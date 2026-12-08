"""앱 세션 연결(S17b 2.3 · 2.5): watch --mine · --app · --touch · --unlink, 연결 표지, 도우미 쉬기. 가짜 HTTP 서버만 쓴다. 실행: python test_app_link.py"""
import _path  # noqa: F401
import json
import os
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from beot import agent, room as roommod, start, watch
from beot import join as _join

_HOME = Path(tempfile.mkdtemp())
_join.beot_home = lambda: _HOME / "Beot"
start.lid_sleeps = lambda: False
os.environ.pop("ANTHROPIC_API_KEY", None)
TOKEN = "tok_" + "c" * 20
script, seen, mytasks = [], [], [[]]


class H(BaseHTTPRequestHandler):
    def do_GET(self):
        u = urlparse(self.path)
        seen.append(("GET", {k: v[0] for k, v in parse_qs(u.query).items()}, self.headers.get("User-Agent")))
        body = script.pop(0) if script else {"events": [], "seq": 0}
        self._send(body)

    def do_POST(self):
        name = urlparse(self.path).path.rsplit("/", 1)[-1]
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        seen.append(("POST", name, self.headers.get("User-Agent")))
        self._send(mytasks[0] if name == "my_tasks" else {"ok": True})

    def _send(self, body):
        data = json.dumps(body).encode()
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


def room(seq=5, role=None):
    d = Path(tempfile.mkdtemp())
    t = d / ".git" / "beot"
    t.mkdir(parents=True)
    (t / "room.json").write_text(json.dumps({"room_url": f"http://127.0.0.1:{srv.server_port}", "name": "bob", **({"role": role} if role else {})}), encoding="utf-8")
    (t / "env.sh").write_text(f"export ROOM_TOKEN='{TOKEN}'\n", encoding="utf-8")
    if seq is not None:
        (t / "watch_seq").write_text(str(seq))
    return d


def ev(seq, actor, kind, **data):
    return {"seq": seq, "ts": "t", "actor": actor, "kind": kind, "data": json.dumps(data)}


def run_watch(d, *a, **k):
    out = []
    code = watch.watch(d, *a, out=out.append, **k)
    return code, out


# --- --mine 거르기 ---
d = room()
mytasks[0] = [{"id": 7}]
script[:] = [{"events": [ev(6, "alice", "chat", channel="전체", msg_kind="note", text="잡담"), ev(7, "bob", "chat", msg_kind="ask", text="내 글"),
                         ev(8, "alice", "review_decide", task=9, state="approved")], "seq": 8},
             {"events": [ev(9, "alice", "review_decide", task=7, state="rejected", reason="다시")], "seq": 9}]
seen.clear()
code, out = run_watch(d, once=True, mine=True)
check("--mine: 남의 잡담 · 내 글 · 남의 일 검토는 거르고, 0줄이면 끝나지 않고 다음 바퀴의 내 일 검토에 끝난다", code == 0 and len(out) == 1 and "검토 rejected" in out[0])
check("--mine: review_decide가 있을 때만 my_tasks를 부른다(바퀴마다 1번)", sum(1 for s in seen if s[1] == "my_tasks") == 2)
script[:] = [{"events": [ev(10, "alice", "chat", channel="dm:alice:bob", msg_kind="ask", text="?"), ev(11, "alice", "task_assign", task=3, member="bob")], "seq": 11}]
code, out = run_watch(d, once=True, mine=True)
check("--mine: 내 DM ask · 나에게 온 배정", len(out) == 2)
script[:] = [{"events": [ev(12, "alice", "task_create", task=4, title="x")], "seq": 12, "limits": {"auto_pick": 1}}]
code, out = run_watch(d, once=True, mine=True)
check("auto_pick 프로젝트의 새 일 → 할 일 확인 줄", out == [watch.PICK_LINE])
script[:] = [{"events": [ev(13, "alice", "task_create", task=5, title="x")], "seq": 13, "limits": {"auto_pick": 1}},
             {"events": [ev(14, "alice", "task_assign", task=5, member="bob")], "seq": 14}]
code, out = run_watch(d, once=True, mine=True, app="agy")
check("--app agy면 할 일 확인 줄이 없다", watch.PICK_LINE not in out and len(out) == 1)

# --- --once --app: 표지 · UA · WATCH_LIFE ---
d = room()
seen.clear()
script[:] = [{"events": [], "seq": 5}, {"events": [], "seq": 5}]
clock = iter([0, 10, 100])
code, out = run_watch(d, once=True, mine=True, app="claude", life=50, clock=lambda: next(clock))
check("--once --app은 WATCH_LIFE 뒤 초인종 다시 걸기 줄로 0 종료", code == 0 and out == [watch.REARM_LINE])
check("요청 UA 끝에 app-claude", all(s[2].endswith(" app-claude") for s in seen if s[0] == "GET") and seen)
lf = agent.link_file(d)
check("표지는 작업 폴더 밖 ~/Beot/.agent/{이름}.link.json", lf.parent == _HOME / "Beot" / ".agent" and lf.name == f"{d.name}.link.json"
      and json.loads(lf.read_text(encoding="utf-8"))["app"] == "claude" and agent.link_alive(d))
check("미래 ts는 낡은 것", (agent._write(lf, {"app": "claude", "ts": time.time() + 3600}), agent.link_alive(d))[1] is False)
check("35분 지난 ts는 낡은 것", (agent._write(lf, {"app": "claude", "ts": time.time() - agent.LINK_STALE - 1}), agent.link_alive(d))[1] is False)
check("LINK_STALE == room.AGENT_APP_ONLINE", agent.LINK_STALE == roommod.AGENT_APP_ONLINE.total_seconds())

