from app.desktop import DesktopServer, build_parser, find_free_port


def test_desktop_parser_and_ephemeral_port():
    args = build_parser().parse_args(["--desktop", "--port", "43123"])
    assert args.desktop is True
    assert args.port == 43123
    port = find_free_port()
    assert 1024 < port < 65536


def test_desktop_server_lifecycle_without_entries(tmp_path, monkeypatch):
    monkeypatch.setenv("PET_DB_PATH", str(tmp_path / "test.db"))
    server = DesktopServer(port=0).start()
    try:
        assert server.port != 8000
        assert server.thread is not None and server.thread.is_alive()
    finally:
        server.stop()
    assert not server.thread.is_alive()


def test_bridge_keeps_native_window_out_of_public_api():
    from unittest.mock import Mock, call
    from app.desktop import DesktopApi

    window = Mock(x=23, y=41)
    api = DesktopApi(window)
    # pywebview walks public objects recursively when building the JS bridge.
    assert all(getattr(api, name) is not window for name in dir(api) if not name.startswith("_"))
    api.resize(1120, 840)
    api.resize(300, 360)
    api.exit()
    assert window.method_calls == [
        call.resize(1120, 840), call.move(23, 41),
        call.resize(300, 360), call.move(23, 41),
        call.destroy(),
    ]

def test_second_launch_signals_first_and_exit_releases_lock(monkeypatch):
    import os
    import threading
    import uuid
    import pytest
    from app.desktop import DesktopInstanceLock

    if os.name != "nt":
        pytest.skip("Windows desktop event")
    monkeypatch.setenv("PET_DESKTOP_INSTANCE", "pet-test-" + uuid.uuid4().hex)
    first = DesktopInstanceLock()
    assert first.acquire()
    try:
        assert not DesktopInstanceLock().acquire()
        restored = threading.Event()
        listener = threading.Thread(target=first.listen, args=(restored.set, restored), daemon=True)
        listener.start()
        listener.join(2)
        assert restored.is_set()
    finally:
        first.release()
    assert first.acquire()
    first.release()


def test_layered_pixels_preserve_antialiasing_without_color_outside_alpha():
    import os
    import pytest
    if os.name != "nt":
        pytest.skip("Windows layered window")
    from app.desktop import PET_DIR
    from app.layered import _pixels

    for pose in ("idle", "question", "remind"):
        for width, height in ((106, 128), (159, 192)):
            pixels = _pixels(PET_DIR / (pose + ".png"), width, height)
            assert len(pixels) == width * height * 4
            assert pixels[:4] == bytes(4)
            assert len(set(pixels[3::4])) > 100
            assert all(max(pixels[i:i + 3]) <= pixels[i + 3] for i in range(0, len(pixels), 4))
