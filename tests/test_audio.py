"""Sound both ways: the call's setup, the entrance's microphone, the loudspeaker, and the RTSP relay's tracks."""

from __future__ import annotations

import asyncio
import contextlib
import struct

import pytest
from fake_panel import ENTRANCE, FakePanel, until

from custom_components.comelit_local.viper.call import VideoCall
from custom_components.comelit_local.viper.ctp import OP_MEDIA_REQUEST, OP_VOICESTATUS
from custom_components.comelit_local.viper.rtp import PAYLOAD_PCMA, RtpPacket, parse_rtp_packet
from custom_components.comelit_local.viper.rtsp import DEFAULT_HOST, RtspRelay
from custom_components.comelit_local.viper.session import ViperSession

# ------------------------------------------------------------------ the call


@pytest.fixture
async def panel(socket_enabled):
    """A panel listening on a free port."""
    panel = FakePanel()
    await panel.start()
    try:
        yield panel
    finally:
        await panel.stop()


@pytest.fixture
async def session(panel):
    """A session already registered with that panel."""
    session = ViperSession(panel.host, panel.port)
    await session.connect()
    await session.authenticate("t" * 32)
    await session.get_configuration()
    await session.start_ctp()
    try:
        yield session
    finally:
        await session.close()


async def _drain(call: VideoCall, seen: list[RtpPacket]) -> None:
    async for packet in call.packets():
        seen.append(packet)


async def test_sound_opens_the_voice_during_setup(session, panel):
    call = VideoCall(session, ENTRANCE, audio=True)
    await call.open()
    try:
        # The video request gets no answer, so open() can return before the panel has read everything.
        await until(lambda: panel.media_requests == 3)
        assert panel.voice_status == [(ENTRANCE, 1)]
        # Audio request, VOICESTATUS, audio request again, then video.
        sequence = [op for op in panel.call_opcodes if op in (OP_MEDIA_REQUEST, OP_VOICESTATUS)]
        assert sequence == [OP_MEDIA_REQUEST, OP_VOICESTATUS, OP_MEDIA_REQUEST, OP_MEDIA_REQUEST]
        assert call.talk_handle == panel.talk_handle
        assert call.talking
    finally:
        await call.close()


async def test_without_sound_no_voicestatus(session, panel):
    call = VideoCall(session, ENTRANCE)
    await call.open()
    seen: list[RtpPacket] = []
    reader = asyncio.create_task(_drain(call, seen))
    try:
        await panel.push_audio()
        await panel.push_video(b"\x65x")
        await until(lambda: seen)
        await asyncio.sleep(0.02)
        assert panel.voice_status == []
        assert [packet.payload_type for packet in seen] == [96]
        assert not call.talking
        await call.send_audio(b"\xd5" * 160)
        await asyncio.sleep(0.02)
        assert panel.talk_handle not in panel.received
    finally:
        await call.close()
        reader.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await reader


async def test_entrance_sound_is_delivered(session, panel):
    call = VideoCall(session, ENTRANCE, audio=True)
    await call.open()
    seen: list[RtpPacket] = []
    reader = asyncio.create_task(_drain(call, seen))
    try:
        await panel.push_audio(b"\x55" * 160)
        await until(lambda: seen)
        assert seen[0].payload_type == PAYLOAD_PCMA
        assert seen[0].payload == b"\x55" * 160
    finally:
        await call.close()
        reader.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await reader


async def test_talk_goes_to_the_handle_the_panel_named(session, panel):
    call = VideoCall(session, ENTRANCE, audio=True)
    await call.open()
    try:
        await call.send_audio(b"\x01" * 160)
        await call.send_audio(b"\x02" * 160)
        await until(lambda: len(panel.received.get(panel.talk_handle, [])) == 2)
        first, second = (parse_rtp_packet(raw) for raw in panel.received[panel.talk_handle])
        assert first.payload_type == second.payload_type == PAYLOAD_PCMA
        assert first.marker and not second.marker
        assert (second.sequence - first.sequence) & 0xFFFF == 1
        assert (second.timestamp - first.timestamp) & 0xFFFFFFFF == 160
        assert second.payload == b"\x02" * 160
    finally:
        await call.close()


async def test_talk_without_a_named_handle_uses_our_audio_channel(session, panel):
    panel.talk_handle = None
    call = VideoCall(session, ENTRANCE, audio=True)
    await call.open()
    try:
        await call.send_audio(b"\x03" * 160)
        await until(lambda: call.audio_handle in panel.received)
    finally:
        await call.close()


