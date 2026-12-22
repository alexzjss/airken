"""Bandeja, riscos na tela e papéis mostrados à câmera."""

import cv2
import numpy as np
import pytest

from airken.objects.ink import Ink
from airken.objects.scan import Scanner, decode, find_sheet, png, scan_photo
from airken.objects.tray import Tray, files_item, free_path, image_item, safe_name, text_item

QUAD = np.array([(430, 120), (860, 170), (830, 640), (380, 600)], np.float32)


def page():
    sheet = np.full((560, 420, 3), 235, np.uint8)
    for row in range(8):
        cv2.putText(sheet, "Texto da folha", (30, 60 + row * 60), 0, 1.0, (30, 30, 30), 2)
    return sheet


def scene(quad=QUAD, light=1.0, sheet=None):
    """Uma folha torta diante de um fundo com sombra e ruído, como a câmera veria."""
    rng = np.random.default_rng(1)
    sheet = page() if sheet is None else sheet
    height, width = sheet.shape[:2]
    corners = np.array([(0, 0), (width, 0), (width, height), (0, height)], np.float32)
    turn = cv2.getPerspectiveTransform(corners, np.asarray(quad, np.float32))
    room = np.full((720, 1280, 3), (92, 80, 70), np.uint8)
    cv2.rectangle(room, (0, 0), (300, 720), (120, 100, 90), -1)
    placed = cv2.warpPerspective(sheet, turn, (1280, 720), flags=cv2.INTER_AREA)
    mask = cv2.warpPerspective(np.full(sheet.shape[:2], 255, np.uint8), turn, (1280, 720))
    room[mask > 127] = placed[mask > 127]
    shade = np.linspace(1.0, 0.72, 1280)[None, :, None] * light
    noisy = room * shade + rng.normal(0, 4, room.shape)
    return np.clip(noisy, 0, 255).astype(np.uint8)


@pytest.mark.parametrize("light", [1.0, 0.65])
def test_a_crooked_sheet_is_found_and_straightened(light):
    image = scene(light=light)
    quad = find_sheet(image)
    assert quad is not None
    assert np.abs(quad * (1280, 720) - QUAD).max() < 8
    found = scan_photo(image)
    height, width = found.image.shape[:2]
    assert 0.75 < width / height < 1.05
    # A sombra saiu: o papel é claro e parecido dos dois lados
    paper = np.percentile(cv2.cvtColor(found.image, cv2.COLOR_RGB2GRAY), 80, axis=0)
    assert paper.min() > 185 and paper.max() - paper.min() < 40


def test_a_wall_or_a_window_edge_is_not_a_sheet():
    room = np.full((720, 1280, 3), 80, np.uint8)
    assert find_sheet(room) is None
    cv2.rectangle(room, (700, 0), (1280, 720), (220, 220, 220), -1)
    assert find_sheet(room) is None


def test_the_sheet_must_stay_still():
    scanner, t = Scanner(), 0.0
    for step in range(12):  # chegando
        t += 0.12
        assert scanner.update(t, scene(QUAD + step * 25 - 150)) is None
    found = None
    while found is None and t < 5:
        t += 0.12
        found = scanner.update(t, scene())
    assert found.kind == "sheet" and t < 3.0


def test_a_code_is_read_at_once():
    import qrcode

    code = qrcode.make("https://example.com/a", box_size=8).convert("RGB")
    code = cv2.resize(np.array(code), (420, 420), interpolation=cv2.INTER_NEAREST)
    image = scene([(430, 140), (850, 140), (850, 560), (430, 560)], sheet=code)
    assert Scanner().update(0.0, image).text == "https://example.com/a"


def test_png_round_trip_keeps_colors():
    image = np.zeros((20, 30, 3), np.uint8)
    image[..., 0] = 200
    assert (decode(png(image)) == image).all() and decode(b"nada") is None


# --- bandeja ---


def test_tray_keeps_the_newest_first_without_repeating():
    tray = Tray()
    first = tray.add(text_item("olá"))
    tray.add(text_item("  https://www.usp.br/x  "))
    again = tray.add(text_item("olá"))
    assert [i.kind for i in tray.items] == ["text", "link"] and tray.items[0] is again
    assert tray.get(first.id) is None and tray.get(again.id) is again
    assert tray.items[1].label == "usp.br/x"
    picture = tray.add(image_item(b"x"))
    assert tray.options()[0].window == -picture.id
    for n in range(30):
        tray.add(text_item(str(n)))
    assert len(tray.items) == 12
    assert text_item(" \n ") is None and files_item([]) is None
    assert files_item(["C:\\a\\foto.png", "C:\\b.txt"]).label == "foto.png e mais 1"


@pytest.mark.parametrize(
    ("given", "safe"),
    [
        ("../../Windows/system.ini", "system.ini"),
        ("..\\..\\a.exe", "a.exe"),
        ("CON.txt", "_CON.txt"),
        ('a<b>:"c?.png', "a b c.png"),
        ("...", "arquivo"),
        ("", "arquivo"),
        ("x" * 300 + ".jpeg", "x" * 100 + ".jpeg"),
        ("nome. ", "nome"),
    ],
)
def test_names_from_the_phone_cannot_leave_the_folder(given, safe):
    assert safe_name(given) == safe


def test_files_are_never_overwritten(tmp_path):
    (tmp_path / "foto.jpg").touch()
    (tmp_path / "foto (2).jpg").touch()
    assert free_path(tmp_path, "foto.jpg").name == "foto (3).jpg"


# --- riscos ---


def test_ink_undoes_and_clears():
    ink = Ink()
    ink.move(0.5, 0.5)
    assert ink.empty
    ink.start(0.1, 0.1)
    ink.move(0.1, 0.1)  # parado: nada novo
    ink.move(0.2, 0.2)
    ink.end()
    ink.start(0.5, 0.5)
    ink.end()
    assert [len(s) for s in ink.done] == [2, 1]
    ink.undo()
    assert [len(s) for s in ink.done] == [2]
    ink.clear()
    assert ink.empty
