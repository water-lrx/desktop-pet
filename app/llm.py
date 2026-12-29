"""可选的 LLM 后端：OpenAI 兼容接口。

只读环境变量 PET_LLM_BASE_URL / PET_LLM_API_KEY / PET_LLM_MODEL，
三者齐全才启用。key 只在内存里用，不写盘、不写日志、不进仓库。
任何失败（网络、状态码、JSON 解析、字段非法）都返回 (None, 原因)，
由 engine 回退到规则引擎。
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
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
- 紧急：有明确截止时间且临近算紧急；没有时间线索算不紧急。
- 只有看不出"要做什么"时才提问：needs_info 置 true，question 写一个最关键的中文问题，
  其余字段照常尽力填写。内容只是应答、闲聊或完全无法理解时，也算看不出要做什么，必须提问，
  不要替用户判成「想法」或「无需行动」。只缺时间（没说哪天什么时候）不算信息不足，按不紧急处理，不要提问。
- 来源类型是 link 或 file 时，它本身就是一份资料，直接判为「资料」，不要提问。
只依据文本里真实出现的信息判断，不要编造。"""


def is_enabled() -> bool:
    return all(os.getenv(name) for name in ("PET_LLM_BASE_URL", "PET_LLM_API_KEY", "PET_LLM_MODEL"))


def model_name() -> str:
    return os.getenv("PET_LLM_MODEL", "")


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
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """返回 (结果, 失败原因)。失败时结果为 None。"""
    if not is_enabled():
        return None, "未配置"

    base = os.environ["PET_LLM_BASE_URL"].rstrip("/")
    key = os.environ["PET_LLM_API_KEY"]
    model = os.environ["PET_LLM_MODEL"]

    user_parts = ["内容：%s" % (text or "（空）"), "来源类型：%s" % source_type]
    if source_ref:
        user_parts.append("来源：%s" % source_ref)
    if question:
        user_parts.append("我之前问过：%s" % question)
    if answer:
        user_parts.append("用户补充：%s" % answer)
    user_parts.append("当前时间：%s" % datetime.now().strftime("%Y-%m-%d %H:%M"))

    payload = {
        "model": model,
        "temperature": 0,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": "\n".join(user_parts)},
        ],
    }
    request = urllib.request.Request(
        base + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + key,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=25) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        content = data["choices"][0]["message"]["content"]
    except urllib.error.HTTPError as exc:
        return None, "接口返回 %s" % exc.code
    except urllib.error.URLError as exc:
        return None, "连接失败：%s" % exc.reason
    except (KeyError, IndexError, ValueError, TypeError):
        return None, "响应结构不对"

    obj = _extract_json(content if isinstance(content, str) else "")
    if obj is None:
        return None, "模型没返回合法 JSON"
    result = _build(obj, text, source_ref)
    if result is None:
        return None, "模型返回的字段不合法"
    return result, None
