"""Paleta, fontes e folha de estilo compartilhadas por toda a interface.

A cor, o tamanho, o vidro e a animação são escolha da pessoa: ``apply`` troca os valores daqui, e
quem desenha os lê na hora de pintar. Por isso nenhum módulo pode guardar uma cópia deles.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from PySide6.QtGui import QColor, QFont

from airken.config import LookConfig

ACCENTS = {
    "blue": ("Azul", "#5ad4ff"),
    "teal": ("Verde-água", "#4fe3c1"),
    "green": ("Verde", "#93e36b"),
    "gold": ("Dourado", "#ffc95c"),
    "red": ("Vermelho", "#ff8577"),
    "violet": ("Violeta", "#b9a2ff"),
    "white": ("Branco", "#dfe9f2"),
}

# Um matiz de destaque e um de alerta: o resto é neutro para o estado saltar aos olhos.
ACCENT = "#5ad4ff"
WARN = "#ffb454"
RECORD = "#ff5d6c"  # só para gravação: não se confunde com aviso
BG = "#070d13"
SURFACE = "#0c151d"
RAISED = "#12202b"
BORDER = "#1f3646"
LINE = "#2c5268"  # traço apagado do mostrador
TEXT = "#e8edf2"
MUTED = "#93a9b8"
FAINT = "#56707f"
# Misturas do destaque com o fundo; quem as calcula é ``apply``
PRESSED = ON = DIM = TIP = INK = WARN_BACK = RECORD_BACK = TOP = BG
ARROW = (Path(__file__).parent / "arrow.svg").as_posix()
SCALE = 1.0  # dos menus no ar e dos avisos
GLASS = 1.0  # quanto o vidro escuro cobre
MOTION = "full"  # "calm" tira os efeitos; "none" tira também os deslizes

HUD_FAMILIES = ["Bahnschrift", "Segoe UI Variable Display", "Segoe UI", "Inter", "DejaVu Sans"]
FAMILIES = ["Segoe UI Variable Text", "Segoe UI", "Inter", "DejaVu Sans"]


def color(hex_code: str, alpha: int = 255) -> QColor:
    result = QColor(hex_code)
    result.setAlpha(alpha)
    return result


def font(px: int = 13, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    result = QFont()
    result.setFamilies(FAMILIES)
    result.setPixelSize(px)
    result.setWeight(weight)
    return result


def hud(px: int) -> QFont:
    """Para números e leituras: algarismos retos, no estilo de painel."""
    result = font(px, QFont.Weight.DemiBold)
    result.setFamilies(HUD_FAMILIES)
    return result


def dark_title_bar(hwnd: int) -> None:
    """Barra de título escura no Windows; em outros sistemas não faz nada."""
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes

    try:
        function = ctypes.windll.dwmapi.DwmSetWindowAttribute
    except (AttributeError, OSError):
        return
    function.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
    function.restype = ctypes.c_long
    value = ctypes.c_int(1)
    function(hwnd, 20, ctypes.byref(value), ctypes.sizeof(value))  # IMMERSIVE_DARK_MODE


def mix(low: str, high: str, part: float) -> str:
    a, b = QColor(low), QColor(high)
    pairs = zip((a.red(), a.green(), a.blue()), (b.red(), b.green(), b.blue()), strict=True)
    return "#" + "".join(f"{round(x + (y - x) * part):02x}" for x, y in pairs)


def readable(hex_code: str) -> str:
    """A mesma cor, clara o bastante para um traço fino sobre fundo escuro."""
    tone = QColor(hex_code)
    if not tone.isValid():
        return ACCENTS["blue"][1]
    red, green, blue = tone.redF(), tone.greenF(), tone.blueF()
    light = 0.30 * red + 0.59 * green + 0.11 * blue
    lift = max((0.55 - light) / max(1 - light, 0.01), 0.0)
    return mix(tone.name(), "#ffffff", lift)


def accent_of(choice: str) -> str:
    """De um nome de ``ACCENTS`` ou de uma cor ``#rrggbb`` escolhida pela pessoa."""
    if choice in ACCENTS:
        return ACCENTS[choice][1]
    known = re.fullmatch(r"#[0-9a-fA-F]{6}", choice)
    return readable(choice) if known else ACCENTS["blue"][1]


def apply(look: LookConfig) -> bool:
    """Adota a aparência escolhida. Verdadeiro se algo mudou e é preciso repintar."""
    global ACCENT, WARN, RECORD, PRESSED, ON, DIM, TIP, INK, WARN_BACK, RECORD_BACK, TOP
    global SCALE, GLASS, MOTION
    before = (ACCENT, SCALE, GLASS, MOTION, PRESSED)
    ACCENT = accent_of(look.accent)
    tone = QColor(ACCENT)
    hue = tone.hsvHue() if tone.hsvSaturation() > 40 else -1
    # Aviso e gravação não podem se confundir com o destaque
    WARN = "#ff8a4c" if 36 <= hue <= 70 else "#ffd23f" if 0 <= hue < 36 else "#ffb454"
    RECORD = "#ff3fa4" if hue >= 335 or 0 <= hue < 20 else "#ff5d6c"
    PRESSED, ON = mix(BG, ACCENT, 0.27), mix(BG, ACCENT, 0.18)
    DIM, TIP, INK = mix(BG, ACCENT, 0.22), mix(BG, ACCENT, 0.11), mix("#000000", ACCENT, 0.14)
    TOP = mix(BG, ACCENT, 0.13)
    WARN_BACK, RECORD_BACK = mix(BG, WARN, 0.13), mix(BG, RECORD, 0.13)
    SCALE = min(max(look.size, 0.8), 1.5)
    GLASS = min(max(look.glass, 0.5), 1.0)
    MOTION = look.motion if look.motion in ("full", "calm", "none") else "full"
    return before != (ACCENT, SCALE, GLASS, MOTION, PRESSED)


