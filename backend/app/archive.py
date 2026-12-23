"""Import an explicitly selected, single-conversation messages.jsonl snapshot."""
import hashlib
import json
import re
import time
from collections import deque
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field, StringConstraints, ValidationError
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError

from . import grouping, media, analysis
from .models import Message, Notice, Subscription, SyncRun
from .schemas import Input

Key = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=256)]
Mode = Literal["notice", "mixed"]


class Choice(Input):
    dataset: Key
    conv_id: Key
    conversation: Key
    mode: Mode


class Settings(Input):
    enabled: bool
    mode: Mode


class Snapshot(Input):
    live: bool = False
    dataset: Key
    jsonl: str = Field(max_length=16 * 1024 * 1024)


class Row(BaseModel):
    local_id: Key
    conv_id: Key
    conversation: Key
    sender: str | None = Field(default=None, max_length=256)
    sender_id: str | None = Field(default=None, max_length=256)
    reply_to: Key | None = None
    files: list[str] = Field(default_factory=list)
    media_status: str | None = None
    send_time: int = Field(strict=True, ge=0, le=253402300799999)
    content: str = Field(max_length=20000)

    @property
    def seconds(self):
        return self.send_time // 1000 if self.send_time > 20_000_000_000 else self.send_time


def group_key(dataset, conv_id):
    return json.dumps([dataset, conv_id], ensure_ascii=False, separators=(",", ":"))


def describe(s):
    dataset, conv_id = json.loads(s.group_key)
    return dict(id=s.id, dataset=dataset, conv_id=conv_id, conversation=s.group_name,
                mode=s.mode, enabled=s.enabled, last_success_at=s.last_success_at)


def listing(db, uid):
    return [describe(s) for s in db.scalars(select(Subscription).where(
        Subscription.user_id == uid).order_by(Subscription.id))]


def subscribe(db, uid, data):
    key = group_key(data.dataset, data.conv_id)
    db.execute(text("BEGIN IMMEDIATE"))
    s = db.scalar(select(Subscription).where(Subscription.user_id == uid,
                                             Subscription.group_key == key))
    if s is None:
        s = Subscription(user_id=uid, group_key=key, group_name=data.conversation,
                         mode=data.mode, enabled=True)
        db.add(s)
    # Re-selecting a file must not silently resume a paused subscription.
    db.commit()
    return describe(s)


def owned(db, uid, sid):
    s = db.scalar(select(Subscription).where(Subscription.user_id == uid, Subscription.id == sid))
    if s is None:
        raise HTTPException(404, "找不到该群订阅")
    return s


def configure(db, uid, sid, data):
    db.execute(text("BEGIN IMMEDIATE"))
    s = owned(db, uid, sid)
    s.mode, s.enabled = data.mode, data.enabled
    if not data.enabled:
        stop_monitor(db,uid,sid)
    db.commit()
    return describe(s)


class SnapshotError(HTTPException):
    def __init__(self,status,detail,code):
        super().__init__(status,detail)
        self.code = code


def parse(snapshot, key):
    unique = {}
    count = 0
    for number, line in enumerate(snapshot.jsonl.lstrip("\ufeff").split("\n"), 1):
        if not line.strip():
            continue
        try:
            row = Row.model_validate_json(line)
        except ValidationError:
            raise SnapshotError(422, f"第 {number} 行格式或字段不正确，本批未写入","bad_row") from None
        if group_key(snapshot.dataset, row.conv_id) != key:
            raise SnapshotError(409, f"第 {number} 行与所选群不符，本批未写入","wrong_group")
        if row.local_id in unique and unique[row.local_id] != row:
            raise SnapshotError(409, f"第 {number} 行消息编号冲突，本批未写入","conflict")
        unique[row.local_id] = row
        count += 1
    if not unique:
        raise HTTPException(422, "归档中没有消息")
    return unique, count


def skip(body, mode):
    if not body.strip():
        return True
    return mode == "mixed" and bool(re.fullmatch(
        r"(收到(?:了)?|好的?|谢谢(?:老师)?|明白|了解|ok|\+1|哈哈+|早安|晚安|在吗|吃饭了吗|辛苦了)[。！!~～？?\s]*",
        body.strip(), re.I))


def stop_monitor(db,uid,sid):
    db.execute(text("""UPDATE monitor_state SET active=0,folder=NULL
        WHERE user_id=:uid AND subscription_id=:sid"""),dict(uid=uid,sid=sid))


def boundary(db,uid,sid,rows,started,folder):
    args = dict(uid=uid,sid=sid)
    record = db.execute(text("""SELECT started_at,active,folder FROM monitor_state
        WHERE user_id=:uid AND subscription_id=:sid"""),args).first()
    if not record or not record.active:
        db.execute(text("""INSERT INTO monitor_state(user_id,subscription_id,started_at,folder)
            VALUES(:uid,:sid,:ts,:folder) ON CONFLICT(user_id,subscription_id) DO UPDATE
            SET started_at=:ts,active=1,folder=:folder"""),dict(**args,ts=started,folder=folder))
        db.execute(text("""INSERT OR IGNORE INTO monitor_excluded(user_id,subscription_id,source_key)
            VALUES(:uid,:sid,:key)"""),[dict(**args,key=k) for k in rows])
        return started,set(rows)
    if not folder and record.folder:
        raise HTTPException(409,"该群已在后台监听，无需重复开启")
    if folder and folder!=record.folder:
        db.execute(text("""UPDATE monitor_state SET folder=:folder
            WHERE user_id=:uid AND subscription_id=:sid"""),dict(**args,folder=folder))
    return record.started_at,set(db.scalars(text("""SELECT source_key FROM monitor_excluded
        WHERE user_id=:uid AND subscription_id=:sid"""),args))


