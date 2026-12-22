"""Encaixes de janela: o palco os mostra e o desktop os aplica, com as mesmas medidas."""

from __future__ import annotations

SIDE, TOP, QUARTER = 0.12, 0.10, 0.28  # frações da tela, a partir das bordas
CORNER = 0.08  # o canto superior direito fecha a janela
NEXT_SCREEN = 0.9  # s na borda até o encaixe virar "outro monitor"

# esquerda, topo, direita, base: frações da área de trabalho
ZONES: dict[str, tuple[float, float, float, float]] = {
    "left": (0.0, 0.0, 0.5, 1.0),
    "right": (0.5, 0.0, 1.0, 1.0),
    "top-left": (0.0, 0.0, 0.5, 0.5),
    "top-right": (0.5, 0.0, 1.0, 0.5),
    "bottom-left": (0.0, 0.5, 0.5, 1.0),
    "bottom-right": (0.5, 0.5, 1.0, 1.0),
    "full": (0.0, 0.0, 1.0, 1.0),
}
SCREENS = {"screen-left": -1, "screen-right": 1}
LABELS = {
    "left": "Metade esquerda",
    "right": "Metade direita",
    "top-left": "Canto superior esquerdo",
    "top-right": "Canto superior direito",
    "bottom-left": "Canto inferior esquerdo",
    "bottom-right": "Canto inferior direito",
    "full": "Tela cheia",
    "screen-left": "Monitor à esquerda",
    "screen-right": "Monitor à direita",
}


def zone_at(x: float, y: float) -> str:
    """Encaixe para uma janela solta neste ponto da tela; vazio no meio."""
    if x > 1 - CORNER and y < CORNER:
        return ""
    side = "left" if x < SIDE else "right" if x > 1 - SIDE else ""
    if side:
        if y < QUARTER:
            return f"top-{side}"
        return f"bottom-{side}" if y > 1 - QUARTER else side
    return "full" if y < TOP else ""


def stretched(scale_x: float, scale_y: float) -> str:
    """O que os dois punhos pedem ao soltar: ``full``, ``minimize`` ou só o novo tamanho."""
    small, large = sorted((scale_x, scale_y))
    if large >= 1.8 and small > 0.8:
        return "full"
    return "minimize" if small <= 0.4 and large < 1.2 else ""