def glass(alpha: int) -> int:
    """A opacidade de um fundo, já com o vidro que a pessoa escolheu."""
    return round(alpha * GLASS)


def style() -> str:
    return f"""
QMainWindow, QWidget#root {{ background: {BG}; }}
QWidget {{ color: {TEXT}; font-size: 13px; }}
QToolTip {{ background: {RAISED}; color: {TEXT}; border: 1px solid {BORDER}; }}
QLabel {{ background: transparent; }}
QLabel[role="muted"] {{ color: {MUTED}; }}
QLabel[role="title"] {{ font-size: 19px; font-weight: 600; }}
QLabel[role="brand"] {{ font-size: 20px; font-weight: 700; letter-spacing: 1px; }}
QLabel[role="section"] {{ color: {MUTED}; font-size: 11px; font-weight: 600; letter-spacing: 1px; }}
QLabel[role="section"][tone="ok"] {{ color: {ACCENT}; }}
QLabel[role="faint"] {{ color: {FAINT}; font-size: 11px; }}
QLabel[tone="alert"] {{ color: {WARN}; }}
QLabel[role="value"] {{ font-size: 20px; font-weight: 600; font-family: "Bahnschrift"; }}
QLabel[role="chip"] {{ background: {RAISED}; border: 1px solid {BORDER}; border-radius: 13px;
    padding: 4px 12px; color: {MUTED}; }}
QLabel[role="chip"][tone="ok"] {{ color: {ACCENT}; border-color: {ACCENT}; }}
QLabel[role="chip"][tone="warn"] {{ color: {WARN}; border-color: {WARN}; }}
QLabel[role="step"] {{ background: {RAISED}; border: 1px solid {BORDER}; border-radius: 12px;
    color: {ACCENT}; font-weight: 700; }}
QLabel[role="key"] {{ background: {RAISED}; border: 1px solid {WARN}; border-bottom-width: 3px;
    border-radius: 6px; padding: 2px 10px; color: {WARN}; font-weight: 700; }}
QFrame[role="card"] {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 10px; }}
QFrame[role="banner"] {{ background: {WARN_BACK}; border: 1px solid {WARN}; border-radius: 8px; }}
QFrame[role="recording"] {{ background: {RECORD_BACK}; border: 1px solid {RECORD};
    border-radius: 8px; }}
QFrame[role="training"] {{ background: {SURFACE}; border: 1px solid {ACCENT};
    border-radius: 10px; }}
QFrame[role="tip"] {{ background: {TIP}; border: none; border-radius: 8px; }}
QPushButton {{ background: {RAISED}; border: 1px solid {BORDER}; border-radius: 8px;
    padding: 8px 14px; font-weight: 600; }}
QPushButton:hover {{ border-color: {ACCENT}; }}
QPushButton:checked {{ background: {ON}; border-color: {ACCENT}; }}
QPushButton:pressed {{ background: {BORDER}; }}
QPushButton:focus {{ border: 2px solid {ACCENT}; padding: 7px 13px; }}
QPushButton[tone="primary"] {{ background: {ACCENT}; border-color: {ACCENT}; color: {INK}; }}
QPushButton[tone="primary"]:hover {{ border-color: {TEXT}; }}
QPushButton[tone="primary"]:focus {{ border-color: {TEXT}; }}
QPushButton[tone="primary"]:disabled {{ background: {DIM}; border-color: {DIM};
    color: {MUTED}; }}
QPushButton:disabled {{ color: {FAINT}; border-color: {BORDER}; background: {SURFACE}; }}
QLabel[role="hint"] {{ color: {WARN}; font-size: 12px; }}
QTabWidget::pane {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 10px;
    top: -1px; }}
QTabBar::tab {{ background: transparent; color: {MUTED}; padding: 8px 18px; font-weight: 600;
    border: none; border-bottom: 2px solid transparent; }}
QTabBar::tab:selected {{ color: {TEXT}; border-bottom-color: {ACCENT}; }}
QTabBar::tab:focus {{ color: {ACCENT}; background: {RAISED}; }}
QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 8px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {BORDER}; border-radius: 2px; min-height: 30px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QComboBox {{ background: {RAISED}; border: 1px solid {BORDER}; border-radius: 8px;
    padding: 6px 10px; min-height: 18px; }}
QComboBox::drop-down {{ border: none; background: transparent; width: 26px; }}
QComboBox::down-arrow {{ image: url({ARROW}); width: 12px; height: 12px; }}
QLineEdit {{ background: {RAISED}; border: 1px solid {BORDER}; border-radius: 8px;
  padding: 6px 10px; color: {TEXT}; }}
QLineEdit:focus {{ border: 2px solid {ACCENT}; padding: 5px 9px; }}
QComboBox:focus {{ border: 2px solid {ACCENT}; padding: 5px 9px; }}
QComboBox QAbstractItemView {{ background: {RAISED}; border: 1px solid {BORDER};
    selection-background-color: {BORDER}; outline: none; }}
QSlider {{ min-height: 22px; border: 1px solid transparent; border-radius: 6px; }}
QSlider:focus {{ border-color: {ACCENT}; }}
QSlider::groove:horizontal {{ height: 4px; background: {BORDER}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: {TEXT}; width: 14px; margin: -5px 0;
    border-radius: 7px; }}
QProgressBar {{ background: {BORDER}; border: none; border-radius: 2px; max-height: 4px; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 2px; }}
"""


apply(LookConfig())
