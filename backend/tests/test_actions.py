import sqlite3
import time

from fastapi.testclient import TestClient
import pytest

from app.main import create_app
from app.analysis import facts
from tests.test_notices import LOGIN, NOTICE, register, client
from tests.test_archive import CHOICE, BASE, row, sync
from tests.test_attachments import payload

N = "/api/notices"
ONE = N+"/1"


def remove(c, action, token=None):
    if token is None:
        token = c.get(ONE+"/deletion").json()["token"]
    return c.request("DELETE",ONE,json=dict(token=token,action=action))


def test_keep_independent_after_restart(tmp_path):
    path = tmp_path/"db"
    with TestClient(create_app(path)) as c:
        register(c)
        c.post(N,json=payload())
        c.post(ONE+"/messages/1/supplements",json={"body":"材料要求"})
        old = c.get(ONE+"/deletion").json()["token"]
        assert c.post(ONE+"/task").json()["id"] == c.post(ONE+"/task").json()["id"]
        assert remove(c,"only",old).status_code == 409
        assert remove(c,"only").status_code == 409
        assert remove(c,"keep").status_code == 204
        assert c.get(ONE).status_code == c.get("/api/attachments/1").status_code == 404
    with TestClient(create_app(path)) as c:
        c.headers["Authorization"]="Bearer "+c.post("/api/login",json=LOGIN).json()["access_token"]
        assert c.get(N).json() == []
        task, = c.get("/api/tasks").json()
        assert task["notice_id"] is None
        for done in [True,False]:
            data = c.patch("/api/tasks/1",json={"done":done}).json()
            assert bool(data["completed_at"]) == done
        with sqlite3.connect(path) as db:
            for table in ["attachments","messages","supplements"]:
                assert db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0


def test_deadline_revision_and_delete(client,tmp_path):
    c = client
    c.post(N,json=NOTICE)
    c.post(ONE+"/task")
    due = int(time.time())+864000
    for t in (due,due+172800):
        result = c.patch(ONE,json=dict(deadline=t,reason="延期")).json()
        assert result["task"]["deadline"] == t
        with sqlite3.connect(tmp_path/"case.db") as db:
            assert db.execute("SELECT count(*) FROM reminders WHERE state='pending'").fetchone()[0] == 3
    assert result["revisions"][0]["old_deadline"] == due
    c.patch("/api/tasks/1",json={"done":True})
    with sqlite3.connect(tmp_path/"case.db") as db:
        assert db.execute("SELECT count(*) FROM reminders WHERE state='pending'").fetchone()[0] == 0
    assert remove(c,"delete").status_code == 204
    assert c.get("/api/tasks").json() == []
    with sqlite3.connect(tmp_path/"case.db") as db:
        for table in ["reminders","revisions"]:
            assert db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0


def test_deleted_archive_stays_deleted(client):
    c=client
    c.post(BASE,json=CHOICE)
    batch=[row(1,"报名通知"),row(2,"报名延期至周日",1793152805)]
    assert sync(c,*batch).json()["merged"] == 1
    assert c.get(ONE).json()["analysis"]["correction"]
    assert remove(c,"only").status_code == 204
    assert sync(c,*batch,row(3,"新通知")).json()["created"] == 1
    assert [item["title"] for item in c.get(N).json()] == ["新通知"]
    register(c,"乙")
    sid=c.post(BASE,json=CHOICE).json()["id"]
    assert sync(c,*batch,sid=sid).json()["created"] == 2


def test_account_boundaries(client):
    c=client
    c.post(N,json=NOTICE)
    c.post(ONE+"/task")
    token=c.get(ONE+"/deletion").json()["token"]
    register(c,"乙")
    assert c.get("/api/tasks").json() == []
    assert c.patch("/api/tasks/1",json={"done":True}).status_code == 404
    assert c.post(ONE+"/task").status_code == c.get(ONE+"/deletion").status_code == 404
    assert remove(c,"delete",token).status_code == 404


def test_grade_and_manual_override(client):
    c=client
    data=c.post(N,json=dict(title="讲座",body="面向2024级，自愿报名。")).json()
    assert data["category"]=="optional" and data["applies"] is None
    for grade in ["2023","2024级"]:
        c.put("/api/me",json=dict(grade=grade))
        assert c.get(ONE).json()["applies"] == grade.startswith("2024")
    c.patch(ONE,json={"applies":False,"category":"info"})
    c.post(ONE+"/messages/1/supplements",json={"body":"请全班提交证明"})
    c.put("/api/me",json=dict(grade="2024"))
    data=c.patch(ONE,json={"reanalyze":True}).json()
    assert data["category"]=="info" and data["applies"] is False
    assert c.get("/api/tasks").json() == []


def test_deadline_is_not_event():
    data=facts("报告",["请全班提交报告，截止2027年3月8日 12:00。活动时间2027年3月9日 15:00。"],"")
    assert data["category"]=="required" and data["candidate"]
    assert len(data["events"])==len(data["deadlines"])==1
    assert facts("",["活动时间2027年3月9日 15:00"],"")["candidate"] is None
    assert facts("",["截止周日"],"")["candidate"] is None
    assert facts("",["截止2027年3月8日 12:00。延期至周日"],"")["conflict"]


def test_delete_after_supplement_requires_new_confirmation(client):
    client.post(ONE.rsplit("/",1)[0],json=NOTICE)
    preview=client.get(ONE+"/deletion").json()
    client.post(ONE+"/messages/1/supplements",json={"body":"补充内容"})
    assert remove(client,"only",preview["token"]).status_code == 409
    assert client.get(ONE+"/deletion").json()["supplements"] == 1
    assert remove(client,"only").status_code == 204
