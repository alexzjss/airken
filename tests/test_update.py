"""Versão nova: o que se aceita do GitHub, o que se baixa e como cada cópia se atualiza."""

import hashlib
import io
import re
import runpy
import sys
from pathlib import Path

import pytest

import airken
from airken import startup, update
from airken.update import DOWNLOADS, INSTALLER, Release, UpdateError, Updater, newer, read

ROOT = Path(__file__).parents[1]
DATA = b"instalador" * 1000
SHA = hashlib.sha256(DATA).hexdigest()


def answer(tag="v9.1.0", url=f"{DOWNLOADS}v9.1.0/{INSTALLER}", digest=f"sha256:{SHA}"):
    asset = {"name": INSTALLER, "browser_download_url": url, "digest": digest}
    return {"tag_name": tag, "body": "- Mais leve\n", "assets": [{"name": "x"}, asset]}


class Response(io.BytesIO):
    headers = {"Content-Length": str(len(DATA))}


def test_versions_compare_as_numbers():
    assert newer("0.10.0", "0.9.9") and newer("v1.0", "0.9.9")
    assert not newer("0.2.0", "0.2.0") and not newer("0.1.9", "0.2.0") and not newer("nova", "0")


def test_only_a_verifiable_installer_from_this_project_is_accepted():
    good = read(answer())
    assert good == Release("9.1.0", "- Mais leve", f"{DOWNLOADS}v9.1.0/{INSTALLER}", SHA)
    for bad in (answer(url="https://example.com/x.exe"), answer(digest="None")):
        found = read(bad)
        assert found.version == "9.1.0" and found.url == "" and found.sha256 == ""
    for wrong in (None, [], {}, {"tag_name": "nightly"}, {"tag_name": 3}):
        assert read(wrong) is None


def test_download_is_checked_and_leaves_nothing_when_wrong(tmp_path, monkeypatch):
    monkeypatch.setattr(update.urllib.request, "urlopen", lambda *a, **k: Response(DATA))
    done = []
    path = update.download(read(answer()), tmp_path, done.append)
    assert path.read_bytes() == DATA and done[-1] == 1.0
    path.unlink()
    with pytest.raises(UpdateError):
        update.download(Release("9.1.0", "", "u", "0" * 64), tmp_path, done.append)
    assert list(tmp_path.iterdir()) == []


def test_each_kind_of_copy_updates_its_own_way(tmp_path, monkeypatch):
    launched, done, found = [], [], []
    monkeypatch.setattr(update, "launch", lambda command, *a, **k: launched.append(command))
    monkeypatch.setattr(update, "download", lambda release, folder, progress: folder / "x.exe")
    monkeypatch.setattr(update, "fetch", lambda: read(answer()))
    updater = Updater(tmp_path, found.append, on_done=done.append)
    assert updater.check() == found[0]
    monkeypatch.setattr(update, "way", lambda: "installer")
    updater._install()
    assert launched.pop()[0] == str(tmp_path / "x.exe") and done.pop() == ""
    monkeypatch.setattr(update, "way", lambda: "source")
    monkeypatch.setattr(update, "source_folder", lambda: tmp_path)
    updater._install()
    assert launched.pop()[2:] == [str(tmp_path / "atualizar.bat"), "abrir"] and done.pop() == ""
    monkeypatch.setattr(update, "way", lambda: "page")
    updater._install()
    assert launched == [] and done == ["page"]
    monkeypatch.setattr(update, "fetch", lambda: read(answer(tag=f"v{airken.__version__}")))
    assert updater.check() is None


def test_no_internet_is_silent_and_turning_off_stops_asking(tmp_path, monkeypatch):
    asked = []

    def fetch():
        asked.append(1)
        raise OSError("sem rede")

    monkeypatch.setattr(update, "fetch", fetch)
    monkeypatch.setattr(update, "FIRST", 0.01)
    monkeypatch.setattr(update, "EVERY", 0.01)
    updater = Updater(tmp_path, asked.append)
    updater.set_enabled(True)
    thread = updater._thread
    while len(asked) < 3:
        pass
    updater.set_enabled(False)
    thread.join(2)
    assert not thread.is_alive()


def test_installed_copy_starts_by_its_own_name(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert startup.command("/x/airken.exe") == '"' + str(Path("/x/airken.exe")) + '" --tray'


def test_every_version_has_notes_and_a_complete_recipe():
    notes = runpy.run_path(str(ROOT / "tools/windows/notes.py"))["notes"]
    assert len(notes(airken.__version__)) > 50 and notes("99.0") == ""
    assert "## " not in notes(airken.__version__)
    recipe = (ROOT / "tools/windows/airken.iss").read_text("utf-8")
    name = re.search(r"OutputBaseFilename=(\S+)", recipe)[1]
    assert f"{name}.exe" == INSTALLER
