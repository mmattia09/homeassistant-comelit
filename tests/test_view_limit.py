"""Stopgaps for a live view that keeps the monitor busy: opening with the view up, and the view limit."""

from __future__ import annotations

import asyncio

import pytest
from fake_panel import ENTRANCE, FakePanel, until
from test_ring_video import _hub, _next_payload, _view

from custom_components.comelit_local.viper.models import Actuator
from custom_components.comelit_local.viper.session import CAUSE_BUSY, ViperRefusedError

RTSP = "custom_components.comelit_local.viper.rtsp"


@pytest.fixture(autouse=True)
def _short_waits(monkeypatch):
    monkeypatch.setattr(f"{RTSP}.IDLE_GRACE", 0.05)
    monkeypatch.setattr(f"{RTSP}.VIEW_RECHECK", 0.02)
    monkeypatch.setattr(f"{RTSP}.REST_KEEPALIVE", 0.02)
    monkeypatch.setattr("custom_components.comelit_local.hub.OPEN_RETRY_DELAYS", (0.0, 0.02))


@pytest.fixture
async def panel(socket_enabled):
    """A panel that, like a 6741W, refuses a door release while the client's own call is up."""
    panel = FakePanel()
    panel.busy_in_own_call = True
    await panel.start()
    try:
        yield panel
    finally:
        await panel.stop()


@pytest.fixture
async def hub(hass, panel):
    hub = await _hub(hass, panel)
    try:
        yield hub
    finally:
        await hub.async_shutdown()


async def _payload(reader, wanted: bytes) -> None:
    """Read past the empty reports of a resting view until ``wanted`` arrives."""
    async with asyncio.timeout(3):
        while True:
            header = await reader.readexactly(4)
            body = await reader.readexactly(int.from_bytes(header[2:4], "big"))
            if header[1] == 0 and body[12:] == wanted:
                return


async def _status(hub) -> str:
    """Return the status line a player gets when it dials by itself."""
    reader, writer = await asyncio.open_connection("127.0.0.1", hub.relay.port)
    writer.write(f"DESCRIBE {hub.stream_url('127.0.0.1')} RTSP/1.0\r\nCSeq: 1\r\n\r\n".encode())
    async with asyncio.timeout(3):
        line = (await reader.readline()).decode()
    writer.close()
    return line


# ------------------------------------------------------------------ opening
async def test_open_with_the_view_up_hangs_up_opens_and_resumes(hub, panel):
    """The reported bug: with the view up the monitor answered busy (cause 8) and the door stayed shut."""
    reader, writer = await _view(hub)

    await hub.async_open(hub.config.doors[0])

    assert panel.refused_opens == 1
    assert panel.opened == [(ENTRANCE, 1)]  # once
    await until(lambda: panel.calls == 2 and panel.media_requests >= 2)
    await panel.push_video(b"\x65back")
    await _payload(reader, b"\x65back")  # same viewer, new call
    writer.close()
    await until(lambda: panel.own_call is None)


async def test_actuator_with_the_view_up(hub, panel):
    _reader, writer = await _view(hub)
    await hub.async_open(Actuator(id=0, name="Light", address=ENTRANCE, module_index=1, output_index=2))
    assert panel.fired == [(ENTRANCE, 1, 2)]
    writer.close()


async def test_open_without_a_view_does_not_wait_when_busy(hub, panel):
    """Somebody else is in a call: nothing of ours to hang up."""
    panel.open_cause = CAUSE_BUSY
    with pytest.raises(ViperRefusedError):
        await hub.async_open(hub.config.doors[0])
    assert len(panel.opened) == 1


async def test_still_busy_after_hanging_up_raises_and_the_view_resumes(hub, panel):
    _reader, writer = await _view(hub)
    panel.open_cause = CAUSE_BUSY
    with pytest.raises(ViperRefusedError):
        await hub.async_open(hub.config.doors[0])
    assert len(panel.opened) == 2  # both retries
    await until(lambda: panel.calls == 2)
    writer.close()


async def test_no_call_starts_while_set_aside(hub, panel):
    _reader, writer = await _view(hub)
    async with hub.relay.set_aside():
        await until(lambda: panel.own_call is None)
        await asyncio.sleep(0.1)
        assert panel.calls == 1
    await until(lambda: panel.calls == 2)
    writer.close()


# ------------------------------------------------------------------ limit
@pytest.fixture
async def rested(hub, panel, monkeypatch):
    """A viewer whose view reached the limit."""
    monkeypatch.setattr(f"{RTSP}.VIEW_LIMIT", 0.2)
    reader, writer = await _view(hub)
    await until(lambda: hub.relay._resting is not None)
    await until(lambda: panel.own_call is None)
    monkeypatch.setattr(f"{RTSP}.VIEW_LIMIT", 60.0)
    yield reader, writer
    writer.close()


async def test_a_forgotten_view_frees_the_monitor(hub, panel, rested):
    reader, _writer = rested
    assert hub.relay.serving is None
    async with asyncio.timeout(3):
        header = await reader.readexactly(4)  # kept connected, so the player does not dial again
    assert header[1] == 1
    assert " 503 " in await _status(hub)
    await asyncio.sleep(0.1)
    assert panel.calls == 1

    await hub.async_open(hub.config.doors[0])
    assert panel.refused_opens == 0


async def test_opening_the_view_again_wakes_it(hub, panel, rested):
    reader, _writer = rested
    await hub.async_wake_view(ENTRANCE)
    await until(lambda: panel.calls == 2 and panel.media_requests >= 2)
    await panel.push_video(b"\x65again")
    await _payload(reader, b"\x65again")
    assert " 200 " in await _status(hub)


async def test_a_ring_wakes_it(hub, panel, rested):
    reader, _writer = rested
    panel.refuse_call_cause = CAUSE_BUSY
    await panel.ring()
    await until(lambda: panel.ring_video_requests)
    await panel.push_video(b"\x65visitor")
    await _payload(reader, b"\x65visitor")


async def test_wakes_after_every_viewer_left(hub, panel, rested):
    _reader, writer = rested
    writer.close()
    await until(lambda: hub.relay.viewers == 0)
    assert " 503 " in await _status(hub)
    await hub.async_wake_view(ENTRANCE)
    assert panel.calls == 1  # nobody is watching yet
    reader, writer = await _view(hub)
    await panel.push_video(b"\x65new")
    assert await _next_payload(reader) == b"\x65new"
    writer.close()


async def test_reopening_restarts_the_limit(hub, panel, monkeypatch):
    monkeypatch.setattr(f"{RTSP}.VIEW_LIMIT", 0.4)
    _reader, writer = await _view(hub)
    for _ in range(4):
        await asyncio.sleep(0.2)
        await hub.async_wake_view(ENTRANCE)
    assert hub.relay._resting is None
    assert panel.calls == 1
    await until(lambda: hub.relay._resting is not None)
    writer.close()


async def test_a_remote_viewer_has_no_limit(hub, panel, monkeypatch):
    monkeypatch.setattr(f"{RTSP}._Client.local", property(lambda self: False))
    monkeypatch.setattr(f"{RTSP}.VIEW_LIMIT", 0.05)
    _reader, writer = await _view(hub)
    await asyncio.sleep(0.3)
    assert hub.relay._resting is None
    assert hub.relay.serving == ENTRANCE
    writer.close()


async def test_shutdown_while_resting(hub, panel, rested):
    task = hub.relay._rest_task
    await hub.async_shutdown()
    assert task.done()
