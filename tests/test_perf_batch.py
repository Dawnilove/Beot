"""최적화 검사: port_busy(bind)와 task_list 묶음 쿼리가 예전 방식과 같은 값을 주는지. 실행: python tests\\test_perf_batch.py"""
import _path  # noqa: F401
from _human import human  # noqa: E402
import json
import os
import socket
import tempfile
import time
from datetime import datetime, timedelta

from beot import start
from beot.room import Room


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


# 1) port_busy: 듣는 포트는 쓰는 중, 닫힌 포트는 비어 있다. 닫힌 포트는 연결 시도처럼 느리지 않다
srv = socket.socket()
srv.bind(("127.0.0.1", 0))
srv.listen()
port = srv.getsockname()[1]
check("듣고 있는 포트는 쓰는 중이다", start.port_busy(port) is True)
srv.close()
t0 = time.perf_counter()
free = start.port_busy(port)
check("닫힌 포트는 비어 있고 0.3초 안에 끝난다", free is False and time.perf_counter() - t0 < 0.3)

# 2) task_list: 일마다 묻던 예전 방식과 같은 값이어야 한다
clock = [datetime(2026, 11, 12, 9, 0, 0)]
room = Room(os.path.join(tempfile.mkdtemp(), "room.db"), stale_hours=2.0, now=lambda: clock[0])
room.init("alice")
O = human(room, "alice")
B = room.auth(room.admin_add("bob", "member"))
ids = [room.task_create(O, f"일{i}", "")["id"] for i in range(30)]
for i in ids[:20]:
    room.task_assign(O, i, "bob")
for i in ids[:8]:
    room.task_claim(B, i)
    clock[0] += timedelta(minutes=7)
for i in ids[:5]:
    room.task_note(B, i, f"메모 {i}-a")
    room.task_note(B, i, f"메모 {i}-b")  # 가장 마지막 메모만 보여야 한다
clock[0] += timedelta(hours=3)  # 오래 멈춘 일(stale)을 만든다
room.task_note(B, ids[0], "다시 움직임")


def old_way(db, tid):
    last = db.execute("SELECT ts FROM events WHERE json_extract(data,'$.task')=? ORDER BY seq DESC LIMIT 1", (tid,)).fetchone()
    note = db.execute("SELECT data FROM events WHERE kind='task_note' AND json_extract(data,'$.task')=? ORDER BY seq DESC LIMIT 1", (tid,)).fetchone()
    age = (room.now() - datetime.fromisoformat(last["ts"])).total_seconds() / 3600 if last else 0
    return age, json.loads(note["data"])["note"] if note else None


rows = room.task_list(O)
with room._db() as db:
    want = {t["id"]: old_way(db, t["id"]) for t in rows}
bad = [t["id"] for t in rows if t["note"] != want[t["id"]][1] or t["stale"] != (t["state"] in ("assigned", "claimed") and want[t["id"]][0] > 2.0)]
check("task_list의 stale·note가 예전 방식과 같다", not bad and any(t["stale"] for t in rows) and any(t["note"] for t in rows) and next(t for t in rows if t["id"] == ids[1])["note"] == f"메모 {ids[1]}-b")
check("state 거르기도 같은 값이다", {t["id"]: t["note"] for t in room.task_list(O, "claimed")} == {t["id"]: t["note"] for t in rows if t["state"] == "claimed"})
print("ALL PASS")
