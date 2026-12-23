import time
import pytest
from fastapi.testclient import TestClient
from app.main import create_app
from app import reminders
from tests.test_notices import NOTICE, client, register, LOGIN

BASE = "/api/reminders"
PLAN = "/api/tasks/1/reminders"


def setup_task(c):
    c.post("/api/notices", json=NOTICE)
    due = int(time.time()) + 864000
    c.patch("/api/notices/1", json=dict(deadline=due, reason="确认"))
    assert c.post("/api/notices/1/task").status_code in (200,201)
    return due


def clock(monkeypatch, instant):
    from types import SimpleNamespace
    monkeypatch.setattr(reminders, "time", SimpleNamespace(time=lambda: instant))


def claim(c):
    return c.post(BASE+"/claim").json()


def report(c, event, channel="desktop"):
    return c.post(BASE+"/report", json=dict(lease=event["lease"], channel=channel))


def test_wake_and_restart(tmp_path, monkeypatch):
    path = tmp_path/"saved.db"
    with TestClient(create_app(path)) as c:
        register(c)
        due = setup_task(c)
        assert not claim(c)
        clock(monkeypatch, due-100)
        event, = claim(c)
        assert event["fire_at"] == due-7200 and not claim(c)
        assert report(c,event).json()["channel"] == "desktop"
        assert report(c,event).status_code == 409
    with TestClient(create_app(path)) as c:
        token = c.post("/api/login",json=LOGIN).json()["access_token"]
        c.headers["Authorization"] = "Bearer "+token
        assert not claim(c)
        assert len(c.get(BASE).json()["1"]["history"]) == 1


def test_custom_and_isolation(client,monkeypatch):
    c = client
    due = setup_task(c)
    for bad in [[0],[-1],[True],[1.2],list(range(1,10))]:
        assert c.put(PLAN,json=dict(minutes=bad)).status_code == 422
    assert c.put(PLAN,json=dict(minutes=[5,5,60])).json()["minutes"] == [60,5]
    assert c.get(BASE).json()["1"]["upcoming"] == [due-3600,due-300]
    clock(monkeypatch,due-3500)
    event, = claim(c)
    register(c,"乙")
    assert c.get(BASE).json() == {} and not claim(c)
    assert c.put(PLAN,json=dict(minutes=[])).status_code == 404
    assert report(c,event).status_code == 409


def test_retries(client,monkeypatch):
    due = setup_task(client)
    for i in range(3):
        clock(monkeypatch,due-600+90*i)
        event, = claim(client)
        expected = "inbox" if i==2 else "retry"
        assert report(client,event,"failed").json()["channel"] == expected
        assert not claim(client)
    assert client.get(BASE).json()["1"]["history"][0]["attempts"] == 3


@pytest.mark.parametrize("change", ["done","overdue","revised","off"])
def test_cancel(client,monkeypatch,change):
    due = setup_task(client)
    clock(monkeypatch,due-100)
    if change == "overdue":
        clock(monkeypatch,due)
    elif change == "done":
        event, = claim(client)
        client.patch("/api/tasks/1",json={"done":True})
        assert report(client,event).status_code == 409
    elif change == "off":
        client.put(PLAN,json={"minutes":[]})
    else:
        client.patch("/api/notices/1",json=dict(deadline=due+864000,reason="延期"))
    assert not claim(client)
