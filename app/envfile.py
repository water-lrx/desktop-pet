"""最小 .env 读取：启动时把根目录 .env 里还没出现在环境里的键补上。

已存在的环境变量不覆盖，.env 不存在时什么都不做。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Dict, Optional

BASE_DIR = (Path(sys.executable).parent.parent / "_internal" if getattr(sys, "frozen", False)
            else Path(__file__).resolve().parent.parent)


loaded_names = set()


def load(path: Optional[Path] = None) -> Dict[str, str]:
    """返回这次真正写进环境变量的键值。"""
    target = Path(path) if path else BASE_DIR / ".env"
    loaded: Dict[str, str] = {}
    if not target.is_file():
        return loaded
    for line in target.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value
            loaded[key] = value
            loaded_names.add(key)
    return loaded
