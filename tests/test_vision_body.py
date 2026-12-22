import math
import os
import shutil
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from airken.config import VisionConfig
from airken.types import Frame
from airken.vision import body, model, tracker


def real_home() -> Path:
    """Onde estaria um modelo já baixado pelo app, sem criar pasta nenhuma."""
    if override := os.environ.get("AIRKEN_HOME"):
        return Path(override)
    if local := os.environ.get("LOCALAPPDATA"):
        return Path(local) / "airken"
    return Path.home() / ".local" / "share" / "airken"


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    original = real_home()
    monkeypatch.setenv("AIRKEN_HOME", str(tmp_path / "home"))
    return original


def frame(t=1.0, width=160, height=90, image=None):
    if image is None:
        image = np.zeros((height, width, 3), np.uint8)
    return Frame(image, 0, t)


def wait(condition, timeout=5.0):
    limit = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < limit, "tempo esgotado"
        time.sleep(0.005)


def rotation(yaw=0.0, pitch=0.0, roll=0.0):
    """Matriz no referencial do MediaPipe para ângulos nos sinais de Face."""
    y, p, r = math.radians(-yaw), math.radians(-pitch), math.radians(roll)
    ry = [[math.cos(y), 0, math.sin(y)], [0, 1, 0], [-math.sin(y), 0, math.cos(y)]]
    rx = [[1, 0, 0], [0, math.cos(p), -math.sin(p)], [0, math.sin(p), math.cos(p)]]
    rz = [[math.cos(r), -math.sin(r), 0], [math.sin(r), math.cos(r), 0], [0, 0, 1]]
    matrix = np.eye(4)
    matrix[:3, :3] = np.array(ry) @ rx @ rz * 7.0  # a matriz real traz escala
    return matrix


@pytest.mark.parametrize("angles", [(25, 0, 0), (0, 15, 0), (0, 0, 20), (-25, -15, -20)])
def test_head_angles(angles):
    assert body.head_angles(rotation(*angles)) == pytest.approx(angles, abs=6)
    single = [a if i == angles.index(max(angles, key=abs)) else 0 for i, a in enumerate(angles)]
    assert body.head_angles(rotation(*single)) == pytest.approx(single, abs=1e-6)


def point(x, y, visibility=1.0):
    return SimpleNamespace(x=x, y=y, z=0.0, visibility=visibility)


def test_mirroring_and_crop_mapping():
    face = body.to_face([point(0, 0), point(0.5, 1)], rotation(), (100, 50, 200, 200), 1000, 500)
    assert (face.x, face.y, face.size) == pytest.approx((1 - 150 / 1000, 150 / 500, 0.4))
    pose = body.to_pose([point(0.1 * (i == 11), 0.5, 0.9) for i in range(33)])
    assert pose.shape == (33, 3) and pose.dtype == np.float32
    assert pose[11] == pytest.approx([0.9, 0.5, 0.9])


def test_face_box_keeps_crop_while_it_serves():
    full = (0, 0, 1280, 720)
    assert body.face_box(None, full, 1280, 720) == full
    assert body.face_box((640, 360, 400), full, 1280, 720) == full  # perto: quadro inteiro
    box = body.face_box((100, 100, 80), full, 1280, 720)
    assert box[2] == box[3] == 256 and box[0] >= 0 and box[1] >= 0
    far = body.face_box((640, 360, 80), full, 1280, 720)
    assert body.face_box((660, 370, 82), far, 1280, 720) == far
    assert body.face_box((900, 360, 80), far, 1280, 720) != far


class Fake:
    def __init__(self, name, fail=False):
        self.name, self.fail, self.calls, self.closed, self.stamps = name, fail, 0, False, []
        self.shapes = []

    def detect_for_video(self, image, ms):
        self.calls += 1
        self.stamps.append(ms)
        self.shapes.append((image.height, image.width))
        if self.fail:
            raise RuntimeError("quebrou")
        if self.name == "face":
            return SimpleNamespace(face_landmarks=[], facial_transformation_matrixes=[])
        return SimpleNamespace(pose_landmarks=[[point(0.5, 0.5)] * 33])

    def close(self):
        self.closed = True


@pytest.fixture
def fakes(monkeypatch, tmp_path):
    made = []
    path = tmp_path / "m.task"
    path.write_bytes(b"x")
    monkeypatch.setattr(model, "ensure_face_model", lambda progress: path)
    monkeypatch.setattr(model, "ensure_pose_model", lambda progress: path)
    state = SimpleNamespace(made=made, broken=set())

    def creator(name):
        def create(options):
            made.append(Fake(name, name in state.broken))
            return made[-1]

        return create

    for name, cls in (("face", "FaceLandmarker"), ("pose", "PoseLandmarker")):
        monkeypatch.setattr(getattr(body.mp_vision, cls), "create_from_options", creator(name))
    return state


