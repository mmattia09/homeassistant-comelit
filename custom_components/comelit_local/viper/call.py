"""Outgoing video call towards an entrance panel.

Setup sequence on the CTPP channel:

    -> 0x0001 INVITE towards the entrance panel
    <- panel answers, we adopt its sequence
    -> open UDPM
    -> 0x0003 capabilities
    <- 0x0003 then 0x000C, call accepted
    -> open two RTPC channels, audio and video
    -> 0x0011 audio media request
    <- 0x0011 naming the handle it wants our audio on
    -> 0x0011 video media request with the settings block

Media arrives as RTP on the media handles, inside the same TCP connection.
Closing sends 0x000E.

With sound, the setup is the one the app uses when it answers: after the
panel's own media request (whose body names the handle it takes our audio
on) comes 0x0070 VOICESTATUS 1, then the audio request again, then the video
request. The panel opens the sound only during setup. G.711 A-law then flows
both ways. That order follows homebridge-comelit-doorbell (Apache-2.0).

While somebody rings, the panel refuses an outgoing call (cause 8, busy), but
it sends video inside the ring itself, even unanswered: see :class:`RingCall`.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import secrets
import struct
from collections.abc import AsyncIterator

from .ctp import (
    FLAG_DATA,
    FLAG_SYN,
    OP_CAPABILITIES,
    OP_MEDIA_REQUEST,
    OP_RELEASE,
    OP_SETUP_ACK,
    OP_VOICESTATUS,
    encode_logaddr,
)
from .rtp import PAYLOAD_PCMA, RtpPacket, build_rtp_packet, parse_rtp_packet
from .session import CtpConnection, InboundCall, ViperError, ViperSession, ViperTimeoutError
from .tasks import end_task

_LOGGER = logging.getLogger(__name__)

_CAPABILITIES = bytes.fromhex("00 03 49 00 27 00 00 00".replace(" ", ""))
_AUDIO_OFFER = bytes.fromhex("00 11 18 02 00 00 00 00".replace(" ", ""))
_VIDEO_OFFER = bytes.fromhex("00 11 14 32 00 00 00 00".replace(" ", ""))

# The panel rounds the request to a mode it has; a 6741W offers 320x240 and 640x240.
SD_RESOLUTION = (320, 240)
HD_RESOLUTION = (800, 480)
MAX_RESOLUTION = (800, 480)
HD_BITRATE = 1000
VIDEO_FPS = 16
MAX_PAYLOAD = 0xFFFF

VIDEO_QUEUE_SIZE = 512
# A 6741W sends about 36 s of video per media request, about 60 s per call if
# the request is repeated, and then nothing, with no RELEASE.
MEDIA_REFRESH = 15.0
MEDIA_START_TIMEOUT = 10.0
MEDIA_SILENCE = 2.0
_MEDIA_POLL = 0.2
# The panel offers its capabilities 0.2 s after the INVITE of a ring.
RING_READY_TIMEOUT = 2.0
# After an answer the panel asks for our sound by itself, usually at once.
RING_TALK_TIMEOUT = 3.0


class VideoCall:
    """A receive-only video call; open it, then iterate :meth:`packets`."""

    def __init__(
        self,
        session: ViperSession,
        target: str,
        *,
        hd: bool = False,
        bitrate: int | None = None,
        audio: bool = False,
        logger: logging.Logger | None = None,
    ) -> None:
        self.session = session
        self.target = target
        # Sound both ways: the entrance's microphone and loudspeaker open for the call.
        self.audio = audio
        self.talk_handle: int | None = None
        self._voice_open = False
        self._tx_sequence = secrets.randbelow(0x10000)
        self._tx_timestamp = secrets.randbits(32)
        self._tx_ssrc = secrets.randbits(32)
        self._tx_first = True
        self.log = logger or _LOGGER
        self.resolution = HD_RESOLUTION if hd else SD_RESOLUTION
        self.bitrate = (HD_BITRATE if hd else 0) if bitrate is None else bitrate
        self.conn: CtpConnection | None = None
        self.udp_handle: int | None = None
        self.audio_handle: int | None = None
        self.video_handle: int | None = None
        self.media_handle: int | None = None
        self.remote_media_handle: int | None = None
        self._video_q: asyncio.Queue[RtpPacket | None] = asyncio.Queue(maxsize=VIDEO_QUEUE_SIZE)
        self._video_handles: set[int] = set()
        self._closed = False
        self._watcher: asyncio.Task | None = None
        self._media_watcher: asyncio.Task | None = None
        self._refresher: asyncio.Task | None = None
        self._last_media: float | None = None
        # What the panel still has to be told, if a close was cut short.
        self._release_conn: CtpConnection | None = None
        self._pending_handles: list[int] = []
        self._voice_pending = False

    # ------------------------------------------------------------------ setup
    async def open(self, timeout: float = 20.0) -> None:
        """Run the call setup; raise if the panel refuses or does not answer."""
        if self.conn is not None:
            return
        source = self.session.source
        if source is None:
            raise ViperError("session has no source address; call get_configuration()")

        self.session.set_incoming_channel_handler(self._on_incoming_channel)
        conn = self.session.new_call_connection(self.target)
        self.conn = conn
        try:
            call_id = secrets.token_bytes(4)
            conn.call_id = call_id  # the panel echoes the INVITE back
            invite = (
                struct.pack(">H", 0x0001)
                + encode_logaddr(source)
                + encode_logaddr(self.target)
                + b"\x01\x20"
                + call_id
                + encode_logaddr(source)
                + b"II"
            )
            await conn.send(invite, FLAG_SYN)
            initial = await conn.wait(timeout=timeout)
            conn.acknowledgement = initial.sequence

            self.udp_handle = await self.session.open_channel("UDPM")
            await conn.send(_CAPABILITIES, FLAG_DATA)
            await conn.wait(opcode=OP_CAPABILITIES, timeout=timeout)
            await conn.wait(opcode=OP_SETUP_ACK, timeout=timeout)

            self.audio_handle = await self.session.open_channel("RTPC")
            await self._open_video_channel()

            audio_offer = self._audio_offer()
            await conn.send(audio_offer, FLAG_DATA)
            panel_request = None
            with contextlib.suppress(ViperTimeoutError):
                panel_request = await conn.wait(opcode=OP_MEDIA_REQUEST, timeout=timeout)
            if panel_request is not None and len(panel_request.body) >= 10:
                # Where the panel takes our sound.
                self.talk_handle = struct.unpack_from("<H", panel_request.body, 8)[0]

            if self.audio:
                # Without VOICESTATUS the panel accepts the audio request but sends no sound.
                await self._voice_status(1)
                self._voice_open = True
                await conn.send(audio_offer, FLAG_DATA)

            await self._request_video()
            self._start_receiving()
        except BaseException:
            await self.close()
            raise

    async def _open_video_channel(self) -> None:
        self.video_handle = await self.session.open_channel("RTPC")
        # The panel sends video on the handle after the one offered.
        self.media_handle = (self.video_handle + 1) & 0xFFFF
        self.session.reserve_handle(self.media_handle)
        self._video_handles = {self.video_handle, self.media_handle}

    def _audio_offer(self) -> bytes:
        return _AUDIO_OFFER + struct.pack("<H", self.audio_handle) + b"\x00\x00"

    def _start_receiving(self) -> None:
        for handle in (self.audio_handle, self.video_handle, self.media_handle):
            if handle is not None:
                self.session.set_binary_handler(handle, self._on_media)
        self._watcher = asyncio.create_task(self._watch_release(), name="comelit_local.call_watch")
        self._media_watcher = asyncio.create_task(self._watch_media(), name="comelit_local.call_media")
        self._refresher = asyncio.create_task(self._refresh_video(), name="comelit_local.call_refresh")

    def _on_incoming_channel(self, name: str, handle: int) -> None:
        """Route a media channel the panel opens towards us."""
        if name != "RTPC":
            return
        self.remote_media_handle = handle
        self._video_handles.add(handle)
        self.session.set_binary_handler(handle, self._on_media)

    def _on_media(self, handle: int, payload: bytes) -> None:
        try:
            packet = parse_rtp_packet(payload)
        except ValueError:
            return
        if packet.payload_type == PAYLOAD_PCMA:
            if not self.audio:
                return
        elif handle not in self._video_handles:
            return
        self._last_media = asyncio.get_running_loop().time()
        if self._video_q.full():
            with contextlib.suppress(asyncio.QueueEmpty):
                self._video_q.get_nowait()
        with contextlib.suppress(asyncio.QueueFull):
            self._video_q.put_nowait(packet)

    async def _watch_release(self) -> None:
        """Finish when the panel releases the call."""
        conn = self.conn
        if conn is None:
            return
        try:
            while True:
                packet = await conn.wait(timeout=3600)
                if packet.opcode == OP_RELEASE or packet.is_fin:
                    self.log.debug("panel released the video call")
                    break
        except ViperTimeoutError, ViperError:
            return
        except asyncio.CancelledError:
            raise
        finally:
            self._signal_end()

    async def _voice_status(self, status: int, conn: CtpConnection | None = None) -> None:
        conn = conn or self.conn
        if conn is None:
            return
        await conn.send(struct.pack(">H", OP_VOICESTATUS) + encode_logaddr(self.target) + bytes((status, 0)), FLAG_DATA)

    @property
    def talking(self) -> bool:
        """Return whether the entrance's loudspeaker takes our sound."""
        return self._voice_open and not self._closed

    async def send_audio(self, alaw: bytes) -> None:
        """Play G.711 A-law (ideally 20 ms, 160 bytes) on the entrance's loudspeaker."""
        handle = self.talk_handle if self.talk_handle is not None else self.audio_handle
        if not self.talking or handle is None or not alaw:
            return
        packet = build_rtp_packet(
            payload_type=PAYLOAD_PCMA,
            sequence=self._tx_sequence,
            timestamp=self._tx_timestamp,
            ssrc=self._tx_ssrc,
            payload=alaw,
            marker=self._tx_first,
        )
        self._tx_first = False
        self._tx_sequence = (self._tx_sequence + 1) & 0xFFFF
        self._tx_timestamp = (self._tx_timestamp + len(alaw)) & 0xFFFFFFFF
        await self.session.send_raw(handle, packet)

    async def _request_video(self) -> None:
        if self.conn is None or self.video_handle is None:
            return
        await self.conn.send(
            _VIDEO_OFFER + struct.pack("<H", self.video_handle) + _video_settings(self.resolution, self.bitrate),
            FLAG_DATA,
        )

    async def _refresh_video(self) -> None:
        """Repeat the video request before the panel's media lease runs out."""
        while True:
            await asyncio.sleep(MEDIA_REFRESH)
            try:
                await self._request_video()
            except ViperError:
                return

    async def _watch_media(self) -> None:
        """Finish when the panel stops sending video, which it does without a RELEASE."""
        loop = asyncio.get_running_loop()
        started = loop.time()
        while True:
            await asyncio.sleep(_MEDIA_POLL)
            now = loop.time()
            if self._last_media is None:
                if now - started > MEDIA_START_TIMEOUT:
                    break
            elif now - self._last_media > MEDIA_SILENCE:
                break
        self.log.debug("no video from %s; treating the call as over", self.target)
        self._on_silence()
        self._signal_end()

    def _on_silence(self) -> None:
        """Note that the panel stopped sending video."""

    # ------------------------------------------------------------------ media
    async def packets(self) -> AsyncIterator[RtpPacket]:
        """Yield video packets, and A-law sound packets when the call has sound, until the call ends."""
        while True:
            packet = await self._video_q.get()
            if packet is None:
                return
            yield packet

    def _signal_end(self) -> None:
        """Queue the end-of-stream sentinel, making room for it if the queue is full."""
        if self._video_q.full():
            with contextlib.suppress(asyncio.QueueEmpty):
                self._video_q.get_nowait()
        with contextlib.suppress(asyncio.QueueFull):
            self._video_q.put_nowait(None)

    # ------------------------------------------------------------------ teardown
    async def close(self) -> None:
        """Release the call and close its channels.

        Local state goes first. The sends to the panel come after, and a close
        cut short by a cancellation finishes them on the next call.
        """
        if not self._closed:
            self._closed = True
            self._voice_pending = self._voice_open
            self._voice_open = False
            self.session.set_incoming_channel_handler(None)
            conn, self.conn = self.conn, None
            handles = [
                handle
                for handle in (
                    self.audio_handle,
                    self.video_handle,
                    self.media_handle,
                    self.remote_media_handle,
                    self.udp_handle,
                )
                if handle is not None
            ]
            self.audio_handle = self.video_handle = self.media_handle = None
            self.remote_media_handle = self.udp_handle = None
            for handle in handles:
                self.session.set_binary_handler(handle, None)
            self._let_go(conn)
            self._pending_handles = handles
            self._signal_end()
        for task in (self._watcher, self._media_watcher, self._refresher):
            if task is not None:
                await end_task(task)
        self._watcher = self._media_watcher = self._refresher = None
        await self._say_goodbye()
        while self._pending_handles:
            with contextlib.suppress(ViperError, OSError, ConnectionError):
                await self.session.close_channel(self._pending_handles[0])
            self._pending_handles.pop(0)

    def _let_go(self, conn: CtpConnection | None) -> None:
        """Give the connection back; the RELEASE still has to be sent."""
        if conn is not None:
            self.session.release_connection(conn)
        self._release_conn = conn

    async def _say_goodbye(self) -> None:
        """Hang up."""
        if self._release_conn is not None:
            if self._voice_pending:
                self._voice_pending = False
                with contextlib.suppress(ViperError, OSError, ConnectionError):
                    await self._voice_status(0, self._release_conn)
            with contextlib.suppress(ViperError, OSError, ConnectionError):
                await self._release_conn.send(struct.pack(">HB", OP_RELEASE, 0), FLAG_DATA)
            self._release_conn = None

    async def __aenter__(self) -> VideoCall:
        await self.open()
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()


