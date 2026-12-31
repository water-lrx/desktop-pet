"""Desktop-only user credentials. Never serialize a Config to the UI."""
import ctypes
import json
import os
import re
import tempfile
import threading
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from app import envfile

NAMES = ("PET_LLM_BASE_URL", "PET_LLM_MODEL", "PET_LLM_API_KEY")
DEFAULT_BASE = "https://api.deepseek.com"
DEFAULT_MODEL = "deepseek-flash"
desktop_token = None
lock = threading.RLock()


@dataclass(frozen=True)
class Config:
    base: str
    model: str
    key: str = field(repr=False)


class Invalid(Exception):
    pass


class Blob(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.c_void_p)]


def crypt(data, protect):
    buf = ctypes.create_string_buffer(data)
    src = Blob(len(data), ctypes.addressof(buf))
    dest = Blob()
    api = ctypes.windll.crypt32
    call = api.CryptProtectData if protect else api.CryptUnprotectData
    # CRYPTPROTECT_UI_FORBIDDEN, current Windows user only.
    if not call(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(dest)):
        raise OSError("DPAPI")
    try:
        return ctypes.string_at(dest.data, dest.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(dest.data))


def path():
    return Path(os.environ["LOCALAPPDATA"]) / "DesktopPet" / "model.dpapi"


def store(cfg):
    target = path()
    target.parent.mkdir(parents=True, exist_ok=True)
    encrypted = crypt(json.dumps([cfg.base, cfg.model, cfg.key]).encode(), True)
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(encrypted)
            f.close()
            os.replace(tmp, target)
        finally:
            tmp.unlink(missing_ok=True)


def validate(base, model, key):
    base, model, key = base.strip().rstrip("/"), model.strip(), key.strip()
    try:
        url = urlsplit(base)
        local = url.hostname in ("localhost", "127.0.0.1", "::1")
        if (not re.fullmatch(r"https?://[A-Za-z0-9.:\[\]_-]+(?:/[\w./~-]*)?", base, re.ASCII)
                or not url.hostname or url.port == 0 or len(base) > 512
                or (url.scheme != "https" and not local)
                or base.endswith("/chat/completions")):
            raise ValueError
    except ValueError:
        raise Invalid("请填写 HTTPS 服务根地址，不含账号、参数或 /chat/completions。仅本机可用 HTTP。")
    if not re.fullmatch(r"[A-Za-z0-9._:/+-]{1,160}", model):
        raise Invalid("请检查模型名，不能包含空格或特殊字符。")
    if not re.fullmatch(r"[!-~]{1,4096}", key):
        raise Invalid("请填写有效的 API 密钥，不能含空格。")
    if key in base or key in model:
        raise Invalid("请勿在地址或模型名中填写密钥。")
    return Config(base, model, key)


def resolve():
    values = [os.getenv(name, "") for name in NAMES]
    sources = {(".env" if n in envfile.loaded_names else "环境变量")
               for n, value in zip(NAMES, values) if value}
    source = " + ".join(sorted(sources))
    if all(values):
        try:
            return validate(*values), source, True
        except Invalid:
            return None, source + "无效，请修正后重启", True
    if sources:
        source += "不完整，已忽略"
    if desktop_token and os.name == "nt" and path().exists():
        try:
            cfg = validate(*json.loads(crypt(path().read_bytes(), False)))
            return cfg, "Windows 本机" + (" · " + source if source else ""), False
        except Exception:
            return None, "本机配置无法解密，请清除后重设", False
    return None, source or "未配置", False


def current():
    with lock:
        return resolve()[0]


def control(action, draft):
    from app import llm
    try:
        with lock:
            cfg, source, readonly = resolve()
            saved = path().exists()
            if action == "status":
                return dict(enabled=bool(cfg), source=source, readonly=readonly, saved=saved,
                            base=cfg.base if cfg else DEFAULT_BASE,
                            model=cfg.model if cfg else DEFAULT_MODEL)
            if action == "clear":
                path().unlink(missing_ok=True)
                return dict(message="已清除本机保存的配置。环境变量和 .env 保持不变。")
            if readonly:
                if action != "test" or not cfg:
                    raise Invalid("请在原配置来源修改并重启。")
            else:
                if saved and not cfg:
                    raise Invalid("无法读取旧配置，请先清除后重设。")
                base = draft["base"].strip().rstrip("/")
                key = draft["key"].strip()
                if cfg and (not key or key == cfg.key):
                    if base != cfg.base:
                        raise Invalid("服务地址已更改，请为新地址重新输入密钥。")
                    key = cfg.key
                cfg = validate(base, draft["model"], key)
            if action == "save":
                store(cfg)
                return dict(message="已保存，下次喂食立即生效。")
            if action != "test":
                raise Invalid("操作无效。")
        _, error = llm.complete(cfg, [{"role": "user", "content": "Reply OK"}])
        return dict(error=error) if error else dict(message="连接成功。测试不会保存修改。")
    except Invalid as exc:
        return dict(error=str(exc))
    except Exception:
        return dict(error="无法访问 Windows 加密存储，请检查账户和目录权限。")
