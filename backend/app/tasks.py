"""Tasks may outlive their source. Apply deletion choices in one transaction."""
import hashlib
import json
import time

from fastapi import HTTPException
from sqlalchemy import select, text

from .models import Attachment, Message, Notice, Supplement, Task


def owned(db, uid, nid):
    item = db.scalar(select(Notice).where(Notice.user_id == uid, Notice.id == nid))
    if item is None:
        raise HTTPException(404, "未找到通知")
    return item


def linked(db, uid, nid):
    return db.scalar(select(Task).where(Task.user_id == uid, Task.notice_id == nid))


def listing(db, uid):
    return db.scalars(select(Task).where(Task.user_id == uid).order_by(
        Task.completed_at.is_not(None), Task.deadline.is_(None), Task.deadline, Task.id.desc())).all()


def replan(db, task):
    db.execute(text("""UPDATE reminders SET state='cancelled'
        WHERE user_id=:uid AND task_id=:tid AND state='pending'"""),
        {"uid":task.user_id, "tid":task.id})
    if task.completed_at is not None or task.deadline is None:
        return
    now = int(time.time())
    for minutes in json.loads(task.offsets):
        fire = task.deadline - minutes * 60
        if fire > now:
            db.execute(text("""INSERT INTO reminders(user_id, task_id, fire_at)
                VALUES (:uid,:tid,:fire) ON CONFLICT(user_id,task_id,fire_at)
                DO UPDATE SET state='pending', lease=NULL, retry_at=0, attempts=0, delivery=NULL WHERE state='cancelled'"""),
                {"uid":task.user_id, "tid":task.id, "fire":fire})


def add(db, uid, nid):
    db.execute(text("BEGIN IMMEDIATE"))
    item = owned(db, uid, nid)
    task = linked(db, uid, nid)
    if task is None:
        task = Task(user_id=uid, notice_id=nid, title=item.title, deadline=item.deadline)
        db.add(task)
        db.flush()
        replan(db, task)
    db.commit()
    return task


def complete(db, uid, tid, done):
    db.execute(text("BEGIN IMMEDIATE"))
    task = db.scalar(select(Task).where(Task.id == tid, Task.user_id == uid))
    if task is None:
        raise HTTPException(404, "未找到待办")
    if done != (task.completed_at is not None):
        task.completed_at = int(time.time()) if done else None
        replan(db, task)
    db.commit()
    return task


def correct(db, item, deadline, reason):
    if item.deadline == deadline:
        return
    db.execute(text("""INSERT INTO revisions(user_id,notice_id,old_deadline,new_deadline,changed_at,reason)
                     VALUES (:uid,:nid,:old,:new,:now,:reason)"""),
               dict(uid=item.user_id,nid=item.id,old=item.deadline,new=deadline,
                    now=int(time.time()),reason=reason))
    item.deadline = deadline
    task = linked(db, item.user_id, item.id)
    if task:
        task.deadline = deadline
        replan(db, task)


def preview(db, uid, nid):
    item = owned(db, uid, nid)
    task = linked(db, uid, nid)
    sources = db.execute(select(Message.id, Message.source_key).where(
        Message.user_id == uid, Message.notice_id == nid).order_by(Message.id)).all()
    supplements = db.scalars(select(Supplement.id).join(Message, Message.id == Supplement.message_id)
        .where(Supplement.user_id == uid, Message.notice_id == nid).order_by(Supplement.id)).all()
    files = db.execute(select(Attachment.id, Attachment.state).join(Message, Message.id == Attachment.message_id)
        .where(Attachment.user_id == uid, Message.notice_id == nid).order_by(Attachment.id)).all()
    task_state = [task.id, task.title, task.completed_at, task.deadline] if task else None
    snapshot = [uid, nid, item.title, item.deadline, task_state, [list(row) for row in sources],
                supplements, [list(row) for row in files]]
    token = hashlib.sha256(json.dumps(snapshot).encode()).hexdigest()
    return dict(title=item.title, task_title=task.title if task else None,
                messages=len(sources), attachments=len(files), supplements=len(supplements), token=token)


def remove(db, uid, nid, choice):
    db.execute(text("BEGIN IMMEDIATE"))
    current = preview(db, uid, nid)
    if current["token"] != choice.token:
        raise HTTPException(409, "关联记录已变化，请重新查看后再确认")
    task = linked(db, uid, nid)
    if task is not None:
        if choice.action == "keep":
            task.notice_id = None
        elif choice.action == "delete":
            db.delete(task)
        else:
            raise HTTPException(409, "请选择保留或删除待办")
        db.flush()
    db.execute(text("""INSERT OR IGNORE INTO removed_sources(user_id,subscription_id,source_key)
        SELECT user_id,subscription_id,source_key FROM messages
        WHERE user_id=:uid AND notice_id=:nid AND subscription_id IS NOT NULL"""),
        dict(uid=uid,nid=nid))
    db.delete(owned(db, uid, nid))
    db.commit()

