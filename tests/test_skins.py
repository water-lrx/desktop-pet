from io import BytesIO
from zipfile import ZipFile

import httpx
from PIL import Image

from app import skins
from app.desktop import DesktopServer


def test_builtin_download_and_offline_switch(client):
    server = DesktopServer().start()
    try:
        items = client.get("/api/skins").json()["items"]
        assert [i["id"] for i in items if i["installed"]] == ["orange"]
        assert next(i for i in items if i["id"] == "shinchan")["name"] == "蜡笔小新"
        assert client.post("/api/skins/mist/use").status_code == 409
        for key in skins.CATALOG:
            result = httpx.post(server.url + "/api/skins/" + key + "/download", trust_env=False)
            assert result.json()["current"] == key
            with ZipFile(skins.package(key)) as archive:
                for pose in skins.POSES:
                    frame = client.get(f"/api/skins/{key}/{pose}.png").content
                    assert frame == archive.read(pose + ".png")
                    if key == "shinchan":
                        image = Image.open(BytesIO(frame))
                        assert image.size == (424, 512)
                        left, top, right, bottom = image.getchannel("A").getbbox()
                        assert 0 < left < right < image.width
                        assert (top, bottom) == (8, 504)
                        continue
                    original = Image.open(skins.STATIC / "pet" / (pose + ".png"))
                    assert Image.open(BytesIO(frame)).getchannel("A") == original.getchannel("A")
    finally:
        server.stop()
    assert client.post("/api/skins/orange/use").json()["current"] == "orange"
    assert client.post("/api/skins/peach/use").json()["current"] == "peach"
    assert client.get("/api/skins").json()["current"] == "peach"
    skins.package("peach").write_bytes(b"damaged")
    assert skins.current() == "orange"


def test_invalid_package_never_replaces_selection(client, monkeypatch):
    async def broken(request, key):
        return b"bad zip"

    monkeypatch.setattr(skins, "fetch_package", broken)
    assert client.post("/api/skins/unknown/download").status_code == 404
    assert client.post("/api/skins/mint/download").status_code == 502
    assert not skins.package("mint").exists()
    assert skins.current() == "orange"

    async def unreachable(request, key):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(skins, "fetch_package", unreachable)
    assert client.post("/api/skins/mint/download").status_code == 502
    assert skins.current() == "orange"
