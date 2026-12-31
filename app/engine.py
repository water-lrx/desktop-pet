"""分类调度：默认规则引擎；配了 LLM 就先试 LLM，失败回退规则并注明。"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Optional

from app import llm, rules


def engine_mode() -> str:
    return "llm" if llm.is_enabled() else "rules"


def classify(
    raw_text: str,
    source_type: str = "text",
    source_ref: Optional[str] = None,
    question: Optional[str] = None,
    answer: Optional[str] = None,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    now = now or datetime.now()
    if llm.is_enabled():
        text = (raw_text or "").strip()
        if answer:
            text = (text + "\n" + answer.strip()).strip() if text else answer.strip()
        if not text and source_ref:
            text = source_ref.strip()
        result, error = llm.classify(text, source_type, source_ref, question, answer, now=now)
        fallback = rules.classify(raw_text, source_type, source_ref, answer=answer, now=now, model=result)
        if result is not None:
            # 时间、象限和追问条件以原文为准。纠正时一并替换矛盾的理由和下一步。
            if fallback["status"] == result["status"] == "active":
                if all(result[k] == fallback[k] for k in ("kind", "due_at", "quadrant")):
                    return result
                fallback.update(title=result["title"], engine="llm")
            return fallback
        fallback["reason"] = "%s（LLM 未成功：%s，已回退规则引擎）" % (fallback["reason"], error)
        return fallback
    return rules.classify(raw_text, source_type, source_ref, answer=answer, now=now)
