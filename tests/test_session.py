import gzip
import threading

import numpy as np
import pytest

from airken import replay as rp
from airken.config import Config
from airken.session import SessionRecorder, load_session
from airken.types import (
    Action,
    BodyFrame,
    ButtonDown,
    Direction,
    EngineOutput,
    EngineState,
    Face,
    GrabEnd,
    Hand,
    HandFrame,
    Mode,
    MoveTo,
    ReleaseAll,
    Resize,
    ResizeEnd,
    ScrollEnd,
    Shortcut,
    Zoom,
)


def hand(x=0.5):
    rng = np.random.default_rng(0)
    points = np.full((21, 2), x, np.float32)
    world = rng.normal(0, 0.05, (21, 3)).astype(np.float32)
    return Hand("right", 0.987654, points, world)


def record(recorder, count, fps=30, enabled=lambda i: True, mark_at=None):
    for i in range(count):
        t = 100.0 + i / fps
        state = EngineState(Mode.POINTING, (0.5, 0.25), pinch=0.1)
        commands = (MoveTo(0.5, 0.25),) if enabled(i) else ()
        recorder.record(HandFrame(i, t, 16 / 9, (hand(),), t), state, commands, enabled(i))
        if i == mark_at:
            recorder.mark("aqui")


class FakeEngine:
    instances: list = []

    def __init__(self, config):
        self.config = config
        self.start = None
        self.calls = []
        FakeEngine.instances.append(self)

    def process(self, frame):
        self.calls.append(("process", frame.t))
        return EngineOutput(EngineState(Mode.POINTING, (0.4, 0.4)), (MoveTo(0.4, 0.4),))

    def tick(self, t):
        self.calls.append(("tick", t))
        return EngineOutput(EngineState())

    def reset(self):
        self.calls.append(("reset", None))
        return EngineOutput(EngineState(), (ReleaseAll(),))


def test_round_trip(tmp_path):
    recorder = SessionRecorder(tmp_path)
    config = Config()
    config.capture.host = "192.168.0.7"
    config.gestures.pointer_speed = 1.5
    meta = {"screen": [1920, 1080], "url": "https://x/#token", "nota": "em 10.0.0.2", "camera": 1}
    path = recorder.start(config, meta)
    assert recorder.active and path.name.startswith("airken-") and path.name.endswith(".jsonl.gz")
    frame = HandFrame(7, 100.123456, 0.5625, (hand(),), 100.13)
    commands = (
        ButtonDown(0.1, 0.2, "right"),
        GrabEnd(0.3, 0.4, Direction.UP),
        GrabEnd(0.3, 0.4),
        ScrollEnd(1.0, 2.0),
        Shortcut(Action.TASK_VIEW),
        Zoom(0.5),
        Resize(1.1, 0.9, 0.01),
        ResizeEnd(),
    )
    recorder.record(frame, EngineState(Mode.PINCHING, (0.1, 0.2), 0.5, 1.0), commands, False)
    recorder.mark("deu errado")
    recorder.event("config", {"host": "1.2.3.4", "magnet": 0.3})
    assert recorder.frames == 1 and recorder.seconds >= 0
    assert recorder.stop() == path and not recorder.active and recorder.stop() is None

    raw = gzip.decompress(path.read_bytes()).decode()
    assert not any(secret in raw for secret in ("192.168", "10.0.0.2", "https://", "1.2.3.4"))
    session = load_session(path)
    saved = session.config()
    assert saved.gestures.pointer_speed == 1.5 and saved.capture.host == ""
    assert session.header["meta"]["screen"] == [1920, 1080] and session.end["frames"] == 1
    (got,) = session.frames
    assert got.commands == commands and got.enabled is False and got.body is None
    assert got.state == EngineState(Mode.PINCHING, (0.1, 0.2), 0.5, 1.0)
    assert got.hands.seq == 7 and got.hands.t == 100.123456
    np.testing.assert_allclose(got.hands.hands[0].world, frame.hands[0].world, atol=1e-5)
    assert got.hands.hands[0].points.dtype == np.float32
    mark = session.marks[0]
    assert (mark.t, mark.note, mark.index) == (100.123456, "deu errado", 1)
    assert session.events[0].data == {"magnet": 0.3}


