"""Rastreamento de mãos com o HandLandmarker do MediaPipe."""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

import mediapipe as mp
import numpy as np
from mediapipe.tasks.python import BaseOptions
from mediapipe.tasks.python import vision as mp_vision

from airken.config import VisionConfig
from airken.types import Frame, Hand, HandFrame

log = logging.getLogger(__name__)

# Com duas mãos pedidas e só uma à vista, o MediaPipe roda o detector de palma em todo quadro
# (o dobro do tempo). Aí um rastreador de uma mão assume, e o de duas só espia. Sem nenhuma
# mão o custo é igual, então fica o de duas, que acha o par de imediato.
_PROBE_EVERY = 5  # quadros: a segunda mão é notada em até ~170 ms a 30 fps
_HOLD_PAIR = 15  # quadros sem o par antes de voltar ao rastreador de uma mão


class TrackerError(Exception):
    """Falha do rastreador; a mensagem é em português e pronta para mostrar."""


def to_hand(label: str, score: float, landmarks, world) -> Hand:
    """Converte um resultado do MediaPipe para o contrato (espelhado, mão real).

    O quadro entra sem espelhar, e nesse caso o rótulo do MediaPipe já é o da mão real
    do usuário (conferido com fotos). Só as coordenadas são espelhadas: virar os pixels
    custaria uma cópia e inverteria o rótulo.
    """
    points = np.array([(p.x, p.y) for p in landmarks], dtype=np.float32)
    points[:, 0] = 1.0 - points[:, 0]
    world3 = np.array([(p.x, p.y, p.z) for p in world], dtype=np.float32)
    world3[:, 0] = -world3[:, 0]
    side = "left" if label.lower() == "left" else "right"
    return Hand(side=side, score=float(score), points=points, world=world3)


