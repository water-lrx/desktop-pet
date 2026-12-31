from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.staticfiles import StaticFiles

from app import backups, calendar_view, db, engine, llm, model_settings, rules, skins, version
from app.models import DeleteGuard, EntryIn, EntryPatch
from app.rules import QUADRANT_ACTION, QUADRANT_LABEL, quadrant_of

BASE_DIR = Path(__file__).resolve().parent.parent

VALID_SOURCES = ("text", "link", "file", "voice")
VALID_STATUS = ("inbox", "needs_info", "active", "done", "archived")
VALID_LEVELS = ("high", "low")
QUADRANT_LEVELS = {
    "Q1": ("high", "high"),
    "Q2": ("high", "low"),
    "Q3": ("low", "high"),
    "Q4": ("low", "low"),
}
CLASSIFIED_FIELDS = (
    "kind", "title", "importance", "urgency", "quadrant",
    "reason", "next_action", "due_at", "engine",
)

app = FastAPI(title="桌面宠物", version=version.VERSION, lifespan=backups.lifespan)
app.include_router(backups.router)


@app.get("/api/update")
def check_update() -> Dict[str, Any]:
    return version.check_update()


@app.get("/api/health")
def health() -> Dict[str, Any]:
    return {
        "status": "ok",
        "engine": engine.engine_mode(),
        "llm_model": llm.model_name() if llm.is_enabled() else None,
    }


def local_feed(request: Request):
    token = model_settings.desktop_token
    origin = request.headers.get("origin")
    if (request.client.host not in ("127.0.0.1", "::1", "testclient")
            or request.url.hostname not in ("127.0.0.1", "localhost", "::1", "testserver")
            or origin and origin != f"{request.url.scheme}://{request.url.netloc}"
            or request.headers.get("sec-fetch-site", "same-origin") != "same-origin"
            or token and request.headers.get("x-pet-session") != token):
        raise HTTPException(403, "仅允许本机应用喂食")


@app.post("/api/entries/preview-time", dependencies=[Depends(local_feed)])
def preview_time(payload: EntryIn, response: Response) -> Dict[str, Optional[str]]:
    # Only the pure rules path: even a recognized date can belong to a needs_info entry.
    response.headers["Cache-Control"] = "no-store"
    text = payload.text.strip()
    if payload.source_type != "text" or not text or len(payload.text) > 300:
        return {"due_at": None}
    return {"due_at": rules.classify(text)["due_at"]}


@app.post("/api/entries", dependencies=[Depends(local_feed)])
def create_entry(payload: EntryIn) -> Dict[str, Any]:
    if payload.source_type not in VALID_SOURCES:
        raise HTTPException(422, "source_type 只能是 %s" % "、".join(VALID_SOURCES))
    if not payload.text.strip() and not (payload.source_ref or "").strip():
        raise HTTPException(422, "text 和 source_ref 不能同时为空")

    request_id = str(payload.request_id) if payload.request_id else None
    if request_id:
        previous = db.find_request(request_id)
        if previous:
            return previous
    result = engine.classify(payload.text, payload.source_type, payload.source_ref)
    return db.create({
        "raw_text": payload.text,
        "source_type": payload.source_type,
        "source_ref": payload.source_ref,
        "attachment": payload.attachment,
        "status": result["status"],
        "question": result["question"],
        **{key: result[key] for key in CLASSIFIED_FIELDS},
    }, request_id=request_id)


@app.get("/api/entries")
def list_entries(status: Optional[str] = None, quadrant: Optional[str] = None) -> Dict[str, Any]:
    if status and status not in VALID_STATUS:
        raise HTTPException(422, "status 只能是 %s" % "、".join(VALID_STATUS))
    if quadrant and quadrant not in QUADRANT_LEVELS:
        raise HTTPException(422, "quadrant 只能是 Q1、Q2、Q3、Q4")
    items = db.list_entries(status or None, quadrant or None)
    return {"items": items, "count": len(items)}


@app.get("/api/board")
def get_board() -> Dict[str, Any]:
    data = db.board()
    data["labels"] = QUADRANT_LABEL
    data["actions"] = QUADRANT_ACTION
    return data


@app.get("/api/calendar")
def get_calendar(month: Optional[str] = None) -> Dict[str, Any]:
    today = date.today()
    try:
        first = calendar_view.parse_month(month, today)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    return calendar_view.build(first, today)


def next_step(quadrant, due):
    action = QUADRANT_ACTION.get(quadrant, "请补充信息或手动选择象限")
    moment = calendar_view.local_moment(due)
    return action + ("，时间点 " + moment.isoformat(" ", timespec="minutes") if moment else "")


def edit_reason(entry, summary):
    # Preserve prior decisions in the existing snapshot-compatible text field.
    previous = " · ".join((entry["title"] or "未命名", entry["due_at"] or "时间待定",
                           entry["quadrant"] or "待确认"))
    if entry["answer"]:
        previous += " · 当时回答：" + entry["answer"]
    return f"{summary}\n修改前：{previous}\n{entry['reason'] or ''}".rstrip()


