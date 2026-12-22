"""Servidor HTTPS da página do celular e da sinalização, numa thread própria."""

from __future__ import annotations

import asyncio
import errno
import ipaddress
import json
import logging
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from aiohttp import web

from airken.capture import cert, net
from airken.capture.pairing import Pairing
from airken.capture.receiver import Converter, PhoneSession
from airken.config import CaptureConfig
from airken.objects.tray import Item, free_path, safe_name
from airken.types import CaptureStatus, FrameSlot

log = logging.getLogger(__name__)

WEB_DIR = Path(__file__).parent / "web"
PAGES = {
    "/": ("index.html", "text/html"),
    "/app.js": ("app.js", "text/javascript"),
    "/items.js": ("items.js", "text/javascript"),
    "/pad.js": ("pad.js", "text/javascript"),
    "/style.css": ("style.css", "text/css"),
    "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
    "/icon.png": ("icon.png", "image/png"),
    "/icon-512.png": ("icon-512.png", "image/png"),
}
SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
        "media-src 'self' blob: mediastream:; img-src 'self' data:; manifest-src 'self'; "
        "base-uri 'none'; "
        "form-action 'none'; frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "Permissions-Policy": "camera=(self), microphone=()",
}
MAX_BODY = 64 * 1024
PORT_ATTEMPTS = 10
STALL_SECONDS = 2.0
PACE_SETTLES = 2.0  # s até a taxa medida voltar ao normal depois de acordar
CONNECT_SECONDS = 15.0  # sem imagem por tanto tempo, a conexão é descartada
ANSWER_SECONDS = 10.0
COOKIE = "airken"
SHARP = (1920, 1080, 30)  # largura, altura e quadros por segundo com o olhar no comando
COOKIE_SECONDS = 400 * 86400  # teto dos navegadores; renovado a cada visita
MAX_FAILURES = 10  # tokens errados por IP dentro da janela
FAILURE_WINDOW = 60.0

MAX_ITEM = 500 * 1024 * 1024
MAX_TEXT = 1024 * 1024
MAX_PHOTO = 40 * 1024 * 1024
MAX_OUTBOX = 8

MAX_PADS = 2  # celulares controlando ao mesmo tempo
PAD_BYTES = 4096
PAD_RATE = 400  # mensagens por segundo; um dedo rápido manda umas 120
PAD_LOGIN = 5.0  # s para dizer o token

WAITING = "Aguardando o celular. Leia o QR code."


