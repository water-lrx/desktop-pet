import sys
from io import BytesIO
from zipfile import ZipFile

import httpx
import pytest
from PIL import Image

from app import skins
from app.desktop import DesktopServer


def test_builtin_download_and_offline_switch(client):
    server = DesktopServer().start()
    try:
        items = client.get("/api/skins").json()["items"]
        assert len(items) == 10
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
                    if key not in ("mist", "peach", "mint"):
                        image = Image.open(BytesIO(frame))
                        assert image.size == (424, 512)
                        left, top, right, bottom = image.getchannel("A").getbbox()
                        assert 0 < left < right < image.width
                        assert image.mode == "RGBA"
                        assert 8 <= top < 110
                        if key == "shinchan":
                            assert top == 8
                        assert bottom == 504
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


def test_preview_assets_and_legacy_hashes():
    legacy = {
        "mist": "935e89231d64791bf0ffb15550937be7431f2158e98a0703b514febd3db69e28",
        "peach": "21a467a192af2b94e6d6d8e2c3be17b3d9290e8f7719f02281895d8087024495",
        "mint": "ed4fe13494f754de30dde94bf13303986677006cea7feec3d1fb83ec884d0be1",
        "shinchan": "baa1b1fbb3186fbe74262552e39fc5c35ecd0f4b24429bff5d4f2e7a85439daf",
    }
    for key, digest in legacy.items():
        assert skins.CATALOG[key]["sha256"] == digest
    for key in (skins.DEFAULT, *skins.CATALOG):
        for pose in skins.POSES:
            if key == skins.DEFAULT and pose == "idle":
                continue
            name = key if pose == "idle" else f"{key}-{pose}"
            with Image.open(skins.STATIC / "skins" / f"{name}.png") as image:
                assert image.mode == "RGBA"
                assert image.height == 160 and image.width <= 144
                assert image.getpixel((0, 0))[3] == 0


@pytest.mark.skipif(sys.platform != "win32", reason="Windows layered compositor")
def test_new_native_silhouettes():
    from app.layered import _pixels

    for key in ("capybara", "opossum", "gull", "shiba", "penguin"):
        with ZipFile(skins.STATIC / f"skins/{key}.zip") as archive:
            for pose in skins.POSES:
                pixels = _pixels(archive.read(pose + ".png"), 106, 128)
                image = Image.frombytes("RGBa", (106, 128), pixels, "raw", "BGRa")
                alpha = image.getchannel("a")
                assert alpha.getpixel((53, 64)) >= 240
                assert all(alpha.getpixel((x, y)) == 0 for x in (1, 104) for y in (1, 126))
                assert all(max(r, g, b) <= a for r, g, b, a in image.getdata())
                assert alpha.point(lambda a: 255 if a >= 128 else 0).getbbox()[3] == 126