@app.patch("/api/entries/{entry_id}", dependencies=[Depends(local_feed)])
def patch_entry(entry_id: int, payload: EntryPatch) -> Dict[str, Any]:
    entry = db.get(entry_id, include_flags=True)
    if entry is None:
        raise HTTPException(404, "没有这条记录")

    changes: Dict[str, Any] = {}

    flags = entry["manual_override"]
    editing = payload.model_fields_set & {"title", "due_at"}
    if editing:
        if not payload.expected_status or not payload.expected_updated_at:
            raise HTTPException(422, "请重新打开详情后编辑")
        if payload.model_fields_set - {"title", "due_at", "expected_status", "expected_updated_at"}:
            raise HTTPException(422, "标题和时间请单独保存")
        if "title" in editing:
            title = (payload.title or "").strip()
            if not title or len(title) > 200 or "\n" in title or "\r" in title:
                raise HTTPException(422, "请输入 1 到 200 字的单行标题")
            changes["title"] = title
        if "due_at" in editing:
            due = payload.due_at
            if due is not None:
                try:
                    moment = datetime.strptime(due, "%Y-%m-%dT%H:%M")
                    if due != moment.isoformat(timespec="minutes"):
                        raise ValueError
                except ValueError:
                    raise HTTPException(422, "请选择有效的本地日期和时间") from None
                due = moment.isoformat()
            changes["due_at"] = due
        if "title" in editing:
            flags |= db.MANUAL_TITLE
        if "due_at" in editing:
            flags |= db.MANUAL_DUE
        changes["manual_override"] = flags
        label = "和".join(name for key, name in (("title", "标题"), ("due_at", "时间")) if key in editing)
        changes["reason"] = edit_reason(entry, f"手动修改{label}，保留原象限与状态。")
        changes["next_action"] = next_step(entry["quadrant"], changes.get("due_at", entry["due_at"]))

    if payload.answer is not None:
        answer = payload.answer.strip()
        if not answer:
            raise HTTPException(422, "回答不能为空")
        changes["answer"] = answer
        if entry["status"] == "needs_info":
            result = engine.classify(
                entry["raw_text"],
                entry["source_type"],
                entry["source_ref"],
                question=entry["question"],
                answer=answer,
            )
            changes.update({key: result[key] for key in CLASSIFIED_FIELDS})
            changes["question"] = result["question"]
            changes["status"] = result["status"]
            if flags:
                if flags & db.MANUAL_TITLE:
                    changes["title"] = entry["title"]
                if flags & db.MANUAL_DUE:
                    changes["due_at"] = entry["due_at"]
                if flags & db.MANUAL_QUADRANT:
                    for key in ("quadrant", "importance", "urgency"):
                        changes[key] = entry[key]
                changes["next_action"] = next_step(changes["quadrant"], changes["due_at"])
                changes["reason"] = edit_reason(entry, "已按补充回答更新，保留手动设置。")

    if payload.status is not None:
        if payload.status not in VALID_STATUS:
            raise HTTPException(422, "status 只能是 %s" % "、".join(VALID_STATUS))
        changes["status"] = payload.status

    override = any(v is not None for v in (payload.importance, payload.urgency, payload.quadrant))
    if override:
        for value, name in ((payload.importance, "importance"), (payload.urgency, "urgency")):
            if value is not None and value not in VALID_LEVELS:
                raise HTTPException(422, "%s 只能是 high 或 low" % name)
        if payload.quadrant is not None and payload.quadrant not in QUADRANT_LEVELS:
            raise HTTPException(422, "quadrant 只能是 Q1、Q2、Q3、Q4")

        importance = payload.importance
        urgency = payload.urgency
        if payload.quadrant is not None:
            quadrant = payload.quadrant
            default_importance, default_urgency = QUADRANT_LEVELS[quadrant]
            importance = importance or default_importance
            urgency = urgency or default_urgency
        else:
            importance = importance or changes.get("importance", entry["importance"]) or "low"
            urgency = urgency or changes.get("urgency", entry["urgency"]) or "low"
            quadrant = quadrant_of(importance, urgency)

        due_at = changes.get("due_at", entry["due_at"])
        next_action = next_step(quadrant, due_at)

        changes.update({
            "importance": importance,
            "urgency": urgency,
            "quadrant": quadrant,
            "next_action": next_action,
            "manual_override": flags | db.MANUAL_QUADRANT,
        })
        changes["reason"] = edit_reason(entry, "人工调整象限为 " + quadrant)
        if entry["status"] == "needs_info" and payload.status is None:
            changes["status"] = "active"

    if (payload.expected_status is None) != (payload.expected_updated_at is None):
        raise HTTPException(422, "请同时提供原状态和更新时间")
    # A model response may arrive after a newer manual correction.
    result = db.update(entry_id, changes,
                       expected_status=payload.expected_status if payload.expected_status is not None else entry["status"],
                       expected_updated_at=payload.expected_updated_at if payload.expected_updated_at is not None else entry["updated_at"])
    if result is None:
        raise HTTPException(409, "条目已变化，已保留最新状态。请查看详情后手动调整。")
    return result


@app.delete("/api/entries/{entry_id}", dependencies=[Depends(local_feed)])
def delete_entry(entry_id: int, guard: Optional[DeleteGuard] = None) -> Dict[str, Any]:
    deleted = db.delete(entry_id, **(guard.model_dump() if guard else {}))
    if deleted is None:
        raise HTTPException(409, "条目已变化，未删除。请查看最新内容后重新确认。")
    if not deleted:
        raise HTTPException(404, "没有这条记录")
    return {"deleted": entry_id}


app.include_router(skins.router)
app.mount("/", StaticFiles(directory=str(BASE_DIR / "static"), html=True), name="static")
