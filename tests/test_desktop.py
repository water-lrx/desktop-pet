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
