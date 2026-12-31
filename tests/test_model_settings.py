import os
from unittest.mock import Mock

import pytest

from app import engine, envfile, llm, model_settings as settings
from app.desktop import DesktopApi


@pytest.fixture
def desktop(client, tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(settings, "desktop_token", "test-session")
    return client


def test_local_only(desktop):
    window = Mock()
    api = DesktopApi(window)
    api._data_url = "http://127.0.0.1:45678/index.html?desktop=1"
    window.get_current_url.return_value = "https://example.org/"
    assert api.model_control("session", {}) is None
    window.get_current_url.return_value = api._data_url
    window.evaluate_js.return_value = False
    assert api.model_control("test", {}) is None
    assert api.model_control("discover", {}) is None
    session = {"x-pet-session": "test-session"}
    for headers in [{}, {**session, "origin": "https://example.org"},
                    {**session, "host": "example.org"}, {**session, "sec-fetch-site": "cross-site"}]:
        assert desktop.post("/api/entries", json={"text": "x"}, headers=headers).status_code == 403
        assert desktop.patch("/api/entries/1", json={"answer": "x"}, headers=headers).status_code == 403
    assert desktop.post("/api/entries", json={"text": "x"}, headers=session).json()["engine"] == "rules"


def test_legacy(desktop, tmp_path, monkeypatch):
    monkeypatch.setattr(envfile, "loaded_names", set())
    monkeypatch.setenv("PET_LLM_MODEL", "test-model")
    p = tmp_path / ".env"
    p.write_text("PET_LLM_MODEL=ignored\nPET_LLM_BASE_URL=https://example.org/v1\nPET_LLM_API_KEY=test-secret")
    for name in (settings.NAMES[0], settings.NAMES[2]):
        monkeypatch.setenv(name, "")
        monkeypatch.delenv(name)
    envfile.load(p)
    state = settings.control("status", {})
    assert state["readonly"] and state["model"] == "test-model"
    assert ".env" in state["source"] and "环境变量" in state["source"]
    assert "test-secret" not in str(state) + desktop.get("/api/health").text
    assert "error" in settings.control("save", {})
    assert not settings.path().exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows DPAPI")
def test_dpapi(desktop, monkeypatch):
    draft = dict(base="https://example.org", model="test", key="fake-private-token")
    assert "message" in settings.control("save", draft)
    assert draft["key"].encode() not in settings.path().read_bytes()
    assert "key" not in settings.control("status", {})
    monkeypatch.setattr(llm, "complete", Mock(side_effect=AssertionError))
    for action in ("discover", "test", "save"):
        for key in ("", draft["key"]):
            assert "重新输入" in settings.control(action, {**draft, "base": "https://other.org", "key": key})["error"]
    llm.complete.assert_not_called()
    settings.path().write_bytes(b"corrupt")
    assert engine.engine_mode() == "rules"
    assert "error" in settings.control("save", draft)
    assert "message" in settings.control("clear", {})
    assert not settings.path().exists()


@pytest.mark.parametrize("base", ["http://example.org", "https://example.org?key=1",
                                  "https://a@b", "https://example.org/chat/completions",
                                  "http://localhost.example.org", "https://a:999999"])
def test_invalid_endpoint(base):
    with pytest.raises(settings.Invalid):
        settings.validate(base, "model", "fake-private-token")


def test_redirect_and_echo(desktop, monkeypatch):
    for name, val in zip(settings.NAMES, ("https://example.org", "model", "fake-private-token")):
        monkeypatch.setenv(name, val)
    conn = Mock()
    monkeypatch.setattr(llm.http.client, "HTTPSConnection", Mock(return_value=conn))
    reply = conn.getresponse.return_value
    reply.status = 302
    assert "302" in llm.classify("example")[1]
    assert conn.request.call_count == 1
    reply.status = 200
    reply.read.return_value = b'{"choices":[{"message":{"content":"fake-private-token"}}]}'
    result = engine.classify("example")
    assert result["engine"] == "rules" and "fake-private-token" not in str(result)


@pytest.mark.parametrize("host,prefix", [
    ("api.openai.com", "/v1"), ("api.deepseek.com", ""),
    ("api.deepseek.com/v1/", "/v1"), ("example.org/gateway/v1", "/gateway/v1"),
])
def test_discover(desktop, monkeypatch, host, prefix):
    conn = Mock()
    monkeypatch.setattr(llm.http.client, "HTTPSConnection", Mock(return_value=conn))
    reply = conn.getresponse.return_value
    reply.status = 200
    reply.read.side_effect = [
        b'{"data":[{"id":"tts-1"},{"id":"deepseek-flash"},{"id":"echo-private-test"}]}',
        b'{"choices":[{"message":{"content":"OK"}}]}']
    result = settings.control("discover", dict(base="https://" + host, key="private-test"))
    assert result["models"] == ["deepseek-flash"]
    assert [c.args for c in conn.request.call_args_list] == [
        ("GET", prefix + "/models"), ("POST", prefix + "/chat/completions")]
    assert not settings.path().exists()


@pytest.mark.parametrize("status,data,hint", [
    (200, b'{"data":[]}', "没有可用"), (200, b'{"data":[{"id":"text-embedding-3"}]}', "没有可用"),
    (200, b'{}', "格式错误"), (401, b'', "密钥无效"), (404, b'', "不支持"),
    (302, b'', "302"), (429, b'', "额度不足"), (200, TimeoutError(), "超时")
])
def test_list_failure(desktop, monkeypatch, status, data, hint):
    conn = Mock()
    monkeypatch.setattr(llm.http.client, "HTTPSConnection", Mock(return_value=conn))
    reply = conn.getresponse.return_value
    reply.status = status
    reply.read.side_effect = [data]
    result = settings.control("discover", dict(base="https://example.org/v1", key="private-test"))
    assert hint in result["error"]
    assert conn.request.call_count == 1


def test_keep_existing_and_fail_chat(desktop, monkeypatch):
    cfg = settings.Config("https://example.org", "custom", "private-test")
    monkeypatch.setattr(settings, "resolve", lambda: (cfg, "Windows", False))
    rows = [{"id": "deepseek-flash"}, {"id": "custom"}]
    mock = Mock(side_effect=[(rows, None), (None, "余额不足")])
    monkeypatch.setattr(llm, "complete", mock)
    result = settings.control("discover", dict(base=cfg.base, key=""))
    assert result["selected"] == "custom"
    assert "对话测试失败" in result["error"] and "余额不足" in result["error"]
    assert mock.call_count == 2 and mock.call_args.args == (cfg, settings.PROBE)


def test_missing_selection_never_probes_another_model(desktop, monkeypatch):
    mock = Mock(return_value=([{"id": "deepseek-flash"}], None))
    monkeypatch.setattr(llm, "complete", mock)
    result = settings.control("discover", dict(base=settings.DEFAULT_BASE, model="custom", key="private-test"))
    assert result["selected"] == "custom" and "未发起对话" in result["error"]
    assert result["models"] == ["deepseek-flash"]
    mock.assert_called_once_with(settings.Config(settings.DEFAULT_BASE, "", "private-test"))


def test_no_implicit_prefix_change(desktop, monkeypatch):
    mock = Mock(return_value=(None, llm.UNSUPPORTED))
    monkeypatch.setattr(llm, "complete", mock)
    result = settings.control("discover", dict(base="https://example.org", key="private-test"))
    assert "不支持" in result["error"]
    mock.assert_called_once_with(settings.Config("https://example.org", "", "private-test"))
