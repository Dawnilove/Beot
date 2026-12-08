"""A102 · M4 R-3: DB 잠금이 대기 시간을 넘으면 500이 아니라 503 "잠시 뒤 다시"다. 실행: python test_db_busy.py"""
import _path  # noqa: F401
import os
import sqlite3
import tempfile
from types import SimpleNamespace

os.environ["ROOM_DB"] = os.path.join(tempfile.mkdtemp(), "room.db")  # server.py가 읽기 전에 정한다

from starlette.testclient import TestClient

from beot import room as roommod
from beot import server
from _human import human

server.room.init("alice")
tok = human(server.room, "alice", token=True)[1]
c = TestClient(server.Bearer(server.mcp.streamable_http_app()))
H = {"Authorization": f"Bearer {tok}"}
assert roommod.DB_TIMEOUT == 15
roommod.DB_TIMEOUT = 0.2  # 시험은 대기를 줄인다

lock = sqlite3.connect(os.environ["ROOM_DB"], isolation_level=None)
lock.execute("BEGIN IMMEDIATE")  # 다른 연결이 쓰기 잠금을 쥔 상태(M4 시험 4 ①)
try:
    r = c.post("/api/call/task_create", headers=H, json={"title": "잠긴 동안"})
    assert r.status_code == 503 and r.json() == {"error": server.BUSY, "retry": True}, (r.status_code, r.text)
finally:
    lock.execute("ROLLBACK")
    lock.close()
r = c.post("/api/call/task_create", headers=H, json={"title": "풀린 뒤"})
assert r.status_code == 200, r.text

# 인증을 지난 뒤 동작 안에서 잠금이 나도 503(api_call). 잠금이 아닌 DB 오류는 500 그대로
real_fn = server.API["task_create"]
try:
    def raiser(msg):
        def f(me, **a):
            raise sqlite3.OperationalError(msg)
        return f
    server.API["task_create"] = raiser("database is locked")
    r = c.post("/api/call/task_create", headers=H, json={"title": "x"})
    assert r.status_code == 503 and r.json()["retry"] is True, r.text
    server.API["task_create"] = raiser("no such table: x")
    assert TestClient(server.Bearer(server.mcp.streamable_http_app()), raise_server_exceptions=False).post("/api/call/task_create", headers=H, json={"title": "x"}).status_code == 500
finally:
    server.API["task_create"] = real_fn

# MCP 도구 경로는 HTTP 상태를 줄 수 없다: 같은 글의 ValueError
ctx = SimpleNamespace(request_context=SimpleNamespace(request=SimpleNamespace(headers={"authorization": "Bearer x"}, client=SimpleNamespace(host="127.0.0.1"))))
real_auth = server.room.auth
server.room.auth = lambda *a, **k: SimpleNamespace(name="alice", role="owner")
real_guard = server._section_guard
server._section_guard = lambda *a: None
try:
    def locked(actor):
        raise sqlite3.OperationalError("database is locked")

    def broken(actor):
        raise sqlite3.OperationalError("no such table: x")
    try:
        server._call(ctx, locked)
        raise AssertionError("ValueError가 나야 한다")
    except ValueError as e:
        assert str(e) == server.BUSY
    try:
        server._call(ctx, broken)
        raise AssertionError("잠금이 아닌 DB 오류는 그대로 올라가야 한다")
    except sqlite3.OperationalError:
        pass
finally:
    server.room.auth, server._section_guard = real_auth, real_guard

# D14: 인증이 잠금을 기다리는 동안에도 이벤트 루프는 다른 일을 한다(인증은 스레드에서 돈다)
import asyncio
import time

done = []
server.room.auth = lambda *a, **k: (time.sleep(0.5), done.append(time.monotonic()), {"name": "alice", "role": "owner"})[2]  # 잠금 대기를 흉내 낸다


async def ok_app(scope, receive, send):
    pass


async def run():
    ticks = []

    async def ticker():
        for _ in range(10):
            ticks.append(time.monotonic())
            await asyncio.sleep(0.02)
    scope = {"type": "http", "path": "/api/state", "method": "GET", "headers": [(b"authorization", b"Bearer x")], "client": ("127.0.0.1", 1)}
    await asyncio.gather(server.Bearer(ok_app)(scope, None, None), ticker())
    return ticks
try:
    ticks = asyncio.run(run())
    assert len(ticks) == 10 and ticks[-1] < done[0], (ticks, done)  # 루프가 막혔다면 틱은 인증이 끝난 뒤에야 돈다
finally:
    server.room.auth = real_auth
print("test_db_busy OK")
