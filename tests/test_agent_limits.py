"""무인 도우미의 안전 전제(K2, 설계 G5-1): 실행 한도 · 프로젝트 상한 · 한도 뒤 일 보존(B-5) · 실행 상태 파일 · 도우미 1개 · 감사 줄 · 거부 규칙 문법 · 전역 CLAUDE.md 경고.
가짜 프로젝트 서버(HTTP)와 가짜 에이전트(함수)만 쓴다. 실제 claude·codex는 부르지 않는다. 실행: python test_agent_limits.py"""
import _path  # noqa: F401
import json
import os
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from beot import agent, start, watch
from beot import join as _join

_HOME = Path(tempfile.mkdtemp())
os.environ["CLAUDE_CONFIG_DIR"] = tempfile.mkdtemp()  # 이 PC의 실제 전역 CLAUDE.md를 읽지 않게 한다
_join.beot_home = lambda: _HOME / "Beot"
_join.start_task = lambda d, i: {"path": str(d)}  # 일 실행은 도우미가 맡고 · 제출한다(발견 25)
_join.finish_task = lambda d, i, summ: None
TOKEN = "tok_" + "b" * 20
tasks, posts = [[]], []  # my_tasks 응답 / chat_post로 받은 글


class H(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        name = urlparse(self.path).path.rsplit("/", 1)[-1]
        if name == "chat_post":
            posts.append(body)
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


def workdir():
    d = Path(tempfile.mkdtemp())
    (d / ".git" / "beot").mkdir(parents=True)
    (d / ".git" / "beot" / "room.json").write_text(json.dumps({"room_url": f"http://127.0.0.1:{srv.server_port}", "name": "bob"}), encoding="utf-8")
    (d / ".git" / "beot" / "env.sh").write_text(f"export ROOM_TOKEN='{TOKEN}'\n", encoding="utf-8")
    return d


def ask(seq):
    return {"seq": seq, "ts": "t", "actor": "alice", "kind": "chat", "data": json.dumps({"channel": "dm:alice:bob", "msg_kind": "ask", "text": "?"})}


def resp(seq, *events, **kw):
    return {"events": list(events), "seq": seq, "paused": False, **kw}


DAY = {"v": "2999-01-01"}
agent.today = lambda: DAY["v"]


def run_script(d, script, **kw):
    """script의 응답을 차례로 돌려주고(함수는 부르기만 한다), 다 쓰면 로그인 끝으로 loop를 끝낸다. (실행한 명령과 timeout 목록, 로그)"""
    runs, items = [], list(script)

    def fetch(*a, **k):
        while items and callable(items[0]):
            items.pop(0)()
        if not items:
            raise PermissionError()
        return items.pop(0)
    orig, watch.fetch = watch.fetch, fetch
    try:
        agent.loop(d, "claude", "claude", run=lambda dest, cmd, timeout=None, **k: (runs.append((cmd, timeout, agent._read(agent.run_file(d)).get("state"))) or (0, ["끝"])),
                   sleep=lambda s: None, out=lambda s: None, **kw)
    finally:
        watch.fetch = orig
    return runs, (d / ".git" / "beot" / "agent.log").read_text(encoding="utf-8")


# --- ① --max-runs: 인자 범위 ---
for bad in ("0", "201", "abc", "-1"):
    try:
        agent.main(["--agent", "claude", "--max-runs", bad, "--room", str(workdir())])
        ok = False
    except SystemExit as e:
        ok = e.code == 2
    check(f"--max-runs {bad}는 argparse 오류로 거부한다", ok)
check("--max-runs의 경계 1 · 200은 받는다", agent.max_runs("1") == 1 and agent.max_runs("200") == 200)

# --- ① ② --max-runs 2: 3번째는 한도. 한도에 걸린 일과 질문은 사라지지 않고 날이 바뀌면 실행한다(B-5) ---
d = workdir()
tasks[0] = [{"id": 1, "state": "assigned"}]
posts.clear()
script = [resp(1), resp(2, ask(2)),
          lambda: tasks.__setitem__(0, [{"id": 1, "state": "assigned"}, {"id": 9, "state": "assigned"}]),
          resp(3, ask(3)), resp(4, ask(4)), resp(5),
          lambda: DAY.__setitem__("v", "2999-01-02"),
          resp(6)]
runs, log = run_script(d, script, day_max=2)
check("--max-runs 2: 한도까지 2번 실행하고, 날이 바뀐 뒤 일 · 질문을 1번씩 실행한다(발견 25: Claude도 일마다 따로 실행)", len(runs) == 4)
check("한도에 걸린 일(#9)과 그날 받은 질문이 날이 바뀐 뒤 실행된다", "실행 시작: 일 [9] + 질문" in log and "한도가 풀렸다" in log)
check("한도 도달 로그는 하루 1번이고 프로젝트 채팅에는 글을 쓰지 않는다(한도 뒤 사건이 더 와도)", log.count("오늘 실행 한도(2회)에 도달했다") == 1 and not any("한도" in p.get("text", "") for p in posts))
check("실행 시간 상한: 일이 있으면 MAX_RUN, 질문만이면 ASK_RUN", [t for _c, t, _s in runs] == [agent.MAX_RUN, agent.ASK_RUN, agent.MAX_RUN, agent.ASK_RUN] and agent.ASK_RUN < agent.MAX_RUN)
check("감사 줄: 깨운 사건 seq, 규칙 해시, 종료 코드", f"감사: 새 소식 seq=[2], 규칙={agent.rules_hash(runs[1][0])}, 종료=0" in log and log.count("감사:") == 4)
check("규칙 해시는 같은 규칙이면 같고 규칙이 다르면 다르다", agent.rules_hash(runs[0][0]) == agent.rules_hash(runs[1][0])
      and agent.rules_hash(agent.build_cmd("claude", "claude", ("Bash(pytest *)",))) != agent.rules_hash(agent.build_cmd("claude", "claude")))

# --- Codex: 일마다 Codex를 1번씩 실행하므로 실행마다 1회로 센다(검토 지적) ---
import types
_cj = (_join.start_task, _join._git, _join.finish_task)
_join.start_task = lambda dest, i: {"path": tempfile.mkdtemp()}
_join._git = lambda *a: types.SimpleNamespace(stdout="")
cruns, budget = [], {"n": 1}  # 첫 실행은 loop가 센 몫. 그 뒤 1회만 남았다

def _more():
    budget["n"] -= 1
    return budget["n"] >= 0
try:
    cd = workdir()
    left, ask_left = agent.task_turn(cd, {"room_url": "http://127.0.0.1:1"}, TOKEN, {(1, "assigned", ""), (2, "assigned", ""), (3, "assigned", "")}, True, "codex",
                                      lambda dest, cmd, env=None, timeout=None: cruns.append(cmd) or (0, []), more=_more)
finally:
    _join.start_task, _join._git, _join.finish_task = _cj
check("Codex: 한도 2회면 일 2개만 실행하고 남은 일 · 질문을 돌려준다", len(cruns) == 2 and left == {(3, "assigned", "")} and ask_left)
cl = (cd / ".git" / "beot" / "agent.log").read_text(encoding="utf-8")
check("Codex: 실행마다 감사 줄을 남긴다", cl.count("감사:") == 2)

# --- ⑤ 도우미를 다시 켜도 같은 날 알림을 2번 쓰지 않는다 ---
d = workdir()
tasks[0] = []
posts.clear()
DAY["v"] = "2999-02-01"
run_script(d, [resp(1, ask(1)), resp(2, ask(2))], day_max=1)
runs, log = run_script(d, [resp(1, ask(3))], day_max=1)
check("다시 켠 도우미는 같은 날 한도 로그를 다시 쓰지 않는다(기록 파일에 1번) · 채팅 글도 없다", log.count("오늘 실행 한도(1회)에 도달했다") == 1 and not posts and not runs)
check("한도 알림 기록은 횟수 파일(작업 폴더 밖)에 있다", agent._read(agent.state_file(d)).get("notified") == "2999-02-01" and d.resolve() not in agent.state_file(d).resolve().parents)

# --- ③ ④ 프로젝트 상한(limits.runs_day)은 낮추기만 한다 ---
d = workdir()
runs, _ = run_script(d, [resp(1, ask(1), limits={"runs_day": 1}), resp(2, ask(2), limits={"runs_day": 1})], day_max=10)
check("limits.runs_day=1이 로컬 10보다 작아 1번만 실행한다", len(runs) == 1)
d = workdir()
runs, _ = run_script(d, [resp(i, ask(i), limits={"runs_day": 50}) for i in range(1, 4)], day_max=2)
check("limits.runs_day=50은 로컬 한도 2를 올리지 못한다", len(runs) == 2)
check("limits가 없거나 이상한 값이면 로컬 한도를 쓴다", all(agent.limit_of(7, r) == 7 for r in ({}, {"limits": None}, {"limits": {"runs_day": 0}}, {"limits": {"runs_day": "3"}}, {"limits": {"runs_day": True}}, {"limits": []})))

# --- ⑥ 실행 상태 파일의 state 전이 ---
d = workdir()
DAY["v"] = "2999-03-01"
states = []
_real_set = agent.set_run
agent.set_run = lambda dest, state, **kw: (states.append(state) if not states or states[-1] != state else None, _real_set(dest, state, **kw))
try:
    runs, _ = run_script(d, [resp(1, ask(1)), resp(2, paused=True), resp(3, ask(3)), resp(4, ask(4))], day_max=2)
finally:
    agent.set_run = _real_set
check("state 전이: waiting → working → waiting → paused → waiting → working → waiting → limit", states == ["waiting", "working", "waiting", "paused", "waiting", "working", "waiting", "limit"])
check("실행 중에는 파일이 working이다", [s for _c, _t, s in runs] == ["working", "working"])
st = agent._read(agent.run_file(d))
check("실행 상태 파일: 값이 있고 비밀값이 없으며 작업 폴더 밖이다", st["state"] == "limit" and st["runs"] == 2 and st["limit"] == 2 and st["day"] == "2999-03-01" and "since" in st
      and TOKEN not in json.dumps(st) and d.resolve() not in agent.run_file(d).resolve().parents)

# --- ⑦ 일시 정지(A05): 멈춘 동안 실행하지 않는다 ---
d = workdir()
tasks[0] = [{"id": 3, "state": "assigned"}]
runs, log = run_script(d, [resp(1, paused=True), resp(2, ask(2), paused=True), resp(3, ask(3), paused=True)])
check("멈춤 동안은 일이 있고 질문이 와도 실행하지 않는다", not runs and "멈췄다" in log and agent._read(agent.run_file(d))["state"] == "paused")
tasks[0] = []

# --- 도우미 1개 보장 · 시작 실패의 상태 파일 ---
d = workdir()
_real = (start._proc_name, agent.shutil.which)
start._proc_name = lambda pid: "python.exe"
agent._write(agent.run_file(d), {"pid": 424242, "exe": "python.exe", "state": "waiting"})
before = agent.run_file(d).read_text(encoding="utf-8")
check("살아 있는 도우미가 있으면 종료 코드 3이고 그 파일을 고치지 않는다", agent.main(["--agent", "claude", "--room", str(d)]) == 3 and agent.run_file(d).read_text(encoding="utf-8") == before)
start._proc_name = lambda pid: "notepad.exe" if pid == 424242 else "python.exe"
agent.shutil.which = lambda name: None
check("pid가 다른 프로그램에 재사용됐으면 이미 켜진 것으로 보지 않는다", agent.main(["--agent", "claude", "--room", str(d)]) == 1)
st = agent._read(agent.run_file(d))
check("시작 실패(실행 파일 없음)는 error 상태와 이유를 남긴다", st["state"] == "error" and "실행 파일" in st["msg"] and st["pid"] == os.getpid())
start._proc_name = lambda pid: "python.exe"
agent._write(agent.run_file(d), {"pid": 424242, "exe": "python.exe", "state": "error"})
check("error 상태 파일은 켜져 있는 것으로 보지 않는다", not agent.helper_running(d))
agent._write(agent.run_file(d), {"pid": os.getpid(), "exe": "python.exe", "state": "waiting"})
check("내 pid의 파일은 남의 도우미가 아니다", not agent.helper_running(d))
agent.shutil.which = lambda name: "claude"
check("약관 동의 없이 구독 로그인이면 error 상태를 남기고 2로 끝난다", agent.main(["--agent", "codex", "--room", str(d)]) == 2 and agent._read(agent.run_file(d))["state"] == "error")

# --- 정상 종료는 상태 파일을 지운다. --accept-terms의 날짜 · 횟수를 남긴다(A17) ---
_real_loop = agent.loop
seen_kw = {}
agent.loop = lambda *a, **k: seen_kw.update(k) or 0
_env = os.environ.pop("ANTHROPIC_API_KEY", None)
try:
    DAY["v"] = "2999-04-01"
    rc1 = agent.main(["--agent", "claude", "--room", str(d), "--accept-terms", "--max-runs", "7"])
    gone = not agent.run_file(d).exists()
    agent.main(["--agent", "claude", "--room", str(d), "--accept-terms"])
finally:
    agent.loop = _real_loop
    if _env is not None:
        os.environ["ANTHROPIC_API_KEY"] = _env
check("정상 종료는 실행 상태 파일을 지운다", rc1 == 0 and gone)
check("--max-runs가 loop의 하루 한도로 간다", seen_kw.get("day_max") == agent.DAY_MAX and rc1 == 0)  # 두 번째 실행은 기본값
log = (d / ".git" / "beot" / "agent.log").read_text(encoding="utf-8")
cnt = agent._read(agent.state_file(d))
check("--accept-terms 실행 날짜 · 횟수를 기록하고 동의 내용은 저장하지 않는다", "약관 동의(--accept-terms)로 시작: 2999-04-01, 오늘 1번째" in log and "오늘 2번째" in log
      and cnt["terms"] == {"day": "2999-04-01", "count": 2} and not (d / ".git" / "beot" / "agent_consent").exists())
DAY["v"] = "2999-04-02"
check("날이 바뀌면 동의 횟수를 다시 센다", agent.record_terms(d) == 1)
agent.loop = lambda *a, **k: seen_kw.update(k) or 0
os.environ["ANTHROPIC_API_KEY"] = "k"  # API 키 실행: 약관 동의 없이 통과한다
try:
    agent.main(["--agent", "claude", "--room", str(d), "--max-runs", "7"])
finally:
    agent.loop = _real_loop
    os.environ.pop("ANTHROPIC_API_KEY", None)
check("--max-runs 7이 loop로 간다", seen_kw.get("day_max") == 7)

# --- 거부 규칙 문법(A08 · D1): 끝이 `:*`인 거부 규칙이 있으면 시작하지 않는다 ---
check("문법 검사: 끝의 `:*`는 잡고 `:**` · 보통 규칙은 통과한다", agent.bad_rules(("Bash(git push *member/*:*)", "Bash(git push *member/*:**)", "Bash(git reset *)")) == ["Bash(git push *member/*:*)"])
check("지금의 거부 목록에는 막지 못하는 문법이 없다", agent.bad_rules((*agent.GIT_DENY, *agent.BEOT_DENY)) == [])
_deny = agent.GIT_DENY
agent.GIT_DENY = (*_deny, "Bash(git push *x:*)")
try:
    rc = agent.main(["--agent", "claude", "--room", str(d)])
finally:
    agent.GIT_DENY = _deny
check("거부 목록에 막지 못하는 문법이 있으면 도우미가 시작하지 않는다(2, error 상태)", rc == 2 and "git push *x:*" in agent._read(agent.run_file(d))["msg"])
start._proc_name, agent.shutil.which = _real

# --- 전역 CLAUDE.md 경고(A16) ---
cfg = Path(tempfile.mkdtemp())
check("전역 CLAUDE.md가 없으면 경고하지 않는다", agent.global_claude_md({"CLAUDE_CONFIG_DIR": str(cfg)}) is None)
(cfg / "CLAUDE.md").write_text("# 규칙", encoding="utf-8")
check("전역 CLAUDE.md가 있으면 그 경로를 돌려준다", agent.global_claude_md({"CLAUDE_CONFIG_DIR": str(cfg)}) == cfg / "CLAUDE.md")
_g, agent.global_claude_md = agent.global_claude_md, lambda env=None: cfg / "CLAUDE.md"
agent.loop, agent.shutil.which = (lambda *a, **k: 0), (lambda n: "claude")
os.environ["ANTHROPIC_API_KEY"] = "k"
try:
    agent.main(["--agent", "claude", "--room", str(d)])
finally:
    agent.global_claude_md, agent.loop, agent.shutil.which = _g, _real_loop, _real[1]
    if _env is None:
        os.environ.pop("ANTHROPIC_API_KEY", None)
    else:
        os.environ["ANTHROPIC_API_KEY"] = _env
check("시작 때 전역 CLAUDE.md 경고 1줄을 로그에 남긴다", (d / ".git" / "beot" / "agent.log").read_text(encoding="utf-8").count("[경고] 사용자 전역 CLAUDE.md") == 1)
print("모두 통과")
