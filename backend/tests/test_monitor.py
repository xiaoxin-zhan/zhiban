import json
import sqlite3
import time

from fastapi.testclient import TestClient

from app.main import create_app
from app.database import MIGRATIONS
from tests.test_notices import LOGIN, register
from tests.test_archive import c, row

M="/api/monitor"
N="/api/notices"


def files(root, *rows):
    root.mkdir(exist_ok=True)
    (root/"status.json").write_text(json.dumps({"group":"学院群"}),encoding="utf8")
    (root/"messages.jsonl").write_text("\n".join(rows),encoding="utf8")


def enable(client):
    item, = client.post(M+"/pick").json()
    return client.post(M,json=dict(token=item["token"],dataset="校园",mode="notice"))


def test_restart_and_recovery(tmp_path,monkeypatch):
    root=tmp_path/"authorized"
    path=tmp_path/"state.db"
    monkeypatch.setattr("app.monitor.pick_root",lambda:root)
    old=row(1,"历史通知",int(time.time())+5)
    files(root,old)
    with TestClient(create_app(path)) as client:
        register(client)
        result=enable(client)
        assert result.status_code==200,result.text
        start=result.json()["started_at"]
        assert client.get(N).json()==[]
        assert enable(client).json()["started_at"]==start
        assert client.get(M).json()[0]["id"]==1
    with sqlite3.connect(path) as con:
        assert con.execute("SELECT count(*) FROM messages").fetchone()==(0,)
    files(root,old,row(2,"离线新增",start+1),row(3,"迟到旧通知",start-1))
    with TestClient(create_app(path)) as client:
        token=client.post("/api/login",json=LOGIN).json()["access_token"]
        client.headers["Authorization"]="Bearer "+token
        client.get("/api/me")
        monitor=client.app.state.monitor
        monitor.poll()
        assert [n["title"] for n in client.get(N).json()]==["离线新增"]
        (root/"messages.jsonl").unlink()
        monitor.poll()
        assert "等待" in client.get(M).json()[0]["state"]
        files(root,row(2,"离线新增",start+1),row(4,"迟到但属于监听期",start))
        monitor.poll()
        monitor.poll()
        assert len(client.get(N).json())==2
        assert client.delete(M+"/1").status_code==204
        files(root,row(5,"停止期间",start+2))
        assert enable(client).json()["created"]==0
        register(client,"乙")
        assert client.get(M).json()==[]
        assert client.delete(M+"/1").status_code==404


def test_worker_and_logout(tmp_path,monkeypatch):
    root=tmp_path/"approved"
    monkeypatch.setattr("app.monitor.pick_root",lambda:root)
    files(root,row(1))
    path=tmp_path/"test.db"
    with TestClient(create_app(path)) as client:
        register(client)
        start=enable(client).json()["started_at"]
        files(root,row(1),row(2,"自动同步",start))
        limit=time.monotonic()+9
        while not client.get(N).json() and time.monotonic()<limit:
            time.sleep(.15)
        assert client.get(N).json()[0]["title"]=="自动同步"
        assert client.post("/api/logout").status_code==204
        files(root,row(3,"退出后",start+1))
        client.app.state.monitor.poll()
        with sqlite3.connect(path) as con:
            assert con.execute("SELECT count(*) FROM messages").fetchone()==(1,)


def test_page_baseline(c):
    endpoint="/api/subscriptions/1/sync"
    def live(*lines):
        return c.post(endpoint,json=dict(live=True,dataset="校园",jsonl="\n".join(lines))).json()
    initial=live(row(1))
    assert initial["created"]==0
    ts=initial["started_at"]
    assert live(row(1),row(2,time=ts*1000),row(3,time=ts-100))["created"]==1
    assert live(row(2,time=ts*1000))["created"]==0
    assert c.delete("/api/page-monitor/1").status_code==204
    assert live(row(4,time=ts+100))["created"]==0


def test_upgrade_hides_existing_group_only(tmp_path):
    path=tmp_path/"old.db"
    with sqlite3.connect(path) as con:
        for migration in MIGRATIONS[:7]:
            con.executescript(migration.read_text(encoding="utf-8-sig"))
        con.execute("INSERT INTO users(username,password_hash) VALUES('old','fake')")
        con.execute("INSERT INTO notices(user_id,title) VALUES(1,'归档历史'),(1,'手动保留')")
        con.execute("INSERT INTO subscriptions(user_id,group_key,group_name,mode) VALUES(1,'[]','群','mixed')")
        con.execute("""INSERT INTO messages(user_id,notice_id,subscription_id,source_key,sent_at,body)
            VALUES(1,1,1,'a',1,'历史'),(1,2,NULL,'b',1,'手动')""")
    with TestClient(create_app(path)),sqlite3.connect(path) as con:
        assert con.execute("SELECT legacy_group FROM notices ORDER BY id").fetchall()==[(1,),(0,)]


def test_selected_group_status_and_retry(tmp_path,monkeypatch):
    root=tmp_path/"exports"
    root.mkdir()
    selected=root/"chosen"
    other=root/"other"
    files(selected,row(1))
    files(other,row(1,conv="R:other"))
    monkeypatch.setattr("app.monitor.pick_root",lambda:root)
    # Drive each cycle explicitly so the worker cannot race file replacements.
    monkeypatch.setattr("app.monitor.Monitor.run",lambda self:None)
    with TestClient(create_app(tmp_path/"state.db")) as client:
        register(client)
        choices=client.post(M+"/pick").json()
        assert len(choices)==2
        token=next(g["token"] for g in choices if g["label"]=="chosen")
        data=dict(token=token,dataset="校园",mode="notice")
        start=client.post(M,json=data).json()["started_at"]
        poll=client.app.state.monitor.poll

        def status():
            group,=client.get(M).json()
            assert group["source"]=="local_jsonl"
            assert str(root) not in str(group)
            return group

        assert status()["last_received_at"] is None
        files(other,row(2,"未选群",start,conv="R:other"))
        files(selected,row(1),row(2,"新增通知",start),row(3,"迟到历史",start-1))
        poll()
        good=status()
        assert good["received"]==1 and good["last_received_at"]>=start
        assert [n["title"] for n in client.get(N).json()]==["新增通知"]
        assert client.post(M,json=data).json()["created"]==0
        assert status()["received"]==1

        for line,reason in [('{"content":"隐私半行',"格式"),
                            (row(9,conv="R:other"),"所选群"),
                            ("","为空")]:
            files(selected,line)
            poll()
            failed=status()
            assert reason in failed["error"] and "隐私半行" not in str(failed)
            assert failed["last_received_at"]==good["last_received_at"]
            assert failed["received"]==1
        files(selected,row(2,"新增通知",start))
        poll()
        assert status()["error"] is None
        assert status()["last_received_at"]==good["last_received_at"]
        files(selected,row(2,"新增通知",start),row(4,"恢复后新增",start+1))
        poll()
        poll()
        assert status()["received"]==2
        assert client.delete(M+"/1").status_code==204
        assert client.post(M,json=data).json()["created"]==0
        assert status()["received"]==0 and status()["last_received_at"] is None

        files(selected,row(5,"再次新增",start+60))
        poll()
        assert status()["received"]==1
        for enabled in (False,True):
            response=client.patch("/api/subscriptions/1",json=dict(enabled=enabled,mode="notice"))
            assert response.status_code==200
        assert client.post(M,json=data).json()["created"]==0
        assert status()["received"]==0 and status()["last_received_at"] is None