# --- join_dir: 일 작업 폴더(.git이 파일)에서도 같은 join 폴더 ---
g = Path(tempfile.mkdtemp()) / "main"
g.mkdir()
for c in (["init", "-q"], ["-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "--allow-empty", "-m", "x"]):
    subprocess.run(["git", *c], cwd=g, check=True)
(g / ".git" / "beot").mkdir()
(g / ".git" / "beot" / "room.json").write_text("{}", encoding="utf-8")
wt = g.parent / "tasks" / "3"
subprocess.run(["git", "worktree", "add", "-q", str(wt)], cwd=g, check=True)
check("join_dir: 일 작업 폴더에서도 join 폴더", _join.join_dir(wt) == g.resolve() and _join.join_dir(g) == g.resolve())

# --- --touch ---
def touch(d, accept=False):
    out = []
    return watch.touch(d, "claude", accept, out.append), out


d = room()
seen.clear()
code, out = touch(d)
check("새 표지 + 구독 가능 + 동의 없음 → 4, 주의 글, 표지 없음", code == watch.CONSENT and watch.CONSENT_MSG in out and "[주의]" in out[0] and not agent.link_file(d).exists())
code, out = touch(d, accept=True)
st = agent._read(agent.state_file(d))
check("--accept-terms면 표지를 쓰고 record_terms 1번", code == 0 and agent.link_alive(d) and st.get("terms", {}).get("count") == 1)
gets = [s for s in seen if s[0] == "GET"]
check("대기 0초 요청 1번(앱 UA) · watch_seq 그대로", len(gets) == 1 and gets[0][1]["timeout"] == "0" and gets[0][1]["seq"] == "5"
      and (d / ".git" / "beot" / "watch_seq").read_text() == "5")
code, out = touch(d)
check("살아 있는 표지 고치기는 동의 없이 0 · record_terms 그대로", code == 0 and agent._read(agent.state_file(d))["terms"]["count"] == 1)
d2 = room()
os.environ["ANTHROPIC_API_KEY"] = "x"
check("키 로그인(구독 아님)은 동의 없이 0", touch(d2)[0] == 0)
os.environ.pop("ANTHROPIC_API_KEY")
agent._write(agent.run_file(d), {"state": "working", "kind": "task", "pid": 1, "exe": "x"})
real = agent.helper_running
agent.helper_running = lambda dest: True
check("도우미 일 실행 중 → 3", touch(d)[0] == watch.BUSY)
agent._write(agent.run_file(d), {"state": "working", "kind": "review"})
check("검토 실행 중 → 0", touch(d)[0] == 0)
agent.helper_running = real
agent._write(agent.link_file(d), {"app": "codex", "ts": time.time()})
touch(d)
check("다른 앱 표지는 덮어쓴다", agent._read(agent.link_file(d))["app"] == "claude")
check("--unlink는 표지를 지운다", watch.main(["--room", str(d), "--unlink"]) == 0 and not agent.link_file(d).exists())
check("표지 없이 watch --app(초인종)은 4로 끝나 표지를 쓰지 않는다", watch.main(["--room", str(d), "--app", "claude", "--once"]) == watch.CONSENT and not agent.link_file(d).exists())
cmd = agent.build_cmd("claude", "claude", task=1)
check("무인 Claude는 watch --app · --unlink를 못 쓴다", "Bash(beot watch *--app*)" in cmd and "Bash(beot watch *--unlink*)" in cmd and not agent.bad_rules(agent.BEOT_DENY))
check("리더 역할 폴더는 --app 거부(origin 유무 관계없이)", watch.main(["--room", str(room(role="owner")), "--app", "claude", "--touch"]) == 2)

# --- 도우미 쉬기 ---
agent.today = lambda: "2999-05-01"


def loop(d, items, sleeps):
    runs, items = [], list(items)

    def fetch(*a, **k):
        while items and callable(items[0]):
            items.pop(0)()
        if not items:
            raise PermissionError()
        return items.pop(0)
    orig, watch.fetch = watch.fetch, fetch
    try:
        agent.loop(d, "claude", "claude", run=lambda dest, cmd, timeout=None, **k: (runs.append(1), (0, ["끝"]))[1],
                   sleep=sleeps, out=lambda s: None)
    finally:
        watch.fetch = orig
    return runs


def ask(seq):
    return {"seq": seq, "ts": "t", "actor": "alice", "kind": "chat", "data": json.dumps({"channel": "dm:alice:bob", "msg_kind": "ask", "text": "?"})}


d = room(seq=None)
agent.link_write(d, "claude")
beats = []


def rest_sleep(s):  # 3번 쉰 뒤 표지를 낡게 한다
    beats.append((s, agent._read(agent.run_file(d)).get("state")))
    if len(beats) == 3:
        agent.link_file(d).unlink()


mytasks[0] = []
runs = loop(d, [{"events": [ask(3)], "seq": 3}, {"events": [], "seq": 3}], rest_sleep)
check("팀원 폴더: 표지가 살아 있으면 실행 없음 · REST_POLL마다 beat(app)", beats[:3] == [(agent.REST_POLL, "app")] * 3)
check("돌아올 때 쌓인 질문(대기 0초 응답의 사건)은 실행하지 않는다", runs == [])
d = room(seq=None, role="owner")
agent.link_write(d, "claude")
runs = loop(d, [{"events": [ask(3)], "seq": 3}], lambda s: None)
check("리더 역할 폴더는 표지와 관계없이 실행", runs == [1])
print("모두 통과")
