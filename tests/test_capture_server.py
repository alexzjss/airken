"""Servidor completo, com um aiortc no lugar do navegador do celular."""

import asyncio
import fractions
import socket
import ssl
import time

import aiohttp
import av
import numpy as np
import pytest
from aiortc import (
    RTCConfiguration,
    RTCPeerConnection,
    RTCRtpSender,
    RTCSessionDescription,
    VideoStreamTrack,
)

from airken.capture import CaptureServer, server
from airken.config import CaptureConfig
from airken.types import FrameSlot

NO_VERIFY = ssl.create_default_context()
NO_VERIFY.check_hostname = False
NO_VERIFY.verify_mode = ssl.CERT_NONE


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("AIRKEN_HOME", str(tmp_path))


@pytest.fixture
def capture():
    statuses = []
    slot = FrameSlot()
    instance = CaptureServer(CaptureConfig(port=0, host="127.0.0.1"), slot, statuses.append)
    instance.slot, instance.statuses = slot, statuses
    instance.start()
    yield instance
    instance.stop()


def _split(capture):
    base, token = capture.url.split("/#")
    return base, {"X-Airken-Token": token}


async def _until(condition, seconds=8.0):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "tempo esgotado"
        await asyncio.sleep(0.05)


class RedOnTop(VideoStreamTrack):
    """640x360, metade de cima vermelha: confere orientação e ordem dos canais."""

    def __init__(self):
        super().__init__()
        image = np.zeros((360, 640, 3), np.uint8)
        image[:180, :, 0] = 255
        image[180:, :, 2] = 255
        self.image = av.VideoFrame.from_ndarray(image, format="rgb24").reformat(format="yuv420p")
        self.paused = False

    async def recv(self):
        pts, _ = await self.next_timestamp()
        while self.paused:
            await asyncio.sleep(0.05)
        self.image.pts, self.image.time_base = pts, fractions.Fraction(1, 90000)
        return self.image


async def _connect(capture, http, codec="video/H264"):
    base, headers = _split(capture)
    pc = RTCPeerConnection(RTCConfiguration(iceServers=[]))
    track = RedOnTop()
    pc.addTrack(track)
    codecs = RTCRtpSender.getCapabilities("video").codecs
    pc.getTransceivers()[0].setCodecPreferences([c for c in codecs if c.mimeType == codec])
    await pc.setLocalDescription(await pc.createOffer())
    offer = pc.localDescription.sdp.replace(
        "a=sendrecv", "a=extmap:13 urn:3gpp:video-orientation\r\na=sendrecv"
    )
    async with http.post(
        f"{base}/api/offer", json={"type": "offer", "sdp": offer}, headers=headers, ssl=NO_VERIFY
    ) as response:
        assert response.status == 200
        answer = await response.json()
    await pc.setRemoteDescription(RTCSessionDescription(sdp=answer["sdp"], type="answer"))
    return pc, track, answer


@pytest.mark.parametrize("codec", ["video/H264", "video/VP8"])
async def test_streams_fresh_frames_and_reports_status(capture, codec):
    async with aiohttp.ClientSession() as http:
        pc, track, answer = await _connect(capture, http, codec)
        try:
            # Sem CVO negociado, o navegador gira os pixels antes de codificar.
            assert "video-orientation" not in answer["sdp"]
            await _until(lambda: capture.status.phase == "streaming" and capture.status.fps > 0)
            assert (capture.status.width, capture.status.height) == (640, 360)
            assert capture.url == capture.status.url

            # Consumidor lento: recebe o quadro mais novo, nunca uma fila atrasada.
            sequence = []
            for _ in range(4):
                await asyncio.sleep(0.3)
                frame = capture.slot.take(1)
                assert time.perf_counter() - frame.t_recv < 0.2
                sequence.append(frame.seq)
            assert min(np.diff(sequence)) > 3

            assert frame.image.shape == (360, 640, 3) and frame.image.dtype == np.uint8
            assert frame.image[40, 320, 0] > 200 and frame.image[320, 320, 2] > 200

            if codec == "video/H264":
                track.paused = True
                await _until(lambda: capture.status.phase == "waiting")
                track.paused = False
                await _until(lambda: capture.status.phase == "streaming")
        finally:
            await pc.close()


async def test_new_phone_replaces_the_old_one(capture):
    base, headers = _split(capture)

    async with aiohttp.ClientSession() as http:

        async def current():
            async with http.get(f"{base}/api/status", headers=headers, ssl=NO_VERIFY) as response:
                return (await response.json())["session"]

        first, _, answer1 = await _connect(capture, http)
        assert await current() == answer1["session"]
        second, _, answer2 = await _connect(capture, http)
        try:
            assert await current() == answer2["session"] != answer1["session"]
            await _until(lambda: capture.status.phase == "streaming")
        finally:
            await first.close()
            await second.close()


async def test_rejects_bad_requests(capture):
    base, headers = _split(capture)
    wrong = {"X-Airken-Token": "errado"}
    async with aiohttp.ClientSession() as http:

        async def status(method, path, **kwargs):
            async with http.request(method, base + path, ssl=NO_VERIFY, **kwargs) as response:
                return response.status

        for bad in ({}, wrong):
            assert await status("GET", "/api/config", headers=bad) == 403
            assert await status("GET", "/api/status", headers=bad) == 403
            assert await status("POST", "/api/offer", headers=bad, json={}) == 403
        assert await status("POST", "/api/offer", headers=headers, data="{") == 400
        for body in ([], {"type": "offer"}, {"type": "answer", "sdp": "m=video"}):
            assert await status("POST", "/api/offer", headers=headers, json=body) == 400
        garbage = {"type": "offer", "sdp": "m=video lixo"}
        assert await status("POST", "/api/offer", headers=headers, json=garbage) == 400
        huge = {"type": "offer", "sdp": "m=video" + "x" * 100_000}
        assert await status("POST", "/api/offer", headers=headers, json=huge) == 413
        assert await status("GET", "/../config.py") == 404
        assert capture.status.phase == "waiting"

        for path in ("/", "/app.js", "/style.css"):
            async with http.get(base + path, ssl=NO_VERIFY) as response:
                assert response.status == 200
                assert "script-src 'self'" in response.headers["Content-Security-Policy"]


def test_start_and_stop_are_idempotent(capture):
    url = capture.url
    capture.start()
    assert capture.url == url and capture.status.phase == "waiting"
    capture.stop()
    capture.stop()
    assert capture.url == ""
    capture.start()
    assert capture.url.endswith(url.split("#")[1])  # o token vale por toda a execução


def test_stop_from_inside_on_status():
    def on_status(status):
        if status.phase == "waiting":
            instance.stop()

    instance = CaptureServer(CaptureConfig(port=0, host="127.0.0.1"), FrameSlot(), on_status)
    instance.start()
    instance.stop()


def test_busy_port_tries_the_next_then_reports_error(monkeypatch):
    with socket.socket() as busy:
        busy.bind(("0.0.0.0", 0))
        busy.listen()
        port = busy.getsockname()[1]
        config = CaptureConfig(port=port, host="127.0.0.1")

        instance = CaptureServer(config, FrameSlot(), lambda status: None)
        instance.start()
        try:
            assert instance.status.phase == "waiting"
            assert f":{port}/" not in instance.url
        finally:
            instance.stop()

        monkeypatch.setattr(server, "PORT_ATTEMPTS", 1)
        instance.start()
        assert instance.status.phase == "error"
        assert "ocupadas" in instance.status.message
        instance.stop()
