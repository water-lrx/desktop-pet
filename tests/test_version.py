import hashlib
import zipfile

import httpx
import pytest

from app import version, updater
from tools import launcher


def release():
    name = "DesktopPet-0.2.0-windows-x64.zip"
    return {"tag_name": "v0.2.0", "assets": [{
        "name": name, "size": 3, "digest": "sha256:" + hashlib.sha256(b"zip").hexdigest(),
        "browser_download_url": f"https://github.com/{updater.OFFICIAL}/releases/download/v0.2.0/{name}"
    }]}


def test_repository(monkeypatch):
    monkeypatch.delenv("UPDATE_GITHUB_REPO", raising=False)
    def fetch(url):
        assert url == "https://api.github.com/repos/water-lrx/desktop-pet/releases/latest"
        return release()
    monkeypatch.setattr(version, "metadata", fetch)
    assert updater.candidate(version.check_update())
    monkeypatch.setenv("UPDATE_GITHUB_REPO", "")
    assert version.check_update()["status"] == "unconfigured"
    monkeypatch.setenv("UPDATE_GITHUB_REPO", "owner/repo")
    monkeypatch.setattr(version, "metadata", lambda _: release())
    info = version.check_update()
    assert info["status"] == "available" and not updater.candidate(info)
    monkeypatch.setattr(version, "metadata", lambda _: (_ for _ in ()).throw(httpx.ConnectError("offline")))
    assert version.check_update()["status"] == "error"


@pytest.mark.parametrize("change", [{"tag_name": "v0.1.1"}, {"tag_name": "v0.3.0-beta"},
                                    {"draft": True}, {"prerelease": True}])
def test_reject_versions(change, monkeypatch):
    monkeypatch.setattr(version, "metadata", lambda _: {**release(), **change})
    assert version.check_update()["status"] != "available"


@pytest.mark.parametrize("change", [{"digest": None}, {"name": "arm.zip"}, {"size": -2},
                                    {"browser_download_url": "https://evil.example/zip"}])
def test_reject_asset(change, monkeypatch):
    data = release()
    data["assets"][0].update(change)
    monkeypatch.setattr(version, "metadata", lambda _: data)
    assert not updater.candidate(version.check_update())


@pytest.mark.parametrize("name", ["../bad", "C:/file", "x:ads", "aux", "a\\b", ".. /bad"])
def test_bad_path(tmp_path, name):
    with zipfile.ZipFile(tmp_path / "a.zip", "w") as z:
        item = zipfile.ZipInfo("test")
        item.filename = "DesktopPet-0.2.0-windows-x64/runtime/" + name
        z.writestr(item, "bad")
    with pytest.raises(ValueError):
        updater.unpack(tmp_path / "a.zip", tmp_path / "stage", "0.2.0")


@pytest.mark.parametrize("step", range(6))
def test_interrupted_swap(tmp_path, monkeypatch, step):
    state = tmp_path / ".pet-update"
    monkeypatch.setattr(launcher, "ROOT", tmp_path)
    monkeypatch.setattr(launcher, "STATE", state)
    for path, value in [(tmp_path/"runtime", "old"), (tmp_path/"_internal", "original"),
                        (state/"snapshot", "copy"), (state/"stage/runtime", "new")]:
        path.mkdir(parents=True)
        (path/"value").write_text(value)
    for src, dest in [(tmp_path/"runtime", state/"runtime"), (tmp_path/"_internal", state/"_internal"),
                      (state/"snapshot", tmp_path/"_internal"), (state/"stage/runtime", tmp_path/"runtime")][:step]:
        src.rename(dest)
    if step == 5:
        (state/"committed").touch()
    launcher.recover()
    launcher.recover()
    assert (tmp_path/"runtime/value").read_text() == ("new" if step == 5 else "old")
    assert (tmp_path/"_internal/value").read_text() == ("copy" if step == 5 else "original")
