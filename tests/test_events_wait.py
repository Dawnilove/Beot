"""대기 요청(/api/events/wait) 검사(서버 프로세스 없이). 실행: python test_events_wait.py"""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)
import os
import tempfile
import threading
import time

os.environ["ROOM_DB"] = os.path.join(tempfile.mkdtemp(), "room.db")

from starlette.testclient import TestClient

from beot import server
from _human import human

tok_o = server.room.init("alice")
tok_b = server.room.admin_add("bob", "member")
tok_oh = human(server.room, "alice", token=True)[1]  # 사람 전용 동작(일 만들기)용. 로그인 사건이 시험 중간에 끼지 않게 처음에 받는다
c = TestClient(server.Bearer(server.mcp.streamable_http_app()))
H = lambda t: {"Authorization": f"Bearer {t}"}
W = "/api/events/wait"


def check(name, ok):
    server.room._fail.clear()
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


server.WAIT_POLL = 0.05
check("토큰 없이는 401", c.get(W).status_code == 401 and c.get(W, headers=H("nope")).status_code == 401)

r = c.get(W, headers=H(tok_o), params={"seq": 0, "timeout": 5})
first = r.json()
check("이미 있는 사건은 기다리지 않고 바로 준다", r.status_code == 200 and first["events"] and first["seq"] == first["events"][-1]["seq"])

t0 = time.monotonic()
r = c.get(W, headers=H(tok_o), params={"seq": first["seq"], "timeout": 1})
check("시간 초과는 빈 목록과 같은 seq로 정상 응답", r.status_code == 200 and r.json() == {"events": [], "seq": first["seq"], "paused": False, "limits": {"runs_day": 0, "auto_pick": 1}, "wrapped": True} and 0.9 <= time.monotonic() - t0 < 3)

server.WAIT_MAX = 1
t0 = time.monotonic()
check("timeout은 WAIT_MAX로 잘린다", c.get(W, headers=H(tok_o), params={"seq": first["seq"], "timeout": 25}).status_code == 200 and time.monotonic() - t0 < 3)
server.WAIT_MAX = 25

res = {}
th = threading.Thread(target=lambda: res.update(r=c.get(W, headers=H(tok_o), params={"seq": first["seq"], "timeout": 10})))
t0 = time.monotonic()
th.start()
time.sleep(0.5)
c.post("/api/call/task_create", headers=H(tok_oh), json={"title": "깨우는 일"})
th.join(8)
check("대기 중 새 사건이 오면 바로 돌려준다", not th.is_alive() and time.monotonic() - t0 < 5
      and any(e["kind"].startswith("task") for e in res["r"].json()["events"]))

c.get("/api/state", headers=H("wrong-token"))  # 리더만 보는 접속 실패 기록을 만든다
_o = c.get(W, headers=H(tok_o), params={"seq": 0, "timeout": 0}).json()["events"]
_b = c.get(W, headers=H(tok_b), params={"seq": 0, "timeout": 0}).json()["events"]
check("팀원에게는 접속·초대 시도 기록을 숨긴다(events_since와 같은 규칙)",
      any(e["kind"] == "auth_fail" for e in _o) and not any(e["kind"] == "auth_fail" for e in _b))

check("입력 검증: 정수가 아니거나 음수면 400", all(c.get(W, headers=H(tok_o), params=p).status_code == 400
      for p in ({"seq": "x"}, {"seq": -1}, {"timeout": "abc"}, {"timeout": -5})))

server.WAIT_PER_MEMBER = 2
ths = [threading.Thread(target=lambda: c.get(W, headers=H(tok_b), params={"seq": 10**9, "timeout": 2})) for _ in range(2)]
[t.start() for t in ths]
time.sleep(0.5)
r = c.get(W, headers=H(tok_b), params={"seq": 10**9, "timeout": 0})
check("동시 대기 한도를 넘으면 429, 다른 멤버는 영향 없음", r.status_code == 429 and "대기 요청" in r.json()["error"]
      and c.get(W, headers=H(tok_o), params={"seq": 10**9, "timeout": 0}).status_code == 200)
[t.join() for t in ths]
check("끝난 대기는 자리를 돌려준다", not server._waiting and c.get(W, headers=H(tok_b), params={"seq": 10**9, "timeout": 0}).status_code == 200)

