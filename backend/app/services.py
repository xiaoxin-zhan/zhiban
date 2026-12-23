import time
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import and_, case, func, select, text

from . import attachments, analysis, tasks
from .tasks import owned
from .models import Message, Notice, Subscription, Supplement
from .schemas import Evidence, NoticeChange, NoticeDetail, NoticeInput, NoticeSummary, SupplementInfo


def summary(item, source):
    return NoticeSummary(id=item.id, title=item.title, category=item.category,
                         starred=item.starred, applies=item.applies, source=source)


def sources(uid):
    return select(Message, Subscription.group_name).outerjoin(
        Subscription, and_(Subscription.id == Message.subscription_id, Subscription.user_id == uid)
    ).where(Message.user_id == uid).order_by(Message.sent_at, Message.id)


def detail(db, uid, nid):
    item = owned(db, uid, nid)
    rows = db.execute(sources(uid).where(Message.notice_id == nid))
    files = attachments.metadata(db, uid, nid)
    additions = {}
    stmt = select(Supplement).join(Message, Supplement.message_id == Message.id).where(
        Supplement.user_id == uid, Message.user_id == uid, Message.notice_id == nid
    ).order_by(Supplement.id)
    for record in db.scalars(stmt):
        additions.setdefault(record.message_id, []).append(SupplementInfo(
            id=record.id, body=record.body, created_at=record.created_at))
    texts = [Evidence(id=m.id, attachments=files.get(m.id, []), source_url=m.source_url,
                      supplements=additions.get(m.id, []), merge_reason=m.merge_reason,
                      source=group or ("链接导入" if m.source_url else "手动导入"),
                      sender=m.sender, sent_at=m.sent_at, body=m.body)
             for m, group in rows]
    info = summary(item, texts[0].source if texts else "暂无来源")
    history = db.execute(text("""SELECT old_deadline,new_deadline,changed_at,reason
        FROM revisions WHERE user_id=:uid AND notice_id=:nid ORDER BY id DESC"""),
        dict(uid=uid,nid=nid)).mappings()
    return NoticeDetail(**info.model_dump(), messages=texts, task=tasks.linked(db,uid,nid),
                        deadline=item.deadline, analysis=analysis.analyze(db,item),
                        revisions=[dict(entry) for entry in history])


def import_notice(db, uid, data: NoticeInput):
    content = attachments.decode(data.attachment) if data.attachment else None
    item = Notice(title=data.title.strip(), user_id=uid)
    db.add(item)
    db.flush()  # 取得通知编号，原文与通知在同一事务中保存
    message = Message(user_id=uid, notice_id=item.id, source_key=uuid4().hex,
                      sent_at=int(time.time()), body=data.body, source_url=data.source_url)
    db.add(message)
    if content is not None:
        db.flush()
        attachments.attach(db, uid, message.id, data.attachment.filename, content)
    analysis.apply(db,item)
    db.commit()
    return detail(db, uid, item.id)


def supplement(db, uid, nid, mid, data):
    message = db.scalar(select(Message).where(
        Message.user_id == uid, Message.notice_id == nid, Message.id == mid))
    if message is None:
        raise HTTPException(404, "未找到该通知的来源消息")
    db.add(Supplement(user_id=uid, message_id=mid, body=data.body, created_at=int(time.time())))
    analysis.apply(db,owned(db,uid,nid))
    db.commit()
    return detail(db, uid, nid)


def list_notices(db, uid, q, tab):
    manual = case((Message.source_url.is_not(None), "链接导入"), else_="手动导入")
    source = select(func.coalesce(Subscription.group_name, manual)).select_from(Message).outerjoin(
        Subscription, and_(Subscription.id == Message.subscription_id, Subscription.user_id == uid)
    ).where(Message.user_id == uid, Message.notice_id == Notice.id).order_by(
        Message.sent_at, Message.id).limit(1).scalar_subquery()
    stmt = select(Notice, source).where(Notice.user_id == uid, Notice.legacy_group.is_(False)).order_by(Notice.id.desc())
    if q.strip():
        stmt = stmt.where(Notice.title.contains(q.strip(), autoescape=True))
    if tab == "related":
        stmt = stmt.where(Notice.applies.is_(True))
    elif tab == "starred":
        stmt = stmt.where(Notice.starred.is_(True))
    elif tab == "pending":
        stmt = stmt.where(Notice.applies.is_(None))
    return [summary(item, group or "暂无来源") for item, group in db.execute(stmt)]


def change(db, uid, nid, data: NoticeChange):
    item = owned(db, uid, nid)
    if data.reanalyze:
        analysis.apply(db,item)
    if data.category is not None:
        item.category = data.category
        item.manual_category = True
    if "deadline" in data.model_fields_set:
        tasks.correct(db,item,data.deadline,data.reason.strip() or "人工核对")
    if data.starred is not None:
        item.starred = data.starred
    if "applies" in data.model_fields_set:
        item.applies = data.applies
        item.manually_classified = True
    db.commit()
    return detail(db, uid, nid)
