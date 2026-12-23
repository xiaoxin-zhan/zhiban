"""Conservative grouping of new records in one account and one subscription."""
import re

WINDOW = 300
TOPICS = ("奖学金", "助学金", "体测", "体检", "选课", "考试", "讲座", "竞赛", "实习",
          "课程报告", "实验报告", "毕业设计", "志愿服务", "宿舍", "缴费", "评优", "运动会")
CONTINUATION = re.compile(
    r"^(?:(?:报名|提交|截止时间)?(?:延期至|延至|改期至|更正为|调整为)|补充[：:]|补发|文件名|命名|请?以学号|材料要求|提交方式|提交地址|截止|截至|"
    r"附件|模板|申请表|\[文件\]|\[图片\]|(?:本?周[一二三四五六日天]|今天|明天|后天).{0,12}前(?:提交|上传|交))"
)


def topics(body):
    return {word for word in TOPICS if word in body}


def choose(row, known, recent):
    """Return a notice id and the explanation shown beside the original text."""
    body = row.content.strip()
    labels = topics(body + " " + " ".join(row.files))
    if row.reply_to:
        target = known.get(row.reply_to)
        if target and target.notice_id and target.sent_at <= row.seconds:
            original = topics(target.body)
            if not labels or not original or labels <= original:
                return target.notice_id, "明确引用同群消息 #" + str(target.id)
        return None, None  # An unresolved reference must never fall back to proximity.
    if not row.sender_id and not row.sender:
        return None, None
    if not (CONTINUATION.search(body) or
            re.search(r"(?:申请表|模板|附件)(?:[.。]|$)", body) or (row.files and not body)):
        return None, None
    candidates = {}
    for message in recent:
        same = (row.sender_id == message.sender_key if row.sender_id or message.sender_key
                else row.sender == message.sender)
        if same and message.notice_id and 0 <= row.seconds - message.sent_at <= WINDOW:
            candidates.setdefault(message.notice_id, set()).update(topics(message.body))
    possible = [nid for nid, old in candidates.items() if not labels or labels <= old]
    if len(possible) != 1:
        return None, None
    return possible[0], "同群同发送人 · 5 分钟内仅一项匹配 · 补充材料或要求"