@pytest.fixture
def subject():
    tracker_ = body.BodyTracker(rate_hz=100)
    yield tracker_
    tracker_.close()


def feed(subject, t, **kwargs):
    subject.submit(frame(t, **kwargs))
    wait(lambda: subject.latest() is not None and subject.latest().t == t)
    return subject.latest()


def test_latest_downscale_and_rotation(fakes, subject):
    assert subject.latest() is None
    subject.start()
    out = feed(subject, 1.0, width=1280, height=720)
    assert out.aspect == pytest.approx(16 / 9) and out.pose.shape == (33, 3) and out.face is None
    out = feed(subject, 2.0, width=720, height=1280)
    assert out.aspect == pytest.approx(9 / 16)
    pose = next(f for f in fakes.made if f.name == "pose")
    assert pose.shapes == [(270, 480), (480, 270)]
    assert all(a < b for a, b in zip(pose.stamps, pose.stamps[1:], strict=False))


def test_rate_drops_frames_and_submit_does_not_block(fakes):
    subject = body.BodyTracker(face=False, rate_hz=5)
    subject.start()
    try:
        start = time.perf_counter()
        for n in range(50):
            subject.submit(frame(1.0 + n))
        assert time.perf_counter() - start < 0.1
        wait(lambda: subject.latest() is not None and subject.latest().t == 50.0)
        assert fakes.made[0].calls <= 2
    finally:
        subject.close()
    assert fakes.made[0].closed


def test_set_enabled_is_lazy_and_reuses(fakes, subject):
    subject.set_enabled(False, False)
    subject.start()
    subject.submit(frame())
    time.sleep(0.05)
    assert not fakes.made and subject.latest() is None
    subject.set_enabled(False, True)
    feed(subject, 2.0)
    assert [f.name for f in fakes.made] == ["pose"]
    subject.set_enabled(False, False)
    assert subject.latest() is None
    subject.set_enabled(False, True)
    feed(subject, 3.0)
    assert len(fakes.made) == 1


def test_one_model_failing_keeps_the_other(fakes, subject):
    fakes.broken.add("face")
    subject.start()
    for n in range(4):
        out = feed(subject, 1.0 + n)
    assert "rosto" in subject.error and out.pose is not None
    assert fakes.made[0].closed and fakes.made[0].calls == 3


def test_presence_looks_for_the_body_before_saying_nobody_is_there(fakes, subject):
    subject.set_enabled(True, False)
    subject.presence = True
    subject.start()
    bright = np.full((90, 160, 3), 90, np.uint8)
    feed(subject, 10.0, image=bright)
    assert subject.person == (10.0, True)  # cabeça baixa: os ombros bastam
    pose = next(f for f in fakes.made if f.name == "pose")
    feed(subject, 10.3, image=bright)
    assert pose.calls == 1  # uma procura por segundo
    pose.detect_for_video = lambda image, ms: SimpleNamespace(pose_landmarks=[])
    feed(subject, 11.1, image=bright)
    assert subject.person == (11.1, False)
    feed(subject, 11.2, image=np.zeros((90, 160, 3), np.uint8))
    assert subject.person is None  # no escuro não dá para saber


def test_download_failure_only_sets_error(monkeypatch, subject):
    def fail(progress):
        raise model.ModelError("sem internet")

    monkeypatch.setattr(model, "ensure_face_model", fail)
    monkeypatch.setattr(model, "ensure_pose_model", fail)
    subject.start()
    subject.submit(frame())
    wait(lambda: subject.error)
    assert subject.error == "sem internet" and subject.latest() is None


# --- Mãos: número de mãos ao vivo ---


class Hands:
    def __init__(self, n, state):
        self.n, self.state, self.calls, self.closed = n, state, 0, False

    def detect_for_video(self, image, ms):
        self.calls += 1
        count = min(self.n, self.state.visible)
        points = [point(0.5, 0.5)] * 21
        label = [SimpleNamespace(category_name="Left", score=1.0)]
        return SimpleNamespace(
            handedness=[label] * count,
            hand_landmarks=[points] * count,
            hand_world_landmarks=[points] * count,
        )

    def close(self):
        self.closed = True


