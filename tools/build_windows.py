"""Build a portable Windows release with PyInstaller.

Usage: python tools/build_windows.py [--version 0.1.1]
The resulting zip is written to dist/releases and contains DesktopPet.exe.
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.version import VERSION


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--version", default=VERSION)
    args = parser.parse_args()
    dist = ROOT / "dist"
    work = ROOT / "build"
    name = f"DesktopPet-{args.version}-windows-x64"
    release_dir = dist / "releases"
    target = release_dir / name
    if work.exists():
        shutil.rmtree(work)
    if target.exists():
        shutil.rmtree(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir",
           "--windowed", "--name", "DesktopPet", "--icon", str(ROOT / "桌宠.ico"),
           "--distpath", str(dist / "_pyinstaller"), "--workpath", str(work),
           "--specpath", str(work), "--add-data", f"{ROOT / 'static'}{';'}static",
           "--add-data", f"{ROOT / '桌宠.ico'}{';'}.", "--hidden-import", "app.main",
           str(ROOT / "tools" / "windows_entry.py")]
    subprocess.run(cmd, cwd=ROOT, check=True)
    built = dist / "_pyinstaller" / "DesktopPet"
    shutil.copytree(built, target)
    shutil.rmtree(dist / "_pyinstaller")
    archive = shutil.make_archive(str(release_dir / name), "zip", root_dir=release_dir, base_dir=name)
    print(archive)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
