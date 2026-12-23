"""Single local Windows tray per API process. No credentials cross the pipe."""
import json
import os
import shutil
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy.exc import SQLAlchemyError

from . import reminders
from .analysis import ZONE
from .models import LoginSession


def read_line(proc):
    watchdog = threading.Timer(12, proc.kill)
    watchdog.start()
    try:
        return proc.stdout.readline().strip()
    finally:
        watchdog.cancel()


class Tray:
    def __init__(self, sessions):
        self.sessions = sessions
        self.lock = threading.RLock()
        self.owner = self.proc = self.stop_event = None

    def enabled(self, digest):
        with self.lock:
            return self.owner == digest and self.proc is not None and self.proc.poll() is None

    def stop(self, digest=None):
        with self.lock:
            if self.proc is None or (digest is not None and digest != self.owner):
                return
            self.stop_event.set()
            proc = self.proc
            self.owner = self.proc = None
            try:
                proc.stdin.close()
                proc.wait(timeout=2)
            except (OSError, subprocess.TimeoutExpired):
                proc.kill()
                proc.wait()
            finally:
                proc.stdout.close()

    def start(self, identity, port):
        if os.name != "nt":
            raise HTTPException(409, "托盘提醒需要 Windows")
        with self.lock:
            if self.enabled(identity.digest):
                return
            if self.proc and self.proc.poll() is None:
                raise HTTPException(409, "请先在托盘菜单中停止已有提醒")
            self.stop()
            shell = shutil.which("pwsh.exe") or "powershell.exe"
            self.stop_event = threading.Event()
            try:
                self.proc = subprocess.Popen(
                    [shell, "-NoProfile", "-STA", "-File", str(Path(__file__).with_name("tray.ps1")), str(port)],
                    creationflags=subprocess.CREATE_NO_WINDOW, stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="ascii")
                if read_line(self.proc) != "ready":
                    raise OSError()
            except (OSError, UnicodeError):
                self.stop()
                raise HTTPException(503, "托盘启动失败，请检查 PowerShell 7 或使用页面提醒") from None
            self.owner = identity.digest
            threading.Thread(target=self.run, args=(self.proc,self.owner,self.stop_event),
                             daemon=True).start()

    def run(self, proc, digest, stop):
        try:
            while not stop.is_set() and proc.poll() is None:
                try:
                    with self.sessions() as db:
                        login = db.get(LoginSession, digest)
                        if not login or login.expires_at <= time.time():
                            return
                        uid = login.user_id
                        events = reminders.claim(db, uid)
                    for event in events:
                        with self.lock:
                            if stop.is_set() or proc.poll() is not None:
                                return
                            with self.sessions() as db:
                                if not reminders.valid(db, uid, event["lease"]):
                                    continue
                            date = datetime.fromtimestamp(event["deadline"], ZONE).strftime("%Y-%m-%d %H:%M")
                            print(json.dumps(dict(task=event["task_id"],date=date)), file=proc.stdin, flush=True)
                            channel = "desktop" if read_line(proc) == "ok" else "failed"
                        with self.sessions() as db:
                            reminders.report(db, uid, reminders.Report(lease=event["lease"],channel=channel))
                except (SQLAlchemyError, HTTPException):
                    pass  # expired lease or temporarily busy database, retry next cycle
                stop.wait(15)
        except OSError:
            pass
        finally:
            with self.lock:
                if self.proc is proc:
                    self.stop()
