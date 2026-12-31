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
    "capybara": ("顶橘水豚", None),
    "opossum": ("背手负鼠", None),
    "gull": ("薯条海鸥", None),
    "shiba": ("打工柴", None),
    "penguin": ("品茶企鹅", None),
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


# X midpoint between the feet in each third of the original sheet. A tail,
# raised wing or snack can move the bounding box without moving the body.
FOOT_CENTERS = {
    "capybara": (347, 327, 291),
    "opossum": (281, 281, 270),
    "gull": (322, 300, 325),
    "shiba": (274, 292, 277),
    "penguin": (335, 330, 321),
}


def split_sheet(source):
    """Use one scale and one foot anchor for all poses of a character."""
    with Image.open(source) as sheet:
        if sheet.mode != "RGBA":
            raise ValueError(f"Expected transparent RGBA artwork: {source.name}")
        # Ignore near-invisible alpha noise that would intercept desktop clicks.
        sheet.putalpha(sheet.getchannel("A").point(lambda a: a if a >= 10 else 0))
        cells = []
        for i, center in enumerate(FOOT_CENTERS[source.stem]):
            left, right = (round(sheet.width * j / 3) for j in (i, i + 1))
            cell = sheet.crop((left, 0, right, sheet.height))
            bounds = cell.getbbox()
            if not bounds or bounds[0] == 0 or bounds[2] == cell.width:
                raise ValueError(f"Check frame boundaries in {source.name}, pose {i}")
            cells.append((cell.crop(bounds), center - bounds[0]))

    left = max(offset for _, offset in cells)
    right = max(image.width - offset for image, offset in cells)
    scale = min(408 / (left + right), 496 / max(image.height for image, _ in cells))
    anchor = max(8 + left * scale, min(212, 416 - right * scale))
    for image, offset in cells:
        size = round(image.width * scale), round(image.height * scale)
        figure = image.resize(size, Image.Resampling.LANCZOS)
        frame = Image.new("RGBA", (424, 512))
        frame.paste(figure, (round(anchor - offset * scale), 504 - figure.height))
        yield frame


def build():
    OUT.mkdir(exist_ok=True)
    catalog = {}
    for pose in ("question", "remind"):
        with Image.open(ROOT / "static/pet" / (pose + ".png")) as image:
            image.thumbnail((144, 160), Image.Resampling.LANCZOS)
            image.save(OUT / f"orange-{pose}.png")
    for key, (name, palette) in SKINS.items():
        source = ROOT / "static/pet" if palette else ROOT / "tools" / key
        colors = [bytes.fromhex(color[1:]) for color in palette] if palette else None
        sheet = ROOT / "tools/artwork" / (key + ".png")
        frames = split_sheet(sheet) if key in FOOT_CENTERS else None
        package = OUT / (key + ".zip")
        with zipfile.ZipFile(package, "w") as archive:
            for pose in ("idle", "question", "remind"):
                with next(frames) if frames else Image.open(source / (pose + ".png")) as image:
                    if colors:
                        image.putdata([tint(pixel, colors) for pixel in image.getdata()])
                    data = io.BytesIO()
                    image.save(data, "PNG")
                    info = zipfile.ZipInfo(pose + ".png")
                    info.create_system = 0
                    archive.writestr(info, data.getvalue())
                    image.thumbnail((144, 160), Image.Resampling.LANCZOS)
                    preview = key if pose == "idle" else f"{key}-{pose}"
                    image.save(OUT / (preview + ".png"))
        catalog[key] = {"name": name, "sha256": hashlib.sha256(package.read_bytes()).hexdigest()}
    (OUT / "catalog.json").write_text(json.dumps(catalog, ensure_ascii=False, indent=2), "utf8")


if __name__ == "__main__":
    build()