def sync(db, uid, sid, snapshot, *, folder=None, expected_start=None):
    started = int(time.time())
    s = owned(db, uid, sid)
    if not s.enabled:
        raise HTTPException(409, "订阅已暂停，请先恢复")
    try:
        rows, total = parse(snapshot, s.group_key)
        digest = hashlib.sha256(snapshot.jsonl.encode()).hexdigest()
        # SQLite's default driver does not begin a write transaction on SELECT.
        # Lock before checking existing keys so simultaneous imports cannot both insert.
        db.execute(text("BEGIN IMMEDIATE"))
        db.refresh(s)
        if not s.enabled:
            raise HTTPException(409, "订阅已暂停")
        cutoff, excluded = 0, set()
        if snapshot.live:
            if expected_start is not None and not db.scalar(text("""SELECT 1 FROM monitor_state
                WHERE user_id=:uid AND subscription_id=:sid AND active=1
                AND started_at=:ts AND folder=:folder"""),dict(uid=uid,sid=sid,ts=expected_start,folder=folder)):
                raise HTTPException(409,"监听已停止")
            cutoff,excluded = boundary(db,uid,sid,rows,started,folder)
        existing = {m.source_key: m for m in db.scalars(select(Message).where(
            Message.user_id == uid, Message.subscription_id == sid))}
        if snapshot.live:
            excluded.update(k for k,m in existing.items() if m.sent_at<cutoff)
            existing = {k:m for k,m in existing.items() if k not in excluded and m.sent_at>=cutoff}
        slots = media.inventory(db, uid, sid)
        removed = set(db.scalars(text("""SELECT source_key FROM removed_sources
            WHERE user_id=:uid AND subscription_id=:sid"""),dict(uid=uid,sid=sid)))
        touched = set()
        pending = []
        history = deque(sorted(existing.values(), key=lambda m: m.sent_at))
        recent = deque()
        created = filtered = changed = merged = 0
        for key, row in sorted(rows.items(), key=lambda pair: pair[1].seconds):
            if snapshot.live and (key in excluded or row.seconds < cutoff):
                filtered += 1
                continue
            while history and history[0].sent_at <= row.seconds:
                recent.append(history.popleft())
            while recent and recent[0].sent_at < row.seconds - grouping.WINDOW:
                recent.popleft()
            if key in removed:
                filtered += 1
                continue
            saved = existing.get(key)
            if saved:
                if (saved.body, saved.sent_at, saved.sender) != (row.content, row.seconds, row.sender):
                    changed += 1
                media.reconcile(db, uid, saved, row, slots, pending)
                continue
            if skip(row.content, s.mode) and not media.has_media(row):
                filtered += 1
                continue
            nid, reason = grouping.choose(row, existing, recent)
            if nid is None:
                title = " ".join(row.content.split())[:90] or "群聊附件"
                notice = Notice(user_id=uid, title=title)
                db.add(notice)
                db.flush()
                nid = notice.id
            else:
                merged += 1
            message = Message(user_id=uid, subscription_id=sid, notice_id=nid,
                              source_key=key, sender=row.sender, sender_key=row.sender_id,
                              merge_reason=reason, sent_at=row.seconds, body=row.content)
            db.add(message)
            db.flush()
            existing[key] = message
            touched.add(nid)
            recent.append(message)
            media.reconcile(db, uid, message, row, slots, pending)
            created += 1
        for nid in touched:
            analysis.apply(db,db.get(Notice,nid))
        s.last_cursor = digest
        s.last_success_at = int(time.time())
        s.group_name = next(reversed(rows.values())).conversation
        db.add(SyncRun(user_id=uid, subscription_id=sid, started_at=started,
                       succeeded=created, failed=0))
        db.commit()
        missing = sum(a.state == "missing" for files in slots.values() for a in files.values())
        return dict(**({"started_at":cutoff} if snapshot.live else {}),created=created, missing=missing, merged=merged, filtered=filtered, changed=changed,
                    pending=[dict(id=item.id, path=path) for item, path in pending],
                    duplicates=total-created-filtered-changed, total=total)
    except (HTTPException, SQLAlchemyError) as error:
        db.rollback()
        code = getattr(error,"code","invalid_snapshot") if isinstance(error, HTTPException) else "storage_error"
        db.add(SyncRun(user_id=uid, subscription_id=sid, started_at=started,
                       succeeded=0, failed=1, error_code=code))
        try:
            db.commit()
        except SQLAlchemyError:
            db.rollback()
        if isinstance(error, HTTPException):
            raise
        raise HTTPException(503, "保存失败，请稍后重新导入") from error
