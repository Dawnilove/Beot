"""연결 모듈 검사(가짜 연결 서버). 실행: python tests\\test_connect.py"""
import _path  # noqa: F401
import http.server
import json
import os
import secrets
import socket
import threading
from pathlib import Path

from beot import connect

TOKEN = secrets.token_urlsafe(24)
FIX = Path(__file__).parent / "fixtures" / "beot_view_1"
PAGE = (FIX / "loops.json").read_bytes()
reply = {"code": 200, "body": PAGE}
seen = []


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        seen.append((self.path, dict(self.headers)))
        self.send_response(reply["code"])
        self.send_header("Content-Length", str(len(reply["body"])))
        self.end_headers()
        self.wfile.write(reply["body"])


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
CONN = {"title": "t", "url": f"http://127.0.0.1:{srv.server_address[1]}/api", "start": "loops", "token": TOKEN}


def norm(url, token=TOKEN, **cfg):
    return connect.normalize("fake", {"url": url, "start": "loops", **cfg}, token)


# normalize: 통과
assert norm("http://127.0.0.1:8765") == ({"title": "fake", "url": "http://127.0.0.1:8765", "start": "loops"}, [])
assert norm("http://100.64.1.2:8765/api")[0]["url"] == "http://100.64.1.2:8765/api"
assert norm("http://127.0.0.1:8765/api/")[0]["url"] == "http://127.0.0.1:8765/api"
assert norm("http://127.0.0.1:8765", title="관제")[0]["title"] == "관제"
# normalize: 거부
for bad in ["http://10.0.0.1:8765", "http://0.0.0.0:8765", "https://127.0.0.1:8765", "http://8.8.8.8:8765", "http://localhost:8765",
            "http://[::1]:8765", "http://127.0.0.2:8765", "http://100.128.0.1:8765", "http://127.0.0.1", "http://127.0.0.1:0",
            "http://127.0.0.1:65536", "http://127.0.0.1:8765/api?x=1", "http://127.0.0.1:8765?x", "http://127.0.0.1:8765/#a",
            "http://u:p@127.0.0.1:8765", "http://127.0.0.1:8765/a/../b", None]:
    c, why = norm(bad)
    assert c is None and why, bad
for tok in [None, "", "x" * 15]:
    assert norm("http://127.0.0.1:8765", token=tok)[0] is None
assert connect.normalize("fake", "문자열", TOKEN)[0] is None
assert connect.normalize("fake", {"url": "http://127.0.0.1:8765"}, TOKEN)[0] is None  # start 없음
assert connect.normalize("Fake", {"url": "http://127.0.0.1:8765", "start": "loops"}, TOKEN)[0] is None
assert connect.normalize("a" * 17, {"url": "http://127.0.0.1:8765", "start": "loops"}, TOKEN)[0] is None
assert norm("http://127.0.0.1:8765", title="가" * 41)[0] is None
assert TOKEN not in json.dumps(norm("http://127.0.0.1:8765", token="x")[1])

# check_path
assert connect.check_path("loops") and connect.check_path("loops/L1") and connect.check_path("a" * 120)
for bad in ["..", "a/../b", "a%2e", "a b", "a" * 201, "a" * 121, "a//b", "/a", "a/", "", None]:
    assert not connect.check_path(bad), bad

# load
assert connect.load("") == ({}, [])
c, why = connect.load("{깨짐")
assert c == {} and why
c, why = connect.load(json.dumps({"ok": {"url": "http://127.0.0.1:8765", "start": "loops", "token": TOKEN},
                                  "bad": {"url": "http://10.0.0.1:1", "start": "loops", "token": TOKEN}, "x": 3}))
assert list(c) == ["ok"] and c["ok"]["token"] == TOKEN and len(why) == 2 and TOKEN not in " ".join(why)
assert connect.load("[1]")[0] == {}


def call(path="loops"):
    assert connect.try_acquire()
    return connect.relay(CONN, path)


def failed(r):
    return r[0] == 502 and json.loads(r[1]) == {"error": connect.FAILED} and r[2]


# 200 + schema: 원본 바이트 그대로, 헤더 집합, 프록시 무시
os.environ["HTTP_PROXY"] = "http://127.0.0.1:9"
assert call("loops/L1") == (200, PAGE, None)
path, headers = seen[-1]
assert path == "/api/loops/L1"
assert {k.lower() for k in headers} == {"host", "accept-encoding", "authorization"}, headers
assert headers["Authorization"] == "Bearer " + TOKEN
# 200이지만 규약이 아니다
for body, word in [(b'{"title": "x"}', "전체 토큰"), (json.dumps({"schema": "beot.view/2"}).encode(), "beot.view/2"),
                   (b"<html>", "JSON"), ('{"schema": "beot.view/1"}'.encode("utf-16"), "JSON"),
                   (b'{"schema": "beot.view/1", "x": NaN}', "JSON"), (b'[1]', "schema")]:
    reply.update(code=200, body=body)
    r = call()
    assert failed(r) and word in r[2], (body, r)
reply.update(code=200, body=json.dumps({"schema": "beot.view/1", "title": TOKEN}).encode())
r = call()
assert failed(r) and "토큰" in r[2] and TOKEN not in r[2] and TOKEN.encode() not in r[1]
reply.update(code=200, body=b" " * (connect.MAX_BYTES + 1))
r = call()
assert failed(r) and "넘는다" in r[2]
# 상태 코드별
reply.update(code=404, body=b'{"error": "no loop"}')
r = call()
assert r[0] == 404 and json.loads(r[1]) == {"error": "없는 페이지"} and "no loop" in r[2]
for code in (401, 403):
    reply.update(code=code, body=b'{"error": "forbidden"}')
    r = call()
    assert failed(r) and "연결 토큰·범위·접속 주소" in r[2] and str(code) in r[2]
reply.update(code=500, body=b"x" * 1000)
r = call()
assert failed(r) and "500" in r[2] and len(r[2]) <= 200
# 접속 실패(닫힌 빈 포트)
s = socket.socket()
s.bind(("127.0.0.1", 0))
closed = s.getsockname()[1]
s.close()
assert connect.try_acquire()
r = connect.relay({**CONN, "url": f"http://127.0.0.1:{closed}"}, "loops")
assert failed(r) and "접속 실패" in r[2]
# 로그 글·본문에 토큰이 없다
reply.update(code=403, body=TOKEN.encode())
r = call()
assert TOKEN.encode() not in r[1] and TOKEN not in r[2]
# 세마포어: 4개까지, relay가 놓는다
assert all(connect.try_acquire() for _ in range(4)) and not connect.try_acquire()
for _ in range(4):
    connect._slots.release()
print("ok")
