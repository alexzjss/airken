"""Rosto e corpo (MediaPipe) numa thread própria, poucas vezes por segundo.

Fica fora do caminho das mãos: quem captura só entrega o quadro mais novo (``submit``) e
segue. Por padrão usa a CPU, para não disputar a GPU com o rastreador de mãos.
"""

from __future__ import annotations

import logging
import math
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import cv2  # vem junto com o mediapipe
import mediapipe as mp
import numpy as np
from mediapipe.tasks.python import BaseOptions
from mediapipe.tasks.python import vision as mp_vision

from airken.types import BodyFrame, Face, Frame
from airken.vision import model

log = logging.getLogger(__name__)

_MAX_SIDE = 480  # lado maior da imagem entregue aos modelos
_SHARP_SIDE = 1024  # para ler os olhos, cada pixel da íris conta
_MAX_FAILURES = 3  # inferências seguidas com erro antes de desistir do modelo
_HEAD_MAX_AGE_S = 1.0  # por quanto tempo a cabeça vista pelo corpo ainda orienta o recorte
_DARK = 12  # brilho médio (0 a 255) de uma câmera tapada ou sem luz
_FACE_LOST_S, _LOOK_AGAIN_S = 1.5, 1.0  # s sem rosto até procurar o corpo; s entre procuras
HEAD_RATE = 30  # Hz
_NAMES = {"face": "do rosto", "pose": "do corpo"}

Box = tuple[int, int, int, int]  # x0, y0, largura, altura em pixels


class _Stop(Exception):
    """Interrompe um download quando o app está fechando."""


def head_angles(matrix) -> tuple[float, float, float]:
    """(yaw, pitch, roll) em graus, nos sinais de ``Face``, da matriz facial do MediaPipe.

    A matriz usa x para a direita da imagem sem espelhar (esquerda do usuário), y para cima e
    z saindo do rosto em direção à câmera; daí os sinais trocados em x.
    """
    rotation = np.asarray(matrix, dtype=np.float64)[:3, :3]
    rotation = rotation / np.linalg.norm(rotation, axis=0)  # a matriz traz escala
    up, forward = rotation[:, 1], rotation[:, 2]
    yaw = math.degrees(math.atan2(-forward[0], forward[2]))
    pitch = math.degrees(math.asin(max(-1.0, min(1.0, forward[1]))))
    roll = math.degrees(math.atan2(-up[0], up[1]))
    return yaw, pitch, roll


def expression(shapes) -> tuple[float, float]:
    """(olhos fechados, boca aberta). Vale o olho mais aberto: piscar um só não conta."""
    found = {shape.category_name: shape.score for shape in shapes}
    blink = min(found.get("eyeBlinkLeft", 0.0), found.get("eyeBlinkRight", 0.0))
    return float(blink), float(found.get("jawOpen", 0.0))


# Canto de fora e de dentro na ordem em que aparecem na imagem, pálpebras e íris
_EYES = ((33, 133, 159, 145, 468), (362, 263, 386, 374, 473))


def eye_shape(points: np.ndarray) -> tuple[float, ...]:
    """Medidas de ``Face.eyes``; ``points`` em pixels da imagem sem espelhar."""
    if len(points) < 478:
        return ()
    found: list[float] = []
    for first, last, upper, lower, iris in _EYES:
        across = points[last] - points[first]
        wide = float(np.linalg.norm(across))
        if wide < 1.0:
            return ()
        across = across / wide
        down = np.array([-across[1], across[0]])
        off = points[iris] - (points[first] + points[last]) / 2
        found += (
            -float(off @ across) / wide,  # sem espelhar, a direita da pessoa é a esquerda
            float(off @ down) / wide,
            float((points[lower] - points[upper]) @ down) / wide,
        )
    return tuple(found)


