"""Consume approved local group exports. Never access the messaging client's database."""
import hashlib
import logging
import base64
import json
import os
import secrets
import subprocess
import sys
import threading
import time
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import text

from . import archive, media
from .attachments import MAX_BYTES
from .models import LoginSession
from .schemas import Input, Upload


class Selection(Input):
    token: str
    dataset: archive.Key
    mode: archive.Mode


def pick_root():
    if os.name != "nt":
        raise HTTPException(409, "后台选目录需要 Windows 本机服务")
    script = """import tkinter as tk
from tkinter.filedialog import askdirectory
root=tk.Tk()
root.withdraw()
root.attributes('-topmost',True)
print(askdirectory(parent=root,title='知办 · 仅选择经授权的群归档根目录',mustexist=True))
root.destroy()"""
    try:
        value = subprocess.run([sys.executable,"-I","-X","utf8","-c",script],
            stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,encoding="utf8",
            timeout=120,check=True,creationflags=subprocess.CREATE_NO_WINDOW).stdout.strip()
    except (OSError,subprocess.SubprocessError):
        raise HTTPException(503,"本机目录选择器不可用，请使用页面监听") from None
    return Path(value).resolve() if value else None


def safe_file(folder, name, limit):
    path = (folder/name).resolve(strict=True)
    if not path.is_relative_to(folder) or not path.is_file() or path.stat().st_size>limit:
        raise ValueError()
    return path


def group_name(folder):
    status = safe_file(folder,'status.json',262144)
    name = json.loads(status.read_text(encoding="utf-8-sig"))["group"]
    if not isinstance(name,str) or not name.strip():
        raise ValueError()
    return name.strip()


def catalog(root):
    paths = [root]
    for path in root.iterdir():
        if not path.is_dir() or path.resolve()!=path or path.name=='assets':
            continue
        if path.name=='conversations':
            paths.extend(p for p in path.iterdir() if p.is_dir() and p.resolve()==p)
        else:
            paths.append(path)
    result = {}
    for folder in paths:
        try:
            result[secrets.token_hex(16)] = (folder,group_name(folder))
        except (ValueError,OSError,KeyError,TypeError):
            continue
    return result


def snapshot(folder, name, dataset):
    if folder.resolve()!=folder or group_name(folder)!=name:
        raise ValueError()
    file = safe_file(folder,"messages.jsonl",16*1024*1024)
    raw = file.read_text(encoding="utf-8-sig")
    return archive.Snapshot(dataset=dataset,jsonl=raw,live=True),int(file.stat().st_mtime)


def fill(db, uid, folder, slots):
    count=0
    for slot in slots:
        try:
            file=safe_file(folder,slot["path"],MAX_BYTES)
            if not file.is_relative_to(folder/"assets"):
                continue
            media.fill(db,uid,slot["id"],Upload(filename=file.name,
                encoded=base64.b64encode(file.read_bytes()).decode()))
            count+=1
        except (ValueError,OSError,HTTPException):
            db.rollback()
    return count


def failure_reason(exc):
    # Never send raw exceptions (paths, message text or database values) to the page.
    if isinstance(exc, FileNotFoundError):
        return "找不到目录或归档文件，请检查导出位置"
    if isinstance(exc, PermissionError):
        return "无法读取归档，请检查目录权限"
    if isinstance(exc, OSError):
        return "读取失败，请检查磁盘和归档目录"
    if isinstance(exc, archive.SnapshotError):
        return {"bad_row": "消息行格式错误，文件可能尚未写完",
                "wrong_group": "消息不属于所选群，请核对导出目录",
                "conflict": "同一消息编号对应多条不同内容"}.get(exc.code, "消息校验失败")
    if isinstance(exc, HTTPException) and exc.status_code == 422:
        return "归档为空，请等待上游导出消息"
    if isinstance(exc, (ValueError, KeyError, TypeError)):
        return "请检查群信息、文件格式及 16 MiB 大小限制"
    return "同步失败，请查看同步诊断"


