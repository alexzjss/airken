import json

import pytest

from airken.config import Config


def test_ida_e_volta(tmp_path):
    path = tmp_path / "config.json"
    config = Config()
    config.gestures.pointer_speed = 0.1
    config.save(path)
    assert Config.load(path) == config


def test_valores_invalidos_viram_padrao(tmp_path):
    path = tmp_path / "config.json"
    path.write_text('{"capture": {"port": "x", "fps": 30, "zzz": 1}, "gestures": 3}')
    config = Config.load(path)
    assert config.capture.port == 8443
    assert config.capture.fps == 30
    path.write_text("{quebrado")
    assert Config.load(path) == Config()


def test_poses_that_were_born_empty_get_their_new_use_once(tmp_path):
    path = tmp_path / "config.json"
    path.write_text('{"stage": {"horns": "", "three": "key:enter", "pinky": ""}}', "utf-8")
    config = Config.load(path)
    assert config.stage.horns == "do:draw" and config.stage.three == "key:enter"
    config.stage.horns = ""  # quem as desliga depois disso é obedecido
    config.save(path)
    assert Config.load(path).stage.horns == ""


def test_two_hands_turn_on_once_for_those_who_had_the_old_default(tmp_path):
    path = tmp_path / "config.json"

    def load(**raw):
        path.write_text(json.dumps(raw), encoding="utf-8")
        return Config.load(path)

    off = {"two_hands": False}
    assert load(big=dict(off), stage={"support": True}).big.two_hands
    assert not load(big=dict(off), stage={"support": False}).big.two_hands
    config = load(big=dict(off), stage={"support": True}, setup={"done": True})
    assert config.big.two_hands and config.setup.done
    config.big.two_hands = False  # desligado depois, de propósito
    config.save(path)
    assert not Config.load(path).big.two_hands


def test_o_foco_que_salta_sai_uma_vez_e_pode_voltar(tmp_path):
    path = tmp_path / "config.json"
    path.write_text('{"setup": {"pair": true}, "gestures": {"move": "focus"}}')
    config = Config.load(path)
    assert config.gestures.move == "hand"
    config.gestures.move = "focus"
    config.save(path)
    assert Config.load(path).gestures.move == "focus"
    path.write_text('{"gestures": {"move": "push"}}')
    assert Config.load(path).gestures.move == "push"


@pytest.mark.parametrize("old", [{"gestures": {"move": "eyes"}}, {"comfort": {"head": "blink"}}])
def test_the_eyes_and_the_head_became_the_face(tmp_path, old):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"gestures": {}, **old}), encoding="utf-8")
    assert Config.load(path).gestures.move == "face"
