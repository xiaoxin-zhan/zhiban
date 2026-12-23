"""Build the same account-scoped context for preview and generation."""
import hashlib
import json
from datetime import datetime, timedelta
from typing import Literal

from fastapi import HTTPException
from pydantic import Field
from sqlalchemy import select

from . import services
from .analysis import ZONE
from .models import Message, Notice, Profile, Supplement, Task
from .schemas import Input


class Query(Input):
    mode: Literal["analysis", "question", "brief", "draft"]
    ids: list[int] = Field(min_length=1, max_length=6)
    question: str = Field(default="", max_length=500)
    confirmation: str | None = None


def local(ts):
    return datetime.fromtimestamp(ts, ZONE).strftime("%Y-%m-%d %H:%M") if ts is not None else None


def overview(db, uid, now=None):
    today = (now or datetime.now(ZONE)).date()
    monday = today - timedelta(days=today.weekday())
    sunday = monday + timedelta(days=6)
    profile = db.get(Profile, uid)
    interests = json.loads(profile.interests_json) if profile else []
    rows = db.execute(select(Notice, Task).outerjoin(Task,
        (Task.notice_id == Notice.id) & (Task.user_id == uid)
    ).where(Notice.user_id == uid, Notice.legacy_group.is_(False)).order_by(Notice.id.desc())).all()
    texts = {}
    latest = {}
    def collect(nid, body, ts):
        latest[nid] = max(latest.get(nid,0),ts)
        if interests:
            texts.setdefault(nid, set()).update(w for w in interests if w.casefold() in body.casefold())
    for nid,body,ts in db.execute(select(Message.notice_id,Message.body,Message.sent_at)
                                 .where(Message.user_id == uid)):
        collect(nid,body,ts)
    for nid,body,ts in db.execute(select(Message.notice_id,Supplement.body,Supplement.created_at)
        .join(Supplement,Supplement.message_id == Message.id)
        .where(Message.user_id==uid,Supplement.user_id==uid)):
        collect(nid,body,ts)
    items = []
    for n,t in rows:
        if t and t.completed_at is not None:
            continue
        if n.applies is False and not t and not n.starred:
            continue
        due = datetime.fromtimestamp(n.deadline, ZONE).date() if n.deadline is not None else None
        stamp = latest.get(n.id)
        fresh = bool(stamp and datetime.fromtimestamp(stamp,ZONE).date() == today)
        matched = [w for w in interests if w.casefold() in n.title.casefold() or w in texts.get(n.id,())]
        items.append(dict(id=n.id,title=n.title,deadline=local(n.deadline),
            week=bool(due and monday <= due <= sunday),
            soon=bool(due and today <= due <= today+timedelta(days=2)),
            pending=n.applies is None or n.category=="pending",
            starred=n.starred, fresh=fresh, interests=matched, task=bool(t)))
    items.sort(key=lambda r:(r["deadline"] is None, r["deadline"] or ""))
    return dict(date=str(today),monday=str(monday),sunday=str(sunday),items=items)


def context(db, uid, query):
    if len(set(query.ids)) != len(query.ids) or (query.mode in ("analysis","draft") and len(query.ids)!=1):
        raise HTTPException(422, "请核对选择的通知数量")
    if query.mode == "question" and not query.question.strip():
        raise HTTPException(422, "请先填写问题")
    sources = []
    for nid in query.ids:
        item = services.detail(db,uid,nid)
        texts = []
        missing = False
        for message in item.messages:
            if message.body:
                texts.append(message.body)
            texts.extend("手动补录 · " + s.body for s in message.supplements)
            missing |= any(not f.size for f in message.attachments)
        sources.append(dict(notice_id=nid, title=item.title, texts=texts,
                            confirmed_deadline=local(item.deadline), missing_attachment=missing))
    payload = dict(mode=query.mode,question=query.question,timezone="北京时间",
                   today=str(datetime.now(ZONE).date()), sources=sources)
    encoded = json.dumps(payload,ensure_ascii=False)
    if len(encoded)>24000:
        raise HTTPException(413, "所选正文合计过长，请减少选择或使用本地规则")
    return payload, hashlib.sha256(encoded.encode()).hexdigest()

