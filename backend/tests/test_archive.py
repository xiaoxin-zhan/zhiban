import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from tests.test_notices import register

CHOICE = dict(dataset="校园", conv_id="R:example", conversation="学院群", mode="mixed")
BASE = "/api/subscriptions"


def row(key, content="请全班周五前提交报告", time=1793152800, conv="R:example"):
    return json.dumps(dict(local_id=str(key), conv_id=conv, conversation="学院群",
                           sender="示例老师", send_time=time, content=content, files=[]))


def sync(c, *lines, sid=1, dataset="校园"):
    return c.post(f"{BASE}/{sid}/sync", json={"dataset":dataset, "jsonl":"\n".join(lines)})


@pytest.fixture
def c(tmp_path):
    with TestClient(create_app(tmp_path / "db")) as client:
        register(client)
        assert client.post(BASE, json=CHOICE).json()["id"] == 1
        yield client


def test_full_snapshot(c):
    lines = [row(1), row(2, "收到！"), row(1), row(3, "哈哈哈"), row(4, "安排变了",1793152801000)]
    assert sync(c,*lines).json() == dict(total=5, created=2, duplicates=1, filtered=2, changed=0,
                                         merged=0, pending=[], missing=0)
    assert sync(c,*lines, row(5,"迟到消息",1793152700)).json()["created"] == 1
    assert sync(c,row(1,"修改的内容")).json()["changed"] == 1
    assert len(c.get("/api/notices").json()) == 3
    msg = c.get("/api/notices/1").json()["messages"][0]
    assert msg["source"] == "学院群" and msg["sender"] == "示例老师"
    assert msg["body"] == "请全班周五前提交报告"
    assert c.get("/api/notices/2").json()["messages"][0]["sent_at"] == 1793152801


def test_pause_and_resume(c):
    sync(c,row(1))
    for enabled in [False,True]:
        assert c.patch(BASE+"/1",json=dict(enabled=enabled,mode="mixed")).status_code == 200
        assert c.post(BASE,json=CHOICE).json()["enabled"] == enabled
        result = sync(c,row(1),row(2))
        if not enabled:
            assert result.status_code == 409
            assert len(c.get("/api/notices").json()) == 1
        else:
            assert result.json()["created"] == 1
    c.patch(BASE+"/1",json=dict(enabled=True,mode="notice"))
    assert sync(c,row(3,"收到")).json()["created"] == 1


def test_atomic_retry(c,tmp_path):
    for line in ["{", row(2,conv="other"), row(1,"冲突")]:
        assert sync(c,row(1),line).status_code in [409,422]
        assert c.get(BASE).json()[0]["last_success_at"] is None
    with sqlite3.connect(tmp_path/"db") as db:
        db.execute("""CREATE TRIGGER interrupt BEFORE INSERT ON messages WHEN new.source_key='2'
                    BEGIN SELECT RAISE(ABORT,'simulated'); END""")
    assert sync(c,row(1),row(2)).status_code == 503
    assert c.get("/api/notices").json() == []
    with sqlite3.connect(tmp_path/"db") as db:
        assert db.execute("SELECT last_cursor FROM subscriptions").fetchone() == (None,)
        assert db.execute("SELECT sum(failed) FROM sync_runs").fetchone() == (4,)
        db.execute("DROP TRIGGER interrupt")
    assert sync(c,row(1),row(2)).json()["created"] == 2


def test_isolation(c):
    assert sync(c,row(1),dataset="其他").status_code == 409
    sync(c,row(1))
    sid = c.post(BASE,json=dict(CHOICE,dataset="其他")).json()["id"]
    assert sync(c,row(1),dataset="其他",sid=sid).json()["created"] == 1
    register(c,"乙")
    assert c.get(BASE).json() == []
    assert sync(c,row(1)).status_code == 404
    assert c.patch(BASE+"/1",json=dict(enabled=False,mode="mixed")).status_code == 404
    sid = c.post(BASE,json=CHOICE).json()["id"]
    assert sync(c,row(1),sid=sid).json()["created"] == 1
    assert len(c.get("/api/notices").json()) == 1


def test_simultaneous_reads(c):
    with ThreadPoolExecutor(max_workers=2) as pool:
        counts = list(pool.map(lambda _:sync(c,row(1)).json()["created"],range(2)))
    assert sorted(counts) == [0,1]