async def test_close_closes_the_voice_before_releasing(session, panel):
    call = VideoCall(session, ENTRANCE, audio=True)
    await call.open()

    await call.close()
    await until(lambda: panel.releases == 1)

    # The panel reads in order, so the voice was closed before the release arrived.
    assert panel.voice_status == [(ENTRANCE, 1), (ENTRANCE, 0)]
    await call.send_audio(b"\x04" * 160)  # after close: ignored
    assert not call.talking


# ------------------------------------------------------------------ the relay


class TalkingCall:
    """A call the test feeds, recording what is played on the loudspeaker."""

    def __init__(self) -> None:
        self.closed = False
        self.spoken: list[bytes] = []
        self._queue: asyncio.Queue = asyncio.Queue()

    async def packets(self):
        while True:
            packet = await self._queue.get()
            if packet is None:
                return
            yield packet

    async def send_audio(self, alaw: bytes) -> None:
        self.spoken.append(alaw)

    async def close(self) -> None:
        self.closed = True
        self._queue.put_nowait(None)

    def push(self, packet: RtpPacket) -> None:
        self._queue.put_nowait(packet)


class Client:
    """A minimal RTSP client over a real socket."""

    def __init__(self, reader, writer, port: int) -> None:
        self.reader, self.writer = reader, writer
        self.url = f"rtsp://{DEFAULT_HOST}:{port}/comelit"
        self.cseq = 0

    async def request(self, method: str, url: str | None = None, **headers: str):
        self.cseq += 1
        lines = [f"{method} {url or self.url} RTSP/1.0", f"CSeq: {self.cseq}"]
        lines += [f"{name.replace('_', '-')}: {value}" for name, value in headers.items()]
        self.writer.write(("\r\n".join(lines) + "\r\n\r\n").encode())
        await self.writer.drain()
        while True:
            first = await asyncio.wait_for(self.reader.readexactly(1), 5)
            if first == b"$":
                await self.frame(already=True)
                continue
            status = (first + await self.reader.readline()).decode().split()[1]
            headers_in: dict[str, str] = {}
            while raw := (await self.reader.readline()).decode().strip():
                name, _, value = raw.partition(":")
                headers_in[name.strip().lower()] = value.strip()
            body = await self.reader.readexactly(int(headers_in.get("content-length", 0)))
            return int(status), headers_in, body.decode()

    async def frame(self, *, already: bool = False) -> tuple[int, bytes]:
        if not already:
            assert await asyncio.wait_for(self.reader.readexactly(1), 5) == b"$"
        channel = (await self.reader.readexactly(1))[0]
        length = int.from_bytes(await self.reader.readexactly(2), "big")
        return channel, await self.reader.readexactly(length)

    def send_interleaved(self, channel: int, payload: bytes) -> None:
        self.writer.write(b"$" + bytes((channel,)) + struct.pack(">H", len(payload)) + payload)


async def _relay(audio: bool):
    calls: list[TalkingCall] = []

    async def _factory(target=None):
        call = TalkingCall()
        calls.append(call)
        return call

    relay = RtspRelay(_factory, port=0, audio=audio)
    await relay.start()
    relay.port = relay._server.sockets[0].getsockname()[1]
    return relay, calls


@pytest.fixture
async def relays(socket_enabled):
    """Make relays and clients, and close them however the test ends."""
    made: list[RtspRelay] = []
    clients: list[Client] = []

    async def _make(audio: bool = True):
        relay, calls = await _relay(audio)
        made.append(relay)
        reader, writer = await asyncio.open_connection(DEFAULT_HOST, relay.port)
        client = Client(reader, writer, relay.port)
        clients.append(client)
        return relay, calls, client

    try:
        yield _make
    finally:
        for client in clients:
            with contextlib.suppress(Exception):
                client.writer.close()
        for relay in made:
            await relay.stop()


def _pcma(payload: bytes, sequence: int = 1, timestamp: int = 160) -> RtpPacket:
    return RtpPacket(marker=False, payload_type=PAYLOAD_PCMA, sequence=sequence, timestamp=timestamp, ssrc=9, payload=payload)


def _rtp(payload: bytes, sequence: int = 1, payload_type: int = PAYLOAD_PCMA) -> bytes:
    return struct.pack(">BBHII", 0x80, payload_type, sequence, sequence * 160, 7) + payload