def to_face(landmarks, matrix, box: Box, width: int, height: int) -> Face:
    """Converte o resultado obtido num recorte para o quadro inteiro, já espelhado."""
    points = np.array([(p.x, p.y) for p in landmarks], dtype=np.float64)
    low, high = points.min(axis=0), points.max(axis=0)
    center = (low + high) / 2
    x0, y0, w, h = box
    yaw, pitch, roll = head_angles(matrix)
    return Face(
        yaw=yaw,
        pitch=pitch,
        roll=roll,
        x=float(1.0 - (x0 + center[0] * w) / width),
        y=float((y0 + center[1] * h) / height),
        size=float((high[1] - low[1]) * h / height),
        eyes=eye_shape(points * (w, h)),
    )


def to_pose(landmarks) -> np.ndarray:
    """(33, 3): x espelhado, y, visibilidade. Sem espelhar na entrada, 11 é o ombro esquerdo."""
    return np.array([(1.0 - p.x, p.y, p.visibility or 0.0) for p in landmarks], dtype=np.float32)


def head_from_pose(pose: np.ndarray, width: int, height: int) -> tuple[float, float, float] | None:
    """(x, y, altura aproximada do rosto) em pixels do quadro sem espelhar."""
    if pose[0, 2] < 0.5:  # nariz
        return None
    scale = np.array([width, height])
    pixels = pose[:, :2] * scale
    size = 1.5 * float(np.linalg.norm(pixels[7] - pixels[8]))  # orelha a orelha
    if min(pose[11, 2], pose[12, 2]) >= 0.5:
        size = max(size, 0.5 * float(np.linalg.norm(pixels[11] - pixels[12])))
    return float(width - pixels[0, 0]), float(pixels[0, 1]), size


def face_box(head: tuple[float, float, float] | None, current: Box, width: int, height: int) -> Box:
    """Recorte para o modelo de rosto.

    O detector de rosto do MediaPipe só acha rostos grandes (cerca de 1/8 do lado maior), então
    quem está longe precisa de um recorte em volta da cabeça. O recorte anterior é mantido
    enquanto servir, porque o modo VIDEO rastreia em coordenadas da imagem recebida.
    """
    full = (0, 0, width, height)
    if head is None:
        return full
    x, y, size = head
    side = max(int(3.2 * size), 160)
    if side >= min(width, height):
        return full
    x0, y0, w, h = current
    if (
        current != full
        and abs(x - x0 - w / 2) < 0.2 * w
        and abs(y - y0 - h / 2) < 0.2 * h
        and 0.2 * h < size < 0.45 * h
    ):
        return current
    left = min(max(int(x - side / 2), 0), width - side)
    top = min(max(int(y - side / 2), 0), height - side)
    return (left, top, side, side)


def eyes_box(head: tuple[float, float, float], current: Box) -> Box:
    """Recorte justo e sempre centrado no rosto, mesmo que saia da imagem.

    A leitura da íris muda com o lugar e o tamanho do rosto no recorte; para comparar um quadro
    com outro, os dois ficam presos.
    """
    x, y, size = head
    side = current[2] if current[2] == current[3] else 0
    if not 0.40 * side < size < 0.50 * side:
        side = max(int(size / 0.45), 96)
    return (int(x - side / 2), int(y - side / 2), side, side)


def cut(image: np.ndarray, box: Box) -> np.ndarray:
    """O recorte; o que passa da borda repete o último pixel."""
    height, width = image.shape[:2]
    x0, y0, w, h = box
    x1, y1 = x0 + w, y0 + h
    inside = image[max(y0, 0) : max(y1, 0), max(x0, 0) : max(x1, 0)]
    over = (max(-y0, 0), max(y1 - height, 0), max(-x0, 0), max(x1 - width, 0))
    return cv2.copyMakeBorder(inside, *over, cv2.BORDER_REPLICATE) if any(over) else inside


def _downscale(image: np.ndarray, most: int = _MAX_SIDE) -> np.ndarray:
    height, width = image.shape[:2]
    scale = most / max(height, width)
    if scale >= 1:
        return np.ascontiguousarray(image)
    size = (round(width * scale), round(height * scale))
    return cv2.resize(image, size, interpolation=cv2.INTER_AREA)


def _lower_priority() -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetCurrentThread.restype = wintypes.HANDLE
        kernel32.SetThreadPriority.argtypes = (wintypes.HANDLE, ctypes.c_int)
        kernel32.SetThreadPriority(kernel32.GetCurrentThread(), -1)  # BELOW_NORMAL
    except Exception as error:  # só uma otimização: nunca impede o rastreio
        log.debug("Não foi possível baixar a prioridade: %s", error)