def test_num_hands_live_and_cheap_with_one_hand(monkeypatch, tmp_path):
    state = SimpleNamespace(made=[], visible=1)

    def create(options):
        state.made.append(Hands(options.num_hands, state))
        return state.made[-1]

    monkeypatch.setattr(tracker.mp_vision.HandLandmarker, "create_from_options", create)
    path = tmp_path / "h.task"
    path.write_bytes(b"x")
    subject = tracker.HandTracker(VisionConfig(delegate="cpu"), path)
    subject.set_num_hands(2)
    assert len(state.made) == 1  # nada é criado fora da thread de process
    for n in range(20):
        subject.process(frame(1.0 + n))
    first, duo, single = state.made
    assert first.closed and (duo.n, single.n) == (2, 1)
    assert single.calls > 3 * (duo.calls - 1)  # duo.calls inclui o aquecimento
    state.visible = 2
    hands = [len(subject.process(frame(100.0 + n)).hands) for n in range(20)]
    assert hands[tracker._PROBE_EVERY :] == [2] * (20 - tracker._PROBE_EVERY)
    subject.set_num_hands(1)
    subject.process(frame(200.0))
    assert duo.closed and single.closed and len(state.made) == 4
    subject.close()


# --- Modelos reais (pulados quando não dá para obtê-los) ---


def real(ensure, name, home, request):
    cache = request.config.cache.mkdir("airken-model") / name
    for candidate in (home / "models" / name, cache):
        if candidate.is_file():
            target = Path(os.environ["AIRKEN_HOME"]) / "models"
            target.mkdir(parents=True, exist_ok=True)
            shutil.copy(candidate, target / name)
            break
    try:
        path = ensure(timeout=5)
    except model.ModelError as error:
        pytest.skip(str(error))
    if not cache.is_file():
        shutil.copy(path, cache)
    return path


@pytest.fixture
def real_body(home, request):
    real(model.ensure_face_model, model.FACE_NAME, home, request)
    real(model.ensure_pose_model, model.POSE_NAME, home, request)
    subject = body.BodyTracker(rate_hz=50)
    subject.start()
    yield subject
    subject.close()


def photo(name):
    folder = os.environ.get("AIRKEN_TEST_IMAGES")
    if not folder or not (Path(folder) / name).is_file():
        pytest.skip(f"defina AIRKEN_TEST_IMAGES com {name} (mediapipe-assets)")
    from airken.vision.bench import load_frames

    (image,) = load_frames(Path(folder) / name, 1)
    return image


def test_real_models_survive_rotation_mid_stream(real_body):
    for n, size in enumerate([(720, 1280), (1280, 720), (720, 1280)]):
        out = feed(real_body, 1.0 + n, width=size[0], height=size[1])
        assert out.face is None and out.pose is None
        assert out.aspect == pytest.approx(size[0] / size[1])
    assert real_body.error == ""


def place(image, width, height, scale_to):
    import cv2

    scale = scale_to / max(image.shape[:2])
    small = cv2.resize(image, None, fx=scale, fy=scale)
    h, w = min(small.shape[0], height), min(small.shape[1], width)
    canvas = np.full((height, width, 3), 90, np.uint8)
    canvas[(height - h) // 2 :][:h, (width - w) // 2 :][:, :w] = small[:h, :w]
    return canvas


def settle(subject, image, start, key):
    """Quadros até achar; o rastreio pode precisar de um ou dois após uma troca."""
    for n in range(4):
        out = feed(subject, start + n / 10, image=image)
        if getattr(out, key) is not None:
            return out
    raise AssertionError(f"{key} não encontrado")


def test_real_face_and_pose_signs_and_rotation(real_body):
    portrait = photo("business-person.png")  # nariz para a direita da imagem: virou à esquerda
    for n, size in enumerate([(720, 1280), (1280, 720), (720, 1280)]):
        image = place(portrait, *size, scale_to=min(size))
        out = settle(real_body, image, 10.0 * n + 1, "face")
        assert out.face.yaw < -2 and out.face.roll == pytest.approx(3.6, abs=4)
        out = settle(real_body, image, 10.0 * n + 2, "pose")
        assert out.pose[11, 0] < out.pose[12, 0]  # ombro esquerdo dele à esquerda no espelho
    mirrored = place(portrait[:, ::-1], 720, 1280, scale_to=720)
    assert settle(real_body, mirrored, 50.0, "face").face.yaw > 2


def test_real_hands_survive_rotation_mid_stream(home, request):
    path = real(model.ensure_model, model.MODEL_NAME, home, request)
    try:
        subject = tracker.HandTracker(VisionConfig(delegate="cpu"), path)
    except (tracker.TrackerError, OSError) as error:
        pytest.skip(str(error))
    picture = photo("victory.jpg")
    for n, size in enumerate([(720, 1280), (1280, 720), (720, 1280), (1280, 720)]):
        image = place(picture, *size, scale_to=600)
        found = []
        for k in range(4):
            out = subject.process(frame(10.0 * n + 1 + k / 30, image=image))
            assert out.aspect == pytest.approx(size[0] / size[1])
            found.append(len(out.hands))
        assert found[1:] == [1, 1, 1], (size, found)
    subject.close()