class CaptureServer:
    """``on_status`` é chamado pela thread da captura; não pode bloquear."""

    def __init__(
        self,
        config: CaptureConfig,
        slot: FrameSlot,
        on_status: Callable[[CaptureStatus], None],
        on_item: Callable[[str, str, bytes | Path], None] = lambda kind, name, data: None,
        downloads: Path | None = None,
        on_pad: Callable[[object], bool] = lambda message: False,
        on_pad_gone: Callable[[], None] = lambda: None,
    ) -> None:
        # ``on_item`` recebe ("text", "", bytes), ("scan", nome, bytes) ou ("file", nome, caminho)
        self._on_item = on_item
        self._downloads = downloads
        # O celular como controle: cada mensagem da página, e o aviso de que ela se foi
        self._on_pad, self._on_pad_gone = on_pad, on_pad_gone
        self._pads: set[web.WebSocketResponse] = set()
        self._pad = False
        self._outbox: tuple[Item, ...] = ()  # só o que a pessoa mandou para o celular
        self._outbox_revision = 0
        self._config = config
        self.sharp = False  # o olhar está no comando
        self._slot = slot
        self._on_status = on_status
        self._pairing = Pairing()
        self._failures: dict[str, list[float]] = {}
        self._address: tuple[str, int] = ("", 0)
        self._status = CaptureStatus()
        self._lock = threading.RLock()
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stopping: asyncio.Event | None = None
        self._ready = threading.Event()
        self._session: PhoneSession | None = None
        self._resting = False
        self._woke = 0.0
        # Criados a cada execução, já dentro do loop.
        self._converter: Converter
        self._offer_lock: asyncio.Lock

    @property
    def status(self) -> CaptureStatus:
        return self._status

    @property
    def url(self) -> str:
        return self._status.url

    @property
    def paired(self) -> bool:
        """Algum celular já conectou: basta abrir o airken nele, sem QR code."""
        return self._pairing.paired

    def forget_devices(self) -> None:
        """Troca o segredo e derruba quem está conectado; só um QR novo volta a valer."""
        self._pairing.rotate()
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        if threading.current_thread() is self._thread:
            loop.create_task(self._forget())
        else:
            asyncio.run_coroutine_threadsafe(self._forget(), loop).result(timeout=10)

    def send(self, item: Item) -> bool:
        """Deixa um item para o celular buscar. Falso se nenhum está conectado."""
        if self._status.phase != "streaming":
            return False
        self._outbox_revision += 1
        item = replace(item, id=self._outbox_revision)
        rest = (old for old in self._outbox if replace(old, id=item.id) != item)
        self._outbox = (item, *rest)[:MAX_OUTBOX]
        return True

    def allow_pad(self, allowed: bool) -> None:
        """Liga ou desliga o controle pelo celular; desligar derruba quem está usando."""
        self._pad = allowed
        if not allowed:
            self.drop_pads()

    def drop_pads(self) -> None:
        loop = self._loop
        if loop is None:
            return
        try:
            loop.call_soon_threadsafe(lambda: loop.create_task(self._close_pads()))
        except RuntimeError:  # o loop já fechou
            pass

    async def _close_pads(self) -> None:
        for pad in tuple(self._pads):
            await pad.close(code=4000)

    def rest(self, resting: bool) -> None:
        """Pede ao celular poucos quadros (ou todos): sem mão à vista, a bateria agradece."""
        self._resting = resting
        if not resting:
            self._woke = time.perf_counter()
        loop = self._loop
        if loop is not None:
            try:
                loop.call_soon_threadsafe(self._send_pace)
            except RuntimeError:  # o loop já fechou
                pass

    def _send_pace(self) -> None:
        if self._session is not None:
            self._session.send(json.dumps({"rest": self._resting}))

    async def _forget(self) -> None:
        self._outbox = ()
        self._outbox_revision += 1
        await self._close_pads()
        async with self._offer_lock:
            await self._drop_session()
            if self._status.url:
                self._update(
                    phase="waiting", message=WAITING, url=self._url(), width=0, height=0, fps=0.0
                )

    def _url(self) -> str:
        host, port = self._address
        return f"https://{host}:{port}/#{self._pairing.token}"

    def start(self) -> None:
        """Retorna quando já está escutando (ou falhou: veja ``status``)."""
        if threading.current_thread() is self._thread:
            return
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._ready.clear()
            self._thread = threading.Thread(target=self._run, name="airken-capture", daemon=True)
            self._thread.start()
            self._ready.wait(timeout=15)

    def stop(self) -> None:
        # Chamado de dentro do on_status: só sinaliza, para não esperar por si mesmo.
        if threading.current_thread() is self._thread:
            self._signal_stop()
            return
        with self._lock:
            if self._thread is None:
                return
            self._signal_stop()
            self._thread.join(timeout=10)
            if self._thread.is_alive():
                log.error("A thread de captura não encerrou a tempo")
                return
            self._thread = None
            self._status = CaptureStatus()

    def _signal_stop(self) -> None:
        loop, stopping = self._loop, self._stopping
        if loop and stopping:
            try:
                loop.call_soon_threadsafe(stopping.set)
            except RuntimeError:  # o loop já fechou
                pass

    # --- thread da captura ---

    def _run(self) -> None:
        loop = asyncio.new_event_loop()
        try:
            loop.run_until_complete(self._serve())
        except Exception as exc:
            log.exception("Falha no servidor de captura")
            self._publish(CaptureStatus(phase="error", message=f"Falha na captura: {exc}"))
        finally:
            self._loop = self._stopping = None
            try:
                # O ICE pode deixar tarefas órfãs de conexões fechadas no meio do aperto de mão.
                orphans = asyncio.all_tasks(loop)
                for task in orphans:
                    task.cancel()
                if orphans:
                    loop.run_until_complete(asyncio.wait(orphans, timeout=2))
                loop.run_until_complete(loop.shutdown_asyncgens())
                loop.run_until_complete(loop.shutdown_default_executor())
            finally:
                loop.close()
                self._ready.set()

    def _publish(self, status: CaptureStatus) -> None:
        if status == self._status:
            return
        self._status = status
        try:
            self._on_status(status)
        except Exception:
            log.exception("on_status falhou")

    def _update(self, **changes) -> None:
        self._publish(replace(self._status, **changes))

    async def _serve(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._stopping = asyncio.Event()
        self._status = CaptureStatus()
        self._publish(CaptureStatus(phase="starting", message="Iniciando a captura..."))

        ips = net.lan_ips()
        # O IP que já funcionou tem preferência: Wi-Fi e cabo juntos não trocam o endereço.
        known = self._pairing.host if self._pairing.host in ips else ""
        host = self._config.host or known or (ips[0] if ips else "")
        if not host:
            self._publish(
                CaptureStatus(
                    phase="error",
                    message="Nenhuma rede local encontrada. Conecte o PC ao Wi-Fi ou cabo.",
                )
            )
            return

        context = cert.server_context([host], ips)
        runner = web.AppRunner(self._application(), access_log=None, shutdown_timeout=1)
        await runner.setup()
        converter = Converter(self._slot)
        self._converter = converter
        self._offer_lock = asyncio.Lock()
        monitor = None
        try:
            port = await self._listen(runner, context)
            if port is None:
                return
            self._address = (host, port)
            if not self._pairing.port:  # a primeira porta fica; uma ocupação passageira não muda
                self._pairing.port = port
                self._pairing.save()
            self._publish(CaptureStatus(phase="waiting", url=self._url(), message=WAITING))
            monitor = asyncio.ensure_future(self._monitor())
            self._ready.set()
            await self._stopping.wait()
        finally:
            if monitor:
                monitor.cancel()
            await self._close_pads()
            await self._drop_session()
            await runner.cleanup()
            converter.close()

    async def _listen(self, runner: web.AppRunner, context) -> int | None:
        first = self._config.port
        ports = [0] if first == 0 else list(range(first, min(first + PORT_ATTEMPTS, 65536)))
        saved = self._pairing.port
        if saved and (first == 0 or saved in ports):
            ports = [saved, *(port for port in ports if port != saved)]
        error: OSError | None = None
        for port in ports:
            site = web.TCPSite(runner, "0.0.0.0", port, ssl_context=context)
            try:
                await site.start()
            except OSError as exc:
                error = exc
                await site.stop()
                continue
            return runner.addresses[-1][1]
        busy = error is None or error.errno in (errno.EADDRINUSE, errno.EACCES, 10013, 10048)
        reason = f"portas a partir de {first} ocupadas" if busy else str(error)
        self._publish(
            CaptureStatus(phase="error", message=f"Não foi possível abrir o servidor: {reason}.")
        )
        return None

    async def _monitor(self) -> None:
        mark, frames, session = time.perf_counter(), 0, None
        while True:
            await asyncio.sleep(0.2)
            now = time.perf_counter()
            current = self._session
            if current is not session:
                mark, frames, session = now, current.frames if current else 0, current
            if current is None:
                continue
            silence = now - (current.last_frame or current.created)
            dead = current.pc.connectionState in ("failed", "closed")
            if dead or silence > CONNECT_SECONDS:
                message = WAITING
                if not current.frames:
                    message = (
                        "O vídeo não chegou. Confira se o celular está na mesma rede "
                        "e se o firewall do Windows liberou o airken."
                    )
                async with self._offer_lock:
                    if self._session is current:
                        await self._drop_session()
                        self._waiting(message)
                continue
            if not current.frames:
                continue
            if silence > STALL_SECONDS:
                if self._status.phase == "streaming":
                    self._waiting("Sem imagem do celular. Mantenha a página aberta.")
                mark, frames = now, current.frames
            elif self._status.phase != "streaming":
                self._streaming(current, 0.0)
                mark, frames = now, current.frames
            elif now - mark >= 1.0:
                self._streaming(current, round((current.frames - frames) / (now - mark), 1))
                mark, frames = now, current.frames

    def _waiting(self, message: str) -> None:
        self._update(phase="waiting", message=message, width=0, height=0, fps=0.0)

    def _streaming(self, session: PhoneSession, fps: float) -> None:
        self._update(
            phase="streaming",
            message="Recebendo vídeo do celular.",
            width=session.width,
            height=session.height,
            fps=fps,
            resting=self._resting or time.perf_counter() - self._woke < PACE_SETTLES,
        )

    async def _drop_session(self) -> None:
        session, self._session = self._session, None
        if session:
            await session.close()

    # --- HTTP ---

    def _application(self) -> web.Application:
        app = web.Application(client_max_size=MAX_BODY, middlewares=[self._lan_only])

        async def add_headers(request: web.Request, response: web.StreamResponse) -> None:
            response.headers.update(SECURITY_HEADERS)
            response.headers["Server"] = "airken"

        app.on_response_prepare.append(add_headers)
        for path in PAGES:
            app.router.add_get(path, self._page)
        app.router.add_get("/api/config", self._get_config)
        app.router.add_get("/api/status", self._get_status)
        app.router.add_post("/api/offer", self._post_offer)
        app.router.add_post("/api/inbox", self._post_inbox)
        app.router.add_get("/api/pad", self._get_pad)
        app.router.add_get("/api/outbox", self._get_outbox)
        app.router.add_get(r"/api/outbox/{id:\d+}", self._get_item)
        return app

    @web.middleware
    async def _lan_only(self, request: web.Request, handler) -> web.StreamResponse:
        # Se o roteador ou o firewall expuserem a porta, a internet não entra.
        try:
            public = ipaddress.ip_address(request.remote or "").is_global
        except ValueError:
            public = True
        if public:
            raise web.HTTPForbidden(text="somente na rede local")
        return await handler(request)

    def _check_tries(self, request: web.Request) -> list[float]:
        client, now = request.remote or "", time.monotonic()
        recent = [t for t in self._failures.get(client, ()) if now - t < FAILURE_WINDOW]
        if len(recent) >= MAX_FAILURES:
            raise web.HTTPTooManyRequests(text="muitas tentativas; espere um minuto")
        return recent

    def _failed(self, request: web.Request) -> None:
        recent = self._check_tries(request)
        if len(self._failures) > 256:
            self._failures.clear()
        self._failures[request.remote or ""] = [*recent, time.monotonic()]

    def _authorize(self, request: web.Request) -> None:
        self._check_tries(request)
        header = request.headers.get("X-Airken-Token")
        # O cookie só vale junto do cabeçalho próprio, que outro site não consegue enviar.
        if header is not None and (
            self._pairing.matches(header) or self._pairing.matches(request.cookies.get(COOKIE, ""))
        ):
            return
        self._failed(request)
        raise web.HTTPForbidden(text="token inválido")

    async def _page(self, request: web.Request) -> web.Response:
        name, content_type = PAGES[request.path]
        charset = None if content_type == "image/png" else "utf-8"
        return web.Response(
            body=(WEB_DIR / name).read_bytes(), content_type=content_type, charset=charset
        )

    async def _get_config(self, request: web.Request) -> web.Response:
        self._authorize(request)
        config = self._config
        # Para ler os olhos valem mais pixels que quadros
        width, height, fps = SHARP if self.sharp else (config.width, config.height, config.fps)
        response = web.json_response({"width": width, "height": height, "fps": fps})
        # Segunda memória do pareamento: o Safari pode apagar o localStorage, não este cookie.
        response.set_cookie(
            COOKIE,
            self._pairing.token,
            max_age=COOKIE_SECONDS,
            path="/",
            secure=True,
            httponly=True,
            samesite="Strict",
        )
        return response

    async def _get_status(self, request: web.Request) -> web.Response:
        self._authorize(request)
        session = self._session.id if self._session else None
        return web.json_response({"session": session, "outbox": self._outbox_revision})

    # --- celular como controle ---

    async def _get_pad(self, request: web.Request) -> web.WebSocketResponse:
        """O navegador não deixa pôr cabeçalhos num WebSocket: a origem é conferida e o token
        vem na primeira mensagem."""
        if request.headers.get("Origin") != f"https://{request.host}":
            raise web.HTTPForbidden(text="origem desconhecida")
        self._check_tries(request)
        pad = web.WebSocketResponse(max_msg_size=PAD_BYTES, heartbeat=5.0)
        await pad.prepare(request)
        try:
            token = await pad.receive_str(timeout=PAD_LOGIN)
        except (TimeoutError, TypeError):
            await pad.close(code=4003)
            return pad
        if not self._pairing.matches(token):
            self._failed(request)
            await pad.close(code=4003)
            return pad
        if not self._pad or len(self._pads) >= MAX_PADS:
            await pad.close(code=4001 if not self._pad else 4002)
            return pad
        self._pads.add(pad)
        try:
            await pad.send_str("ok")
            mark, count = time.monotonic(), 0
            async for message in pad:
                if message.type is not web.WSMsgType.TEXT:
                    break
                now = time.monotonic()
                if now - mark >= 1.0:
                    mark, count = now, 0
                count += 1
                if count > PAD_RATE:
                    continue
                try:
                    data = json.loads(message.data)
                except ValueError:
                    continue
                if self._pad:
                    self._on_pad(data)
        finally:
            self._pads.discard(pad)
            self._on_pad_gone()
        return pad

    # --- itens ---

    async def _post_inbox(self, request: web.Request) -> web.Response:
        self._authorize(request)
        kind, name = request.query.get("kind", ""), safe_name(request.query.get("name", ""))
        if kind == "file":
            data = await self._store(request, name)
            name = data.name
        elif kind in ("text", "scan"):
            data = await self._read(request, MAX_TEXT if kind == "text" else MAX_PHOTO)
        else:
            raise web.HTTPBadRequest(text="tipo desconhecido")
        try:
            self._on_item(kind, name, data)
        except Exception:
            log.exception("on_item falhou")
        return web.json_response({"ok": True})

    @staticmethod
    async def _read(request: web.Request, limit: int) -> bytes:
        data = bytearray()
        async for chunk in request.content.iter_chunked(64 * 1024):
            data += chunk
            if len(data) > limit:
                raise web.HTTPRequestEntityTooLarge(limit, len(data), text="grande demais")
        return bytes(data)

    async def _store(self, request: web.Request, name: str) -> Path:
        """Grava com nome provisório: um envio cortado não deixa arquivo pela metade."""
        folder = self._downloads
        if folder is None:
            raise web.HTTPServiceUnavailable(text="o PC não está recebendo arquivos")
        part = folder / f"{secrets.token_hex(8)}.part"
        done = False
        try:
            folder.mkdir(parents=True, exist_ok=True)
            size = 0
            with part.open("xb") as file:
                async for chunk in request.content.iter_chunked(256 * 1024):
                    size += len(chunk)
                    if size > MAX_ITEM:
                        raise web.HTTPRequestEntityTooLarge(MAX_ITEM, size, text="grande demais")
                    await asyncio.to_thread(file.write, chunk)
            path = free_path(folder, name)
            part.rename(path)
            done = True
            return path
        except OSError:
            log.warning("Não foi possível guardar o arquivo do celular", exc_info=True)
            raise web.HTTPInsufficientStorage(text="o PC não conseguiu guardar") from None
        finally:
            if not done:
                part.unlink(missing_ok=True)

    async def _get_outbox(self, request: web.Request) -> web.Response:
        self._authorize(request)
        items = [
            {
                "id": item.id,
                "kind": item.kind,
                "label": item.label,
                "text": item.text,
                "name": Path(item.paths[0]).name if item.paths else "imagem.png",
            }
            for item in self._outbox
        ]
        return web.json_response({"items": items})

    async def _get_item(self, request: web.Request) -> web.StreamResponse:
        self._authorize(request)
        number = int(request.match_info["id"])
        item = next((i for i in self._outbox if i.id == number), None)
        if item is None:
            raise web.HTTPNotFound(text="não está mais aqui")
        if item.kind == "image":
            return web.Response(body=item.image, content_type="image/png")
        path = Path(item.paths[0]) if item.paths else None
        if path is None or not path.is_file():
            raise web.HTTPNotFound(text="não está mais aqui")
        return web.FileResponse(path)

    async def _post_offer(self, request: web.Request) -> web.Response:
        self._authorize(request)
        token = self._pairing.token
        try:
            data = await request.json()
        except (ValueError, LookupError):
            raise web.HTTPBadRequest(text="JSON inválido") from None
        offer = data.get("sdp") if isinstance(data, dict) else None
        if not isinstance(offer, str) or data.get("type") != "offer" or "m=video" not in offer:
            raise web.HTTPBadRequest(text="oferta inválida")

        async with self._offer_lock:
            if token != self._pairing.token:  # "esquecer" no meio da negociação
                raise web.HTTPForbidden(text="token inválido")
            await self._drop_session()
            session = PhoneSession(
                self._converter,
                lambda: self._first_frame(session),
                on_channel=self._send_pace,
            )
            try:
                answer = await asyncio.wait_for(session.answer(offer), ANSWER_SECONDS)
            except Exception:
                log.warning("Oferta recusada", exc_info=True)
                await session.close()
                self._waiting(WAITING)
                raise web.HTTPBadRequest(text="não foi possível negociar o vídeo") from None
            session.created = time.perf_counter()
            self._session = session
            self._update(
                phase="connecting",
                message="Celular encontrado, conectando...",
                width=0,
                height=0,
                fps=0.0,
            )
        return web.json_response({"type": "answer", "sdp": answer, "session": session.id})

    def _first_frame(self, session: PhoneSession) -> None:
        if session is self._session:
            self._remember()
            self._streaming(session, 0.0)

    def _remember(self) -> None:
        """Vídeo chegou: o celular está pareado e este endereço funciona."""
        pairing = self._pairing
        host = self._address[0]
        if not pairing.paired or pairing.host != host:
            pairing.paired, pairing.host = True, host
            pairing.save()
