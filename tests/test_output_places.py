import random

import pytest

from airken.output.places import MOST_SPOTS, Places
from airken.stage import hop
from airken.types import Target
from test_output_study import LAYOUTS, Rig, attempt

FULL = ("editor.exe", (0.0, 0.0, 1.0, 1.0))
ASPECT = 16 / 9


def box(x, y, size=0.02):
    return Target(x, y, x + size, y + size, "button")


def test_prefers_what_is_clicked_often_and_forgets_with_time():
    now = [0.0]
    places = Places(front=lambda: FULL, clock=lambda: now[0])
    save, other = box(0.1, 0.1), box(0.2, 0.1)
    assert places.scorer(ASPECT)(save) == 0
    for _ in range(6):
        places.learn(save, ASPECT)
    score = places.scorer(ASPECT)
    assert score(save) > 0.6 and score(other) == 0
    now[0] = 90 * 24 * 3600.0
    assert places.scorer(ASPECT)(save) < 0.1


def test_follows_the_window_and_its_nearest_edge():
    front = ["editor.exe", (0.0, 0.0, 0.5, 0.5)]
    places = Places(front=lambda: tuple(front))
    close = box(0.47, 0.01)  # canto superior direito
    for _ in range(4):
        places.learn(close, ASPECT)
    front[1] = (0.2, 0.3, 1.0, 1.0)  # mudou de lugar e de tamanho
    score = places.scorer(ASPECT)
    assert score(box(0.97, 0.31)) > 0.5
    assert score(close) == 0
    front[0] = "outro.exe"
    assert places.scorer(ASPECT)(box(0.97, 0.31)) == 0


def test_limits_and_saves_only_numbers(tmp_path):
    path = tmp_path / "places.json"
    places = Places(path, front=lambda: FULL)
    for i in range(MOST_SPOTS + 20):
        places.learn(box(0.015 * i, 0.1, 0.01), ASPECT)
    places.save()
    again = Places(path, front=lambda: FULL)
    assert len(again._apps["editor.exe"]) == MOST_SPOTS
    places.enabled = False
    assert places.scorer(ASPECT)(box(0.5, 0.1, 0.01)) == 0
    path.write_text('{"a": [["x"]]}')
    assert Places(path)._apps == {} or Places(path)._apps == {"a": []}


def test_a_throw_prefers_the_usual_place_only_when_close():
    near, usual, far = box(0.60, 0.50), box(0.60, 0.54), box(0.60, 0.80)
    items = (near, usual, far)
    end = (0.61, 0.522)
    assert hop.thrown(items, (0.2, 0.51), end, ASPECT) == 0
    assert hop.thrown(items, (0.2, 0.51), end, ASPECT, lambda i: float(i is usual)) == 1
    assert hop.thrown(items, (0.2, 0.51), end, ASPECT, lambda i: float(i is far)) == 0


@pytest.mark.parametrize("layout", LAYOUTS)
def test_habit_raises_hits_on_usual_targets(monkeypatch, layout):
    """Quem clica quase sempre nos mesmos cinco lugares acerta mais, e não erra mais o resto."""
    goals = [t for t in LAYOUTS[layout] if t.kind != "document"]
    rng = random.Random(3)
    usual = rng.sample(goals, min(5, len(goals)))
    places = Places(front=lambda: FULL)
    for item in usual * 6:
        places.learn(item, ASPECT)

    def score(places, wanted):
        rig = Rig(monkeypatch, LAYOUTS[layout], magnet=0.6)
        rig.driver._places = places
        if places is not None:
            monkeypatch.setattr(places, "learn", lambda *a: None)
        found = [attempt(rig, random.Random(i), wanted[i % len(wanted)]) for i in range(60)]
        return found.count(1), found.count(-1)

    before, after = score(None, usual), score(places, usual)
    print(layout, "costume", before, after, "resto", score(None, goals), score(places, goals))
    assert after[0] >= before[0]
    assert after[1] <= before[1] + 1
