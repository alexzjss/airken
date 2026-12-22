"""Movimento contínuo a partir de posições que chegam no ritmo da câmera. Sem relógio próprio.

A cada posição nova traçamos uma curva de Hermite que sai do ponto e da velocidade em que o
cursor está agora e chega, um intervalo de câmera depois, à posição extrapolada em ``lead``
segundos. A velocidade nunca dá degraus, e a extrapolação devolve o atraso da interpolação.
"""

from __future__ import annotations

import math

MIN_INTERVAL, MAX_INTERVAL = 1 / 120, 1 / 15
REST_SECONDS = 0.15  # sem amostras por mais que isso, a velocidade anterior não vale nada
MAX_LEAD_INTERVALS = 1.2
# A 60 fps o tremor da chegada é grande perto do intervalo: curvas mais longas o diluem
MIN_SPAN = 0.028
COAST_INTERVALS = 0.6  # quadro perdido: segue um pouco antes de desistir da previsão
RETURN_SECONDS = 0.08
NOISE_SPEED = 0.06  # alturas/s; abaixo disso o "movimento" é tremor e prever o amplificaria

Point = tuple[float, float]


def _hermite(p0: float, v0: float, p1: float, v1: float, span: float, u: float) -> Point:
    """Posição e velocidade em ``u`` (0..1) de uma cúbica que dura ``span`` segundos."""
    a = 2 * (p0 - p1) + (v0 + v1) * span
    b = 3 * (p1 - p0) - (2 * v0 + v1) * span
    return ((a * u + b) * u + v0 * span) * u + p0, ((3 * a * u + 2 * b) * u) / span + v0


def _tame(slope: float, distance: float, span: float) -> float:
    """Limita a inclinação para a cúbica não passar do destino (Fritsch-Carlson)."""
    limit = 3 * distance / span
    return min(max(slope, min(limit, 0.0)), max(limit, 0.0))


