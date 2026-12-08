"""외부 연결 중계 검사: 진짜 uvicorn + 답하지 않는 가짜 연결 서버. 실행: python tests\\test_connect_live.py
연결 요청 4개가 막혀 있어도 방의 다른 요청(/api/state, 파일 보기)은 답한다(성공 기준 4)."""
import _path  # noqa: F401
import http.client
import http.server
import json
import os
import secrets
import socket
import tempfile
import threading
import time
from pathlib import Path

TOKEN = secrets.token_urlsafe(24)
PAGE = (Path(__file__).parent / "fixtures" / "beot_view_1" / "loops.json").read_bytes()
release = threading.Event()
seen, lock = [], threading.Lock()


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        with lock:
            seen.append((self.command, self.path))
        release.wait(120)  # 놓기 전까지 답하지 않는다
        self.send_response(200)
        self.send_header("Content-Length", str(len(PAGE)))
        self.end_headers()
        self.wfile.write(PAGE)


fake = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
fake.daemon_threads = True
threading.Thread(target=fake.serve_forever, daemon=True).start()

tmp = tempfile.mkdtemp()
with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    PORT = s.getsockname()[1]
os.environ.update(ROOM_DB=os.path.join(tmp, "data", "room.db"), ROOM_GIT="local", ROOM_PUBLIC_URL=f"http://127.0.0.1:{PORT}",
                  HOME=os.path.join(tmp, "home"), USERPROFILE=os.path.join(tmp, "home"),
                  ROOM_CONNECTIONS=json.dumps({"fake": {"url": f"http://127.0.0.1:{fake.server_address[1]}", "start": "loops", "token": TOKEN}}))
os.makedirs(os.environ["HOME"])
os.makedirs(os.path.join(tmp, "data"))

import uvicorn

from beot import connect, server

connect.TIMEOUT = 120  # 시험 동안 가짜 연결 서버를 기다리게 한다
server.git.ensure_base()
tok = server.room.init("alice")
srv = uvicorn.Server(uvicorn.Config(server.Bearer(server.mcp.streamable_http_app()), host="127.0.0.1", port=PORT, log_level="warning"))
threading.Thread(target=srv.run, daemon=True).start()
for _ in range(100):
    try:
        socket.create_connection(("127.0.0.1", PORT), timeout=0.2).close()
        break
    except OSError:
        time.sleep(0.1)


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


def call(path, method="GET", timeout=10):
    c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=timeout)
    try:
        c.request(method, path, headers={"Authorization": "Bearer " + tok})
        r = c.getresponse()
        return r.status, r.read()
    finally:
        c.close()


def wait_seen(n):
    end = time.monotonic() + 20
    while time.monotonic() < end:
        with lock:
            if len(seen) >= n:
                return True
        time.sleep(0.05)
    return False


results = []
threads = [threading.Thread(target=lambda m=m: results.append(call("/api/connect/fake/loops?x=1", m, 60))) for m in ("HEAD", "GET", "GET", "GET")]
for t in threads:
    t.start()
check("요청 4개가 가짜 연결 서버에 들어왔다", wait_seen(4))
check("HEAD는 GET으로 중계하고 쿼리는 버린다", all(x == ("GET", "/loops") for x in seen))
r5 = call("/api/connect/fake/loops")
check("5번째 요청은 503", r5[0] == 503 and json.loads(r5[1]) == {"error": "잠시 뒤 다시 읽는다"})
t0 = time.monotonic()
st = call("/api/state")
fl = call("/api/files")
check("막힌 동안 /api/state와 파일 보기가 답한다", st[0] == 200 and json.loads(st[1])["connections"][0]["name"] == "fake" and fl[0] == 200 and time.monotonic() - t0 < 5)
release.set()
for t in threads:
    t.join(30)
check("놓은 뒤 막혔던 요청이 200으로 끝난다(HEAD는 본문 없음)", sorted(r[0] for r in results) == [200] * 4 and sorted(len(r[1]) for r in results) == [0, len(PAGE), len(PAGE), len(PAGE)])
r = call("/api/connect/fake/loops")
check("새 요청은 200이고 원본 바이트 그대로", r == (200, PAGE))
srv.should_exit = True
print("OK: 연결 중계 검사 통과")
