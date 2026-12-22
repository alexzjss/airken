from airken.catalog import BY_ID
from airken.hints import (
    BETWEEN,
    GHOSTS,
    HESITATE,
    HINTS,
    IDEAS,
    KNOWN,
    SETTLED,
    SHOW,
    TIRED,
    Hints,
    ghost_of,
)
from airken.types import EngineState, Flick, GrabEnd, Mode, MoveTo, RingStart, StageView

POINT = EngineState(Mode.POINTING, (0.5, 0.5))
NOTHING = StageView()


def pointing(hints, start, seconds, commands=()):
    texts = []
    for i in range(int(seconds * 10)):
        texts.append(hints.update(commands if i == 0 else (), POINT, NOTHING, start + i / 10))
    return texts


def test_hint_waits_shows_for_a_while_and_rests():
    hints = Hints()
    texts = pointing(hints, 0, 30)
    assert texts[10] == ""  # quem acabou de começar não é interrompido
    shown = [t for t in texts if t]
    assert set(shown) == {HINTS["ring"]} and abs(len(shown) / 10 - SHOW) < 0.3
    assert any(pointing(hints, 30, BETWEEN))


def test_doing_it_hides_the_hint_and_teaches():
    hints = Hints()
    pointing(hints, 0, 5)
    assert hints.text == HINTS["ring"]
    hints.update((RingStart(0.5, 0.5),), POINT, NOTHING, 5.0)
    assert hints.text == ""
    for _ in range(KNOWN):
        hints.update((RingStart(0.5, 0.5),), POINT, NOTHING, 6.0)
    assert hints.learnt("ring")
    assert HINTS["ring"] not in pointing(hints, 100, 30)


def test_gives_up_on_a_hint_nobody_follows():
    hints = Hints()
    seen = []
    for turn in range(30):
        seen += set(pointing(hints, turn * 100, 12)) - {""}
    assert all(seen.count(text) <= TIRED for text in HINTS.values())


def test_contextual_hints():
    hints = Hints()
    grab = EngineState(Mode.GRABBING, (0.5, 0.5))
    hints.update((), grab, NOTHING, 0.0)
    assert hints.update((), grab, NOTHING, 0.1) == HINTS["zone"]
    hints.update((GrabEnd(0, 0, zone="left"),), POINT, NOTHING, 0.5)
    assert hints.text == ""
    hints = Hints()
    menu = StageView("ring", sticky=True)
    assert hints.update((), POINT, menu, 0.0) == HINTS["cancel"]
    assert hints.update((), POINT, NOTHING, 0.1) == ""  # fechou o menu


def test_off_and_idle_show_nothing():
    hints = Hints()
    hints.enabled = False
    assert not any(pointing(hints, 0, 20))
    hints.enabled = True
    pointing(hints, 20, 5)
    assert hints.text and hints.update((), EngineState(), NOTHING, 25.1) == ""


def test_remembers_between_runs(tmp_path):
    path = tmp_path / "hints.json"
    hints = Hints(path)
    for _ in range(KNOWN):
        hints.update((Flick(0, 0, 0, 0, 0, 0),), POINT, NOTHING, 0.0)
    hints.save()
    assert Hints(path).learnt("flick")
    path.write_text("[1")
    assert not Hints(path).learnt("flick")


def test_hesitating_shows_an_idea_only_after_the_basics():
    hints = Hints()
    hints._shown = dict.fromkeys(HINTS, TIRED)
    assert set(pointing(hints, 0, HESITATE + SETTLED + 1)) - {""} == {IDEAS["shake"]}
    assert ghost_of(IDEAS["shake"]) == "undo"
    moving = Hints()
    moving._shown = dict.fromkeys(HINTS, TIRED)
    for i in range(300):
        state = EngineState(Mode.POINTING, (0.2 + (i % 20) * 0.03, 0.5))
        assert moving.update((MoveTo(*state.cursor),), state, NOTHING, i / 10) == ""


def test_every_ghost_is_a_known_gesture():
    assert set(GHOSTS) <= {*HINTS, *IDEAS} and set(GHOSTS.values()) <= set(BY_ID)