class RingCall(VideoCall):
    """The media of a ring, taken inside the call the panel raised.

    Unanswered, the panel sends video only, and the monitor and phones keep
    ringing. With sound on, the first sound a viewer sends (talking) asks for
    an answer: this session ends and the next one answers the ring and has
    sound both ways. Closing an answered one hangs up; closing an unanswered
    one leaves the ring alone.

    Asking for video before the answer, and closing it before answering,
    follow homebridge-comelit-doorbell (Apache-2.0), tested there on a 6741W.
    """

    def __init__(
        self,
        session: ViperSession,
        call: InboundCall,
        *,
        audio: bool = False,
        logger: logging.Logger | None = None,
    ) -> None:
        super().__init__(session, call.event.origin, logger=logger)
        self.call = call
        self.sound = audio
        self._answered = False
        self._hang_up_pending = False
        self._closing = asyncio.Lock()

    async def open(self, timeout: float = RING_READY_TIMEOUT) -> None:
        """Ask for the ring's media; raise if the ring is over."""
        if self.conn is not None:
            return
        call = self.call
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(call.ready.wait(), timeout)
        if call.answer_wanted:
            await self.session.answer_call(call)
        # Held for the whole setup, so an answer (a door being opened) waits for it.
        async with call.lock:
            if call.ended:
                raise ViperError("the ring is over")
            self._answered = self._hang_up_pending = call.answered
            self.audio = self.sound and call.answered
            self.conn = call.conn
            call.media = self
            self.session.set_incoming_channel_handler(self._on_incoming_channel)
            try:
                self.udp_handle = await self.session.open_channel("UDPM")
                if call.answered:
                    self.audio_handle = await self.session.open_channel("RTPC")
                await self._open_video_channel()
                if self.audio:
                    await self._open_sound()
                await self._request_video()
                self._start_receiving()
            except BaseException:
                await self.close()
                raise

    async def _open_sound(self) -> None:
        if self.conn is None:
            return
        request = self.call.expect(OP_MEDIA_REQUEST) if self.call.talk_handle is None else None
        await self.conn.send(self._audio_offer(), FLAG_DATA)
        if request is not None:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(request, RING_TALK_TIMEOUT)
        self.talk_handle = self.call.talk_handle
        await self._voice_status(1)
        self._voice_open = True
        await self.conn.send(self._audio_offer(), FLAG_DATA)

    async def send_audio(self, alaw: bytes) -> None:
        """Play sound at the entrance; on an unanswered ring, ask for an answer first."""
        if self._answered:
            await super().send_audio(alaw)
        elif self.sound and alaw and not self._closed and not self.call.answer_wanted:
            self.log.debug("somebody talks to the visitor; answering the ring")
            self.call.answer_wanted = True
            self._signal_end()

    async def _watch_release(self) -> None:
        """Finish when the ring ends; the session reads its packets."""
        await self.call.expect(OP_RELEASE)
        self._signal_end()

    def _on_silence(self) -> None:
        self.call.video_over = True

    async def close(self) -> None:
        """Close the media channels, and hang up if the ring was answered."""
        # The relay and an answer may both close it.
        async with self._closing:
            await super().close()

    def _let_go(self, conn: CtpConnection | None) -> None:
        """Leave the connection to the session, which follows the ring."""

    async def _say_goodbye(self) -> None:
        if self._hang_up_pending:
            self._hang_up_pending = False
            await self.session.hang_up(self.call)

    @property
    def closed(self) -> bool:
        """Return whether this media session is over."""
        return self._closed


def _video_settings(resolution: tuple[int, int], bitrate: int) -> bytes:
    """Pack the settings block of a video media offer: the largest accepted picture, then the requested one."""
    width, height = resolution
    limit_width, limit_height = MAX_RESOLUTION
    return struct.pack("<HIHHHHBB", MAX_PAYLOAD, bitrate & 0xFFFFFFFF, limit_width, limit_height, width, height, VIDEO_FPS, 0)
