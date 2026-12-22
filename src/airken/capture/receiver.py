"""Uma conexão WebRTC de um celular: só o quadro mais novo segue adiante."""

from __future__ import annotations

import asyncio
import logging
import secrets
import threading
import time
from collections.abc import Callable

import av
from aiortc import (
    MediaStreamTrack,
    RTCConfiguration,
    RTCPeerConnection,
    RTCRtpReceiver,
    RTCSessionDescription,
    jitterbuffer,
)
from aiortc.mediastreams import MediaStreamError

from airken.capture.sdp import tune_answer
from airken.types import Frame, FrameSlot

log = logging.getLogger(__name__)

# O aiortc segura o vídeo até 1 s esperando um pacote perdido. Na rede local a
# retransmissão chega em milissegundos; depois disso é melhor pedir um quadro-chave.
jitterbuffer.MAX_VIDEO_WAIT = int(0.4 * 90000)


class Converter:
    """Converte para RGB fora do loop, sempre o quadro mais recente (os outros são pulados)."""

    def __init__(self, slot: FrameSlot) -> None:
        self._slot = slot
        self._cond = threading.Condition()
        self._pending: tuple[av.VideoFrame, float] | None = None
        self._closed = False
        self._seq = 0
        self._thread = threading.Thread(target=self._run, name="airken-rgb", daemon=True)
        self._thread.start()

    def submit(self, frame: av.VideoFrame, t_recv: float) -> None:
        with self._cond:
            self._pending = (frame, t_recv)
            self._cond.notify()

    def close(self) -> None:
        with self._cond:
            self._closed = True
            self._cond.notify()
        self._thread.join(timeout=2)

    def _run(self) -> None:
        while True:
            with self._cond:
                self._cond.wait_for(lambda: self._pending is not None or self._closed)
                if self._closed:
                    return
                frame, t_recv = self._pending
                self._pending = None
            try:
                image = frame.to_ndarray(format="rgb24")
            except Exception:
                log.exception("Falha ao converter o quadro")
                continue
            self._seq += 1
            self._slot.put(Frame(image=image, seq=self._seq, t_recv=t_recv))


class PhoneSession:
    """``on_message`` recebe o texto que o celular manda pelo canal de dados."""

    def __init__(
        self,
        converter: Converter,
        on_first_frame: Callable[[], None],
        on_message: Callable[[str], None] = lambda text: None,
        on_channel: Callable[[], None] = lambda: None,
    ) -> None:
        self.id = secrets.token_hex(8)
        self.created = time.perf_counter()
        self.last_frame = 0.0
        self.frames = 0  # quadros decodificados, inclusive os pulados
        self.width = 0
        self.height = 0
        self._converter = converter
        self._on_first_frame = on_first_frame
        self._tasks: set[asyncio.Task] = set()
        # Sem STUN/TURN (o padrão do aiortc consultaria um servidor do Google).
        self.pc = RTCPeerConnection(RTCConfiguration(iceServers=[]))
        self.pc.on("track", self._on_track)
        self.pc.on("datachannel", self._on_datachannel)
        self._on_message, self._on_channel = on_message, on_channel
        self._channel = None

    def _on_datachannel(self, channel) -> None:
        self._channel = channel
        channel.on("message", lambda data: self._on_message(data) if type(data) is str else None)
        self._on_channel()

    def send(self, text: str) -> None:
        """Só no loop da captura. Sem canal aberto, a mensagem se perde: nenhuma é essencial."""
        if self._channel is not None and self._channel.readyState == "open":
            self._channel.send(text)

    async def answer(self, offer_sdp: str) -> str:
        transceiver = self.pc.addTransceiver("video", direction="recvonly")
        # H.264 primeiro: o celular codifica em hardware e o PC decodifica 2x mais rápido.
        codecs = RTCRtpReceiver.getCapabilities("video").codecs
        order = ["video/h264", "video/vp8", "video/rtx"]
        transceiver.setCodecPreferences(
            sorted(codecs, key=lambda c: order.index(c.mimeType.lower()))
        )
        await self.pc.setRemoteDescription(RTCSessionDescription(sdp=offer_sdp, type="offer"))
        await self.pc.setLocalDescription(await self.pc.createAnswer())  # já reúne o ICE
        return tune_answer(self.pc.localDescription.sdp)

    async def close(self) -> None:
        for task in self._tasks:
            task.cancel()
        try:
            await asyncio.wait_for(self.pc.close(), timeout=3)
        except Exception:
            log.warning("Falha ao encerrar a conexão com o celular", exc_info=True)

    def _on_track(self, track: MediaStreamTrack) -> None:
        if track.kind == "video":
            task = asyncio.ensure_future(self._consume(track))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

    async def _consume(self, track: MediaStreamTrack) -> None:
        try:
            while True:
                frame = await track.recv()
                count = 1
                # A fila do aiortc não tem limite: esvazia e fica só com o mais novo.
                queue: asyncio.Queue = track._queue
                while not queue.empty():
                    newer = queue.get_nowait()
                    if newer is None:
                        return
                    frame, count = newer, count + 1
                now = time.perf_counter()
                first = not self.frames
                self.frames += count
                self.last_frame = now
                self.width, self.height = frame.width, frame.height
                self._converter.submit(frame, now)
                if first:
                    self._on_first_frame()
        except MediaStreamError:
            pass
