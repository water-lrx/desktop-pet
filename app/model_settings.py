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
NON_CHAT = re.compile(
    r"(?:^|[^a-z0-9])(?:embed(?:ding)?s?|rerank(?:er)?|moderation|whisper|tts|stt|"
    r"transcribe|transcription|audio|realtime|images?|dall-e|sora|video|"
    r"babbage|davinci|bge|speech|stable-diffusion|music)(?:$|[^a-z])", re.I)
PREFERRED = ("deepseek-flash", "deepseek-v4-flash", "deepseek-chat",
             "gpt-4o-mini", "gpt-4.1-mini", "gpt-4.1", "gpt-4o")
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


def validate(base, model, key, *, listing=False):
    base, model, key = base.strip().rstrip("/"), model.strip(), key.strip()
    try:
        url = urlsplit(base)
        local = url.hostname in ("localhost", "127.0.0.1", "::1")
        if (not re.fullmatch(r"https?://[A-Za-z0-9.:\[\]_-]+(?:/[\w./~-]*)?", base, re.ASCII)
                or not url.hostname or url.port == 0 or len(base) > 512
                or (url.scheme != "https" and not local)
                or base.endswith(("/chat/completions", "/models"))):
            raise ValueError
    except ValueError:
        raise Invalid("请填写 HTTPS 服务根地址，不含账号、参数、/models 或 /chat/completions。仅本机可用 HTTP。")
    if not listing and not re.fullmatch(r"[A-Za-z0-9._:/+-]{1,160}", model):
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


def rank(model):
    name = model.lower()
    if name in PREFERRED:
        return (PREFERRED.index(name), name)
    costly = re.search(r"reason|think|preview|codex|(?:^|[-/])(pro|r1|o[134])\b", name)
    common = re.search(r"chat|instruct|mini|flash|turbo", name)
    return (12 if costly else 10 if common else 11, name)


def discover(cfg, preferred):
    from app import llm
    rows, error = llm.complete(cfg)
    if error:
        return dict(error=f"获取模型列表失败，{error}。可手填模型名后单独测试。")
    ids = set()
    for row in rows:
        name = row.get("id") if isinstance(row, dict) else None
        if not isinstance(name, str) or name != name.strip() or NON_CHAT.search(name):
            continue
        try:
            ids.add(validate(cfg.base, name, cfg.key).model)
        except Invalid:
            continue
    if not ids:
        return dict(error="列表获取成功，但没有可用的对话模型。可手填模型名后单独测试。")
    models = sorted(ids, key=rank)
    selected = next((item for item in preferred if item), models[0])
    if selected not in ids:
        return dict(models=models, base=cfg.base, selected=selected,
                    error=f"已导入 {len(ids)} 个候选。列表未包含当前模型，已保留原选择，未发起对话。可单独测试或从上方列表选择。")
    _, error = llm.complete(Config(cfg.base, selected, cfg.key), PROBE)
    result = dict(models=models, selected=selected, base=cfg.base)
    if error:
        result["error"] = f"已导入 {len(ids)} 个候选，{selected} 对话测试失败，{error}。可切换后单独测试。"
    else:
        result["message"] = f"已导入 {len(ids)} 个候选，{selected} 对话测试成功。点击「保存并启用」生效。"
    return result


PROBE = [{"role": "user", "content": "Reply OK"}]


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
                if action == "discover":
                    same = cfg and cfg.base == base
                    requested = draft.get("model", "").strip()
                    if requested:
                        validate(base, requested, key)
                    preferred = [requested, cfg.model if same else ""]
                    cfg = validate(base, "", key, listing=True)
                else:
                    cfg = validate(base, draft["model"], key)
            if action == "save":
                store(cfg)
                return dict(message="已保存，下次喂食立即生效。")
            if action not in ("test", "discover"):
                raise Invalid("操作无效。")
        if action == "discover":
            return discover(cfg, preferred)
        _, error = llm.complete(cfg, PROBE)
        return dict(error=error) if error else dict(message="连接成功。测试不会保存修改。")
    except Invalid as exc:
        return dict(error=str(exc))
    except Exception:
        return dict(error="无法访问 Windows 加密存储，请检查账户和目录权限。")
