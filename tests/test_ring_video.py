"""Watching the entrance while somebody rings: video inside the ring, talking, opening, the fallbacks."""

from __future__ import annotations

import asyncio

import pytest
from fake_panel import ENTRANCE, FakePanel, until

from custom_components.comelit_local.hub import ComelitVipHub
from custom_components.comelit_local.viper.call import RingCall, VideoCall
from custom_components.comelit_local.viper.ctp import OP_MEDIA_REQUEST, OP_RELEASE, OP_SETUP_ACK, OP_VOICESTATUS
from custom_components.comelit_local.viper.session import CAUSE_BUSY, ViperError, ViperRefusedError

SOUND = b"\xd5" * 160


@pytest.fixture(autouse=True)
def _short_waits(monkeypatch):
    monkeypatch.setattr("custom_components.comelit_local.viper.session.IN_CALL_OPEN_TIMEOUT", 0.05)
    monkeypatch.setattr("custom_components.comelit_local.hub.HANG_UP_AFTER_OPEN", 0.1)
    monkeypatch.setattr("custom_components.comelit_local.viper.rtsp.IDLE_GRACE", 0.05)


@pytest.fixture
async def panel(socket_enabled):
    """A panel that, like a 6741W, refuses a new call while it rings."""
    panel = FakePanel()
    await panel.start()
    try:
        yield panel
    finally:
        await panel.stop()


async def _hub(hass, panel, *, audio: bool = False) -> ComelitVipHub:
    hub = ComelitVipHub(hass, "entry", host=panel.host, token="t" * 32, port=panel.port, rtsp_port=0)
    hub.follow_calls = True
    hub.live_audio = audio
    await hub.async_setup()
    return hub


@pytest.fixture
async def hub(hass, panel):
    """A hub without sound."""
    hub = await _hub(hass, panel)
    try:
        yield hub
    finally:
        await hub.async_shutdown()


@pytest.fixture
async def sound_hub(hass, panel):
    """A hub with sound on."""
    hub = await _hub(hass, panel, audio=True)
    try:
        yield hub
    finally:
        await hub.async_shutdown()


async def _ring(hub, panel) -> bytes:
    panel.refuse_call_cause = CAUSE_BUSY
    connection = await panel.ring()
    await until(lambda: hub.ringing)
    return connection


async def _view(hub) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    """Play the relay's stream as an RTSP client."""
    reader, writer = await asyncio.open_connection("127.0.0.1", hub.relay.port)
    url = hub.stream_url("127.0.0.1")
    requests = (
        ("DESCRIBE", url, ""),
        ("SETUP", f"{url}/trackID=0", "Transport: RTP/AVP/TCP;unicast;interleaved=0-1\r\n"),
        ("PLAY", url, "Session: 1\r\n"),
    )
    for number, (method, target, extra) in enumerate(requests, 1):
        writer.write(f"{method} {target} RTSP/1.0\r\nCSeq: {number}\r\n{extra}\r\n".encode())
        await writer.drain()
        async with asyncio.timeout(3):
            head = (await reader.readuntil(b"\r\n\r\n")).decode()
            assert " 200 " in head.splitlines()[0], head
            for line in head.splitlines():
                if line.lower().startswith("content-length:"):
                    await reader.readexactly(int(line.split(":")[1]))
    return reader, writer


async def _next_payload(reader) -> bytes:
    async with asyncio.timeout(3):
        header = await reader.readexactly(4)
        return (await reader.readexactly(int.from_bytes(header[2:4], "big")))[12:]


async def test_live_view_during_a_ring_leaves_it_ringing(hub, panel):
    """The reported bug: the view was refused (cause 8) exactly when somebody rang."""
    connection = await _ring(hub, panel)

    reader, writer = await _view(hub)
    await panel.push_video(b"\x65visitor")

    assert await _next_payload(reader) == b"\x65visitor"
    assert panel.calls == 0  # no call of our own
    assert panel.sent_in_call(OP_SETUP_ACK) == []  # not answered: the others keep ringing
    assert hub.ringing

    writer.close()
    await until(lambda: hub.relay.serving is None)
    await until(lambda: len(panel.closed_handles) >= 4)
    assert panel.hang_ups == 0
    assert hub.session.inbound_call(connection) is not None


async def test_a_second_view_of_the_same_ring(hub, panel):
    await _ring(hub, panel)
    _reader, writer = await _view(hub)
    writer.close()
    await until(lambda: hub.relay.serving is None)

    reader, writer = await _view(hub)
    await until(lambda: len(panel.ring_video_requests) == 2)
    await panel.push_video(b"\x65again")
    assert await _next_payload(reader) == b"\x65again"
    writer.close()


async def test_view_opened_before_the_panel_is_ready(hub, panel):
    panel.offer_media_on_ring = False
    await _ring(hub, panel)
    call = hub._ringing_call()
    opening = asyncio.create_task(hub._start_call(ENTRANCE))
    await asyncio.sleep(0.05)
    assert panel.ring_video_requests == []
    call.ready.set()
    media = await opening
    await until(lambda: panel.ring_video_requests)
    await media.close()


