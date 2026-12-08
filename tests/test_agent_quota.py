"""무인 도우미의 구독 한도 인식 · 실행 중 절전 막기(S17b 4.2 · 4.3). 가짜 프로젝트 서버와 가짜 에이전트만 쓴다. 실행: python test_agent_quota.py"""
import _path  # noqa: F401
import json
import os
import tempfile
import threading
import time
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from beot import agent, start, watch
from beot import join as _join

_HOME = Path(tempfile.mkdtemp())
os.environ["CLAUDE_CONFIG_DIR"] = tempfile.mkdtemp()
_join.beot_home = lambda: _HOME / "Beot"
_join.start_task = lambda d, i: {"path": str(d)}
_join.finish_task = lambda d, i, summ, **k: None
start.lid_sleeps = lambda: False
TOKEN = "tok_" + "q" * 20
tasks, calls = [[]], []


class H(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        name = urlparse(self.path).path.rsplit("/", 1)[-1]
        calls.append((name, body))
        data = json.dumps(tasks[0] if name == "my_tasks" else {"ok": True}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


# --- quota_until: 문구 2개 ---
now = datetime(2026, 11, 17, 12, 0)
qu = agent.quota_until
check("Claude 문구(시간대 없음)는 오늘 그 시각", qu(["You've hit your limit · resets 3:50pm"], now) == datetime(2026, 11, 17, 15, 50))
check("이미 지난 시각은 다음 날", qu(["hit your limit · resets 9am"], now) == datetime(2026, 11, 18, 9, 0))
got = qu(["You've hit your limit · resets 3:50pm (Asia/Tokyo)"], now)
check("시간대가 있으면 PC 지역 시각으로 바꾼다(또는 못 찾으면 그대로)", got is not None and now < got <= now + timedelta(hours=24))
check("없는 시간대 이름은 지역 시각", qu(["resets 3:50pm (Nowhere/City)"], now) == datetime(2026, 11, 17, 15, 50))
check("Codex 문구", qu(["You've hit your usage limit. Try again at Nov 17th, 2026 1:21 PM."], now) == datetime(2026, 11, 17, 13, 21))
check("24시간 넘으면 자른다", qu(["Try again at Nov 20th, 2026 1:21 PM."], now) == now + timedelta(hours=24))
check("지난 시각 · 못 읽음 → None", qu(["Try again at Nov 1st, 2026 1:21 PM."], now) is None and qu(["usage limit"], now) is None)
check("hit your limit은 quota", agent.classify(1, ["You've hit your limit · resets 3pm"]) == "quota")
u = []
agent.add_kind(k := [], u, 1, ["usage limit"])
agent.add_kind(k, u, 1, ["usage limit, Try again at Nov 17th, 2026 1:21 PM."])
agent.add_kind(k, u, 1, ["boom"])
check("quota만 시각 칸을 더한다(못 읽으면 None)", k == ["quota", "quota", "other"] and len(u) == 2 and u[0] is None)


# --- loop: quota 길 ---
DAY = {"v": "2999-01-01"}
agent.today = lambda: DAY["v"]


def workdir():
    d = Path(tempfile.mkdtemp())
    (d / ".git" / "beot").mkdir(parents=True)
    (d / ".git" / "beot" / "room.json").write_text(json.dumps({"room_url": f"http://127.0.0.1:{srv.server_port}", "name": "bob"}), encoding="utf-8")
    (d / ".git" / "beot" / "env.sh").write_text(f"export ROOM_TOKEN='{TOKEN}'\n", encoding="utf-8")
    return d


def ask(seq):
    return {"seq": seq, "ts": "t", "actor": "alice", "kind": "chat", "data": json.dumps({"channel": "dm:alice:bob", "msg_kind": "ask", "text": "?"})}


def resp(seq, *events):
    return {"events": list(events), "seq": seq, "paused": False}


def run_script(d, script, results):
    """results: 실행마다 돌려줄 (종료 코드, 끝 줄). 다 쓰면 (0, 끝)."""
    runs, items, res = [], list(script), list(results)

    def fetch(*a, **k):
        while items and callable(items[0]):
            items.pop(0)()
        if not items:
            raise PermissionError()
        return items.pop(0)

    def run(dest, cmd, timeout=None, **k):
        runs.append(agent._read(agent.run_file(d)).get("state"))
        return res.pop(0) if res else (0, ["끝"])
    orig, watch.fetch = watch.fetch, fetch
    try:
        code = agent.loop(d, "claude", "claude", run=run, sleep=lambda s: None, out=lambda s: None)
    finally:
        watch.fetch = orig
    return code, runs


T = {"v": time.time()}
real_time, agent.time.time = agent.time.time, lambda: T["v"]  # loop의 벽시계만 바꾼다
QUOTA = (1, ["You've hit your usage limit."])  # 시각 없음 → 60분

d = workdir()
calls.clear()
beats = []
script = [resp(1, ask(1)),
          lambda: beats.append(agent._read(agent.run_file(d))),
          resp(2, ask(2)),
          lambda: beats.append(agent._read(agent.run_file(d))),
          lambda: T.__setitem__("v", T["v"] + 3601),
          resp(3)]
code, runs = run_script(d, script, [QUOTA])
st = agent._read(agent.state_file(d))
check("quota → 상태 파일 quota · until", beats[0].get("state") == "quota" and beats[0].get("until"))
check("그 시각 전에는 실행하지 않고 beat를 고친다", len(runs) == 2 and beats[1].get("state") == "quota")
check("시각 뒤 미뤄 둔 질문을 다시 실행한다", runs[1] == "working")
q = [b for n, b in calls if n == "agent_status" and b.get("state") == "quota"]
check("agent_status quota(시간대 붙은 시각) → ok를 부른다", ("agent_status", {"state": "ok"}) in calls
      and len(q) == 1 and datetime.fromisoformat(q[0]["until"]).tzinfo is not None)
check("quota는 서킷에 세지 않는다(같은 날 1번)", code == 1 and st.get("quota_n") == 1)

# quota + other 섞임: fails 1 늘림 → 3바퀴면 서킷. quota만 3번이면 quota_n으로 서킷
d = workdir()
calls.clear()
DAY["v"] = "2999-02-01"
script = [resp(1, ask(1))]
for i in range(2, 6):
    script += [lambda: T.__setitem__("v", T["v"] + 3601), resp(i, ask(i))]
code, runs = run_script(d, script, [QUOTA, QUOTA, QUOTA, QUOTA])
check("같은 날 3번째 quota는 서킷", code == agent.CIRCUIT and len(runs) == 3)
check("서킷 알림에 종류 quota", any(n == "chat_post" and "quota" in b.get("text", "") for n, b in calls))
d2 = workdir()
agent.state_file(d2).parent.mkdir(parents=True, exist_ok=True)
agent._write(agent.state_file(d2), {"quota_day": DAY["v"], "quota_n": 2})
code, runs = run_script(d2, [resp(1, ask(1))], [QUOTA])
check("다시 켜도 같은 날 횟수를 이어 센다", code == agent.CIRCUIT)

# other만: 지금처럼 fails가 는다(재시도 1번 포함). quota가 끼어도 other가 있으면 1 는다
d = workdir()
DAY["v"] = "2999-03-01"
script = [resp(1, ask(1)), lambda: T.__setitem__("v", T["v"] + 3601)]
code, runs = run_script(d, script + [resp(2)], [(1, ["boom"]), QUOTA])
check("other 뒤 재시도가 quota면 quota 길(fails 1 · 서킷 없음)", code == 1 and agent._read(agent.state_file(d)).get("quota_n") == 1)

# is_error: 종료 0이어도 JSON의 is_error가 참이면 실패
f = Path(tempfile.mkdtemp()) / "stdout.json"
f.write_text(json.dumps({"is_error": True, "result": "You've hit your limit"}), encoding="utf-8")
check("is_error 참 → 실패로 본다", agent._is_error(f) is True)
f.write_text("not json", encoding="utf-8")
check("깨진 JSON은 종료 코드를 믿는다", agent._is_error(f) is False)

# keep_awake: 실행하는 동안만, 예외에서도 푼다
seen = []
orig = start.keep_awake
start.keep_awake = lambda on: seen.append(on)
agent.awake(lambda c, m, **k: (seen.append("run"), (0, []))[1])(".", [])
try:
    agent.awake(lambda c, m, **k: 1 / 0)(".", [])
except ZeroDivisionError:
    pass
start.keep_awake = orig
check("keep_awake True → 실행 → False, 예외에서도 False", seen == [True, "run", False, True, False])
agent.time.time = real_time

# 서킷: 그 바퀴의 일마다 막힘 보고 1번(S17b 3.5), 검토 서킷(빈 값)은 없음
calls.clear()
info = {"room_url": f"http://127.0.0.1:{srv.server_port}"}
agent.circuit(workdir(), info, TOKEN, "other", 3, [4, 7])
agent.circuit(workdir(), info, TOKEN, "other", 3)
notes = [b for n, b in calls if n == "task_note"]
check("서킷이 일마다 stuck 메모 1번 · 검토 서킷은 없음", [b["task_id"] for b in notes] == [4, 7] and all(b["stuck"] is True for b in notes))
print("모두 통과")
