from app.desktop import DesktopServer, build_parser, find_free_port


def test_desktop_parser_and_ephemeral_port():
    args = build_parser().parse_args(["--desktop", "--port", "43123"])
    assert args.desktop is True
    assert args.port == 43123
    port = find_free_port()
    assert 1024 < port < 65536


def test_desktop_server_lifecycle_without_entries():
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
