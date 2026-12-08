"""A71: pid 파일이 없어도 그 프로젝트 포트의 서버가 이 프로젝트 이름으로 답하면 "켜짐"이다. 실행: python test_room_running.py"""
import _path  # noqa: F401
import json
import socket
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from beot import start

answer = {"project": "alpha"}


class Info(BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps(answer if self.path == "/api/info" else {}).encode()
        self.send_response(200 if self.path == "/api/info" else 404)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


srv = HTTPServer(("127.0.0.1", 0), Info)  # 빈 포트의 가짜 프로젝트 서버(사용자의 프로젝트는 건드리지 않는다)
threading.Thread(target=srv.serve_forever, daemon=True).start()
port = srv.server_address[1]

with socket.socket() as _s:  # 닫힌 빈 포트
    _s.bind(("127.0.0.1", 0))
    closed = _s.getsockname()[1]
home = Path(tempfile.mkdtemp())
a, b, off = home / "alpha", home / "beta", home / "off"
for d, cfg in ((a, {"room": "alpha", "port": port}), (b, {"room": "beta", "port": port}), (off, {"room": "off", "port": closed})):
    d.mkdir()
    (d / start.CONFIG).write_text(json.dumps(cfg), encoding="utf-8")

assert not (a / start.PIDFILE).exists()
assert start.room_running(a), "pid 파일이 없어도 서버가 이 프로젝트 이름으로 답하면 켜짐"
assert not start.room_running(b), "같은 포트의 다른 프로젝트 이름이면 켜짐이 아니다"
answer["project"] = None
assert not start.room_running(a), "이름을 주지 않는 서버(다른 프로그램)는 켜짐이 아니다"
answer["project"] = "alpha"

(a / start.CONFIG).write_text(json.dumps({"room": "alpha", "project": "proj-x", "port": port}), encoding="utf-8")
assert not start.room_running(a)
answer["project"] = "proj-x"
assert start.room_running(a), "project가 있으면 project로 대조한다(서버의 ROOM_PROJECT와 같은 규칙)"

calls = []
real_ans = start._answers_as
start._answers_as = lambda d: calls.append(d) or True
try:
    assert not start.room_running(off) and not calls, "포트가 닫힌 프로젝트는 HTTP를 부르지 않는다"
finally:
    start._answers_as = real_ans

# 끄기: pid 파일이 없어도 이 프로젝트가 답하면 포트 주인을 끈다
real_po, real_kt, real_pn = start._port_owner, start._kill_tree, start._proc_name
killed = []
start._port_owner = lambda p: 4242 if p == port else None
start._proc_name = lambda pid: "beot.exe" if pid == 4242 else None
start._kill_tree = lambda pid: (killed.append(pid), srv.shutdown(), srv.server_close())
try:
    assert start.stop_room(a) == 0 and killed == [4242], killed
    assert (a / start.STOP_REQ).exists(), "감시가 다시 켜지 않게 끄기 표지를 쓴다"
    assert not start.room_running(a)
finally:
    start._port_owner, start._kill_tree, start._proc_name = real_po, real_kt, real_pn
# D16: pid 파일의 번호가 파일을 쓴 뒤 켜진 프로세스(번호 재사용)면 벗으로 보지 않는다
import os
import time
pf = off / start.PIDFILE
pf.write_text(str(os.getpid()))
assert start._pid_name(pf, os.getpid()) == start._proc_name(os.getpid()), "파일보다 먼저 켜진 프로세스는 그대로"
real_ps = start._proc_started
start._proc_started = lambda pid: time.time() + 60  # 파일을 쓴 뒤 켜진 프로세스
try:
    assert start._pid_name(pf, os.getpid()) is None
finally:
    start._proc_started = real_ps
if os.name == "nt":
    assert abs(start._proc_started(os.getpid()) - time.time()) < 600, "실제 생성 시각을 읽는다"
    os.utime(pf, (time.time() - 3600,) * 2)  # 한 시간 전에 쓴 파일: 지금 프로세스는 그 뒤에 켜졌다
    assert start._pid_name(pf, os.getpid()) is None
pf.unlink()
print("test_room_running OK")
