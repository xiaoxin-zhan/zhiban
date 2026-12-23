import base64
import json

from tests.test_archive import BASE, c, sync
from tests.test_attachments import PNG
from tests.test_notices import register


def line(n, text, dt=0, sender="A", **fields):
    return json.dumps(dict(local_id=str(n), conv_id="R:example", conversation="学院群",
                           content=text, sender="老师", sender_id=sender,
                           send_time=1793152800 + dt, **fields))


def messages(client, nid=1):
    return client.get(f"/api/notices/{nid}").json()["messages"]


def test_multi_part_then_new_topic(c):
    rows = [line(1, "请全班提交软件工程课程报告"), line(2, "文件名用学号加姓名", 5),
            line(3, "本周五晚上八点前提交。", 20), line(4, "附件：课程报告模板.docx", 25,
            files=["assets/template.docx"]), line(5, "体测安排另行通知", 35)]
    result = sync(c, *rows).json()
    assert result["created"] == 5 and result["merged"] == 3
    assert len(c.get("/api/notices").json()) == 2
    assert all(m["merge_reason"] for m in messages(c)[1:])
    assert len(messages(c)) == 4
    assert sync(c, *rows).json()["duplicates"] == 5
    assert len(messages(c, 2)) == 1


def test_boundaries(c):
    sync(c, line(1, "奖学金申请通知"))
    assert sync(c, line(2, "奖学金申请表", 1)).json()["merged"] == 1
    assert sync(c, line(3, "附件：体测模板", 2)).json()["merged"] == 0
    assert sync(c, line(4, "截止明天", 3)).json()["merged"] == 0
    assert sync(c, line(5, "截止明天", 4, sender="B")).json()["merged"] == 0
    assert sync(c, line(6, "文件名用学号", 3600)).json()["merged"] == 0
    assert sync(c, line(7, "附件", 3601, reply_to="unknown")).json()["merged"] == 0


def test_late_reference_retry_and_access(c):
    sync(c, line(1,"奖学金通知"))
    ref = line(2,"[文件]",86400,reply_to="1",media_status="not_found")
    assert sync(c,ref).json()["merged"] == 1
    original = messages(c)[1]
    slot, = original["attachments"]
    assert slot["size"] is None
    arrived = line(2,"[文件]",86400,reply_to="1",files=["assets/表.png","assets/表.png"])
    pending = sync(c,arrived).json()["pending"]
    assert pending == [{"id":slot["id"], "path":"assets/表.png"}]
    url = f"/api/attachments/{slot['id']}"
    data = {"filename":"表.png", "encoded":base64.b64encode(PNG).decode()}
    assert c.put(url+"/content",json=dict(data,encoded="bad")).status_code == 422
    assert c.get(url).status_code == 404
    headers = c.headers.copy()
    register(c, "乙")
    assert c.put(url+"/content",json=data).status_code == 404
    c.headers.update(headers)
    c.patch(BASE+"/1",json={"mode":"mixed","enabled":False})
    assert c.put(url+"/content",json=data).status_code == 409
    c.patch(BASE+"/1",json={"mode":"mixed","enabled":True})
    assert c.put(url+"/content",json=data).status_code == 200
    assert c.put(url+"/content",json=data).status_code == 409
    assert c.get(url).content == PNG
    assert sync(c,arrived).json()["pending"] == []
    assert messages(c)[1]["attachments"] == [dict(id=slot["id"],filename="表.png",size=len(PNG))]


def test_no_filesystem_escape(c):
    for i, path in enumerate(["../file.png", "assets/../../a.png", "D:/file.png", "/assets/f.png"]):
        result = sync(c, line(i, "", files=[path])).json()
        assert result["pending"] == []
    assert messages(c)[0]["attachments"][0]["size"] is None

