"""Paleta, fontes e folha de estilo compartilhadas por toda a interface."""

from __future__ import annotations

import sys

from PySide6.QtGui import QColor, QFont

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


STYLE = f"""
QMainWindow, QWidget#root {{ background: {BG}; }}
QWidget {{ color: {TEXT}; font-size: 13px; }}
QToolTip {{ background: {RAISED}; color: {TEXT}; border: 1px solid {BORDER}; }}
QLabel {{ background: transparent; }}
QLabel[role="muted"] {{ color: {MUTED}; }}
QLabel[role="title"] {{ font-size: 19px; font-weight: 600; }}
QLabel[role="brand"] {{ font-size: 20px; font-weight: 700; letter-spacing: 1px; }}
QLabel[role="section"] {{ color: {MUTED}; font-size: 11px; font-weight: 600; letter-spacing: 1px; }}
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
QFrame[role="banner"] {{ background: #2a2117; border: 1px solid {WARN}; border-radius: 8px; }}
QFrame[role="recording"] {{ background: #2a171d; border: 1px solid {RECORD};
    border-radius: 8px; }}
QFrame[role="training"] {{ background: {SURFACE}; border: 1px solid {ACCENT};
    border-radius: 10px; }}
QFrame[role="tip"] {{ background: #0e2430; border: none; border-radius: 8px; }}
QPushButton {{ background: {RAISED}; border: 1px solid {BORDER}; border-radius: 8px;
    padding: 8px 14px; font-weight: 600; }}
QPushButton:hover {{ border-color: {ACCENT}; }}
QPushButton:pressed {{ background: {BORDER}; }}
QPushButton:focus {{ border: 2px solid {ACCENT}; padding: 7px 13px; }}
QPushButton[tone="primary"] {{ background: {ACCENT}; border-color: {ACCENT}; color: #06232d; }}
QPushButton[tone="primary"]:hover {{ border-color: {TEXT}; }}
QPushButton[tone="primary"]:focus {{ border-color: {TEXT}; }}
QPushButton[tone="primary"]:disabled {{ background: #17394a; border-color: #17394a;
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
