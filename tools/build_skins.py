"""Build the local catalog from recolored and custom poses."""
import hashlib
import io
import json
import zipfile
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "static" / "skins"
# Stripe, midtone and sunlit fur. Keep eyes, ear pinks and cream bib intact.
SKINS = {
    "mist": ("雾蓝", ("#304767", "#637fa1", "#afd4e5")),
    "peach": ("桃酥", ("#9c405a", "#da7280", "#ffa9ac")),
    "mint": ("青团", ("#25594c", "#469882", "#a2ddba")),
    "shinchan": ("蜡笔小新", None),
}


def tint(pixel, colors):
    r, g, b, a = pixel
    if not a or r <= b or g <= b:
        return pixel
    weight = min(1, (g - b) / 48, (r - b) / 96, max(0, (r - 95) / 65))
    level = max(0, min(2, (g - 55) / 62))
    i = min(1, int(level))
    rgb = []
    for old, low, high in zip((r, g, b), colors[i], colors[i + 1]):
        new = low + (high - low) * (level - i) + max(0, g - 179)
        rgb.append(round(min(255, old + weight * (new - old))))
    return (*rgb, a)


def build():
    OUT.mkdir(exist_ok=True)
    catalog = {}
    for key, (name, palette) in SKINS.items():
        source = ROOT / "static/pet" if palette else ROOT / "tools" / key
        colors = [bytes.fromhex(color[1:]) for color in palette] if palette else None
        package = OUT / (key + ".zip")
        with zipfile.ZipFile(package, "w") as archive:
            for pose in ("idle", "question", "remind"):
                with Image.open(source / (pose + ".png")) as image:
                    if colors:
                        image.putdata([tint(pixel, colors) for pixel in image.getdata()])
                    data = io.BytesIO()
                    image.save(data, "PNG")
                    info = zipfile.ZipInfo(pose + ".png")
                    info.create_system = 0
                    archive.writestr(info, data.getvalue())
                    if pose == "idle":
                        image.thumbnail((144, 160), Image.Resampling.LANCZOS)
                        image.save(OUT / (key + ".png"))
        catalog[key] = {"name": name, "sha256": hashlib.sha256(package.read_bytes()).hexdigest()}
    (OUT / "catalog.json").write_text(json.dumps(catalog, ensure_ascii=False, indent=2), "utf8")


if __name__ == "__main__":
    build()
