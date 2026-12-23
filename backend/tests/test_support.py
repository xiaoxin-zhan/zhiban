import pytest
from fastapi.testclient import TestClient
from app.main import create_app
from tests.test_archive import c, sync
from tests.test_grouping import line, messages
from tests.test_notices import register, LOGIN

F = "/api/feedback"
D = "/api/diagnostics"
S = "/api/notices/1/split"


def test_feedback_access(c,tmp_path):
    assert c.post(F,json=dict(kind="其他",description="   ")).status_code==422
    assert c.post(F,json=dict(kind="误合并",description="请核实")).json()=={"id":1}
    change = dict(previous="open",state="processing",response="已受理")
    assert c.patch(F+"/1",json=change).status_code==403
    register(c,"乙")
    assert c.get(F).json()["items"]==[]
    with TestClient(create_app(tmp_path/"db",maintainer=2)) as admin:
        admin.headers.update(c.headers)
        assert admin.get(F).json()["staff"]
        assert admin.patch(F+"/1",json=change).status_code==200
        assert admin.patch(F+"/1",json=change).status_code==409
        change.update(previous="processing",state="resolved",response="已核实")
        assert admin.patch(F+"/1",json=change).status_code==200
    c.headers["Authorization"]="Bearer "+c.post("/api/login",json=LOGIN).json()["access_token"]
    assert c.get(F).json()["items"][0]["response"]=="已核实"


def test_unregistered_staff(tmp_path):
    with pytest.raises(RuntimeError),TestClient(create_app(tmp_path/"db",maintainer=42)):
        pass


def test_diagnostics(c):
    row=line(1,"不要显示原文")
    assert sync(c,row).status_code==200
    assert sync(c,row,"bad").status_code==422
    assert sync(c,row).json()["duplicates"]==1
    r=c.get(D+"?sid=1")
    assert "字段不正确" in r.text
    assert "不要显示" not in r.text and "学院群" not in r.text
    assert [i["failed_batches"] for i in r.json()["items"]]==[0,1,0]
    assert not c.get(D+"?until=1").json()["items"]
    assert not c.get(D+"?sid=2").json()["items"]
    register(c,"乙")
    assert not c.get(D).json()["items"]


def test_split(c):
    rows=[line(1,"请全班提交软件工程课程报告"),line(2,"文件名用学号加姓名",5,
          files=["assets/template.docx"])]
    assert sync(c,*rows).json()["merged"]==1
    c.post("/api/notices/1/task")
    for ids in [[1,2],[2,2],[99],[]]:
        assert c.post(S,json=dict(ids=ids)).status_code==422
    preview=c.post(S,json=dict(ids=[2])).json()
    assert preview["move"][0]["attachments"] and len(messages(c))==2
    c.post("/api/notices/1/messages/2/supplements",json={"body":"补录材料"})
    stale=dict(ids=[2],confirmation=preview["confirmation"])
    assert c.post(S,json=stale).status_code==409
    token=c.post(S,json=dict(ids=[2])).json()["confirmation"]
    assert c.post(S,json=dict(ids=[2],confirmation=token)).json()=={"id":2}
    assert messages(c,2)[0]["supplements"][0]["body"]=="补录材料"
    assert messages(c,2)[0]["attachments"]==preview["move"][0]["attachments"]
    assert len(messages(c))==1 and c.get("/api/tasks").json()[0]["notice_id"]==1
    assert sync(c,*rows).json()["duplicates"]==2 and len(messages(c))==1
    register(c,"乙")
    assert c.post(S,json=dict(ids=[1])).status_code==404
