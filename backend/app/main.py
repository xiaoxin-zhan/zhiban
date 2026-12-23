from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session, sessionmaker
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import monitor, support, reminders, assistant, deepseek, tasks, archive, attachments, auth, media, schemas, services
from .database import ROOT, build_engine, migrate
from .models import LoginSession, User
from .tray import Tray


def get_session(request: Request):
    with request.app.state.sessions() as db:
        yield db


DB = Annotated[Session, Depends(get_session)]


def current(db: DB, credentials: HTTPAuthorizationCredentials | None = Depends(HTTPBearer(auto_error=False))):
    return auth.authenticate(db, credentials.credentials if credentials else None)


Identity = Annotated[LoginSession, Depends(current)]


def create_app(path: Path, *, serve_frontend: bool = True, maintainer: int = 0) -> FastAPI:
    engine = build_engine(path)
    keys = deepseek.Connections()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        try:
            migrate(engine)
            if maintainer:
                with api.state.sessions() as db:
                    if db.get(User,maintainer) is None:
                        raise RuntimeError("请指定已注册的维护账号编号")
            watcher.worker.start()
            yield
        finally:
            if watcher.worker.is_alive():
                watcher.close()
            tray.stop()
            keys.clear()
            engine.dispose()

    api = FastAPI(title="知办 · 通知中心", version="0.12.0", lifespan=lifespan)
    api.state.keys = keys
    api.state.sessions = sessionmaker(engine, expire_on_commit=False)
    watcher = monitor.Monitor(api.state.sessions)
    api.state.monitor = watcher
    tray = Tray(api.state.sessions)
    api.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])

    @api.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        # 不把原始密码或通知正文回传到错误响应
        return JSONResponse({"detail": "请检查字段格式与长度", "fields": [
            error["loc"] for error in exc.errors()]}, status_code=422)

    @api.middleware("http")
    async def no_cache(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    @api.post("/api/register", status_code=201, response_model=schemas.Access)
    def register(data: schemas.Registration, db: DB):
        return auth.register(db, data)

    @api.post("/api/login", response_model=schemas.Access)
    def login(data: schemas.Credentials, db: DB):
        return auth.login(db, data)

    @api.post("/api/logout", status_code=204)
    def logout(db: DB, identity: Identity):
        watcher.logout(identity)
        tray.stop(identity.digest)
        keys.clear(identity.digest)
        db.delete(identity)
        db.commit()

    @api.get("/api/me", response_model=schemas.Account)
    def profile(db: DB, identity: Identity):
        watcher.resume(identity)
        return auth.account(db, identity.user_id)

    @api.put("/api/me", response_model=schemas.Account)
    def save(data: schemas.Student, db: DB, identity: Identity):
        return auth.account(db, identity.user_id, data)

    @api.post("/api/notices", status_code=201, response_model=schemas.NoticeDetail)
    def submit(data: schemas.NoticeInput, db: DB, identity: Identity):
        return services.import_notice(db, identity.user_id, data)

    @api.get("/api/notices", response_model=list[schemas.NoticeSummary])
    def search(db: DB, identity: Identity, q: str = "",
               tab: Literal["all", "related", "starred", "pending"] = "all"):
        return services.list_notices(db, identity.user_id, q, tab)

    @api.get("/api/attachments/{attachment_id}", response_class=Response)
    def download(attachment_id: int, db: DB, identity: Identity):
        filename, content = attachments.download(db, identity.user_id, attachment_id)
        return Response(content, media_type="application/octet-stream", headers={
            "Content-Disposition": "attachment; filename*=UTF-8''" + quote(filename, safe=""),
            "X-Content-Type-Options": "nosniff",
        })

    @api.get("/api/notices/{notice_id}", response_model=schemas.NoticeDetail)
    def detail(notice_id: int, db: DB, identity: Identity):
        return services.detail(db, identity.user_id, notice_id)

    @api.patch("/api/notices/{notice_id}", response_model=schemas.NoticeDetail)
    def change(notice_id: int, data: schemas.NoticeChange, db: DB, identity: Identity):
        return services.change(db, identity.user_id, notice_id, data)

    @api.post("/api/notices/{notice_id}/messages/{message_id}/supplements",
              status_code=201, response_model=schemas.NoticeDetail)
    def supplement(notice_id: int, message_id: int, data: schemas.SupplementInput,
                   db: DB, identity: Identity):
        return services.supplement(db, identity.user_id, notice_id, message_id, data)

    @api.post("/api/monitor/pick")
    def pick(identity: Identity):
        return watcher.select(identity,monitor.pick_root())

    @api.post("/api/monitor")
    def enable_monitor(data: monitor.Selection, db: DB, identity: Identity):
        return watcher.enable(db,identity,data)

    @api.get("/api/monitor")
    def monitors(db: DB,identity: Identity):
        return [{k:v for k,v in r.items() if k not in ("signature","digest","reviewed")}
                for r in watcher.listing(db,identity.user_id)]

    @api.delete("/api/page-monitor/{sid}",status_code=204)
    def stop_page_monitor(sid: int, db: DB,identity: Identity):
        from sqlalchemy import text
        db.execute(text("""UPDATE monitor_state SET active=0 WHERE user_id=:uid
            AND subscription_id=:sid AND folder IS NULL"""),dict(uid=identity.user_id,sid=sid))
        db.commit()

    @api.delete("/api/monitor/{sid}",status_code=204)
    def stop_monitor(sid: int, db: DB,identity: Identity):
        with watcher.lock:
            archive.owned(db,identity.user_id,sid)
            archive.stop_monitor(db,identity.user_id,sid)
            db.commit()
            watcher.stats.pop((identity.user_id,sid),None)

    @api.get("/api/subscriptions")
    def subscriptions(db: DB, identity: Identity):
        return archive.listing(db, identity.user_id)

    @api.post("/api/subscriptions")
    def subscribe(data: archive.Choice, db: DB, identity: Identity):
        return archive.subscribe(db, identity.user_id, data)

    @api.patch("/api/subscriptions/{sid}")
    def configure(sid: int, data: archive.Settings, db: DB, identity: Identity):
        with watcher.lock:
            result = archive.configure(db, identity.user_id, sid, data)
            if not data.enabled:
                watcher.stats.pop((identity.user_id,sid),None)
            return result

    @api.post("/api/subscriptions/{sid}/sync")
    def sync(sid: int, data: archive.Snapshot, db: DB, identity: Identity):
        return archive.sync(db, identity.user_id, sid, data)

    @api.put("/api/attachments/{aid}/content")
    def fill_attachment(aid: int, data: schemas.Upload, db: DB, identity: Identity):
        return media.fill(db, identity.user_id, aid, data)

    @api.get("/api/feedback")
    def feedback(db: DB, identity: Identity):
        return support.feedback(db,identity.user_id,identity.user_id==maintainer)

    @api.post("/api/feedback",status_code=201)
    def submit_feedback(data: support.Feedback, db: DB, identity: Identity):
        return support.submit(db,identity.user_id,data)

    @api.patch("/api/feedback/{fid}")
    def resolve_feedback(fid: int, data: support.Resolution, db: DB, identity: Identity):
        if identity.user_id != maintainer:
            raise HTTPException(403,"仅维护账号可处理反馈")
        return support.resolve(db,fid,data)

    @api.get("/api/diagnostics")
    def diagnostics(db: DB, identity: Identity, sid: int=0, since: int=0, until: int=253402300800):
        return support.diagnostics(db,identity.user_id,identity.user_id==maintainer,sid,since,until)

    @api.post("/api/notices/{nid}/split")
    def split(nid: int, data: support.Split, db: DB, identity: Identity):
        return support.split(db,identity.user_id,nid,data)

    @api.get("/api/tray")
    def tray_state(identity: Identity):
        return {"enabled":tray.enabled(identity.digest), "available":serve_frontend}

    @api.put("/api/tray")
    def enable_tray(request: Request, identity: Identity):
        if not serve_frontend or not request.scope.get("server"):
            raise HTTPException(409, "请使用合并启动模式")
        tray.start(identity, request.scope["server"][1])
        return tray_state(identity)

    @api.delete("/api/tray")
    def stop_tray(identity: Identity):
        tray.stop(identity.digest)
        return tray_state(identity)

    @api.get("/api/reminders")
    def schedule(db: DB, identity: Identity):
        return reminders.schedule(db, identity.user_id)

    @api.put("/api/tasks/{tid}/reminders")
    def plan(tid: int, data: reminders.Plan, db: DB, identity: Identity):
        return reminders.save(db, identity.user_id, tid, data)

    @api.post("/api/reminders/claim")
    def claim(db: DB, identity: Identity):
        if tray.enabled(identity.digest):
            return []
        return reminders.claim(db, identity.user_id)

    @api.post("/api/reminders/report")
    def report(data: reminders.Report, db: DB, identity: Identity):
        return reminders.report(db, identity.user_id, data)

    @api.get("/api/tasks", response_model=list[schemas.TaskView])
    def list_tasks(db: DB, identity: Identity):
        return tasks.listing(db,identity.user_id)

    @api.post("/api/notices/{nid}/task", response_model=schemas.TaskView)
    def add_task(nid: int, db: DB, identity: Identity):
        return tasks.add(db,identity.user_id,nid)

    @api.patch("/api/tasks/{tid}", response_model=schemas.TaskView)
    def finish_task(tid: int, data: schemas.TaskUpdate, db: DB, identity: Identity):
        return tasks.complete(db,identity.user_id,tid,data.done)

    @api.get("/api/notices/{nid}/deletion")
    def deletion_preview(nid: int, db: DB, identity: Identity):
        return tasks.preview(db,identity.user_id,nid)

    @api.delete("/api/notices/{nid}", status_code=204)
    def remove_notice(nid: int, data: schemas.Removal, db: DB, identity: Identity):
        tasks.remove(db,identity.user_id,nid,data)

    @api.get("/api/overview")
    def dashboard(db: DB, identity: Identity):
        return assistant.overview(db,identity.user_id)

    @api.get("/api/ai/settings")
    def ai_settings(identity: Identity):
        config = keys.get(identity)
        return {"model":config.model if config else None}

    @api.put("/api/ai/settings")
    def ai_connect(data: deepseek.Connection, identity: Identity):
        keys.connect(identity,data)
        return {"model":data.model}

    @api.delete("/api/ai/settings", status_code=204)
    def ai_disconnect(identity: Identity):
        keys.clear(identity.digest)

    @api.post("/api/ai/preview")
    def ai_preview(data: assistant.Query, db: DB, identity: Identity):
        payload, token = assistant.context(db,identity.user_id,data)
        return {"payload":payload,"confirmation":token}

    @api.post("/api/ai/generate")
    def ai_generate(data: assistant.Query, db: DB, identity: Identity):
        payload, token = assistant.context(db,identity.user_id,data)
        if data.confirmation != token:
            raise HTTPException(409, "内容已变更，请重新预览")
        digest = identity.digest
        uid = identity.user_id
        db.expunge(identity)
        db.rollback()
        result = keys.generate(identity,payload)
        if keys.get(identity) is None or db.get(LoginSession,digest) is None:
            raise HTTPException(409, "会话已结束")
        if assistant.context(db,uid,data)[1] != token:
            raise HTTPException(409, "生成期间内容已变更，请重新预览")
        return result

    if not serve_frontend:
        return api

    # Windows 限制读取注册表时，仍能返回正确的脚本和样式类型。
    assets = {"support.js":"text/javascript", "reminders.js": "text/javascript", "ai.js": "text/javascript", "actions.js": "text/javascript", "index.html": "text/html", "app.js": "text/javascript", "archive.js": "text/javascript",
              "api.js": "text/javascript", "style.css": "text/css", "logo.png": "image/png"}

    @api.get("/", include_in_schema=False)
    @api.get("/{filename}", include_in_schema=False)
    def frontend(filename: str = "index.html"):
        if filename not in assets:
            raise HTTPException(404)
        return FileResponse(ROOT / "frontend" / filename, media_type=assets[filename])

    return api


def configured_maintainer():
    import os
    return int(os.environ.get("ZHIBAN_MAINTAINER_ID","0"))


def api_only():
    return create_app(ROOT / "backend/zhiban.db", serve_frontend=False,maintainer=configured_maintainer())


def combined():
    return create_app(ROOT / "backend/zhiban.db",maintainer=configured_maintainer())