class Monitor:
    def __init__(self,sessions):
        self.sessions=sessions
        self.lock=threading.RLock()
        self.shutdown=threading.Event()
        self.wake=threading.Event()
        self.users={}
        self.options={}
        self.stats={}
        self.worker=threading.Thread(target=self.run,daemon=True)

    def resume(self,identity):
        with self.lock:
            if self.users.get(identity.user_id)!=identity.digest:
                self.stats={k:v for k,v in self.stats.items() if k[0]!=identity.user_id}
            self.users[identity.user_id]=identity.digest
        self.wake.set()

    def logout(self,identity):
        with self.lock:
            self.users.pop(identity.user_id,None)
            self.options.pop(identity.digest,None)

    def select(self,identity,root):
        result=catalog(root) if root else {}
        with self.lock:
            self.options[identity.digest]=result
        return [dict(token=k,name=name,label=folder.name) for k,(folder,name) in result.items()]

    def enable(self,db,identity,data):
        uid=identity.user_id
        with self.lock:
            pair=self.options.get(identity.digest,{}).get(data.token)
            if not pair:
                raise HTTPException(409,"请重新选择授权目录")
            folder,name=pair
            try:
                snap,modified=snapshot(folder,name,data.dataset)
                first=archive.Row.model_validate_json(next(l for l in snap.jsonl.splitlines() if l.strip()))
                if not first.conv_id.startswith("R:") or first.conversation!=name:
                    raise ValueError()
                choice=archive.Choice(dataset=data.dataset,conv_id=first.conv_id,
                                      conversation=name,mode=data.mode)
                archive.parse(snap,archive.group_key(data.dataset,first.conv_id))
            except (ValueError,KeyError,TypeError,StopIteration,OSError):
                raise HTTPException(422,"无法确认群归属或快照为空，请检查归档") from None
            sub=archive.subscribe(db,uid,choice)
            sid=sub["id"]
            result=archive.sync(db,uid,sid,snap,folder=str(folder))
            self.resume(identity)
            now=int(time.time())
            old=self.stats.get((uid,sid),{})
            created=result["created"]
            self.stats[uid,sid]=dict(state="已核对归档",modified=modified,
                received=old.get("received",0)+created,updates=old.get("updates",0)+created,
                checked=now,last_received_at=now if created else old.get("last_received_at"),
                error=None)
            return {"id":sid,"started_at":result["started_at"],"created":result["created"]}

    def listing(self,db,uid):
        rows=db.execute(text("""SELECT s.id,s.group_name,m.started_at FROM monitor_state m
            JOIN subscriptions s ON s.id=m.subscription_id AND s.user_id=m.user_id
            WHERE m.user_id=:uid AND m.active=1 AND m.folder IS NOT NULL AND s.enabled=1"""),
            dict(uid=uid))
        with self.lock:
            return [dict(id=r.id,name=r.group_name,started_at=r.started_at,
                source="local_jsonl",
                **self.stats.get((uid,r.id),dict(state="等待检查",last_received_at=None,error=None)))
                for r in rows]

    def check(self,db,uid,row):
        folder=Path(row.folder)
        key=(uid,row.id)
        old=self.stats.get(key,{})
        now=int(time.time())
        try:
            if folder.resolve()!=folder or group_name(folder)!=row.group_name:
                raise ValueError()
            p=safe_file(folder,"messages.jsonl",16*1024*1024)
            st=p.stat()
            signature=f"{st.st_mtime_ns}-{st.st_size}"
            if old.get("signature")==signature and now-old["reviewed"]<30:
                old["checked"]=now
                return
            snap,modified=snapshot(folder,row.group_name,json.loads(row.group_key)[0])
            digest=hashlib.sha256(snap.jsonl.encode()).hexdigest()
            created=filled=0
            if digest!=old.get("digest") or old.get("pending"):
                result=archive.sync(db,uid,row.id,snap,folder=row.folder,expected_start=row.started_at)
                created=result["created"]
                filled=fill(db,uid,folder,result["pending"])
                pending=len(result["pending"])>filled
            else:
                pending=False
            self.stats[key]=dict(state="检查归档中",checked=now,modified=modified,reviewed=now,
                last_received_at=int(time.time()) if created else old.get("last_received_at"),error=None,
                signature=signature,digest=digest,pending=pending,
                received=old.get("received",0)+created,updates=old.get("updates",0)+created+filled)
        except Exception as exc:
            db.rollback()
            self.stats[key]=dict(state="等待归档恢复" if isinstance(exc,OSError) else "归档校验或同步失败，将重试",
                checked=now,modified=old.get("modified"),error=failure_reason(exc),
                last_received_at=old.get("last_received_at"),
                received=old.get("received",0),updates=old.get("updates",0))

    def poll(self):
        with self.lock:
            owners=list(self.users.items())
        for uid,digest in owners:
            with self.sessions() as db:
                targets=db.execute(text("""SELECT s.id,s.group_name,s.group_key,m.folder,m.started_at
                    FROM monitor_state m JOIN subscriptions s ON s.id=m.subscription_id AND s.user_id=m.user_id
                    WHERE m.user_id=:uid AND m.active=1 AND m.folder IS NOT NULL AND s.enabled=1"""),
                    dict(uid=uid)).all()
            for row in targets:
                with self.lock,self.sessions() as db:
                    if self.shutdown.is_set() or self.users.get(uid)!=digest:
                        break
                    session=db.get(LoginSession,digest)
                    if not session or session.expires_at<=time.time():
                        self.users.pop(uid,None)
                        break
                    if db.scalar(text("""SELECT 1 FROM monitor_state WHERE user_id=:uid AND
                            subscription_id=:sid AND active=1 AND folder=:path AND started_at=:start"""),
                            dict(uid=uid,sid=row.id,path=row.folder,start=row.started_at)):
                        self.check(db,uid,row)

    def run(self):
        while not self.shutdown.is_set():
            self.wake.clear()
            try:
                self.poll()
            except Exception:
                # A temporary database failure must not terminate monitoring.
                logging.getLogger(__name__).warning("Monitor cycle failed; retrying")
            self.wake.wait(3)

    def close(self):
        self.shutdown.set()
        self.wake.set()
        self.worker.join()
