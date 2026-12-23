import json

import httpx
import pytest

from tests.test_notices import client, register, NOTICE

SET = "/api/ai/settings"
KEY = "fake-test-secret-only"
CONFIG = {"key": KEY, "model":"deepseek-flash"}
QUERY = {"ids":[1],"mode":"analysis"}


def fake(request):
    assert str(request.url) == "https://api.deepseek.com/chat/completions"
    assert request.headers["authorization"] == "Bearer "+KEY
    data = json.loads(request.content)
    assert data["response_format"] == {"type":"json_object"}
    user = data["messages"][1]["content"]
    if user == "测试连接":
        result = {"ok":True}
    else:
        payload = json.loads(user)
        result = {"items":[{"notice_id":s["notice_id"], "quote":s["texts"][0][:10] if s["texts"]
                            else s["title"],"answer":"示例回答"} for s in payload["sources"]]}
    return httpx.Response(200,json={"choices":[{"finish_reason":"stop",
        "message":{"content":json.dumps(result,ensure_ascii=False)}}]})


def configure(c):
    c.app.state.keys.transport = httpx.MockTransport(fake)
    r = c.put(SET,json=CONFIG)
    assert r.status_code == 200 and KEY not in r.text


def prepare(c, query=QUERY):
    r = c.post("/api/ai/preview",json=query)
    assert r.status_code==200
    return dict(query,confirmation=r.json()["confirmation"])


def test_session_key(client):
    c=client
    configure(c)
    assert c.get(SET).json()=={"model":"deepseek-flash"}
    headers=c.headers.copy()
    register(c,"乙")
    assert c.get(SET).json()=={"model":None}
    c.headers.update(headers)
    assert c.delete(SET).status_code==204
    assert c.get(SET).json()=={"model":None}
    configure(c)
    assert c.post("/api/logout").status_code==204
    assert not c.app.state.keys._values


@pytest.mark.parametrize("status",[401,402,429,503])
def test_api_failure_is_not_app_logout(client,status):
    client.app.state.keys.transport=httpx.MockTransport(lambda req:httpx.Response(status,text=KEY))
    r=client.put(SET,json=CONFIG)
    assert r.status_code==502 and KEY not in r.text
    assert client.get("/api/me").status_code==200
    assert client.get(SET).json()["model"] is None


def test_context_isolation(client):
    c=client
    c.post("/api/notices",json=NOTICE)
    query=prepare(c)
    assert c.post("/api/ai/generate",json=query).status_code==409
    configure(c)
    response=c.post("/api/ai/generate",json=query)
    assert response.json()["items"][0]["notice_id"]==1
    assert c.post("/api/notices/1/messages/1/supplements",json={"body":"更新材料"}).status_code==201
    assert c.post("/api/ai/generate",json=query).status_code==409
    register(c,"乙")
    assert c.post("/api/ai/preview",json=QUERY).status_code==404
    assert c.post("/api/ai/generate",json=query).status_code==404


@pytest.mark.parametrize("content",["  ", "{}", '{"items":[{"notice_id":1,"quote":"无中生有","answer":"答"}]}',
    '{"items":[{"notice_id":8,"quote":"报告","answer":"答"}]}'])
def test_invalid_generation(client,content):
    configure(client)
    client.post("/api/notices",json=NOTICE)
    client.app.state.keys.transport=httpx.MockTransport(lambda req:httpx.Response(200,
        json={"choices":[{"finish_reason":"stop","message":{"content":content}}]}))
    assert client.post("/api/ai/generate",json=prepare(client)).status_code==502


def test_dashboard(client):
    c=client
    c.put("/api/me",json={"interests":["竞赛","讲座","竞赛"]})
    assert c.get("/api/me").json()["interests"]==["竞赛","讲座"]
    c.post("/api/notices",json={"title":"数学竞赛","body":"自愿报名"})
    c.post("/api/notices",json=NOTICE)
    items=c.get("/api/overview").json()["items"]
    assert len(items)==2 and items[1]["interests"]==["竞赛"]
    assert c.get("/api/notices/1").json()["category"]=="optional"
    assert c.get("/api/tasks").json()==[]
    configure(c)
    query=prepare(c,dict(mode="question",question="交什么",ids=[1,2]))
    assert len(c.post("/api/ai/generate",json=query).json()["items"])==2
    register(c,"乙")
    assert c.get("/api/overview").json()["items"]==[]