async def test_opening_the_door_keeps_the_view_until_it_closes(hub, panel):
    await _ring(hub, panel)
    reader, writer = await _view(hub)
    await until(lambda: panel.ring_video_requests)

    await hub.async_open(hub.config.doors[0])

    assert panel.in_call_opened == [(ENTRANCE, 1)]
    await until(lambda: len(panel.ring_video_requests) == 2)  # asked again in the answered call
    await asyncio.sleep(0.2)  # past the hang-up that follows an open nobody watches
    assert panel.hang_ups == 0
    await panel.push_video(b"\x65inside")
    assert await _next_payload(reader) == b"\x65inside"

    writer.close()
    await until(lambda: panel.hang_ups == 1)
    assert len(panel.sent_in_call(OP_SETUP_ACK)) == 1


async def test_opening_without_a_view_still_hangs_up(hub, panel):
    await _ring(hub, panel)
    await hub.async_open(hub.config.doors[0])
    await until(lambda: panel.hang_ups == 1)


async def test_talking_answers_the_ring(sound_hub, panel):
    await _ring(sound_hub, panel)
    _reader, writer = await _view(sound_hub)
    await until(lambda: panel.ring_video_requests)
    first = sound_hub.relay._episode.call
    assert isinstance(first, RingCall)
    assert not first.talking
    assert panel.sent_in_call(OP_SETUP_ACK) == []

    await first.send_audio(SOUND)
    await until(lambda: sound_hub.relay._episode.call not in (None, first))
    second = sound_hub.relay._episode.call
    assert second.talking
    assert len(panel.sent_in_call(OP_SETUP_ACK)) == 1
    await until(lambda: len(panel.ring_video_requests) == 2)
    order = [op for _flags, op, _body in panel.in_call if op in (OP_SETUP_ACK, OP_MEDIA_REQUEST, OP_VOICESTATUS)]
    assert order == [
        OP_MEDIA_REQUEST,  # video, unanswered
        OP_SETUP_ACK,
        OP_MEDIA_REQUEST,  # sound
        OP_VOICESTATUS,
        OP_MEDIA_REQUEST,  # sound again
        OP_MEDIA_REQUEST,  # video
    ]
    await second.send_audio(SOUND)
    await until(lambda: panel.received.get(panel.talk_handle))

    writer.close()
    await until(lambda: panel.hang_ups == 1)


async def test_the_view_outlives_the_ring(hub, panel):
    """The ring ends unanswered: the relay calls the entrance, which takes calls again."""
    connection = await _ring(hub, panel)
    reader, writer = await _view(hub)
    await until(lambda: panel.ring_video_requests)

    panel.refuse_call_cause = None
    panel.rtpc_handles.clear()
    await panel.release(connection)
    await until(lambda: panel.calls == 1)
    await until(lambda: isinstance(hub.relay._episode.call, VideoCall) and not isinstance(hub.relay._episode.call, RingCall))
    await panel.push_video(b"\x65later")
    assert await _next_payload(reader) == b"\x65later"
    writer.close()


async def test_a_ring_that_went_silent_is_not_asked_again(hub, panel, monkeypatch):
    """An unanswered ring may never be released; its video stops, and then only a new call helps."""
    monkeypatch.setattr("custom_components.comelit_local.viper.call.MEDIA_START_TIMEOUT", 0.05)
    monkeypatch.setattr("custom_components.comelit_local.viper.call._MEDIA_POLL", 0.02)
    await _ring(hub, panel)
    media = await hub._start_call(ENTRANCE)
    assert isinstance(media, RingCall)
    assert [packet async for packet in media.packets()] == []
    await media.close()

    panel.refuse_call_cause = None
    panel.rtpc_handles.clear()
    call = await hub._start_call(ENTRANCE)
    assert not isinstance(call, RingCall)
    await call.close()


async def test_a_ring_that_starts_while_dialling(hub, panel, monkeypatch):
    await _ring(hub, panel)
    ring = hub._ringing_call()
    answers = iter([None, ring])
    monkeypatch.setattr(hub, "_ring_to_watch", lambda target: next(answers))
    media = await hub._start_call(ENTRANCE)
    assert isinstance(media, RingCall)
    assert panel.calls == 1
    await media.close()


async def test_without_following_rings_the_refusal_is_reported(hub, panel):
    hub.follow_calls = False
    await _ring(hub, panel)
    with pytest.raises(ViperRefusedError):
        await hub._start_call(ENTRANCE)


async def test_a_ring_that_ended_gives_no_media(hub, panel):
    connection = await _ring(hub, panel)
    ring = hub._ringing_call()
    await panel.release(connection)
    await until(lambda: ring.ended)
    with pytest.raises(ViperError):
        await RingCall(hub.session, ring).open()
    assert panel.sent_in_call(OP_RELEASE) == []
