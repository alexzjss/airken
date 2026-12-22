import hashlib
import os
import shutil
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from airken.config import VisionConfig, data_dir
from airken.types import Frame
from airken.vision import model, tracker
from airken.vision.stats import RollingStats


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    original = data_dir_without_override()
    monkeypatch.setenv("AIRKEN_HOME", str(tmp_path / "home"))
    for name in ("no_proxy", "NO_PROXY"):
        monkeypatch.setenv(name, "127.0.0.1")
    return original


def data_dir_without_override() -> Path:
    """Onde estaria um modelo já baixado pelo app, sem criar pasta nenhuma."""
    if override := os.environ.get("AIRKEN_HOME"):
        return Path(override)
    if local := os.environ.get("LOCALAPPDATA"):
        return Path(local) / "airken"
    return Path.home() / ".local" / "share" / "airken"


# --- Modelo ---

PAYLOAD = b"modelo de mentira " * 10_000


@pytest.fixture
def server(monkeypatch):
    state = SimpleNamespace(body=PAYLOAD, status=200, hits=0, truncate=False)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            state.hits += 1
            self.send_response(state.status)
            self.send_header("Content-Length", str(len(state.body)))
            self.end_headers()
            self.wfile.write(state.body[: len(state.body) // 2] if state.truncate else state.body)

        def log_message(self, *args):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, args=(0.01,), daemon=True).start()
    monkeypatch.setattr(model, "MODEL_URL", f"http://127.0.0.1:{httpd.server_port}/m.task")
    monkeypatch.setattr(model, "MODEL_SHA256", hashlib.sha256(PAYLOAD).hexdigest())
    yield state
    httpd.shutdown()
    httpd.server_close()


def leftovers():
    return list((data_dir() / "models").glob("*.part"))


def test_download_once_with_progress_and_repair(server):
    seen = []
    path = model.ensure_model(seen.append)
    assert path == data_dir() / "models" / "hand_landmarker.task"
    assert path.read_bytes() == PAYLOAD
    assert seen == sorted(seen) and seen[-1] == 1.0
    model.ensure_model()
    assert server.hits == 1
    path.write_bytes(b"corrompido")
    assert model.ensure_model().read_bytes() == PAYLOAD
    assert server.hits == 2 and not leftovers()


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("body", b"adulterado", "SHA-256"),
        ("status", 404, "baixar"),
        ("truncate", True, "SHA-256|baixar"),
    ],
)
def test_bad_download_leaves_nothing(server, field, value, message):
    setattr(server, field, value)
    with pytest.raises(model.ModelError, match=message):
        model.ensure_model()
    assert not (data_dir() / "models" / "hand_landmarker.task").exists()
    assert not leftovers()


# --- Espelhamento e rastreador com MediaPipe falso ---


def landmarks(x, y, z=0.0):
    return [SimpleNamespace(x=x, y=y, z=z) for _ in range(21)]


def test_mirroring_and_real_hand_side():
    hand = tracker.to_hand("Left", 0.9, landmarks(0.2, 0.7), landmarks(0.03, -0.01, 0.02))
    assert hand.side == "left"
    assert hand.points.dtype == np.float32 and hand.points.shape == (21, 2)
    assert hand.points[0] == pytest.approx([0.8, 0.7])
    assert hand.world.shape == (21, 3)
    assert hand.world[0] == pytest.approx([-0.03, -0.01, 0.02])
    assert tracker.to_hand("Right", 1, landmarks(0, 0), landmarks(0, 0)).side == "right"


class Fake:
    def __init__(self, gpu, log, fail_at):
        self.gpu, self.log, self.fail_at = gpu, log, fail_at
        self.calls, self.closed = 0, False

    def detect_for_video(self, image, ms):
        self.calls += 1
        self.log.append(ms)
        if self.gpu and self.calls == self.fail_at:
            raise RuntimeError("GPU perdida")
        return SimpleNamespace(handedness=[], hand_landmarks=[], hand_world_landmarks=[])

    def close(self):
        self.closed = True


def fake_mediapipe(monkeypatch, *, gpu_fail_at=0, gpu_creation_fails=False):
    made, stamps = [], []

    def create(options):
        gpu = options.base_options.delegate == tracker.BaseOptions.Delegate.GPU
        if gpu and gpu_creation_fails:
            raise RuntimeError("sem GPU")
        made.append(Fake(gpu, stamps, gpu_fail_at))
        return made[-1]

    monkeypatch.setattr(tracker.mp_vision.HandLandmarker, "create_from_options", create)
    return made, stamps


def frame(t, seq=1):
    return Frame(np.zeros((90, 160, 3), np.uint8), seq, t)


@pytest.fixture
def fake_model(tmp_path):
    path = tmp_path / "m.task"
    path.write_bytes(b"x")
    return path


