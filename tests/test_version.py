from app import version

def test_default_repository(monkeypatch):
    import io
    def fetch(request, timeout):
        assert request.full_url == "https://api.github.com/repos/water-lrx/desktop-pet/releases/latest"
        return io.BytesIO(b'{"tag_name":"v0.1.1"}')
    monkeypatch.setattr(version.urllib.request, "urlopen", fetch)
    monkeypatch.delenv("UPDATE_GITHUB_REPO", raising=False)
    result = version.check_update()
    assert result["status"] == "latest"
    assert result["url"] == "https://github.com/water-lrx/desktop-pet/releases/latest"
    monkeypatch.setenv("UPDATE_GITHUB_REPO", "")
    assert version.check_update()["status"] == "unconfigured"

def test_update_latest_and_available(monkeypatch):
    class Response:
        def __init__(self, data): self.data = data
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def read(self): return self.data
    monkeypatch.setenv("UPDATE_GITHUB_REPO", "owner/repo")
    monkeypatch.setattr(version.urllib.request, "urlopen", lambda request, timeout: Response(b'{"tag_name":"v0.1.0","body":"same","html_url":"https://github.com/o/r/releases/tag/v0.1.0","assets":[{"name":"DesktopPet.zip","browser_download_url":"https://example.test/DesktopPet.zip","size":12,"content_type":"application/zip"}]}'))
    latest = version.check_update()
    assert latest["status"] == "latest"
    assert latest["assets"][0]["url"] == "https://example.test/DesktopPet.zip"
    monkeypatch.setattr(version.urllib.request, "urlopen", lambda request, timeout: Response(b'{"tag_name":"v0.2.0","body":"new","html_url":"https://github.com/o/r/releases/tag/v0.2.0"}'))
    result = version.check_update()
    assert result["status"] == "available"
    assert result["url"] == "https://github.com/o/r/releases/tag/v0.2.0"

def test_update_failure(monkeypatch):
    import urllib.error
    monkeypatch.setenv("UPDATE_GITHUB_REPO", "owner/repo")
    monkeypatch.setattr(version.urllib.request, "urlopen", lambda request, timeout: (_ for _ in ()).throw(urllib.error.URLError("offline")))
    assert version.check_update()["status"] == "error"
