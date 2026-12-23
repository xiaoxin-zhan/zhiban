"""Durable per-account schedules. Only a logged-in client claims deliveries."""
import json
import secrets
import time
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import Field
from sqlalchemy import select, text

from . import tasks
from .models import Task
from .schemas import Input


class Plan(Input):
    minutes: list[Annotated[int, Field(strict=True, ge=1, le=525600)]] = Field(max_length=8)


class Report(Input):
    lease: str = Field(min_length=16, max_length=64)
    channel: Literal["desktop", "inbox", "failed"]


def save(db, uid, tid, data):
    db.execute(text("BEGIN IMMEDIATE"))
    task = db.scalar(select(Task).where(Task.user_id == uid, Task.id == tid))
    if task is None:
        raise HTTPException(404, "未找到待办")
    if task.completed_at is not None or task.deadline is None or task.deadline <= time.time():
        raise HTTPException(409, "请先核对任务状态和截止时间")
    task.offsets = json.dumps(sorted(set(data.minutes), reverse=True))
    tasks.replan(db, task)
    db.commit()
    return {"minutes": json.loads(task.offsets)}


def schedule(db, uid):
    result = {t.id: dict(minutes=json.loads(t.offsets), upcoming=[], history=[])
              for t in tasks.listing(db, uid)}
    rows = db.execute(text("""SELECT task_id,fire_at,sent_at,delivery,attempts
        FROM reminders WHERE user_id=:uid AND state!='cancelled' ORDER BY fire_at DESC"""),
        {"uid": uid}).mappings()
    for row in rows:
        plan = result.get(row.task_id)
        if plan is None:
            continue
        if row.sent_at is None:
            plan["upcoming"].insert(0, row.fire_at)
        elif len(plan["history"]) < 10:
            plan["history"].append(dict(row))
    return result


def claim(db, uid):
    db.execute(text("BEGIN IMMEDIATE"))
    now = int(time.time())
    params = dict(uid=uid, now=now)
    db.execute(text("""UPDATE reminders SET state='cancelled', lease=NULL
        WHERE user_id=:uid AND state='pending' AND task_id IN
        (SELECT id FROM tasks WHERE user_id=:uid AND
         (completed_at IS NOT NULL OR deadline IS NULL OR deadline<=:now))"""), params)
    # Select the latest missed node before checking leases. Never fall back to an older one.
    rows = db.execute(text("""SELECT r.id,r.task_id,r.fire_at,t.deadline
        FROM reminders r JOIN tasks t ON t.user_id=r.user_id AND t.id=r.task_id
        WHERE r.user_id=:uid AND r.state='pending' AND r.fire_at<=:now
        AND r.retry_at<=:now AND NOT EXISTS (
            SELECT 1 FROM reminders newer WHERE newer.user_id=r.user_id
            AND newer.task_id=r.task_id AND newer.state='pending'
            AND newer.fire_at>r.fire_at AND newer.fire_at<=:now)
        ORDER BY t.deadline LIMIT 20"""), params).mappings().all()
    events = []
    for row in rows:
        db.execute(text("""UPDATE reminders SET state='cancelled',lease=NULL
            WHERE user_id=:uid AND task_id=:tid AND state='pending' AND fire_at<:fire"""),
            dict(uid=uid, tid=row.task_id, fire=row.fire_at))
        lease = secrets.token_hex(16)
        db.execute(text("""UPDATE reminders SET lease=:lease,retry_at=:until
            WHERE id=:id AND user_id=:uid"""),
            dict(lease=lease, until=now+60, id=row.id, uid=uid))
        events.append(dict(row, lease=lease))
    db.commit()
    return events


def valid(db, uid, lease):
    return db.scalar(text("""SELECT 1 FROM reminders r JOIN tasks t ON r.task_id=t.id
        AND r.user_id=t.user_id WHERE r.user_id=:uid AND r.lease=:lease
        AND r.state='pending' AND t.completed_at IS NULL AND t.deadline>:now"""),
        dict(uid=uid,lease=lease,now=int(time.time()))) == 1


def report(db, uid, data):
    db.execute(text("BEGIN IMMEDIATE"))
    now = int(time.time())
    row = db.execute(text("""SELECT id,attempts FROM reminders
        WHERE user_id=:uid AND lease=:lease AND state='pending'"""),
        dict(uid=uid, lease=data.lease)).first()
    if not row:
        raise HTTPException(409, "提醒已变更")
    attempts = row.attempts + 1
    retry = data.channel == "failed" and attempts < 3
    channel = "inbox" if data.channel == "failed" else data.channel
    db.execute(text("""UPDATE reminders SET state=:state,delivery=:delivery,
        sent_at=:sent,attempts=:attempts,lease=NULL,retry_at=:retry WHERE id=:id"""),
        dict(state="pending" if retry else "sent", delivery=None if retry else channel,
             sent=None if retry else now, attempts=attempts, retry=now+30*attempts, id=row.id))
    db.commit()
    return {"channel": "retry" if retry else channel}
