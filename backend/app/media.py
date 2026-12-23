"""Track missing archive files separately from message deduplication."""
from fastapi import HTTPException
from sqlalchemy import select, text

from . import attachments
from .models import Attachment, Message, Subscription


def relative_path(name):
    path = name.replace("\\", "/")
    parts = path.split("/")
    if (len(parts) < 2 or parts[0] != "assets" or len(parts[-1]) > 255 or
            any(not p or p in (".", "..") or ":" in p or "\0" in p for p in parts)):
        return None
    return path


def has_media(row):
    return bool(row.files or row.media_status in ("not_found", "missing", "failed", "unavailable")
                or row.content.strip() in ("[图片]", "[文件]"))


def inventory(db, uid, sid):
    result = {}
    stmt = select(Attachment).join(Message, Attachment.message_id == Message.id).where(
        Message.subscription_id == sid, Message.user_id == uid, Attachment.user_id == uid)
    for item in db.scalars(stmt):
        result.setdefault(item.message_id, {})[item.file_key] = item
    return result


def reconcile(db, uid, message, row, index, pending):
    if not has_media(row):
        return
    slots = index.setdefault(message.id, {})
    paths = list(dict.fromkeys(relative_path(p) for p in row.files))
    paths = [p for p in paths if p]
    if not paths:
        if not slots:
            item = Attachment(user_id=uid, message_id=message.id, file_key="unresolved",
                              filename="待补附件", state="missing")
            db.add(item)
            slots[item.file_key] = item
        return
    for path in paths:
        key = "archive:" + path
        item = slots.get(key)
        if item is None:
            item = slots.pop("unresolved", None)
            if item is None:
                item = Attachment(user_id=uid, message_id=message.id, state="missing")
                db.add(item)
            item.file_key = key
            if item.state == "missing":
                item.filename = path.split("/")[-1]
            slots[key] = item
        if item.state == "missing":
            pending.append((item, path))


def fill(db, uid, aid, upload):
    db.execute(text("BEGIN IMMEDIATE"))
    pair = db.execute(select(Attachment, Subscription).join(
        Message, Message.id == Attachment.message_id).join(
        Subscription, Subscription.id == Message.subscription_id).where(
        Attachment.id == aid, Attachment.user_id == uid, Message.user_id == uid,
        Subscription.user_id == uid)).one_or_none()
    if pair is None:
        raise HTTPException(404, "未找到该附件")
    item, subscription = pair
    if not subscription.enabled:
        raise HTTPException(409, "请先恢复群订阅")
    if item.state != "missing":
        raise HTTPException(409, "附件已存在，请刷新详情")
    if item.file_key != "unresolved" and item.filename != upload.filename:
        raise HTTPException(422, "文件名与归档记录不一致")
    item.content = attachments.decode(upload)
    item.filename = upload.filename
    item.state = "ready"
    db.commit()
    return {"id": aid, "size": len(item.content)}

