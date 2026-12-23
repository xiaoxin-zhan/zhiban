import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from tests.test_notices import LOGIN, NOTICE, register


URL = "https://example.org/课程?x=%2f&x=2#材料"


def test_link_and_supplement(tmp_path):
    path = tmp_path / "case.db"
    with TestClient(create_app(path, serve_frontend=False)) as c:
        assert c.get("/").status_code == c.get("/app.js").status_code == 404
        register(c)
        r = c.post("/api/notices", json={"title":"报告提交", "source_url":URL})
        assert r.status_code == 201
        msg, = r.json()["messages"]
        assert msg["source_url"] == URL and msg["body"] == ""
        assert c.get("/api/notices").json()[0]["source"] == "链接导入"
        endpoint = "/api/notices/1/messages/1/supplements"
        for body in [" ", "字" * 20001]:
            assert c.post(endpoint, json={"body": body}).status_code == 422
        for body in ["第一段\n下一行", "新的截止时间"]:
            assert c.post(endpoint, json={"body": body}).status_code == 201
        c.post("/api/notices", json=NOTICE)
        assert c.post("/api/notices/2/messages/1/supplements", json={"body":"错配"}).status_code == 404
        register(c, "学生乙")
        assert c.post(endpoint, json={"body":"越权"}).status_code == 404
        assert c.get("/api/notices/1").status_code == 404
        c.headers.clear()
        assert c.post(endpoint, json={"body":"未登录"}).status_code == 401
    with TestClient(create_app(path)) as c:
        c.headers["Authorization"] = "Bearer " + c.post("/api/login", json=LOGIN).json()["access_token"]
        saved, = c.get("/api/notices/1").json()["messages"]
        assert saved["source_url"] == URL and saved["body"] == ""
        assert [s["body"] for s in saved["supplements"]] == ["第一段\n下一行", "新的截止时间"]


@pytest.mark.parametrize("url", ["javascript:alert(1)", "file:///x", "https://a:b@example.org",
                                 "https://", "https:///x", "ftp://example.org", "http://x y"])
def test_reject_invalid_links(tmp_path, url):
    with TestClient(create_app(tmp_path / "case.db")) as c:
        register(c)
        response = c.post("/api/notices", json=dict(NOTICE, source_url=url))
        assert response.status_code == 422
        assert c.get("/api/notices").json() == []

