"""Account-scoped support tools. Maintenance access is assigned at server startup."""
import hashlib
import time
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import Field, StringConstraints
from sqlalchemy import select, text

from . import analysis, services, tasks
from .models import Message, Notice
from .schemas import Input

Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class Feedback(Input):
    kind: Literal["误合并", "分类错误", "时间错误", "附件缺失", "其他"]
    description: Note


class Resolution(Input):
    state: Literal["processing", "resolved"]
    response: Note
    previous: Literal["open", "processing"]


def submit(db, uid, data):
    result = db.execute(text("""INSERT INTO feedback(user_id,kind,description,created_at)
        VALUES (:uid,:kind,:description,:now)"""), dict(uid=uid,now=int(time.time()),**data.model_dump()))
    db.commit()
    return {"id":result.lastrowid}


def feedback(db, uid, staff):
    rows = db.execute(text("""SELECT id,kind,description,created_at,state,response
        FROM feedback WHERE user_id=:uid OR :staff=1 ORDER BY id DESC"""),
        dict(uid=uid,staff=staff)).mappings()
    return {"account":uid,"staff":staff,"items":[dict(r) for r in rows]}


def resolve(db, fid, data):
    result = db.execute(text("""UPDATE feedback SET state=:state,response=:response
        WHERE id=:fid AND state=:previous AND state!='resolved'"""),dict(fid=fid,**data.model_dump()))
    if not result.rowcount:
        raise HTTPException(409,"反馈不存在或状态已变化，请刷新")
    db.commit()
    return {"id":fid}


def diagnostics(db, uid, staff, sid, since, until):
    if since < 0 or since >= until or until > 253402300800 or not 0 <= sid < 2**63:
        raise HTTPException(422,"请检查订阅编号和时间范围")
    rows = db.execute(text("""SELECT r.subscription_id AS sid,r.started_at,r.succeeded,r.failed,
        r.error_code, r.user_id=:uid AS own FROM sync_runs r
        WHERE (:staff=1 OR r.user_id=:uid) AND (:sid=0 OR r.subscription_id=:sid)
        AND r.started_at>=:since AND r.started_at<:until
        ORDER BY r.started_at DESC,r.id DESC LIMIT 101"""),
        dict(uid=uid,staff=staff,sid=sid,since=since,until=until)).mappings().all()
    missing = dict(db.execute(text("""SELECT m.subscription_id,count(*) FROM attachments a
        JOIN messages m ON m.id=a.message_id AND m.user_id=a.user_id
        WHERE (:staff=1 OR m.user_id=:uid) AND a.state!='ready'
        GROUP BY m.subscription_id"""),dict(uid=uid,staff=staff)).all())
    reasons = {"bad_row":"消息格式或字段不正确，请修复后重试",
               "wrong_group":"归档与所选订阅不符，请重新选择",
               "conflict":"同一消息编号对应多条不同内容，请核对源文件",
               "invalid_snapshot":"归档格式、群归属或编号冲突，请核对文件",
               "storage_error":"保存失败，请检查存储后重试"}
    return {"more":len(rows)>100,"items":[dict(sid=r.sid,started_at=r.started_at,
        created=r.succeeded,failed_batches=r.failed,missing_now=missing.get(r.sid,0),
        own=bool(r.own),reason=reasons.get(r.error_code,"同步失败") if r.failed else None)
        for r in rows[:100]]}


class Split(Input):
    ids: list[Annotated[int, Field(strict=True,gt=0)]] = Field(min_length=1,max_length=500)
    confirmation: str | None = None


def split(db, uid, nid, data):
    if data.confirmation is not None:
        db.execute(text("BEGIN IMMEDIATE"))
    detail = services.detail(db,uid,nid)
    chosen = set(data.ids)
    if len(chosen)!=len(data.ids) or not chosen < {m.id for m in detail.messages}:
        raise HTTPException(422,"请选中部分消息，原通知至少保留一条")
    move = [m for m in detail.messages if m.id in chosen]
    keep = [m for m in detail.messages if m.id not in chosen]
    token = hashlib.sha256((detail.model_dump_json()+str(sorted(chosen))).encode()).hexdigest()
    if data.confirmation is None:
        return dict(move=move,keep=keep,task=detail.task,confirmation=token)
    if token != data.confirmation:
        raise HTTPException(409,"通知或待办已变化，请重新预览")
    old = tasks.owned(db,uid,nid)
    def title(m):
        return " ".join(m.body.split())[:90] or "群聊附件"
    new = Notice(user_id=uid,title=title(move[0]))
    db.add(new)
    db.flush()
    if detail.messages[0].id in chosen:
        old.title = title(keep[0])
        task = tasks.linked(db,uid,nid)
        if task:
            task.title = old.title
    for msg in db.scalars(select(Message).where(Message.user_id==uid,Message.notice_id==nid)):
        if msg.id in chosen:
            msg.notice_id = new.id
            msg.merge_reason = "手动拆分自通知 #"+str(nid)
        elif msg.id == keep[0].id:
            msg.merge_reason = None
    db.flush()
    analysis.apply(db,old)
    analysis.apply(db,new)
    db.commit()
    return {"id":new.id}
