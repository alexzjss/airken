"""Pinça detectada pelo MOVIMENTO de fechar, não por um contato perfeito.

Em vista oblíqua as pontas parecem próximas sem se tocar, e quem aponta com o polegar
encostado tem uma distância pequena o tempo todo. O que distingue o clique é a queda rápida
em relação ao passado recente, na proporção da mão de cada um (o perfil do treino).
"""

from __future__ import annotations

from collections import deque

WINDOW = 1.0  # s de passado
FRESH, FADE = 0.35, 0.30  # s e palmas/s: fechar devagar vale menos
NEED = 0.26  # queda exigida, em fração do perfil
NEED_MIN = 0.12  # palmas; bem acima do ruído do rastreador
SHRINK = 0.38  # e a distância precisa encolher ao menos isto
LEVEL = 0.40  # nível do perfil onde a pinça já vale (0 = contato, 1 = aberta)
LEVEL_STRICT = 0.06  # quando outros dedos também mexem ou a mão corre
BENT = 0.84  # extensão; pinça real: p95 = 0,81; dedo apontando: p5 = 0,85
SAME_POSE, POSE_COST, POSE_CHANGED = (
    0.15,
    3.0,
    0.25,
)  # extensão; passado com os outros dedos em outra pose conta menos
EASED, EASED_LEVEL = 0.35, 0.22  # quanto a mão cansada precisa de menos
HALF = 0.45  # quanto do fechamento o quadro anterior precisa ter visto
AGAIN = 0.65  # segundo toque de um duplo clique: os dedos mal se afastam


class PinchTracker:
    def __init__(self) -> None:
        self._samples: deque[tuple[float, float, tuple[float, float, float]]] = deque()
        self.clear()

    def clear(self) -> None:
        """Esquece o passado: a próxima pinça precisa de um novo fechamento."""
        self._samples.clear()
        self._ease = 1.0
        self.score = self._before = 0.0  # score >= 1: fechou
        self.peak = 0.0  # distância antes de fechar
        self.onset = 0.0  # instante em que os dedos começaram a fechar

    def update(
        self,
        t: float,
        gap: float,
        finger: float,
        others: tuple[float, float, float],
        opened: float,
        closed: float,
        rush: float,
        again: bool,
        ease: float = 0.0,
    ) -> None:
        """``ease`` 0..1: aceita fechar pela metade.
        ``finger``, ``others``: extensão do dedo que pinça e dos demais.
        ``rush`` 0..1: mão correndo."""
        self._samples.append((t, gap, others))
        while self._samples[0][0] < t - WINDOW:
            self._samples.popleft()
        span = max(opened - closed, 0.15)
        self._before = self.score
        # Mudar de pose (abrir a mão, passar a apontar) também aproxima o polegar. Se os
        # outros dedos mexeram junto, só conta um contato de verdade com o dedo dobrado:
        # quem passa a apontar encosta o polegar com o indicador esticado.
        self._ease = 1.0 - EASED * ease
        x, y, z = others
        changes = [max(abs(a - x), abs(b - y), abs(c - z)) for _, _, (a, b, c) in self._samples]
        level = LEVEL + EASED_LEVEL * ease
        level += (LEVEL_STRICT - level) * rush
        costs = [POSE_COST * max(0.0, c - SAME_POSE) for c in changes]
        easy = self._measure(t, gap, span, closed + level * span, again, costs)
        best = easy
        recent = max(c for (s, *_), c in zip(self._samples, changes, strict=True) if s >= t - 0.5)
        if recent > POSE_CHANGED:
            if finger > BENT:
                best = (min(easy[0], 0.9), *easy[1:])
            else:
                none = [0.0] * len(costs)
                full = self._measure(t, gap, span, closed + LEVEL_STRICT * span, again, none)
                best = easy if easy[0] >= min(full[0], 1.0) else full
        self.score, self.peak, self.onset = best

    def _measure(
        self, t: float, gap: float, span: float, limit: float, again: bool, costs: list[float]
    ) -> tuple[float, float, float]:
        """Quanto fechou (1 = clique), de que distância e desde quando."""
        values = [
            g - FADE * max(0.0, t - s - FRESH) - cost
            for (s, g, _), cost in zip(self._samples, costs, strict=True)
        ]
        peak = max(values)
        ease = (AGAIN if again else 1.0) * self._ease
        drop = peak - gap
        room = 1.0 if gap <= limit else drop / max(peak - limit, 1e-9)
        need = max(NEED * span, NEED_MIN) * ease
        score = min(drop / need, drop / (SHRINK * ease * max(peak, 1e-3)), room)
        floor = peak - max(0.12 * drop, 0.03)
        onset = max(s[0] for s, v in zip(self._samples, values, strict=True) if v >= floor)
        return max(score, 0.0), peak, onset

    @property
    def closed(self) -> bool:
        """Dois quadros precisam concordar, mas o primeiro pode ser o meio do caminho: a
        24 quadros/s um toque rápido fica fechado por pouco mais de um quadro."""
        return self.score >= 1.0 and self._before >= HALF


class Press:
    """Botão apertado. Solta por abertura relativa ao próprio toque, não por distância fixa."""

    def __init__(self, gap: float, peak: float):
        self._low = gap
        self._peak = peak

    @property
    def depth(self) -> tuple[float, float]:
        """Distância antes de fechar e a menor já vista."""
        return self._peak, self._low

    def released(self, gap: float, dragging: bool) -> bool:
        self._low = min(self._low, gap)
        size = max(self._peak - self._low, 0.2)
        # Arrastando, a mão gira e a distância flutua: exige abrir de verdade.
        part, least, most = (0.55, 0.18, 0.35) if dragging else (0.38, 0.12, 0.22)
        return gap > self._low + min(max(part * size, least), most)