# M5a-11: 앱 알림(client=tray)은 에이전트 자리와 따로 1개
TRAY = {"seq": 10**9, "timeout": 2, "client": "tray"}
ths = [threading.Thread(target=lambda: c.get(W, headers=H(tok_b), params={"seq": 10**9, "timeout": 2})) for _ in range(2)]
ths.append(threading.Thread(target=lambda: res.update(t1=c.get(W, headers=H(tok_b), params=TRAY))))
[t.start() for t in ths]
time.sleep(0.5)
r_tray2 = c.get(W, headers=H(tok_b), params={**TRAY, "timeout": 0})
r_agent = c.get(W, headers=H(tok_b), params={"seq": 10**9, "timeout": 0})
[t.join() for t in ths]
check("에이전트 대기가 가득 차도 트레이 대기 1개는 열린다", res["t1"].status_code == 200)
check("같은 멤버의 트레이 대기 2번째는 429", r_tray2.status_code == 429)
check("트레이 대기는 에이전트 자리를 쓰지 않는다(에이전트 자리는 그대로 가득)", r_agent.status_code == 429 and not server._waiting)
tok_c = server.room.admin_add("carol", "member")
c.get(W, headers=H(tok_c), params={**TRAY, "timeout": 0})
check("트레이 대기는 에이전트 접속을 남기지 않는다", not [a for a in server.room.agent_list({"name": "alice", "role": "owner"}) if a["member"] == "carol"])
c.get(W, headers={**H(tok_c), "User-Agent": "claude-code/2.0 app-claude"}, params={"seq": 10**9, "timeout": 0})
check("client 없는 앱 세션(UA app-claude) 대기는 에이전트 대기로 센다", [a for a in server.room.agent_list({"name": "alice", "role": "owner"}) if a["member"] == "carol"])

# V1: 요청 하나에 인증 1번, 접속 시각은 60초마다 한 번만 쓴다
calls, _auth = [], server.room.auth
server.room.auth = lambda *a, **k: calls.append(1) or _auth(*a, **k)
check("REST 요청 하나는 인증을 한 번만 한다(미들웨어의 행위자를 처리기가 쓴다)",
      c.post("/api/call/my_tasks", headers=H(tok_b), json={}).status_code == 200 and len(calls) == 1)
server.room.auth = _auth
import sqlite3  # noqa: E402
from datetime import datetime, timedelta  # noqa: E402
watch = sqlite3.connect(os.environ["ROOM_DB"])
dv = lambda: watch.execute("PRAGMA data_version").fetchone()[0]  # 다른 연결이 커밋할 때마다 바뀐다
c.get(W, headers=H(tok_b), params={"seq": 10**9, "timeout": 0})
v0, w0 = dv(), server.room.writes
for _ in range(3):
    c.get(W, headers=H(tok_b), params={"seq": 10**9, "timeout": 0})
check("60초 안에 다시 온 인증 · 대기 요청은 DB에 쓰지 않는다", dv() == v0)
server.room.now = lambda: datetime.now() + timedelta(seconds=61)
c.get(W, headers=H(tok_b), params={"seq": 10**9, "timeout": 0})
check("60초가 지나면 접속 시각을 다시 쓴다", dv() != v0
      and [m for m in server.room.members_list({"name": "alice", "role": "owner"}) if m["name"] == "bob"][0]["last_seen"] > datetime.now().isoformat(timespec="seconds"))
check("V2: 사건이 아닌 쓰기(접속 시각)는 대기 요청을 깨우지 않는다", server.room.writes == w0)
server.room.now = datetime.now
c.post("/api/call/chat_post", headers=H(tok_b), json={"text": "깨움"})
check("V2: 사건을 쓴 거래는 대기 요청을 깨운다", server.room.writes == w0 + 1)

# V3: 쓰기 잠금을 기다리는 REST 호출이 이벤트 루프를 멈추지 않는다
lock = sqlite3.connect(os.environ["ROOM_DB"], isolation_level=None)
lock.execute("BEGIN IMMEDIATE")
th = threading.Thread(target=lambda: res.update(p=c.post("/api/call/chat_post", headers=H(tok_b), json={"text": "잠금 뒤"})))
th.start()
time.sleep(0.3)
t0 = time.monotonic()
ok = c.get("/api/info").status_code == 200 and time.monotonic() - t0 < 0.5
lock.execute("COMMIT")
th.join(10)
check("V3: 잠금을 기다리는 호출이 있어도 다른 요청은 바로 답한다", ok and res["p"].status_code == 200)

active, peak = [0], [0]


def slow(actor):
    active[0] += 1
    peak[0] = max(peak[0], active[0])
    time.sleep(0.2)
    active[0] -= 1


ths = [threading.Thread(target=server._run, args=({"name": "bob", "role": "member", "via": "room"}, slow)) for _ in range(3)]
[t.start() for t in ths]
[t.join() for t in ths]
check("V3 검토: 스레드의 프로젝트 동작은 한 번에 하나만 돈다(읽고 나서 쓰기 경합 방지)", peak[0] == 1)
