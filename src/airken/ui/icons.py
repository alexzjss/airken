"""Ícones de traço dos menus, numa grade de 24. Um só peso de linha, como o resto da interface."""

from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QByteArray, QRectF
from PySide6.QtGui import QPainter
from PySide6.QtSvg import QSvgRenderer

SPEAKER = '<path d="M4 9.5v5h3.5l4.5 4v-13l-4.5 4z"/>'
SHAPES = {
    "windows": '<rect x="3" y="8" width="12" height="11" rx="1.5"/>'
    '<path d="M8 8V6.5A1.5 1.5 0 0 1 9.5 5H19.5A1.5 1.5 0 0 1 21 6.5V14'
    'a1.5 1.5 0 0 1-1.5 1.5H15"/>',
    "actions": '<path d="M13 3 5.5 13.5H11L10.5 21 18.5 10H13z"/>',
    "mic": '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5.5 11.5a6.5 6.5 0 0'
    ' 0 13 0M12 18v3"/>',
    "labels": '<path d="M4 8.5h16M4 15.5h16M10 4 8 20M16 4l-2 16"/>',
    "sliders": '<path d="M4 7h8M17 7h3M4 17h3M12 17h8"/><circle cx="14.5" cy="7" r="2.5"/>'
    '<circle cx="9.5" cy="17" r="2.5"/>',
    "layout": '<rect x="3" y="4.5" width="18" height="15" rx="1.5"/>'
    '<path d="M11 4.5v15M11 12h10"/>',
    "copy": '<rect x="8.5" y="8.5" width="11.5" height="11.5" rx="1.5"/>'
    '<path d="M15.5 5.5V5A1.5 1.5 0 0 0 14 3.5H5A1.5 1.5 0 0 0 3.5 5v9'
    'A1.5 1.5 0 0 0 5 15.5h.5"/>',
    "paste": '<rect x="5" y="5" width="14" height="16" rx="1.5"/>'
    '<path d="M9 5V3h6v4H9zM9 12h6M9 16h4"/>',
    "undo": '<path d="M8 5 4 9l4 4M4 9h10a5.5 5.5 0 0 1 0 11h-3"/>',
    "volume_up": SPEAKER + '<path d="M15.5 9.5a3.5 3.5 0 0 1 0 5M18.2 7a7 7 0 0 1 0 10"/>',
    "volume_down": SPEAKER + '<path d="M15.5 9.5a3.5 3.5 0 0 1 0 5"/>',
    "mute": SPEAKER + '<path d="m16 9.5 5 5M21 9.5l-5 5"/>',
    "next": '<path d="M5 5.5v13L15 12zM19 5.5v13"/>',
    "prev": '<path d="M19 5.5v13L9 12zM5 5.5v13"/>',
    "play": '<path d="M4 6v12l8.5-6zM16.5 6v12M20.5 6v12"/>',
    "wifi": '<path d="M3 9.5a13 13 0 0 1 18 0M6.2 13a8.4 8.4 0 0 1 11.6 0'
    'M9.4 16.3a4 4 0 0 1 5.2 0M12 19.5v.1"/>',
    "bell": '<path d="M6 16.5V11a6 6 0 0 1 12 0v5.5l1.5 1.5h-15zM10 20.5h4"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "close": '<path d="m6 6 12 12M18 6 6 18"/>',
    "expand": '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>',
    "save": '<path d="M12 4v11M7.5 10.5 12 15l4.5-4.5M4.5 16v3.5h15V16"/>',
    "tray": '<path d="M4 13.5 6.5 5h11L20 13.5V19H4zM4 13.5h4.5l1.5 2.5h4l1.5-2.5H20"/>',
    "pause": '<path d="M8.5 5.5v13M15.5 5.5v13"/>',
    "battery": '<rect x="3" y="7.5" width="15.5" height="9" rx="1.8"/>'
    '<path d="M21 10.5v3M6 10.5v3M9 10.5v3"/>',
    "text": '<path d="M4 6h16M4 10.5h16M4 15h16M4 19.5h9"/>',
    "link": '<path d="M10 14a4.2 4.2 0 0 0 6 .3l3-3a4.2 4.2 0 0 0-6-6l-1.5 1.5'
    'M14 10a4.2 4.2 0 0 0-6-.3l-3 3a4.2 4.2 0 0 0 6 6l1.5-1.5"/>',
    "image": '<rect x="3.5" y="5" width="17" height="14" rx="1.5"/>'
    '<circle cx="8.5" cy="9.5" r="1.5"/><path d="m4 17 5-4.5 3.5 3 3-2.5 4.5 4"/>',
    "file": '<path d="M6 3h8l4.5 4.5V21H6zM14 3v5h4.5"/>',
    "take": '<path d="M12 3v9M8.5 8.5 12 12l3.5-3.5M5 12.5V20h14v-7.5"/>',
    "cursor": '<path d="M6 3.5v15l4-3.8 2.6 5.8 2.6-1.1-2.6-5.7h5.6z"/>',
    "keyboard": '<rect x="2.5" y="6" width="19" height="12" rx="1.8"/>'
    '<path d="M6 10h.1M9 10h.1M12 10h.1M15 10h.1M18 10h.1M7.5 14.5h9"/>',
    "sparkle": '<path d="M12 3.5 13.9 10l6.6 2-6.6 2L12 20.5 10.1 14l-6.6-2 6.6-2z"/>',
    "check": '<path d="m5 12.5 4.5 4.5L19 7.5"/>',
    "alert": '<path d="M12 4 21 19.5H3zM12 10v4.5M12 17v.1"/>',
    "timer": '<circle cx="12" cy="13" r="7.5"/><path d="M12 9v4l2.5 2M9.5 2.5h5"/>',
    "help": '<circle cx="12" cy="12" r="8.5"/>'
    '<path d="M9.6 9.6a2.5 2.5 0 1 1 3.6 2.2c-.8.4-1.2.9-1.2 1.8M12 16.4v.1"/>',
    "panel": '<path d="M4.5 17.5a8.5 8.5 0 1 1 15 0M12 13.5l4-4"/>'
    '<circle cx="12" cy="13.5" r="1.2"/>',
    "routine": '<path d="m4 6 1.5 1.5L8 5M4 12.5 5.5 14 8 11.5M4 19l1.5 1.5L8 18'
    'M12 6.5h8M12 13h8M12 19.5h8"/>',
    "pen": '<path d="m4 20 1-4.5L16.5 4l3.5 3.5L8.5 19zM14 6.5l3.5 3.5"/>',
    "camera": '<path d="M4 7.5h3.5L9 5h6l1.5 2.5H20V19H4z"/><circle cx="12" cy="13" r="3.5"/>',
    "phone": '<rect x="7" y="2.5" width="10" height="19" rx="2"/><path d="M11 18.5h2"/>',
    "lock": '<rect x="5" y="11" width="14" height="9.5" rx="1.5"/>'
    '<path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
    "zoom": '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m15.5 15.5 5 5M10.5 8v5M8 10.5h5"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2.5V5M12 19v2.5M2.5 12H5M19 12h2.5'
    'M5.3 5.3 7 7M17 17l1.7 1.7M18.7 5.3 17 7M7 17l-1.7 1.7"/>',
    "moon": '<path d="M19.5 14.5A8 8 0 0 1 9.5 4.5a8 8 0 1 0 10 10z"/>',
    "first": '<path d="M5 5.5v13M19 5.5 9 12l10 6.5z"/>',
    "shift": '<path d="M12 4 4.5 12H8.5v7h7v-7h4z"/>',
    "backspace": '<path d="M8 5.5h12.5v13H8L2.5 12zM11 9.5l5 5M16 9.5l-5 5"/>',
    "enter": '<path d="M19.5 5v7.5h-14M9.5 8.5l-4 4 4 4"/>',
    "cube": '<path d="M12 3 4.5 7v10l7.5 4 7.5-4V7zM4.5 7l7.5 4 7.5-4M12 11v10"/>',
    "space": '<rect x="7" y="8" width="10" height="8" rx="1.2"/>'
    '<path d="M4.5 10.5 2.5 11v6l5 1.5M19.5 10.5l2 .5v6l-5 1.5M8 4.5h8"/>',
    "macro": '<path d="M5 6h9M5 12h9M5 18h5M17 4v9M14.5 10.5 17 13l2.5-2.5"/>'
    '<circle cx="17" cy="18" r="2"/>',
    "hub": '<rect x="3" y="4" width="8" height="9" rx="1.2"/>'
    '<rect x="14" y="4" width="7" height="5" rx="1.2"/>'
    '<rect x="14" y="12" width="7" height="8" rx="1.2"/><rect x="3" y="16" width="8" height="4"'
    ' rx="1.2"/>',
    "laser": '<circle cx="8" cy="8" r="2.5"/><path d="M8 2.5v.1M2.5 8h.1M12.5 12.5l8 8'
    'M4 4l.1.1M12 4l-.1.1M4 12l.1-.1"/>',
    "erase": '<path d="M9 20 3.5 14.5 14 4l6.5 6.5L11 20zM8 9.5 15 16.5M9 20h11"/>',
}  # fmt: skip


@lru_cache(maxsize=128)
def _drawing(name: str, tone: str) -> QSvgRenderer:
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        f'stroke="{tone}" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        f"{SHAPES[name]}</svg>"
    )
    return QSvgRenderer(QByteArray(svg.encode()))


def paint(painter: QPainter, name: str, area: QRectF, tone: str) -> bool:
    """Falso se não há ícone com esse nome."""
    if name not in SHAPES:
        return False
    _drawing(name, tone).render(painter, area)
    return True