def _is_person(pose: np.ndarray) -> bool:
    """Ombros ou cabeça à vista. Só um deles basta: na mesa, o resto fica fora da imagem."""
    return bool(max(pose[0, 2], pose[11, 2], pose[12, 2]) >= 0.5)


class BodyTracker:
    def __init__(
        self, face: bool = True, pose: bool = True, rate_hz: float = 10, delegate: str = "cpu"
    ) -> None:
        self.error = ""  # última falha, pronta para mostrar; nunca vira exceção para fora
        self._period = 1.0 / max(rate_hz, 0.1)
        self._delegate = delegate.lower()
        self._enabled = {"face": bool(face), "pose": bool(pose)}
        self._generation = 0  # descarta resultados calculados antes de um set_enabled
        self._pending: Frame | None = None
        self._latest: BodyFrame | None = None
        self.presence = False  # procura o corpo quando o rosto some: abaixar a cabeça não é sair
        self.person: tuple[float, bool] | None = None  # quando se olhou e se havia alguém
        self._face_t = self._looked_t = 0.0
        self.people = 1  # corpos procurados; muda com ``set_reading``
        self.expressions = False  # lê piscadas e boca
        self.sharp = False  # o olhar move o cursor: o rosto vai ao modelo sem encolher
        self.owner: tuple[float, float] | None = None  # cabeça de quem manda, espelhada
        self._rate = rate_hz
        self._made: dict[str, object] = {}  # com que opção cada modelo foi criado
        self._posed_t = 0.0
        self._condition = threading.Condition()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        # Daqui para baixo, só a thread de trabalho mexe (exceto set_enabled ao limpar falhas).
        self._landmarkers: dict[str, object] = {}
        self._failed: set[str] = set()
        self._failures = {"face": 0, "pose": 0}
        self._last_ms = 0
        self._shape: tuple[int, int] | None = None
        self._reset_face_search()

    def start(self) -> None:
        if self._thread is None and not self._stop.is_set():
            self._thread = threading.Thread(target=self._run, name="airken-body", daemon=True)
            self._thread.start()

    def submit(self, frame: Frame) -> None:
        with self._condition:
            self._pending = frame
            self._condition.notify()

    def latest(self) -> BodyFrame | None:
        return self._latest

    def set_enabled(self, face: bool, pose: bool) -> None:
        with self._condition:
            wanted = {"face": bool(face), "pose": bool(pose)}
            if wanted == self._enabled:
                return
            # Ligar de novo é o jeito de tentar outra vez depois de uma falha.
            for name in wanted:
                if wanted[name] and not self._enabled[name]:
                    self._failed.discard(name)
                    self._failures[name] = 0
                    self.error = ""
            self._enabled = wanted
            self._generation += 1
            self._latest = self.person = None
            self._condition.notify()

    def set_reading(self, head: bool, people: int, eyes: bool = False) -> None:
        """``head`` e ``eyes``: movem o cursor, então o rosto é lido no ritmo da câmera."""
        with self._condition:
            fast = head or eyes
            self.expressions, self.people, self.sharp = fast, max(people, 1), eyes
            self._period = 1.0 / max(HEAD_RATE if fast else self._rate, 0.1)
            self._condition.notify()

    def close(self) -> None:
        self._stop.set()
        with self._condition:
            self._condition.notify_all()
        if self._thread is not None:
            self._thread.join(timeout=5)
        self._latest = None

    # --- thread de trabalho ---

    def _run(self) -> None:
        _lower_priority()
        due = 0.0
        try:
            while not self._stop.is_set():
                with self._condition:
                    active = any(on and n not in self._failed for n, on in self._enabled.items())
                    wait = due - time.monotonic()
                    if not active or self._pending is None or wait > 0:
                        self._condition.wait(wait if wait > 0 else None)
                        continue
                    frame, self._pending = self._pending, None
                    enabled, generation = dict(self._enabled), self._generation
                due = time.monotonic() + self._period
                try:
                    self._tick(frame, enabled, generation)
                except _Stop:
                    break
                except Exception as error:
                    log.exception("Falha no rastreio de rosto e corpo")
                    self.error = f"Falha no rastreio de rosto e corpo: {error}"
        finally:
            for name in list(self._landmarkers):
                self._discard(name)

    def _tick(self, frame: Frame, enabled: dict[str, bool], generation: int) -> None:
        height, width = frame.image.shape[:2]
        if (height, width) != self._shape:  # celular girado: recortes antigos não valem
            self._shape = (height, width)
            self._reset_face_search()
        names = [n for n in ("face", "pose") if enabled[n] and self._ready(n)]
        face, pose, people = None, None, ()
        if self.expressions and "pose" in names and "face" in names:
            # O corpo segue no ritmo de sempre; o que ele diria nos outros quadros não faz falta
            if frame.t_recv - self._posed_t < 1.0 / self._rate:
                names.remove("pose")
                if (last := self._latest) is not None:
                    pose, people = last.pose, last.people
            else:
                self._posed_t = frame.t_recv
        for index, name in enumerate(names):
            # Espaça os modelos para não ocupar a CPU numa rajada só.
            if index and not self.expressions and self._stop.wait(self._period / 2):
                raise _Stop
            try:
                if name == "face":
                    face = self._face(frame)
                else:
                    pose = self._pose(frame)
                    people = self._everyone
                self._failures[name] = 0
            except Exception as error:
                self._failures[name] += 1
                log.warning("Falha no rastreio %s: %s", _NAMES[name], error)
                if self._failures[name] >= _MAX_FAILURES:
                    self._fail(name, error)
        if not names:
            return
        if self.presence:
            self._see(frame, face, pose)
        with self._condition:
            if generation == self._generation and not self._stop.is_set():
                self._latest = BodyFrame(
                    t=frame.t_recv, aspect=width / height, face=face, pose=pose, people=people
                )

    def _see(self, frame: Frame, face: Face | None, pose: np.ndarray | None) -> None:
        t = frame.t_recv
        if frame.image[::16, ::16].mean() < _DARK:
            self.person = None
        elif face is not None:
            self._face_t, self.person = t, (t, True)
        elif pose is not None:
            self.person = (t, _is_person(pose))
        elif t - self._face_t < _FACE_LOST_S or t - self._looked_t < _LOOK_AGAIN_S:
            return
        elif self._ready("pose"):
            self._looked_t = t
            pose = self._pose(frame)
            self.person = (t, pose is not None and _is_person(pose))
        else:
            self.person = None  # sem o modelo do corpo não dá para ter certeza

    def _ready(self, name: str) -> bool:
        if name in self._failed:
            return False
        option = self.expressions if name == "face" else self.people
        if self._made.get(name, option) != option:
            self._discard(name)
        self._made[name] = option
        if name not in self._landmarkers:
            try:
                self._landmarkers[name] = self._create(name)
            except _Stop:
                raise
            except model.ModelError as error:
                self._fail(name, error, str(error))
                return False
            except Exception as error:
                self._fail(name, error)
                return False
        return True

    def _fail(self, name: str, error: Exception, message: str = "") -> None:
        self._failed.add(name)
        self._discard(name)
        self.error = message or f"O rastreio {_NAMES[name]} falhou: {error}"
        log.warning("%s", self.error)

    def _discard(self, name: str) -> None:
        landmarker = self._landmarkers.pop(name, None)
        if landmarker is not None:
            try:
                landmarker.close()
            except Exception as error:
                log.debug("Erro ao fechar o rastreador %s: %s", _NAMES[name], error)

    def _abort_if_closing(self, _progress: float) -> None:
        if self._stop.is_set():
            raise _Stop

    def _create(self, name: str):
        ensure: Callable[..., Path]
        ensure = model.ensure_face_model if name == "face" else model.ensure_pose_model
        # Em memória: o carregador nativo falha com caminhos acentuados no Windows.
        data = ensure(self._abort_if_closing).read_bytes()

        def build(delegate):
            base = BaseOptions(model_asset_buffer=data, delegate=delegate)
            if name == "face":
                return mp_vision.FaceLandmarker.create_from_options(
                    mp_vision.FaceLandmarkerOptions(
                        base_options=base,
                        running_mode=mp_vision.RunningMode.VIDEO,
                        output_facial_transformation_matrixes=True,
                        output_face_blendshapes=self.expressions,
                    )
                )
            return mp_vision.PoseLandmarker.create_from_options(
                mp_vision.PoseLandmarkerOptions(
                    base_options=base,
                    running_mode=mp_vision.RunningMode.VIDEO,
                    num_poses=self.people,
                )
            )

        if self._delegate != "cpu":
            try:
                return build(BaseOptions.Delegate.GPU)
            except Exception as error:
                log.info("GPU indisponível para o rastreio %s: %s", _NAMES[name], error)
        return build(BaseOptions.Delegate.CPU)

    def _detect(self, name: str, image: np.ndarray, t: float):
        # O modo VIDEO exige carimbos estritamente crescentes.
        self._last_ms = max(int(t * 1000), self._last_ms + 1)
        data = _downscale(image, _SHARP_SIDE if name == "face" and self.sharp else _MAX_SIDE)
        return self._landmarkers[name].detect_for_video(
            mp.Image(image_format=mp.ImageFormat.SRGB, data=data), self._last_ms
        )

    def _reset_face_search(self) -> None:
        self._face_head: tuple[float, float, float] | None = None  # do último rosto achado
        self._pose_head: tuple[float, tuple[float, float, float]] | None = None
        self._box: Box | None = None
        self._misses = 0
        self._everyone: tuple[np.ndarray, ...] = ()

    def _face(self, frame: Frame) -> Face | None:
        height, width = frame.image.shape[:2]
        current = self._box or (0, 0, width, height)
        head = self._face_head
        if head is None and self._pose_head and frame.t_recv - self._pose_head[0] < _HEAD_MAX_AGE_S:
            head = self._pose_head[1]
        if (owner := self.owner) is not None and self._pose_head is not None:
            # O modelo lê um rosto só: se ele ficou com o de outra pessoa, volta ao corpo certo
            x, y = (1.0 - owner[0]) * width, owner[1] * height
            if head is None or math.hypot(head[0] - x, head[1] - y) > 1.2 * head[2]:
                head = (x, y, self._pose_head[1][2])
        if head is not None:
            sharp = self.sharp and self._face_head is not None
            box = eyes_box(head, current) if sharp else face_box(head, current, width, height)
        elif self._misses % 4 >= 2:  # sem pista: tenta também o miolo da imagem
            side = int(0.6 * min(width, height))
            box = ((width - side) // 2, (height - side) // 2, side, side)
        else:
            box = (0, 0, width, height)
        self._box = box
        result = self._detect("face", cut(frame.image, box), frame.t_recv)
        if not result.face_landmarks or not result.facial_transformation_matrixes:
            self._misses += 1
            # Um erro só costuma ser o rastreio se reajustando ao recorte novo.
            if self._misses >= 2:
                self._face_head = None
            return None
        face = to_face(
            result.face_landmarks[0],
            result.facial_transformation_matrixes[0],
            box,
            width,
            height,
        )
        if self.expressions and result.face_blendshapes:
            blink, mouth = expression(result.face_blendshapes[0])
            face = replace(face, blink=blink, mouth=mouth)
        self._misses = 0
        self._face_head = ((1.0 - face.x) * width, face.y * height, face.size * height)
        return face

    def _pose(self, frame: Frame) -> np.ndarray | None:
        height, width = frame.image.shape[:2]
        result = self._detect("pose", frame.image, frame.t_recv)
        everyone = tuple(to_pose(found) for found in result.pose_landmarks)
        self._everyone = everyone if self.people > 1 else ()
        if not everyone:
            return None
        pose = everyone[0]
        if self.owner is not None:
            pose = min(everyone, key=lambda p: math.dist(p[0, :2], self.owner))
        if head := head_from_pose(pose, width, height):
            self._pose_head = (frame.t_recv, head)
        return pose