class HandTracker:
    def __init__(self, config: VisionConfig, model_path: Path) -> None:
        self._config = config
        try:
            # Em memória: o carregador nativo falha com caminhos acentuados no Windows.
            self._model = Path(model_path).read_bytes()
        except OSError as error:
            raise TrackerError(f"Não foi possível ler o modelo de mãos: {error}") from error
        self._lock = threading.Lock()
        self._last_ms = 0
        self._landmarker = None
        self._single = None  # auxiliar de uma mão, só quando num_hands > 1
        self._since_pair = _HOLD_PAIR
        self._count = 0
        self._seen = 0  # mãos no último resultado
        self._delegate = "CPU"
        self._num_hands = self._wanted_hands = config.num_hands

        wanted = config.delegate.lower()
        if wanted != "cpu":
            try:
                self._landmarker = self._create(gpu=True)
                self._delegate = "GPU"
            except Exception as error:  # o MediaPipe levanta tipos variados
                if wanted == "gpu":
                    raise TrackerError(f"A GPU não pôde ser usada: {error}") from error
                log.info("GPU indisponível, usando CPU: %s", error)
        if self._landmarker is None:
            try:
                self._landmarker = self._create(gpu=False)
            except Exception as error:
                raise TrackerError(f"Não foi possível iniciar o rastreador: {error}") from error
        self._add_single()

    @property
    def delegate(self) -> str:
        return self._delegate

    def set_num_hands(self, n: int) -> None:
        """Só anota: a troca acontece na thread de ``process``, sem bloquear quem chama."""
        self._wanted_hands = max(1, int(n))

    def _apply_num_hands(self) -> None:
        previous, self._num_hands = self._num_hands, self._wanted_hands
        try:
            # Cria antes de fechar o atual: se falhar, o rastreio das mãos não para.
            replacement = self._create(gpu=self._delegate == "GPU")
        except Exception as error:
            log.warning("Não foi possível mudar o número de mãos: %s", error)
            self._num_hands = self._wanted_hands = previous
            return
        old, self._landmarker = self._landmarker, replacement
        self._close_quietly(old)
        self._drop_single()
        self._add_single()

    def _add_single(self) -> None:
        if self._num_hands < 2:
            return
        try:
            self._single = self._create(gpu=self._delegate == "GPU", num_hands=1)
        except Exception as error:  # é só economia: sem ele o rastreio funciona igual
            log.info("Rastreador auxiliar de uma mão indisponível: %s", error)

    def _drop_single(self) -> None:
        single, self._single = self._single, None
        self._since_pair = _HOLD_PAIR
        if single is not None:
            self._close_quietly(single)

    def _run(self, image: np.ndarray, ms: int):
        self._count += 1
        probe = self._count % _PROBE_EVERY == 0
        alone = self._seen == 1 and self._since_pair >= _HOLD_PAIR
        if self._single is not None and alone and not probe:
            result = self._detect(self._single, image, ms)
        else:
            result = self._detect(self._landmarker, image, ms)
            self._since_pair = 0 if len(result.handedness) > 1 else self._since_pair + 1
        self._seen = len(result.handedness)
        return result

    def _create(self, *, gpu: bool, num_hands: int | None = None):
        delegate = BaseOptions.Delegate.GPU if gpu else BaseOptions.Delegate.CPU
        options = mp_vision.HandLandmarkerOptions(
            base_options=BaseOptions(model_asset_buffer=self._model, delegate=delegate),
            running_mode=mp_vision.RunningMode.VIDEO,
            num_hands=num_hands or self._num_hands,
            min_hand_detection_confidence=self._config.min_detection,
            min_hand_presence_confidence=self._config.min_presence,
            min_tracking_confidence=self._config.min_tracking,
        )
        landmarker = mp_vision.HandLandmarker.create_from_options(options)
        try:
            # Aquecimento: erros de GPU costumam surgir só na primeira inferência, e a
            # compilação de shaders não deve cair sobre o primeiro quadro real.
            blank = np.zeros((480, 640, 3), dtype=np.uint8)
            self._detect(landmarker, blank, self._next_ms(0))
        except Exception:
            self._close_quietly(landmarker)
            raise
        return landmarker

    def _next_ms(self, ms: int) -> int:
        """O modo VIDEO exige carimbos estritamente crescentes."""
        self._last_ms = max(ms, self._last_ms + 1)
        return self._last_ms

    @staticmethod
    def _detect(landmarker, image: np.ndarray, ms: int):
        data = np.ascontiguousarray(image)  # sem cópia quando já é contíguo
        return landmarker.detect_for_video(
            mp.Image(image_format=mp.ImageFormat.SRGB, data=data), ms
        )

    def process(self, frame: Frame) -> HandFrame:
        height, width = frame.image.shape[:2]
        with self._lock:
            if self._landmarker is None:
                raise TrackerError("O rastreador já foi encerrado.")
            if self._wanted_hands != self._num_hands:
                self._apply_num_hands()
            ms = int(frame.t_recv * 1000)
            try:
                result = self._run(frame.image, self._next_ms(ms))
            except Exception as error:
                if self._delegate != "GPU":
                    raise
                log.warning("Falha na GPU, continuando na CPU: %s", error)
                self._rebuild_on_cpu()
                result = self._run(frame.image, self._next_ms(ms))
        hands = tuple(
            to_hand(categories[0].category_name, categories[0].score, points, world)
            for categories, points, world in zip(
                result.handedness,
                result.hand_landmarks,
                result.hand_world_landmarks,
                strict=True,
            )
        )
        return HandFrame(
            seq=frame.seq,
            t=frame.t_recv,
            aspect=width / height,
            hands=hands,
            t_done=time.perf_counter(),
        )

    def _rebuild_on_cpu(self) -> None:
        self._drop_single()
        broken, self._landmarker = self._landmarker, None
        self._delegate = "CPU"
        self._close_quietly(broken)
        try:
            self._landmarker = self._create(gpu=False)
        except Exception as error:
            raise TrackerError(f"A GPU falhou e a CPU também não iniciou: {error}") from error
        self._add_single()

    @staticmethod
    def _close_quietly(landmarker) -> None:
        try:
            landmarker.close()
        except Exception as error:  # um delegate quebrado pode falhar até ao fechar
            log.debug("Erro ao fechar o rastreador: %s", error)

    def close(self) -> None:
        with self._lock:
            self._drop_single()
            landmarker, self._landmarker = self._landmarker, None
            if landmarker is not None:
                self._close_quietly(landmarker)
