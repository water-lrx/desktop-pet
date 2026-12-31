from unittest.mock import Mock

import httpx
import pytest

from app import updater
from app.desktop import DesktopApi


def test_install_requires_exact_local_url_and_trusted_click():
    window = Mock()
    api = DesktopApi(window)
    assert not api.install_release()
    api._updates = Mock(url="http://127.0.0.1:43111/index.html?desktop=1")
    window.get_current_url.return_value = "https://example.org/"
    assert not api.install_release()
    window.get_current_url.return_value = api._updates.url
    window.evaluate_js.return_value = False
    assert not api.install_release()
    api._updates.begin.assert_not_called()


@pytest.mark.parametrize("location", ["http://release-assets.githubusercontent.com/evil",
                                      "https://github.com.example.org/x", "file:///etc",
                                      "https://release-assets.githubusercontent.com@evil.test/"])
def test_download_rejects_redirect_before_following(location, tmp_path, monkeypatch):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(302, headers={"location": location})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(httpx, "Client", lambda **kwargs: client)
    with pytest.raises(ValueError, match="来源"):
        updater.download({"url": "https://github.com/example"}, tmp_path/"package", Mock())
    assert len(requests) == 1
    assert not (tmp_path/"package").exists()


def test_no_http_install(client):
    assert client.post("/api/update").status_code in (404, 405)
    assert client.post("/api/update/install").status_code in (404, 405)


def test_later_and_manual_recheck(tmp_path, monkeypatch):
    updates = updater.Updates("http://127.0.0.1")
    updates.state = tmp_path
    monkeypatch.setattr(updater.version, "check_update", lambda: {"tag": "v0.2.0"})
    monkeypatch.setattr(updater, "candidate", lambda _: {"size": 12})
    assert updates.check(True)["bytes"] == 12
    assert updates.check(True)["status"] == "seen"
    assert updates.check(False)["bytes"] == 12
    assert not (tmp_path/"package.zip").exists()
    updates.lock.acquire()
    assert not updates.begin(Mock())
    assert updates.check(False)["status"] == "busy"