async def test_sdp_has_no_sound_unless_enabled(relays):
    _relay, _calls, client = await relays(audio=False)
    _code, _headers, sdp = await client.request("DESCRIBE", Require="www.onvif.org/ver20/backchannel")
    assert "m=audio" not in sdp


async def test_sdp_sound_and_backchannel(relays):
    _relay, _calls, client = await relays()
    _code, _headers, plain = await client.request("DESCRIBE")
    assert plain.count("m=audio") == 1
    assert "PCMA/8000" in plain and "a=recvonly" in plain

    _code, _headers, onvif = await client.request("DESCRIBE", Require="www.onvif.org/ver20/backchannel")
    assert onvif.count("m=audio") == 2
    assert "a=control:trackID=2" in onvif and "a=sendonly" in onvif


async def _play_all(client: Client) -> None:
    assert (await client.request("DESCRIBE", Require="www.onvif.org/ver20/backchannel"))[0] == 200
    base = client.url
    assert (await client.request("SETUP", f"{base}/trackID=0", Transport="RTP/AVP/TCP;unicast;interleaved=0-1"))[0] == 200
    assert (await client.request("SETUP", f"{base}/trackID=1", Transport="RTP/AVP/TCP;unicast;interleaved=2-3"))[0] == 200
    assert (await client.request("SETUP", f"{base}/trackID=2", Transport="RTP/AVP/TCP;unicast;interleaved=4-5"))[0] == 200
    assert (await client.request("PLAY", Session="s"))[0] == 200


async def test_entrance_sound_on_the_audio_channel(relays):
    relay, calls, client = await relays()
    await _play_all(client)
    await until(lambda: relay.viewers == 1)

    calls[0].push(_pcma(b"\x11" * 160))
    channel, data = await client.frame()

    assert channel == 2
    packet = parse_rtp_packet(data)
    assert packet.payload_type == PAYLOAD_PCMA
    assert packet.payload == b"\x11" * 160


async def test_sound_is_not_mistaken_for_parameter_sets(relays):
    relay, calls, client = await relays()
    await _play_all(client)
    await until(lambda: relay.viewers == 1)

    calls[0].push(_pcma(b"\x67" + b"\x00" * 159))  # 0x67 & 0x1f == 7, an SPS if it were video
    await client.frame()

    assert relay._sps == {}


async def test_backchannel_is_played_in_20ms_frames(relays):
    relay, calls, client = await relays()
    await _play_all(client)
    await until(lambda: relay.viewers == 1)

    client.send_interleaved(4, _rtp(b"\x21" * 100, 1))
    client.send_interleaved(4, _rtp(b"\x22" * 100, 2))
    client.send_interleaved(4, _rtp(b"\x23" * 120, 3))
    await client.writer.drain()
    await until(lambda: len(calls[0].spoken) == 2)

    assert calls[0].spoken == [b"\x21" * 100 + b"\x22" * 60, b"\x22" * 40 + b"\x23" * 120]


async def test_rtcp_and_other_codecs_are_ignored(relays):
    relay, calls, client = await relays()
    await _play_all(client)
    await until(lambda: relay.viewers == 1)

    client.send_interleaved(1, b"\x81\xc9\x00\x01" + b"\x00" * 4)  # an RTCP receiver report
    client.send_interleaved(4, _rtp(b"\x00" * 160, 1, payload_type=0))  # PCMU, not offered
    # A request after the interleaved data is still understood.
    assert (await client.request("GET_PARAMETER", Session="s"))[0] == 200

    assert calls[0].spoken == []


async def test_rtcp_does_not_break_a_video_only_relay(relays):
    relay, _calls, client = await relays(audio=False)
    assert (await client.request("DESCRIBE"))[0] == 200
    assert (await client.request("SETUP", Transport="RTP/AVP/TCP;unicast;interleaved=0-1"))[0] == 200
    assert (await client.request("PLAY", Session="s"))[0] == 200
    await until(lambda: relay.viewers == 1)

    client.send_interleaved(1, b"\x81\xc9\x00\x01" + b"\x00" * 4)

    assert (await client.request("GET_PARAMETER", Session="s"))[0] == 200


async def test_sound_tracks_refused_without_sound(relays):
    _relay, _calls, client = await relays(audio=False)
    await client.request("DESCRIBE")

    code, _headers, _body = await client.request(
        "SETUP", f"{client.url}/trackID=1", Transport="RTP/AVP/TCP;unicast;interleaved=2-3"
    )

    assert code == 404
