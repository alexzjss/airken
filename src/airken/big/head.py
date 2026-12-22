"""Cabeça: pausa quando a pessoa olha para fora da tela.

O celular nunca fica bem atrás do monitor, então "de frente" é aprendido durante o uso, e
todos os limiares são diferenças para essa posição.
"""

from __future__ import annotations

import statistics
from collections import deque
from typing import Literal

from airken.types import BodyFrame, Face, Mode

LEARN = 8  # leituras, ~1 s
TAU_FIRST, TAU = 3.0, 20.0  # a primeira referência pode ter pego um olhar de lado
NEUTRAL = 15.0  # graus; só aqui dentro a referência acompanha a postura
YAW_AWAY, YAW_BACK = 30.0, 20.0
UNSURE, UNSURE_SECONDS = 8.0, 10.0  # folga extra enquanto a referência é nova
TURNING, TURNING_GROWTH = 25.0, 6.0  # graus, e quanto cresceu nas 3 últimas leituras
UP_AWAY, DOWN_AWAY, PITCH_BACK = 28.0, 32.0, 18.0  # para baixo tolera olhar o teclado
AWAY, BACK = 0.6, 0.2
FACE_GONE = 1.0
GAP = 0.5
DEAD_FEED = 2.0
PALM_RECENTER, PALM_PATIENT = 0.7, 3.0
DRAGGING = (Mode.PINCHING, Mode.GRABBING, Mode.CLOSING, Mode.CHOOSING)


class Head:
    def __init__(self) -> None:
        self.patient = False  # a palma de lado também serve à mesa em volta
        self.reset()

    def reset(self) -> None:
        self.paused = False
        self.side: Literal["left", "right"] | None = None
        self._base: tuple[float, float] | None = None
        self._samples: list[Face] = []
        self._learned = 0.0  # s de uso que formaram a referência
        self._face: Face | None = None
        self._t: float | None = None
        self._yaws: deque[float] = deque(maxlen=3)
        self._last_yaw = 0.0
        self._turning = False
        self._away: float | None = None
        self._away_t = 0.0
        self._back: float | None = None
        self._gone: float | None = None
        self._palm: float | None = None

    @property
    def turn(self) -> tuple[float, float] | None:
        if self._base is None or self._face is None:
            return None
        return self._face.yaw - self._base[0], self._face.pitch - self._base[1]

    def recenter(self) -> None:
        """A direção atual do rosto passa a ser "de frente" e o controle volta."""
        if self._face is not None:
            self._base = (self._face.yaw, self._face.pitch)
        self._resume()

    def _resume(self) -> None:
        self.paused, self.side = False, None
        self._away = self._back = self._gone = self._palm = None
        self._last_yaw, self._turning = 0.0, False
        self._yaws.clear()

    def update(self, t: float, body: BodyFrame | None, mode: Mode, busy: bool, palm: bool) -> None:
        """``body`` só quando há leitura nova; ``palm``: palma aberta visível agora."""
        if body is not None:
            self._read(body, mode)
        elif self._t is not None and t - self._t > DEAD_FEED:
            self._resume()  # sem leituras não há como saber que a pessoa voltou

        if self.paused:
            # Mostrar a palma olhando para lá é pedir controle ali: vale para o segundo
            # monitor e conserta uma referência aprendida errada.
            self._palm = (self._palm if self._palm is not None else t) if palm else None
            if self._palm is not None and t - self._palm >= (
                PALM_PATIENT if self.patient else PALM_RECENTER
            ):
                self.recenter()
        elif self._away is not None and self._away_t - self._away >= AWAY - 1e-6:
            if not busy and mode not in DRAGGING:
                self.paused = True
                if abs(self._last_yaw) > YAW_BACK:
                    self.side = "right" if self._last_yaw > 0 else "left"

    def _read(self, body: BodyFrame, mode: Mode) -> None:
        now, face = body.t, body.face
        dt = now - self._t if self._t is not None else 0.0
        if dt > GAP:
            self._away = self._back = self._gone = None
            dt = 0.0
        self._t = now
        if self._base is None:
            self._learn(face, mode)
            return
        if face is None:
            # A mão cobre o rosto o tempo todo. Só conta quando ele sumiu enquanto virava.
            self._back = None
            self._gone = self._gone if self._gone is not None else now
            if not self._turning:
                self._away = None
            elif now - self._gone >= FACE_GONE:
                self._away, self._away_t = now - AWAY, now
            return
        self._gone = None
        self._face = face
        yaw, pitch = face.yaw - self._base[0], face.pitch - self._base[1]
        self._last_yaw = yaw
        self._yaws.append(abs(yaw))
        # Parado de lado e com a mão na frente do rosto não é estar virando
        self._turning = abs(yaw) > TURNING and abs(yaw) > min(self._yaws) + TURNING_GROWTH

        if self.paused:
            if abs(yaw) > YAW_AWAY:
                self.side = "right" if yaw > 0 else "left"
            if abs(yaw) < YAW_BACK and abs(pitch) < PITCH_BACK:
                self._back = self._back if self._back is not None else now
                if now - self._back >= BACK - 1e-6:
                    self._resume()
            else:
                self._back = None
            return
        unsure = UNSURE * max(0.0, 1 - self._learned / UNSURE_SECONDS)
        if abs(yaw) > YAW_AWAY + unsure or pitch > UP_AWAY or pitch < -DOWN_AWAY:
            self._away = self._away if self._away is not None else now
            self._away_t = now
            return
        self._away = None
        if mode is not Mode.IDLE and max(abs(yaw), abs(pitch)) < NEUTRAL + 2 * unsure:
            self._learned += dt
            rate = dt / min(max(self._learned, TAU_FIRST), TAU)
            self._base = (self._base[0] + rate * yaw, self._base[1] + rate * pitch)

    def _learn(self, face: Face | None, mode: Mode) -> None:
        self._face = face
        if face is None or mode is Mode.IDLE:
            return
        self._samples.append(face)
        if len(self._samples) >= LEARN:
            self._base = (
                statistics.median(f.yaw for f in self._samples),
                statistics.median(f.pitch for f in self._samples),
            )
            self._samples.clear()
