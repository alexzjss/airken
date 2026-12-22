"""Servidor completo, com um aiortc no lugar do navegador do celular."""

import asyncio
import fractions
import os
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
from airken.capture.pairing import Pairing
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


async def _connect(capture, http, codec="video/H264", track=None, prepare=None):
    base, headers = _split(capture)
    pc = RTCPeerConnection(RTCConfiguration(iceServers=[]))
    track = track or RedOnTop()
    pc.addTrack(track)
    codecs = RTCRtpSender.getCapabilities("video").codecs
    pc.getTransceivers()[0].setCodecPreferences([c for c in codecs if c.mimeType == codec])
    if prepare:
        prepare(pc)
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


async def test_pc_asks_the_phone_for_fewer_frames(capture):
    async with aiohttp.ClientSession() as http:
        heard, opened = [], []

        def prepare(pc):
            channel = pc.createDataChannel("airken")
            channel.on("open", lambda: opened.append(1))
            channel.on("message", heard.append)

        capture.rest(True)  # antes de haver celular: ele fica sabendo ao chegar
        pc, *_ = await _connect(capture, http, prepare=prepare)
        try:
            await _until(lambda: heard == ['{"rest": true}'])
            await _until(lambda: capture.status.phase == "streaming" and capture.status.resting)
            capture.rest(False)
            await _until(lambda: heard[-1] == '{"rest": false}')
            await _until(lambda: not capture.status.resting)
        finally:
            await pc.close()


class Rotating(RedOnTop):
    """Como um celular girado no meio da transmissão: os lados da imagem trocam."""

    def turn(self, width, height):
        image = np.zeros((height, width, 3), np.uint8)
        image[: height // 2, :, 0] = 255
        image[height // 2 :, :, 2] = 255
        self.image = av.VideoFrame.from_ndarray(image, format="rgb24").reformat(format="yuv420p")


@pytest.mark.parametrize("codec", ["video/H264", "video/VP8"])
async def test_rotation_mid_stream(capture, codec):
    async with aiohttp.ClientSession() as http:
        track = Rotating()
        track.turn(360, 640)
        pc, _, answer = await _connect(capture, http, codec, track)
        try:
            for width, height in ((360, 640), (640, 360), (360, 640)):
                track.turn(width, height)

                def arrived(size=(width, height)):
                    status = capture.status
                    return status.phase == "streaming" and (status.width, status.height) == size

                await _until(arrived)
                await asyncio.sleep(0.2)
                image = capture.slot.take(1).image
                assert image.shape == (height, width, 3)
                # Em pé: vermelho em cima, azul embaixo, sem faixas nem corte.
                for x in (20, width - 20):
                    assert image[20, x, 0] > 200 and image[height - 20, x, 2] > 200
            async with http.get(
                f"{_split(capture)[0]}/api/status", headers=_split(capture)[1], ssl=NO_VERIFY
            ) as response:
                assert (await response.json())["session"] == answer["session"]  # sem reconectar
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

        for path in server.PAGES:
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
    assert capture.url == url  # mesmo segredo e mesma porta ao reabrir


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


def _server(port=0):
    return CaptureServer(CaptureConfig(port=port, host="127.0.0.1"), FrameSlot(), lambda s: None)


async def test_pairing_survives_restart_and_can_be_forgotten(capture, tmp_path):
    base, headers = _split(capture)
    async with aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True)) as http:

        async def config(sent):
            async with http.get(f"{base}/api/config", headers=sent, ssl=NO_VERIFY) as response:
                return response.status

        assert not capture.paired
        pc, _, _ = await _connect(capture, http)
        try:
            # O disco vem um instante depois da memória, em outra thread
            await _until(lambda: Pairing(tmp_path / "pairing.json").paired)
            assert capture.paired
            url = capture.url
            again = _server()
            assert again.paired and again._pairing.token == headers["X-Airken-Token"]
            assert again._pairing.port == int(base.rsplit(":", 1)[1])

            assert await config(headers) == 200
            # Página sem o token (armazenamento apagado): o cookie basta, mas só com o cabeçalho.
            assert await config({"X-Airken-Token": ""}) == 200
            assert await config({}) == 403

            capture.forget_devices()
            assert not capture.paired and capture.url != url
            assert capture.status.phase == "waiting" and capture._session is None
            assert await config(headers) == 403
            assert await config(_split(capture)[1]) == 200
            assert not _server().paired
        finally:
            await pc.close()
    if os.name == "posix":
        assert (tmp_path / "pairing.json").stat().st_mode & 0o777 == 0o600