class CameraClock:
    """Intervalo típico entre amostras, resistente a rajadas e a quadros perdidos."""

    def __init__(self) -> None:
        self.interval = 1 / 30
        self._recent: list[float] = []

    def add(self, dt: float) -> None:
        if dt < 0.002:
            return  # dois comandos do mesmo quadro
        self._recent = [*self._recent[-8:], min(max(dt, MIN_INTERVAL), MAX_INTERVAL)]
        self.interval = sorted(self._recent)[len(self._recent) // 2]


class SmoothMotion:
    """Alimente com ``feed`` quando chega uma posição; leia com ``sample`` a cada passo."""

    def __init__(self, *, bounded: bool = True) -> None:
        self.aspect = 16 / 9
        self._bounded = bounded  # posição na tela; falso para grandezas livres
        self._clock = CameraClock()
        self._raw: Point | None = None
        self._t = 0.0
        self._velocity: Point = (0.0, 0.0)  # medida entre as duas últimas amostras
        self._speed = 0.0
        # Curva atual: (início, duração, p0, v0, p1, v1); None = parado em _raw
        self._curve: tuple[float, float, Point, Point, Point, Point] | None = None

    @property
    def goal(self) -> Point | None:
        """Última posição recebida, sem suavização."""
        return self._raw

    @property
    def moving(self) -> bool:
        return self._curve is not None

    def reset(self, point: Point | None = None) -> None:
        """Vai direto a ``point``, sem transição: clique, agarre ou primeira posição."""
        self._raw = point
        self._curve = None
        self._velocity = (0.0, 0.0)
        self._speed = 0.0

    def feed(self, t: float, x: float, y: float, lead: float = 0.0) -> None:
        raw = self._raw
        if raw is None:
            self.reset((x, y))
            self._t = t
            return
        now, velocity = self._state(t)
        dt = t - self._t
        rested = dt > REST_SECONDS
        if rested:
            self._velocity, self._speed = (0.0, 0.0), 0.0
        else:
            self._clock.add(dt)
        self._t = t
        if self._curve is None and raw == (x, y):
            self._velocity, self._speed = (0.0, 0.0), 0.0
            return
        interval = self._clock.interval
        # O instante de chegada treme mais que o da câmera; o intervalo típico corrige metade
        span = interval if rested else max((dt + interval) / 2, interval / 2)
        measured = ((x - raw[0]) / span, (y - raw[1]) / span)
        lead = min(max(lead, 0.0), MAX_LEAD_INTERVALS * interval)
        ahead = self._foresee(measured, lead, interval)
        self._raw = (x, y)
        # Prever para fora da tela faria o cursor grudar e descolar da borda
        goal = self._fit((x + ahead[0] * lead, y + ahead[1] * lead))
        self._curve = (t, max(interval, MIN_SPAN), now, velocity, goal, ahead)

    def _fit(self, point: Point) -> Point:
        if not self._bounded:
            return point
        return min(max(point[0], 0.0), 1.0), min(max(point[1], 0.0), 1.0)

    def _foresee(self, velocity: Point, lead: float, interval: float) -> Point:
        """Velocidade média esperada daqui para a frente, sempre menor ou igual à medida."""
        speed = math.hypot(velocity[0] * self.aspect, velocity[1])
        previous, last = self._velocity, self._speed
        self._velocity, self._speed = velocity, speed
        if speed == 0.0 or last == 0.0:
            return 0.0, 0.0  # uma amostra só não diz se é partida ou tremor
        cosine = (velocity[0] * previous[0] * self.aspect**2 + velocity[1] * previous[1]) / (
            speed * last
        )
        # Freando, a queda continua pelo tempo previsto; a medida já é meio intervalo velha
        braking = 1 + (min(speed / last, 1.0) - 1) * (interval + lead) / interval
        calm = speed * speed / (speed * speed + NOISE_SPEED**2)
        factor = max(cosine, 0.0) * max(braking, 0.0) * calm
        return velocity[0] * factor, velocity[1] * factor

    def _state(self, t: float) -> tuple[Point, Point]:
        """Posição e velocidade no instante ``t``."""
        assert self._raw is not None
        if self._curve is None:
            return self._raw, (0.0, 0.0)
        start, span, p0, v0, p1, v1 = self._curve
        elapsed = max(t - start, 0.0)
        if elapsed <= span:
            u = elapsed / span
            x, y = (
                _hermite(
                    p0[i],
                    _tame(v0[i], p1[i] - p0[i], span),
                    p1[i],
                    _tame(v1[i], p1[i] - p0[i], span),
                    span,
                    u,
                )
                for i in (0, 1)
            )
            return (x[0], y[0]), (x[1], y[1])
        # A amostra seguinte não veio: desliza freando, depois volta ao que foi medido
        late, coast = elapsed - span, COAST_INTERVALS * span
        u = min(late / coast, 1.0)
        glide = coast * (u - u * u / 2)
        point = (p1[0] + v1[0] * glide, p1[1] + v1[1] * glide)
        speed = (v1[0] * (1 - u), v1[1] * (1 - u))
        if late > coast:
            w = min((late - coast) / RETURN_SECONDS, 1.0)
            ease, slope = w * w * (3 - 2 * w), 6 * w * (1 - w) / RETURN_SECONDS
            back = (self._raw[0] - point[0], self._raw[1] - point[1])
            point = (point[0] + back[0] * ease, point[1] + back[1] * ease)
            speed = (back[0] * slope, back[1] * slope)
        return point, speed

    def sample(self, t: float) -> Point | None:
        if self._raw is None or self._curve is None:
            return self._raw
        start, span, _, _, goal, ahead = self._curve
        point, _ = self._state(t)
        settle = span
        if ahead != (0.0, 0.0) or goal != self._raw:
            settle += COAST_INTERVALS * span + RETURN_SECONDS
        if t - start >= settle:
            self._curve = None
            return self._raw
        return self._fit(point)
