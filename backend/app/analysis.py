"""Deterministic suggestions, always grounded in the supplied text."""
import re
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from .models import Message, Notice, Profile, Supplement

ZONE = timezone(timedelta(hours=8))
DATE = re.compile(r"(?<!\d)(20\d{2})[-年/.](\d{1,2})[-月/.](\d{1,2})日?\s*(\d{1,2})[:：](\d{2})(?!\d)")
DUE = re.compile(r"截止|截至|延期至|延至|改期至|前(?:完成|提交|报名|上传|交)")
EVENT = re.compile(r"活动时间|活动开始|讲座时间|开讲时间|开课时间|举办时间")
CORRECTION = re.compile(r"延期至|延至|更正|改为|改期至|调整为")
GRADE = re.compile(r"(?<!\d)(20\d{2})\s*级")


def classify(content):
    optional = re.search(r"自愿|自选|感兴趣|欢迎报名|可自行报名|非强制", content)
    required = re.search(r"必须|务必|均需|须在|请(?:全班|全体|各位).{0,32}(?:提交|上传|填写|完成)", content)
    info = re.search(r"仅供参考|仅需知悉|无需办理|无需操作|请知悉", content)
    types = [k for k, match in (("required",required),("optional",optional),("info",info)) if match]
    return types[0] if len(types) == 1 else "pending"


def grade_match(content, grade):
    grades = set(GRADE.findall(content))
    mine = re.search(r"20\d{2}", grade or "")
    if not mine or len(grades) != 1 or re.search(r"除|以外|及以上|及以下|专业|学院|\d班|至\d|20\d{2}[-、~]", content):
        return None
    return mine[0] in grades


def facts(title, texts, grade):
    # Archive titles may be a truncated copy of the original message.
    content = "\n".join(texts if texts and " ".join(texts[0].split()).startswith(title)
                        else [title, *texts])
    chunks = [s.strip() for s in re.split(r"[\n。；;，,]",content) if s.strip()]
    def matching(pattern):
        return list(dict.fromkeys(s for s in chunks if re.search(pattern,s)))[:4]

    deadlines = matching(DUE)
    times = set()
    for s in deadlines:
        for m in DATE.finditer(s):
            try:
                times.add(int(datetime(*map(int,m.groups()),tzinfo=ZONE).timestamp()))
            except ValueError:
                pass
    candidate = next(iter(times)) if len(times) == 1 and len(deadlines) == 1 and not EVENT.search(deadlines[0]) else None
    return dict(category=classify(content), applies=grade_match(content,grade),
                audience=matching(r"面向|适用对象|全班|全体|20\d{2}\s*级"),
                actions=matching(r"提交|参加|报名|填写|上传|办理|领取"),
                materials=matching(r"材料|申请表|成绩单|证明|证件|照片|报告|附件"),
                deadlines=deadlines, events=matching(EVENT),
                entrances=list(dict.fromkeys(re.findall(r"https?://[^\s，。；、<>]+",content)))[:5],
                candidate=candidate, correction=any(CORRECTION.search(s) for s in deadlines),
                conflict=len(times)>1 or len(deadlines)>1)


def analyze(db, item):
    uid = item.user_id
    messages = db.scalars(select(Message).where(Message.user_id==uid,
        Message.notice_id==item.id).order_by(Message.sent_at,Message.id)).all()
    additions = db.scalars(select(Supplement.body).join(Message,Supplement.message_id==Message.id)
        .where(Supplement.user_id==uid,Message.user_id==uid,Message.notice_id==item.id)
        .order_by(Supplement.id)).all()
    profile = db.get(Profile,uid)
    texts = [value for m in messages for value in (m.body,m.source_url) if value]
    return facts(item.title, [*texts,*additions], profile.grade if profile else None)


def apply(db, item):
    result = analyze(db,item)
    if not item.manual_category:
        item.category = result["category"]
    if not item.manually_classified:
        item.applies = result["applies"]
    return result


def refresh_profile(db,uid):
    for item in db.scalars(select(Notice).where(Notice.user_id==uid,Notice.manually_classified.is_(False))):
        apply(db,item)

