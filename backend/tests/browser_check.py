"""Run both development and bundled modes against isolated temporary databases."""
import json
from unittest.mock import patch
import socket
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import httpx
import uvicorn
from tests.test_ai import fake
from app.main import create_app
from app.database import ROOT


def exercise(path, split):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        url = f"http://127.0.0.1:{port}"
        app = create_app(path, serve_frontend=not split)
        app.state.keys.transport = httpx.MockTransport(fake)
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]})
        thread.start()
        frontend = None
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(.1)
            else:
                raise RuntimeError("测试服务未就绪")
            if split:
                frontend = subprocess.Popen(
                    ["node", str(ROOT / "frontend/dev.mjs"), "0", str(port)],
                    stdout=subprocess.PIPE, text=True)
                url = frontend.stdout.readline().strip()
            print("mode:", "split" if split else "combined", flush=True)
            folder=path.parent/("approved-"+str(split))
            folder.mkdir()
            (folder/"status.json").write_text(json.dumps(dict(group="后台验收群")),encoding="utf8")
            (folder/"messages.jsonl").write_text(json.dumps(dict(conv_id="R:background",
                conversation="后台验收群",local_id="old",send_time=1700000000,content="历史不应出现")),encoding="utf8")
            with patch("app.monitor.pick_root",return_value=folder.resolve()):
                subprocess.run(["node", str(Path(__file__).with_name("browser.cjs")), url, str(folder/"messages.jsonl")],
                               check=True, timeout=180)
        finally:
            if frontend:
                frontend.terminate()
                frontend.wait(timeout=5)
                frontend.stdout.close()
            server.should_exit = True
            thread.join()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        for split in (False, True):
            exercise(Path(folder) / f"browser-{split}.db", split)

