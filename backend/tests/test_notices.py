import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app

LOGIN = {"username": "甲", "password": "example123"}
NOTICE = {"title": "课程设计报告", "body": "  报告和原型文件\n今晚 20:00 前提交。  "}


def register(client, name="甲"):
    payload = dict(LOGIN, username=name, confirm_password=LOGIN["password"])
    response = client.post("/api/register", json=payload)
    assert response.status_code == 201
    client.headers["Authorization"] = "Bearer " + response.json()["access_token"]


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path / "case.db")) as api:
        register(api)
        yield api


def test_ui(client):
    assert "导入通知" in client.get("/").text
    assert client.get("/logo.png").headers["content-type"] == "image/png"
    assert client.get("/app.js").status_code == 200
    assert client.get("/api/notices").headers["cache-control"] == "no-store"


def test_login_rules(client):
    payload = dict(LOGIN, confirm_password="wrong")
    assert client.post("/api/register", json=payload).status_code == 422
    payload["confirm_password"] = LOGIN["password"]
    assert client.post("/api/register", json=payload).status_code == 409
    assert client.post("/api/register", json=dict(payload, username="  ")).status_code == 422
    response = client.post("/api/login", json=dict(LOGIN, password="abc"))
    assert response.status_code == 422 and "abc" not in response.text
    assert client.post("/api/login", json=dict(LOGIN, password="wrong111")).status_code == 401
    assert client.post("/api/login", json=LOGIN).status_code == 200


def test_logout_revokes_token(client):
    assert client.post("/api/logout").status_code == 204
    assert client.get("/api/me").status_code == 401
    assert client.post("/api/notices", json=NOTICE).status_code == 401
    client.headers.clear()
    assert client.get("/api/notices").status_code == 401


def test_account_isolation(client):
    nid = client.post("/api/notices", json=NOTICE).json()["id"]
    url = f"/api/notices/{nid}"
    client.put("/api/me", json={"nickname": "甲同学"})
    register(client, "乙")
    assert not client.get("/api/me").json()["nickname"]
    for query in ("", "?q=报告", "?tab=pending"):
        assert client.get("/api/notices" + query).json() == []
    assert client.get(url).status_code == 404
    assert client.patch(url, json={"starred": True}).status_code == 404
    assert client.post("/api/notices", json=dict(NOTICE, user_id=1)).status_code == 422


def test_import_survives_restart(tmp_path):
    path = tmp_path / "case.db"
    with TestClient(create_app(path)) as first:
        register(first)
        assert first.put("/api/me", json={"grade": "2024"}).status_code == 200
        response = first.post("/api/notices", json=NOTICE)
        assert response.status_code == 201
        item = response.json()
        assert item["category"] == "pending"
        assert item["source"] == "手动导入"
    with TestClient(create_app(path)) as second:
        token = second.post("/api/login", json=LOGIN).json()["access_token"]
        second.headers["Authorization"] = "Bearer " + token
        assert second.get("/api/me").json()["grade"] == "2024"
        result = second.get(f"/api/notices/{item['id']}")
        assert result.json()["messages"][0]["body"] == NOTICE["body"]


def test_search_and_tabs(client):
    for title in ["报告提交", "讲座报名", "报告补交"]:
        client.post("/api/notices", json={"title": title, "body": "测试"})

    def search(q="", tab="all"):
        rows = client.get("/api/notices", params={"q": q, "tab": tab}).json()
        return [r["title"] for r in rows]

    assert search("报告") == ["报告补交", "报告提交"]
    assert search("%") == []
    assert len(search()) == 3
    client.patch("/api/notices/1", json={"applies": True, "starred": True})
    assert search(tab="related") == search(tab="starred") == ["报告提交"]
    assert search("讲座", "starred") == []
    assert search(tab="pending") == ["报告补交", "讲座报名"]
    client.patch("/api/notices/1", json={"applies": None})
    assert len(search(tab="pending")) == 3


@pytest.mark.parametrize("title,body", [("  ", "内容"), ("标题", "\n "), ("标题", "字"*20001)])
def test_invalid_input_is_not_saved(client, title, body):
    assert client.post("/api/notices", json={"title": title, "body": body}).status_code == 422
    assert client.get("/api/notices").json() == []


def test_limit_and_missing_id(client):
    assert client.post("/api/notices", json={"title": "正文", "body": "字"*20000}).status_code == 201
    assert client.get("/api/notices/999").status_code == 404


def test_preserve_legacy_db(tmp_path):
    path = tmp_path / "legacy.db"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE notices(id INTEGER PRIMARY KEY, body TEXT)")
    before = path.read_bytes()
    with pytest.raises(RuntimeError), TestClient(create_app(path)):
        pass
    assert path.read_bytes() == before


def test_upgrade_v1(tmp_path):
    path = tmp_path / "v1.db"
    with sqlite3.connect(path) as db:
        db.executescript((Path(__file__).resolve().parents[2] / "design/schema.sql").read_text(encoding="utf-8-sig"))
        db.execute("INSERT INTO users(username,password_hash) VALUES ('existing','fixture')")
    with TestClient(create_app(path)), sqlite3.connect(path) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 8
        assert db.execute("SELECT username FROM users").fetchone()[0] == "existing"

