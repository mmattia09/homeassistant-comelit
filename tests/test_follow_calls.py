"""Taking part in rings: echo, capabilities, answer, open inside the call, hang up."""

from __future__ import annotations

import asyncio
import struct

import pytest
from fake_panel import ENTRANCE, FakePanel, until

from custom_components.comelit_local.viper.ctp import (
    APP_CAPABILITIES,
    FLAG_DATA_FIN,
    OP_CAPABILITIES,
    OP_INVITE,
    OP_OPEN_DOOR,
    OP_RELEASE,
    OP_SETUP_ACK,
    SETUP_ACK_BODY,
    encode_logaddr,
)
from custom_components.comelit_local.viper.session import ViperRefusedError, ViperSession


@pytest.fixture(autouse=True)
def _short_waits(monkeypatch):
    """A 6741W never replies to an open inside a call; do not wait the full timeout for it."""
    monkeypatch.setattr("custom_components.comelit_local.viper.session.IN_CALL_OPEN_TIMEOUT", 0.1)


@pytest.fixture
async def panel(socket_enabled):
    """A panel listening on a free port."""
    panel = FakePanel()
    await panel.start()
    try:
        yield panel
    finally:
        await panel.stop()


async def _session(panel: FakePanel, *, follow: bool) -> ViperSession:
    session = ViperSession(panel.host, panel.port)
    session.follow_calls = follow
    await session.connect()
    await session.authenticate("t" * 32)
    await session.get_configuration()
    await session.start_ctp()
    return session


@pytest.fixture
async def session(panel):
    """A session that follows rings."""
    session = await _session(panel, follow=True)
    try:
        yield session
    finally:
        await session.close()


async def _ringing(session: ViperSession, panel: FakePanel):
    ends: list[int | None] = []
    session.on_call_end = lambda event, cause: ends.append(cause)
    connection = await panel.ring()
    await until(lambda: session.inbound_call(connection) is not None and panel.sent_in_call(OP_CAPABILITIES))
    return session.inbound_call(connection), connection, ends


async def test_ring_is_echoed_and_capabilities_answered(session, panel):
    call, _connection, _ends = await _ringing(session, panel)

    assert len(panel.sent_in_call(OP_INVITE)) == 1
    assert panel.sent_in_call(OP_CAPABILITIES) == [APP_CAPABILITIES]
    # Following is not answering: the other devices keep ringing.
    assert panel.sent_in_call(OP_SETUP_ACK) == []
    assert not call.answered


async def test_retransmission_is_acknowledged_once_more(session, panel):
    call, connection, _ends = await _ringing(session, panel)
    acks = panel.acks

    # The panel repeats its CAPABILITIES with the same sequence number.
    await panel._send_ctp(connection, struct.pack(">H", OP_CAPABILITIES) + b"\x50\x03\x3b\x00\x00\x00", 0x40)
    await until(lambda: panel.acks > acks)

    assert len(panel.sent_in_call(OP_CAPABILITIES)) == 1
    assert not call.ended


async def test_without_following_the_ring_is_only_acknowledged(panel):
    session = await _session(panel, follow=False)
    try:
        connection = await panel.ring()
        await until(lambda: panel.acks > 0)
        await asyncio.sleep(0.05)
        assert session.inbound_call(connection) is None
        assert panel.sent_in_call(OP_INVITE) == []
        assert panel.sent_in_call(OP_CAPABILITIES) == []
    finally:
        await session.close()


async def test_open_in_call_answers_then_opens(session, panel):
    call, _connection, _ends = await _ringing(session, panel)

    assert await session.open_in_call(call, ENTRANCE, 1)

    assert panel.sent_in_call(OP_SETUP_ACK) == [SETUP_ACK_BODY]
    assert panel.in_call_opened == [(ENTRANCE, 1)]
    assert panel.sent_in_call(OP_OPEN_DOOR) == [struct.pack(">H", OP_OPEN_DOOR) + encode_logaddr(ENTRANCE) + b"\x01"]
    assert call.answered


async def test_output_zero_is_sent_as_one(session, panel):
    call, _connection, _ends = await _ringing(session, panel)

    await session.open_in_call(call, ENTRANCE, 0)

    assert panel.in_call_opened == [(ENTRANCE, 1)]


async def test_refused_open_in_call_raises(session, panel):
    call, _connection, _ends = await _ringing(session, panel)
    panel.refuse_open_in_call_cause = 8

    with pytest.raises(ViperRefusedError):
        await session.open_in_call(call, ENTRANCE, 1)


async def test_open_after_the_ring_ended_falls_back(session, panel):
    call, connection, ends = await _ringing(session, panel)
    await panel.release(connection)
    await until(lambda: ends == [0])

    assert call.ended
    assert session.inbound_call(connection) is None
    assert not await session.open_in_call(call, ENTRANCE, 1)
    assert panel.in_call_opened == []


async def test_hang_up_releases_and_reports_the_end(session, panel):
    call, connection, ends = await _ringing(session, panel)
    await session.answer_call(call)

    await session.hang_up(call)
    await until(lambda: ends == [None])

    flags, _op, body = next(entry for entry in panel.in_call if entry[1] == OP_RELEASE)
    assert flags == FLAG_DATA_FIN
    assert body == struct.pack(">HB", OP_RELEASE, 0)
    assert panel.hang_ups == 1
    assert session.inbound_call(connection) is None
    # A second hang-up sends nothing.
    await session.hang_up(call)
    assert panel.hang_ups == 1


async def test_answer_is_sent_once(session, panel):
    call, _connection, _ends = await _ringing(session, panel)

    await asyncio.gather(session.answer_call(call), session.answer_call(call))

    assert len(panel.sent_in_call(OP_SETUP_ACK)) == 1


async def test_disconnect_ends_followed_calls(session, panel):
    call, connection, _ends = await _ringing(session, panel)

    await panel.drop()
    await until(lambda: call.ended)

    assert session.inbound_call(connection) is None
    assert connection not in session._connections