@pytest.mark.parametrize(
    ("kwargs", "delegate"),
    [({}, "GPU"), ({"gpu_creation_fails": True}, "CPU"), ({"gpu_fail_at": 1}, "CPU")],
)
def test_auto_delegate(monkeypatch, fake_model, kwargs, delegate):
    made, _ = fake_mediapipe(monkeypatch, **kwargs)
    subject = tracker.HandTracker(VisionConfig(), fake_model)
    assert subject.delegate == delegate
    assert all(f.closed for f in made[:-1])


def test_timestamps_strictly_increase_and_output(monkeypatch, fake_model):
    _, stamps = fake_mediapipe(monkeypatch)
    subject = tracker.HandTracker(VisionConfig(), fake_model)
    for t in (5.0, 5.0, 4.0, 5.0004, 6.0):
        out = subject.process(frame(t, seq=7))
    assert all(a < b for a, b in zip(stamps, stamps[1:], strict=False))
    assert (out.seq, out.t, out.hands) == (7, 6.0, ())
    assert out.aspect == pytest.approx(16 / 9) and out.t_done > 0
    subject.close()
    subject.close()
    with pytest.raises(tracker.TrackerError):
        subject.process(frame(7.0))


def test_gpu_failure_mid_run_rebuilds_once_on_cpu(monkeypatch, fake_model):
    made, stamps = fake_mediapipe(monkeypatch, gpu_fail_at=3)
    subject = tracker.HandTracker(VisionConfig(), fake_model)
    for n in range(5):
        subject.process(frame(1.0 + n))
    assert subject.delegate == "CPU"
    assert len(made) == 2 and made[0].closed and not made[1].closed
    assert all(a < b for a, b in zip(stamps, stamps[1:], strict=False))


def test_forced_delegates(monkeypatch, fake_model):
    made, _ = fake_mediapipe(monkeypatch, gpu_creation_fails=True)
    with pytest.raises(tracker.TrackerError, match="GPU"):
        tracker.HandTracker(VisionConfig(delegate="gpu"), fake_model)
    assert tracker.HandTracker(VisionConfig(delegate="cpu"), fake_model).delegate == "CPU"
    assert len(made) == 1
    with pytest.raises(tracker.TrackerError, match="modelo"):
        tracker.HandTracker(VisionConfig(), fake_model.with_name("nao-existe"))


# --- Estatísticas ---


def test_rolling_stats():
    now = [0.0]
    stats = RollingStats(window=1.0, clock=lambda: now[0])
    assert (stats.fps(), stats.median(), stats.p90()) == (0.0, 0.0, 0.0)
    for n in range(31):
        now[0] = n / 30
        stats.add(now[0], n)
    assert stats.fps() == pytest.approx(30)
    assert stats.median() == pytest.approx(15) and stats.p90() == pytest.approx(27)
    now[0] = 5.0
    assert stats.count() == 0 and stats.fps() == 0.0


# --- Modelo real (pulado quando não dá para obtê-lo) ---


@pytest.fixture
def real_model(home, request):
    """AIRKEN_TEST_MODEL, o modelo já baixado pelo app, ou o cache do pytest (baixa uma vez)."""
    cache = request.config.cache.mkdir("airken-model") / "hand_landmarker.task"
    candidates = [
        os.environ.get("AIRKEN_TEST_MODEL"),
        home / "models" / "hand_landmarker.task",
        cache,
    ]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return Path(candidate)
    try:
        downloaded = model.ensure_model(timeout=5)
    except model.ModelError as error:
        pytest.skip(str(error))
    shutil.copy(downloaded, cache)
    return cache


@pytest.fixture
def real_tracker(real_model):
    try:
        subject = tracker.HandTracker(VisionConfig(delegate="cpu", num_hands=2), real_model)
    except (tracker.TrackerError, OSError) as error:  # ex.: falta libGLESv2 no sistema
        pytest.skip(str(error))
    yield subject
    subject.close()


def test_real_model_on_blank_frames(real_tracker):
    for n in range(3):
        assert real_tracker.process(frame(1.0 + n / 30, n)).hands == ()


def test_real_model_handedness(real_tracker):
    """Fotos do mediapipe-assets (fora do repositório), em AIRKEN_TEST_IMAGES."""
    folder = os.environ.get("AIRKEN_TEST_IMAGES")
    if not folder:
        pytest.skip("defina AIRKEN_TEST_IMAGES")
    from airken.vision.bench import load_frames

    cases = {"right_hands.jpg": ["right", "right"], "left_hands.jpg": ["left", "left"]}
    cases |= {"victory.jpg": ["right"], "t_pointing_up.jpg": ["left"]}
    for n, (name, sides) in enumerate(cases.items()):
        (image,) = load_frames(Path(folder) / name, 1)
        # Salto grande de tempo e imagem preta no meio para o rastreio não herdar a anterior.
        real_tracker.process(frame(10.0 * n + 1))
        out = real_tracker.process(Frame(image, n, 10.0 * n + 2))
        assert [hand.side for hand in out.hands] == sides, name
