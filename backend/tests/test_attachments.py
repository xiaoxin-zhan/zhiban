import base64
import sqlite3
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app import attachments
from tests.test_notices import LOGIN, register

PNG = (Path(__file__).resolve().parents[2] / "frontend/logo.png").read_bytes()


def payload(name="课程安排.png", data=PNG):
    return {"title": "课程安排", "attachment": {
        "filename": name, "encoded": base64.b64encode(data).decode()}}


def test_file_only_and_restart(tmp_path):
    path = tmp_path / "test.db"
    with TestClient(create_app(path)) as c:
        register(c)
        response = c.post("/api/notices", json=payload())
        assert response.status_code == 201
        message = response.json()["messages"][0]
        assert message["body"] == ""
        info, = message["attachments"]
        assert info == {"filename": "课程安排.png", "size": len(PNG), "id": 1}
        url = "/api/attachments/1"
        register(c, "乙")
        assert c.get(url).status_code == 404
        c.headers.clear()
        assert c.get(url).status_code == 401
    with TestClient(create_app(path)) as c:
        token = c.post("/api/login", json=LOGIN).json()["access_token"]
        c.headers["Authorization"] = "Bearer " + token
        assert c.get("/api/notices/1").json()["messages"][0] == message
        result = c.get(url)
        assert result.content == PNG
        assert result.headers["content-disposition"].startswith("attachment;")
        assert result.headers["cache-control"] == "no-store"


def test_rejections_and_rollback(tmp_path, monkeypatch):
    path = tmp_path / "test.db"
    with TestClient(create_app(path)) as c:
        register(c)
        for name, content in [("x.jpg", PNG), ("../x.png", PNG), ("x.exe", PNG),
                              ("x.pdf", b""), ("x.xlsx", b"PK\\bad")]:
            assert c.post("/api/notices", json=payload(name, content)).status_code == 422
        invalid = payload()
        invalid["attachment"]["encoded"] = "???"
        assert c.post("/api/notices", json=invalid).status_code == 422

        def failure(*args):
            raise RuntimeError("simulated storage failure")

        monkeypatch.setattr(attachments, "attach", failure)
        with pytest.raises(RuntimeError, match="simulated"):
            c.post("/api/notices", json=payload())
        assert c.get("/api/notices").json() == []
        with sqlite3.connect(path) as db:
            for table in ("messages", "notices", "attachments"):
                assert db.execute(f"SELECT count(*) FROM {table}").fetchone() == (0,)


def test_size_limit(tmp_path):
    with TestClient(create_app(tmp_path / "test.db")) as c:
        register(c)
        data = b"%PDF-".ljust(20 * 1024 * 1024, b" ")
        assert c.post("/api/notices", json=payload("x.pdf", data)).status_code == 201
        assert c.post("/api/notices", json=payload("x.pdf", data+b" ")).status_code == 413
        assert len(c.get("/api/notices").json()) == 1


def test_file_signatures():
    assert attachments.matches_extension(".jpg", b"\xff\xd8\xff")
    for ext, member in [(".docx", "word/document.xml"), (".xlsx", "xl/workbook.xml")]:
        data = BytesIO()
        with ZipFile(data, "w") as archive:
            archive.writestr("[Content_Types].xml", "")
            archive.writestr(member, "")
        assert attachments.matches_extension(ext, data.getvalue())
        other = ".docx" if ext == ".xlsx" else ".xlsx"
        assert not attachments.matches_extension(other, data.getvalue())


def test_v2_preserves_existing_records(tmp_path):
    from app.database import MIGRATIONS
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as db:
        for script in MIGRATIONS[:2]:
            db.executescript(script.read_text(encoding="utf-8-sig"))
        db.executescript("""
            INSERT INTO users(username,password_hash) VALUES ('old','fixture');
            INSERT INTO messages(user_id,source_key,sent_at,body) VALUES (1,'k',1,'original');
            INSERT INTO attachments(user_id,message_id,file_key,filename,state,local_path)
              VALUES(1,1,'k','old.pdf','ready','old.pdf');
        """)
    with TestClient(create_app(path)), sqlite3.connect(path) as db:
        assert db.execute("SELECT local_path,content FROM attachments").fetchone() == ("old.pdf", None)
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("DELETE FROM messages")
        assert not db.execute("SELECT id FROM attachments").fetchall()

