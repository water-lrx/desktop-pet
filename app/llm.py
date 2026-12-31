"""OpenAI 兼容分类与连接测试。只返回固定的错误提示。"""
from __future__ import annotations

import json
import http.client
import re
from urllib.parse import urlsplit

from app import model_settings
from datetime import datetime
from typing import Any, Dict, Optional, Tuple

from app.rules import QUADRANT_ACTION, make_title, quadrant_of

VALID_KINDS = ("任务", "日程", "想法", "资料")

SYSTEM_PROMPT = """你是桌面宠物的分类引擎。用户会喂给你一段内容，你要判断它属于哪一类，
并按艾森豪威尔矩阵判断重要与紧急。

严格只输出一个 JSON 对象，不要输出任何解释或代码块标记。字段：
{
  "kind": "任务" | "日程" | "想法" | "资料",
  "title": "不超过 20 字的中文标题",
  "importance": "high" | "low",
  "urgency": "high" | "low",
  "reason": "一句话中文理由，说明依据",
  "next_action": "一句话中文下一步行动",
  "due_at": "ISO 8601 时间或 null",
  "needs_info": false,
  "question": null
}

判断标准：
- 重要：论文、审稿、投稿、汇报、导师、组会、答辩、基金、报销、缴费、合同、面试、会议、家人、健康等；
  闲聊、随手记、可能、以后再说、随便看看等算不重要。没有任何重要线索时不要猜重要。
- 紧急：有明确截止时间且临近算紧急；明确说紧急、马上、尽快算紧急。不急、不紧急优先按不紧急，不重要优先按不重要。没有时间线索算不紧急，due_at 填 null。
- 只有看不出"要做什么"时才提问：needs_info 置 true，question 写一个最关键的中文问题，
  其余字段照常尽力填写。内容只是应答、闲聊或完全无法理解时，也算看不出要做什么，必须提问，
  不要替用户判成「想法」或「无需行动」。只缺时间（没说哪天什么时候）不算信息不足，按不紧急处理，不要提问。
- 来源类型是 link 或 file 时，它本身就是一份资料，直接判为「资料」，不要提问。
只依据文本里真实出现的信息判断，不要编造。"""


def is_enabled() -> bool:
    return model_settings.current() is not None


def model_name() -> str:
    cfg = model_settings.current()
    return cfg.model if cfg else ""


TIMEOUT = 25
UNSUPPORTED = "该地址不支持模型列表，请检查服务前缀"


def complete(cfg, messages=None):
    listing = messages is None
    url = urlsplit(cfg.base)
    client = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
    try:
        conn = client(url.hostname, url.port, timeout=TIMEOUT)
        try:
            prefix = url.path or ("/v1" if url.hostname == "api.openai.com" else "")
            data = None if listing else json.dumps(dict(model=cfg.model, messages=messages)).encode()
            conn.request("GET" if listing else "POST",
                         prefix + ("/models" if listing else "/chat/completions"), body=data, headers={
                "Content-Type": "application/json", "Authorization": "Bearer " + cfg.key})
            resp = conn.getresponse()
            if resp.status != 200:
                if listing and resp.status in (404, 405, 501):
                    return None, UNSUPPORTED
                hint = {401: "密钥无效", 403: "没有访问权限", 402: "余额不足",
                        404: "请检查服务地址和模型名", 429: "请求过多或额度不足",
                        400: "请检查模型名和接口参数"}.get(resp.status, "请检查服务地址或稍后再试")
                return None, f"接口返回 {resp.status}，{hint}"
            payload = json.loads(resp.read(1024 * 1024))
            if listing:
                if not isinstance(payload["data"], list):
                    raise ValueError
                return payload["data"], None
            content = payload["choices"][0]["message"]["content"]
            if not isinstance(content, str) or not content.strip() or cfg.key in content:
                return None, "模型回复为空或异常"
            return content, None
        finally:
            conn.close()
    except TimeoutError:
        return None, "连接超时，请稍后重试"
    except (OSError, http.client.HTTPException):
        return None, "连接失败，请检查网络、证书和服务地址"
    except Exception:
        if listing:
            return None, "模型列表格式错误，请确认支持 OpenAI 模型列表接口"
        return None, "响应格式错误，请确认支持 OpenAI 聊天接口"


def _extract_json(content: str) -> Optional[Dict[str, Any]]:
    text = content.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        obj = json.loads(text)
    except ValueError:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            return None
        try:
            obj = json.loads(text[start : end + 1])
        except ValueError:
            return None
    return obj if isinstance(obj, dict) else None


def _parse_due(value: Any) -> Optional[str]:
    if not value or not isinstance(value, str):
        return None
    text = value.strip().replace("Z", "+00:00")
    try:
        datetime.fromisoformat(text)
    except ValueError:
        return None
    return text


def _build(obj: Dict[str, Any], text: str, source_ref: Optional[str]) -> Optional[Dict[str, Any]]:
    kind = obj.get("kind")
    importance = obj.get("importance")
    urgency = obj.get("urgency")
    if kind not in VALID_KINDS:
        return None
    if importance not in ("high", "low") or urgency not in ("high", "low"):
        return None

    title = str(obj.get("title") or "").strip() or make_title(text, source_ref)
    reason = str(obj.get("reason") or "").strip() or "（模型未给出理由）"
    due_at = _parse_due(obj.get("due_at"))

    if obj.get("needs_info"):
        question = str(obj.get("question") or "").strip()
        if not question:
            return None
        return {
            "kind": None,
            "title": title,
            "importance": None,
            "urgency": None,
            "quadrant": None,
            "reason": reason,
            "next_action": None,
            "due_at": None,
            "status": "needs_info",
            "question": question,
            "engine": "llm",
        }

    quadrant = quadrant_of(importance, urgency)
    next_action = str(obj.get("next_action") or "").strip() or QUADRANT_ACTION[quadrant]
    return {
        "kind": kind,
        "title": title,
        "importance": importance,
        "urgency": urgency,
        "quadrant": quadrant,
        "reason": reason,
        "next_action": next_action,
        "due_at": due_at,
        "status": "active",
        "question": None,
        "engine": "llm",
    }


def classify(
    text: str,
    source_type: str = "text",
    source_ref: Optional[str] = None,
    question: Optional[str] = None,
    answer: Optional[str] = None,
    now: Optional[datetime] = None,
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """返回 (结果, 失败原因)。失败时结果为 None。"""
    cfg = model_settings.current()
    if not cfg:
        return None, "未配置"

    user_parts = ["内容：%s" % (text or "（空）"), "来源类型：%s" % source_type]
    if source_ref:
        user_parts.append("来源：%s" % source_ref)
    if question:
        user_parts.append("我之前问过：%s" % question)
    if answer:
        user_parts.append("用户补充：%s" % answer)
    user_parts.append("当前时间：%s" % (now or datetime.now()).strftime("%Y-%m-%d %H:%M"))

    content, error = complete(cfg, [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": "\n".join(user_parts)},
    ])
    if error:
        return None, error
    try:
        obj = _extract_json(content)
        if obj is None or cfg.key in json.dumps(obj, ensure_ascii=False):
            return None, "模型没返回合法 JSON"
        result = _build(obj, text, source_ref)
    except Exception:
        result = None
    if result is None:
        return None, "模型返回的字段不合法"
    return result, None