def test_body_is_stored_once_per_reading(tmp_path):
    recorder = SessionRecorder(tmp_path)
    path = recorder.start(Config(), {})
    face = Face(1.0, -2.0, 3.0, 0.5, 0.4, 0.2)
    pose = np.full((33, 3), 0.25, np.float32)
    first, second = BodyFrame(1.0, 1.5, face), BodyFrame(2.0, 1.5, None, pose)
    for body in (first, first, second, None, second):
        recorder.record(HandFrame(0, 3.0, 1.5), EngineState(), (), True, body)
    recorder.stop()
    bodies = [f.body for f in load_session(path).frames]
    assert [b.t if b else None for b in bodies] == [1.0, None, 2.0, None, None]
    assert bodies[0].face == face and bodies[0].pose is None
    np.testing.assert_allclose(bodies[2].pose, pose)


def test_truncated_file_keeps_complete_lines(tmp_path):
    recorder = SessionRecorder(tmp_path)
    path = recorder.start(Config(), {})
    record(recorder, 200)
    recorder.stop()
    blob = path.read_bytes()
    path.write_bytes(blob[: len(blob) * 2 // 3])
    session = load_session(path)
    assert 30 < len(session.frames) < 200 and session.end is None


def test_unclosed_recording_is_readable(tmp_path, monkeypatch):
    monkeypatch.setattr("airken.session.FLUSH_SECONDS", 0.05)
    recorder = SessionRecorder(tmp_path)
    path = recorder.start(Config(), {})
    record(recorder, 20)
    for _ in range(100):
        if len(load_session(path).frames) == 20:
            break
        threading.Event().wait(0.05)
    assert len(load_session(path).frames) == 20  # sem stop(): só o que já foi descarregado
    recorder.stop()


def test_limit_stops_by_itself(tmp_path):
    recorder = SessionRecorder(tmp_path)
    path = recorder.start(Config(), {})
    record(recorder, 3)
    recorder.max_seconds = 0.0
    record(recorder, 3)
    assert not recorder.active and recorder.limit_reached and recorder.frames == 3
    assert recorder.stop() == path
    assert load_session(path).end["limit"] is True


def test_not_a_recording(tmp_path):
    path = tmp_path / "x.jsonl.gz"
    path.write_bytes(gzip.compress(b'{"a":1}\n'))
    with pytest.raises(ValueError):
        load_session(path)


def make_session(tmp_path, **kwargs):
    recorder = SessionRecorder(tmp_path)
    path = recorder.start(Config(), {"screen": [1920, 1080]})
    record(recorder, 90, **kwargs)
    recorder.stop()
    return path


def test_replay_resets_on_toggle_and_ticks_gaps(tmp_path):
    session = load_session(make_session(tmp_path, enabled=lambda i: not 30 <= i < 40))
    del session.frames[60:70]  # engasgo de um terço de segundo
    FakeEngine.instances.clear()
    outputs = rp.replay(session, Config(), FakeEngine)
    engine = FakeEngine.instances[0]
    assert len(outputs) == len(session.frames) == 80
    assert engine.start == (0.5, 0.25)
    assert [c for c, _ in engine.calls].count("reset") == 3
    ticks = [t for c, t in engine.calls if c == "tick"]
    assert len(ticks) >= 8 and ticks == sorted(ticks)
    assert outputs[35].state.mode is Mode.IDLE and outputs[35].commands == ()


def test_report_counts_the_magnet(tmp_path):
    recorder = SessionRecorder(tmp_path)
    path = recorder.start(Config(), {})
    record(recorder, 5)
    for magnet in ("snapped", "none", "none"):
        recorder.event("click", {"magnet": magnet})
    recorder.stop()
    session = load_session(path)
    text = rp.report(session, rp.replay(session, Config(), FakeEngine))
    assert "Ímã em 3 cliques: corrigidos 1, sem alvo ao alcance 2" in text


def test_report_and_cli(tmp_path, capsys, monkeypatch):
    path = make_session(tmp_path, mark_at=45)
    monkeypatch.setattr("airken.gestures.engine.GestureEngine", FakeEngine)
    csv_path = tmp_path / "saida.csv"
    args = [str(path), "--set", "gestures.pointer_speed=1.2", "--csv", str(csv_path)]
    assert rp.main(args) == 0
    assert FakeEngine.instances[-1].config.pointer_speed == 1.2
    text = capsys.readouterr().out
    for piece in ("30.0 fps", "MoveTo", "Tremor com a mão parada", "px", "Marca 1", "aqui"):
        assert piece in text
    assert len(csv_path.read_text(encoding="utf-8").splitlines()) == 91
    assert rp.main([str(path), "--set", "gestures.nada=1"]) == 2