async def test_wrong_tokens_are_rate_limited(capture):
    base, headers = _split(capture)
    async with aiohttp.ClientSession() as http:

        async def status(sent):
            async with http.get(f"{base}/api/status", headers=sent, ssl=NO_VERIFY) as response:
                return response.status

        for _ in range(server.MAX_FAILURES):
            assert await status({"X-Airken-Token": "errado"}) == 403
        assert await status({"X-Airken-Token": "errado"}) == 429
        assert await status(headers) == 429


def test_damaged_pairing_file_is_replaced(tmp_path):
    (tmp_path / "pairing.json").write_text("[1]")
    instance = _server()
    assert len(instance._pairing.token) >= 32 and not instance.paired
    instance.forget_devices()  # parado também funciona


# --- itens ---


@pytest.fixture
def items(tmp_path):
    got = []
    instance = CaptureServer(
        CaptureConfig(port=0, host="127.0.0.1"),
        FrameSlot(),
        lambda status: None,
        lambda *item: got.append(item),
        tmp_path / "recebidos",
    )
    instance.start()
    instance.got, instance.folder = got, tmp_path / "recebidos"
    yield instance
    instance.stop()


async def _put(http, server_, headers, body=b"x", **query):
    base, _ = _split(server_)
    async with http.post(
        f"{base}/api/inbox", params=query, data=body, headers=headers, ssl=NO_VERIFY
    ) as reply:
        return reply.status


async def test_phone_sends_text_photo_and_files(items):
    _, headers = _split(items)
    big = os.urandom(700_000)
    async with aiohttp.ClientSession() as http:
        assert await _put(http, items, headers, "olá".encode(), kind="text") == 200
        assert await _put(http, items, headers, b"jpeg", kind="scan", name="a.jpg") == 200
        for _ in range(2):
            name = "../../Startup/nota.txt"
            assert await _put(http, items, headers, big, kind="file", name=name) == 200
        assert await _put(http, items, headers, kind="outro") == 400
    assert items.got[0] == ("text", "arquivo", "olá".encode()) and items.got[1][2] == b"jpeg"
    assert sorted(p.name for p in items.folder.iterdir()) == ["nota (2).txt", "nota.txt"]
    assert items.got[2] == ("file", "nota.txt", items.folder / "nota.txt")
    assert (items.folder / "nota.txt").read_bytes() == big


async def test_strangers_and_oversized_files_leave_nothing_behind(items, monkeypatch):
    base, headers = _split(items)
    monkeypatch.setattr(server, "MAX_ITEM", 1000)
    async with aiohttp.ClientSession() as http:
        assert await _put(http, items, {}, kind="file", name="a.txt") == 403
        assert await _put(http, items, {"X-Airken-Token": "x"}, kind="text") == 403
        for path in ("/api/outbox", "/api/outbox/1"):
            async with http.get(base + path, ssl=NO_VERIFY) as reply:
                assert reply.status == 403
        big = os.urandom(5000)
        assert await _put(http, items, headers, big, kind="file", name="a.txt") == 413
    assert items.got == [] and list(items.folder.iterdir()) == []


async def test_pc_sends_only_what_was_chosen(items, tmp_path):
    from airken.objects.tray import Item

    base, headers = _split(items)
    path = tmp_path / "relatório.txt"
    path.write_text("oi", "utf-8")
    assert not items.send(Item("text", "a", "a", id=1))  # nenhum celular
    items._status = server.replace(items._status, phase="streaming")
    for item in (
        Item("files", path.name, paths=(str(path),)),
        Item("text", "a", "a", id=9),
        Item("files", path.name, paths=(str(path),)),  # de novo: só vem para a frente
        Item("image", "Papel", image=b"png"),
    ):
        assert items.send(item)
    async with aiohttp.ClientSession() as http:

        async def get(where):
            async with http.get(base + where, headers=headers, ssl=NO_VERIFY) as reply:
                return reply.status, await reply.read()

        status, body = await get("/api/outbox")
        assert [i["id"] for i in __import__("json").loads(body)["items"]] == [4, 3, 2]
        assert str(tmp_path) not in body.decode()  # as pastas do PC não interessam ao celular
        assert await get("/api/outbox/3") == (200, b"oi")
        assert await get("/api/outbox/4") == (200, b"png")
        assert (await get("/api/outbox/9"))[0] == 404
        items.forget_devices()
        assert (await get("/api/outbox"))[0] == 403
    assert items._outbox == ()
