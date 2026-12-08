"""beot agent(무인 도우미) 검사: 가짜 프로젝트 서버(HTTP)와 가짜 에이전트(함수). 실제 claude·codex는 부르지 않는다. 실행: python test_agent_helper.py"""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)
from _human import human
import json
import os
import subprocess
import tempfile
import threading
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

os.environ["ROOM_DB"] = os.path.join(tempfile.mkdtemp(), "room.db")

from starlette.testclient import TestClient

from beot import agent, main as beot_main, server
from beot import join as _join

_HOME = Path(tempfile.mkdtemp())  # 횟수 한도 파일이 사용자 홈의 ~/Beot에 쓰이지 않게 한다
_join.beot_home = lambda: _HOME / "Beot"
def _set_state(i, state):
    for t in (tasks[0] if tasks else []):
        if t["id"] == i:
            t["state"] = state


# 일 실행은 두 에이전트 모두 도우미가 맡고 · 제출한다(발견 25): 작업 폴더를 그대로 쓴다.
# 가짜도 진짜처럼 맡으면 claimed, 제출하면 submitted로 바꾼다(구상 7장 Q1: 바꾸지 않으면 "맡은 채 멈춤"을 시험이 가린다)
_join.start_task = lambda d, i: (_set_state(i, "claimed"), {"path": str(d)})[1]
_join.finish_task = lambda d, i, summ: _set_state(i, "submitted")
agent.RETRY_WAIT = (0, 0, 0)  # 실패 뒤 대기(T2)는 아래에서 가짜 시계로 따로 본다
from beot.room import RoomError

TOKEN = "tok_" + "a" * 20
waits, tasks, nexts = [], [], []  # 대기 응답(앞에서부터 꺼낸다) / my_tasks 응답 / task_next 응답
review = {"rows": None, "calls": 0, "brief": None}  # brief: briefing의 seq(None이면 옛 서버처럼 거부)  # review_list 응답(None이면 검토 권한 없음 = 400)


class H(BaseHTTPRequestHandler):
    def _send(self, body, code=200):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        assert urlparse(self.path).path == "/api/events/wait"
        self._send(waits.pop(0) if waits else {"events": [], "seq": 99, "paused": False})

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        assert self.headers.get("Authorization") == f"Bearer {TOKEN}"
        if urlparse(self.path).path == "/api/call/briefing":
            return self._send({"seq": review["brief"]}) if review["brief"] is not None else self._send({"error": "알 수 없는 동작"}, 404)
        if urlparse(self.path).path == "/api/call/task_next":  # S17a: 부른 횟수를 세고 nexts에서 꺼낸다
            review["next_calls"] = review.get("next_calls", 0) + 1
            return self._send(nexts.pop(0) if nexts else {"id": None})
        if urlparse(self.path).path == "/api/call/wake_claim":  # S17a (h): wake가 None이면 옛 서버(404), 아니면 {"ok": wake}
            review.setdefault("wakes", []).append(1)
            return self._send({"ok": review["wake"]} if review.get("wake") is not None else {"error": "알 수 없는 동작"}, 200 if review.get("wake") is not None else 404)
        if urlparse(self.path).path == "/api/call/review_list":
            review["calls"] += 1
            return self._send(review["rows"], 200) if review["rows"] is not None else self._send({"error": "권한 없음"}, 400)
        assert urlparse(self.path).path == "/api/call/my_tasks", self.path
        self._send(tasks[0])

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
    t = d / ".git" / "beot"
    t.mkdir(parents=True)
    (t / "room.json").write_text(json.dumps({"room_url": f"http://127.0.0.1:{srv.server_port}", "name": "bob"}), encoding="utf-8")
    (t / "env.sh").write_text(f"export ROOM_TOKEN='{TOKEN}'\n", encoding="utf-8")
    return d


def task(i, state, reason=None):
    return {"id": i, "state": state, "reason": reason}


def ev(seq, actor, kind, **data):
    return {"seq": seq, "ts": "t", "actor": actor, "kind": kind, "data": json.dumps(data)}


def run_loop(d, n, **kw):
    runs = []
    rc = agent.loop(d, "claude", "claude", run=lambda dest, cmd, **k: (runs.append(cmd) or (0, ["끝", "tok=" + "x" * 40])), sleep=lambda s: None, max_turns=n, **kw)
    return rc, runs


# --- 명령: 권한 전체 허용을 쓰지 않고, 승인·반려 도구를 막는다 ---
c = agent.build_cmd("claude", "claude", ("Bash(pytest *)",))
check("claude 명령: 권한 우회 옵션이 없고 허용 도구가 좁다", "--dangerously-skip-permissions" not in c and "Bash(git *)" not in c and "Bash(git push *)" in c[c.index("--disallowedTools"):] and "Bash(pytest *)" in c and "-p" in c)
check("claude 명령: 무인 실행 지시를 시스템 프롬프트에 덧붙인다", c[c.index("--append-system-prompt") + 1] == agent.UNATTENDED and c.index("--append-system-prompt") < c.index("--allowedTools"))
cb = agent.build_cmd("claude", "claude", inv={"name": "bob"})
_allow, _deny = cb[cb.index("--allowedTools"):cb.index("--disallowedTools")], cb[cb.index("--disallowedTools"):]
check("발견 25: Claude에게 git은 읽기 명령만 허용한다(push · 커밋 · 가지는 도우미가 한다)", [a for a in _allow if a.startswith("Bash(git")] == ["Bash(git status *)", "Bash(git diff *)", "Bash(git log *)", "Bash(git show *)"])
check("claude 명령: 프로젝트 도구를 막는 인자는 없다(프로젝트 서버가 막는다, 설계 5절)", not any(a.startswith("mcp__") for a in c[c.index("--disallowedTools"):]))
_beot = lambda cmd: {t for t in cmd[cmd.index("--allowedTools"):cmd.index("--disallowedTools")] if t.startswith("Bash(beot")}
check("claude 명령: 벗 명령은 file · watch만 허용한다(관리 명령 없음)", _beot(agent.build_cmd("claude", "claude")) == {"Bash(beot file *)", "Bash(beot watch *)"})
check("claude 명령: --allow를 더해도 벗 명령 허용은 그대로다", "Bash(pytest *)" in c and _beot(c) == {"Bash(beot file *)", "Bash(beot watch *)"})
check("claude 명령: 아무 경로 쓰기 · 명령 실행 옵션과 file --to를 막는다(M0b 검토)", all(p in _deny for p in ("Bash(git *--output*)", "Bash(git *--upl*)", "Bash(beot file *--to*)")))
check("P3 (a): git diff --no-index로 토큰 파일을 읽지 못한다", "Bash(git *--no-index*)" in _deny)
check("거부 규칙에 `:`가 없다(옛 접두 문법 · 경고 문제가 없다, 발견 16 · 25)", not any(":" in p for p in _deny))
# 권한 문서: 거부가 허용보다 앞서고 *는 공백을 포함한 아무 글. fnmatch로 같은 뜻을 흉내 낸다
_fm = __import__("fnmatch").fnmatchcase
_allowed = lambda cmd: not any(_fm(cmd, p[5:-1]) for p in _deny if p.startswith("Bash(")) and any(_fm(cmd, p[5:-1]) for p in _allow if p.startswith("Bash("))  # noqa: E731
_table = {"git status --short": True, "git diff HEAD": True, "git push origin member/bob/1-x": False, "git push -u origin HEAD:refs/heads/member/bob/1-x": False,
          "git push origin main": False, "git push origin member/bob/1-x:member/alice/1-x": False, "git push origin --delete member/bob/1-x": False,
          "git commit -am x": False, "git checkout -b member/alice/x": False, "git config core.hooksPath x": False}
check("발견 25: git은 읽기만 허용, push(모든 형태) · 커밋 · 가지 · 설정은 거부", all(_allowed(k) == v for k, v in _table.items()))
# C0: 쓰기 도구는 작업 폴더(실행 cwd) 안만. 작업 폴더의 .git · GUARDED는 거부(B3b 실측, docs/시험/B3b_쓰기범위_실측.md)
_tool = lambda r: r.split("(")[0]  # noqa: E731
check("C0: Edit · Write 허용은 작업 폴더 상대 규칙(./**)뿐이다(경로 없는 Edit · Write가 없다)",
      [a for a in _allow if _tool(a) in ("Edit", "Write")] == ["Edit(./**)", "Write(./**)"])
check("C0: 작업 폴더의 .git · .claude · .codex · .agents · .mcp.json 쓰기를 Edit · Write 둘 다 거부한다",
      all(f"{t}(./{g}{s})" in _deny for g in (".git", ".claude", ".codex", ".agents", ".mcp.json") for s in ("", "/**") for t in ("Edit", "Write")))
_odd = (Path("C:/작업 폴더/it's \"q\""), Path("C:/작업 폴더/tasks/1-x"))
_ow = lambda cmd: [r for r in cmd if _tool(r) in ("Edit", "Write")]  # noqa: E731
check("C0: 작업 폴더 경로에 공백 · 한글 · 따옴표가 있어도 쓰기 규칙은 같다(규칙에 경로를 넣지 않는다)",
      _ow(agent.build_cmd("claude", "claude", hide=_odd, task=1)) == _ow(cb) and not any(":" in r or "작업" in r for r in _ow(cb)))
check("C0: --allow를 더해도 쓰기 거부 규칙은 그대로 실린다", all(r in c[c.index("--disallowedTools"):] for r in agent.WRITE_DENY))
x = agent.build_cmd("codex", "codex")
check("codex 명령: 작업 폴더 쓰기 샌드박스(전체 허용 아님)", x[:4] == ["codex", "exec", "--sandbox", "workspace-write"] and "--dangerously-bypass-approvals-and-sandbox" not in x)
check("beot 명령 목록에 agent가 있다", "agent" in beot_main.COMMANDS)

# --- 진짜 하위 프로세스: 출력 끝 20줄, 시간 초과 ---
import sys as _sys
code, tail = agent.run_agent(Path(tempfile.mkdtemp()), [_sys.executable, "-c", "print(*range(30), sep=chr(10))"])
check("실행: 종료 코드와 출력 끝 20줄을 돌려준다", code == 0 and tail == [str(i) for i in range(10, 30)])
check("실행: 시간이 지나면 끝낸다", agent.run_agent(Path(tempfile.mkdtemp()), [_sys.executable, "-c", "import time; time.sleep(30)"], timeout=1)[0] == "timeout")
_t0 = __import__("time").time()
_pidf = Path(tempfile.mkdtemp()) / "child.pid"  # 손자가 파이프를 물고 오래 사는 경우: 제때 돌아오고 손자도 끝나야 한다
_code = f"import subprocess,sys,time; c=subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)']); open(r'{_pidf}','w').write(str(c.pid)); time.sleep(60)"
_r = agent.run_agent(Path(tempfile.mkdtemp()), [_sys.executable, "-c", _code], timeout=3)[0]
check("실행: 손자 프로세스가 파이프를 물어도 시간에 맞춰 돌아온다", _r == "timeout" and __import__("time").time() - _t0 < 15)
_alive = subprocess.run(["tasklist", "/FI", f"PID eq {_pidf.read_text()}"], capture_output=True).stdout if os.name == "nt" else b""  # 출력은 로케일 글자라 바이트로 본다
check("실행: 시간이 지나면 손자 프로세스도 끝낸다", os.name != "nt" or _pidf.read_text().encode() not in _alive)
check("실행: 없는 프로그램은 오류로 돌려준다", agent.run_agent(Path(tempfile.mkdtemp()), ["no-such-agent-exe"])[0] == "error")
# 콘솔 없는 도우미가 에이전트 · git을 띄울 때 터미널 창이 뜨지 않는다(2026-11-21: claude 실행마다 창이 열렸다)
_seen = []


def _fake_popen(*a, **kw):
    _seen.append(kw)
    raise OSError("stop")  # 인자만 보고 실제로 띄우지 않는다


_orig_popen = agent.subprocess.Popen
agent.subprocess.Popen = _fake_popen
try:
    agent.run_agent(Path(tempfile.mkdtemp()), ["x"])
finally:
    agent.subprocess.Popen = _orig_popen
check("실행: 에이전트를 창 없이 띄운다(CREATE_NO_WINDOW)", os.name != "nt" or _seen[0]["creationflags"] & 0x08000000)

# --- 하루 한도 ---
d = workdir()
st = Path(tempfile.mkdtemp()) / "state.json"
check("하루 실행 한도: 10번까지 되고 11번째는 거부", all(agent.take_turn(d, path=st) for _ in range(10)) and not agent.take_turn(d, path=st))
st.write_text(json.dumps({"day": "2000-01-01", "runs": 99}))
check("날짜가 바뀌면 다시 센다", agent.take_turn(d, path=st) and json.loads(st.read_text())["runs"] == 1)
check("횟수 한도 파일이 작업 폴더 밖에 있다", d.resolve() not in agent.state_file(d).resolve().parents)
check("path 없이 부르면 state_file에 쓰고 작업 폴더에는 쓰지 않는다", agent.take_turn(d) and agent.state_file(d).exists() and not (d / ".git" / "beot" / "agent_state.json").exists())

# --- 흐름: 사건 → 할 일 확인 → 실행 ---
d = workdir()
tasks[:] = [[task(1, "assigned")]]
waits[:] = [{"events": [], "seq": 5, "paused": False}, {"events": [ev(6, "alice", "task_assign", task=1)], "seq": 6, "paused": False},
            {"events": [ev(7, "alice", "chat", channel="dm:alice:bob", msg_kind="ask", text="?")], "seq": 7, "paused": False}]
rc, runs = run_loop(d, 2)
check("시작할 때 이미 배정된 일이 있으면 한 번 실행한다. 같은 일은 되풀이하지 않는다", rc == 0 and len(runs) == 2)  # 시작 1회 + DM 질문 1회(배정 사건은 같은 일이라 건너뜀)
log = (d / ".git" / "beot" / "agent.log").read_text(encoding="utf-8")
check("로그에 시작·끝이 남고 토큰·긴 비밀값은 없다", "도우미 시작" in log and "실행 끝: 종료=0" in log and TOKEN not in log and "x" * 40 not in log)

d = workdir()
tasks[:] = [[task(2, "rejected", "충돌: a.py")]]
waits[:] = [{"events": [], "seq": 1, "paused": False}]
_mm, agent.merge_main = agent.merge_main, lambda dest, tid, path: "conflict"  # 도우미가 기본 가지를 합친 뒤 에이전트가 충돌 표시를 푼다(K11-2)
try:
    rc, runs = run_loop(d, 1)
finally:
    agent.merge_main = _mm
check("충돌로 반려된 일도 실행한다(도우미 병합 뒤 충돌 풀기 프롬프트)", len(runs) == 1 and runs[0][2] == agent.MERGE_PROMPT.format(id=2))

# --- 멈춤: 리더가 멈추면 실행하지 않고, 풀리면 쌓인 일을 확인한다 ---
d = workdir()
tasks[:] = [[task(3, "assigned")]]
waits[:] = [{"events": [], "seq": 1, "paused": True}, {"events": [ev(2, "alice", "task_assign", task=3)], "seq": 2, "paused": True},
            {"events": [], "seq": 2, "paused": False}]
rc, runs = run_loop(d, 1)
log = (d / ".git" / "beot" / "agent.log").read_text(encoding="utf-8")
check("멈춤 동안은 실행하지 않고, 풀리면 기다리던 일을 실행한다", len(runs) == 1 and "멈췄다" in log)

# --- 할 일이 없으면 실행하지 않는다(내가 쓴 글·무관한 사건) ---
tasks[:] = [[task(4, "claimed"), task(5, "approved")]]
check("질문 판별: 내가 쓴 글·남의 DM·일반 글은 내게 온 질문이 아니다",
      not agent.asks_me(ev(2, "bob", "chat", channel="dm:alice:bob", msg_kind="ask"), "bob")
      and not agent.asks_me(ev(3, "alice", "chat", channel="dm:alice:carol", msg_kind="ask"), "bob")
      and not agent.asks_me(ev(4, "alice", "chat", channel="dm:alice:bob", msg_kind="note"), "bob")
      and agent.asks_me(ev(5, "alice", "chat", channel="dm:alice:bob", msg_kind="ask"), "bob"))
check("진행 중·승인된 일만 있으면 확인해도 표지가 비어 있다", agent.pending({"room_url": f"http://127.0.0.1:{srv.server_port}"}, TOKEN) == set())

# --- 선행 일(D3): 막힌 일은 실행하지 않고, 선행이 승인되면 새 표지로 실행한다 ---
d = workdir()
tasks[:] = [[{**task(8, "assigned"), "blocked_by": [7]}]]
waits[:] = [{"events": [], "seq": 1, "paused": False}, {"events": [ev(2, "alice", "review_decide", task=7)], "seq": 2, "paused": False}]
real_api, api_calls, run_at = agent.api_call, [], []
def api_then_unblock(*a, **k):  # 첫 확인 뒤 선행 일이 승인된 것으로 바꾼다
    r = real_api(*a, **k)
    api_calls.append(1)
    tasks[0] = [{**task(8, "assigned"), "blocked_by": []}]
    return r
agent.api_call = api_then_unblock
try:
    agent.loop(d, "claude", "claude", run=lambda dest, cmd, **k: (run_at.append(len(api_calls)) or (0, [])), sleep=lambda s: None, max_turns=1)
finally:
    agent.api_call = real_api
check("선행 일이 남은 일은 실행하지 않고, 선행 승인 뒤 같은 일을 실행한다", run_at == [2])

# --- 로그인 끝남 ---
import beot.watch as watch
orig = watch.fetch
watch.fetch = lambda *a, **k: (_ for _ in ()).throw(PermissionError())
out = []
check("로그인이 끝나면 1로 끝난다", agent.loop(workdir(), "claude", "claude", out=out.append) == 1 and out)
watch.fetch = orig

# --- 오류 시 재시도 간격이 늘어난다 ---
calls, sleeps = [], []
def flaky(*a, **k):
    calls.append(1)
    if len(calls) < 4:
        raise OSError("끊김")
    return {"events": [], "seq": 1, "paused": False}
watch.fetch = flaky
tasks[:] = [[task(6, "assigned")]]
agent.loop(workdir(), "claude", "claude", run=lambda *a, **k: (0, []), sleep=sleeps.append, max_turns=1)
check("네트워크 오류는 1, 2, 4초로 늘려 다시 붙는다", sleeps == [1, 2, 4])
watch.fetch = lambda *a, **k: {}["코드 결함"]
try:
    agent.loop(workdir(), "claude", "claude", sleep=lambda s: None, max_turns=1)
    check("네트워크 오류가 아닌 예외는 삼키지 않는다", False)
except KeyError:
    check("네트워크 오류가 아닌 예외는 삼키지 않는다(main이 오류로 남긴다)", True)
watch.fetch = orig

# --- 일 확인(my_tasks)이 한 번 실패해도 다음 바퀴에 다시 확인해 일을 잃지 않는다 ---
real_pending, pend = agent.pending, []
def pending_once(*a, **k):
    pend.append(1)
    if len(pend) == 1:
        raise OSError("503")
    return real_pending(*a, **k)
tasks[:] = [[task(9, "assigned")]]
waits[:] = []
agent.pending = pending_once
try:
    _, runs = run_loop(workdir(), 1)
finally:
    agent.pending = real_pending
check("일 확인이 실패하면 사건 없이도 다음 바퀴에 다시 확인해 실행한다", len(pend) == 2 and len(runs) == 1)

d = workdir()
lf = d / ".git" / "beot" / "agent.log"
lf.write_text("x" * (agent.LOG_MAX + 1), encoding="utf-8")
agent.log(d, "새 줄")
check("agent.log가 크기를 넘으면 1벌만 남기고 새로 쓴다", lf.with_name("agent.log.1").stat().st_size > agent.LOG_MAX and lf.read_text(encoding="utf-8").count("\n") == 1)

# --- 인증: API 키가 있으면 통과, 없으면 실행마다 --accept-terms가 필요하다 ---
d = workdir()
mark = d / ".git" / "beot" / "agent_consent"
check("API 키가 있으면 accept 없이 통과하고 동의 파일을 만들지 않는다", agent.check_auth("claude", d, False, env={"ANTHROPIC_API_KEY": "k"}) and not mark.exists())
check("키도 --accept-terms도 없으면 거부", not agent.check_auth("claude", d, False, env={}))
try:
    agent.check_auth("claude", d, False, inp=lambda p: "yes", env={})
    _typeerr = False
except TypeError:
    _typeerr = True
check("입력(yes)으로 동의하는 경로가 없다", _typeerr)
check("--accept-terms는 그 실행에만 통하고 동의가 남지 않는다", agent.check_auth("claude", d, True, env={}) and not agent.check_auth("claude", d, False, env={}) and not mark.exists())
mark.write_text("claude", encoding="utf-8")
check("옛 동의 파일이 있어도 거부하고 그 파일을 지운다", not agent.check_auth("claude", d, False, env={}) and not mark.exists())
mark.write_text("claude", encoding="utf-8")
check("codex는 OPENAI_API_KEY가 있어도 --accept-terms 없이는 거부한다(구독 로그인일 수 있다)", not agent.check_auth("codex", d, False, env={"OPENAI_API_KEY": "k"}) and agent.check_auth("codex", d, True, env={"OPENAI_API_KEY": "k"}))
check("키가 있을 때도 옛 동의 파일을 지운다", agent.check_auth("claude", d, False, env={"ANTHROPIC_API_KEY": "k"}) and not mark.exists())

# --- 리더의 멈춤(서버) ---
r = server.room
tok_o = r.init("alice")
tok_b = r.admin_add("bob", "member")
o, tok_h = human(r, "alice", token=True)
b = r.auth(tok_b)  # o: 사람 세션(멈춤 풀기는 사람 전용)
try:
    r.agent_pause(b, "bob", True)
    ok = False
except RoomError:
    ok = True
check("팀원은 도우미를 멈출 수 없다", ok and not r.agent_paused("bob"))
check("리더가 멈추고 푼다", r.agent_pause(o, "bob", True)["paused"] and r.agent_paused("bob") and [m for m in r.members_list(o) if m["name"] == "bob"][0]["agent_paused"]
      and not r.agent_pause(o, "bob", False)["paused"] and not r.agent_paused("bob"))
try:
    r.agent_pause(o, "nobody", True)
    ok = False
except RoomError:
    ok = True
check("없는 멤버는 거부", ok)
cl = TestClient(server.Bearer(server.mcp.streamable_http_app()))
hb = {"Authorization": f"Bearer {tok_b}"}
r.agent_pause(o, "bob", True)
check("대기 응답이 멈춤 상태를 알린다", cl.get("/api/events/wait", headers=hb, params={"seq": 10**6, "timeout": 0}).json()["paused"] is True)
check("화면 API로 리더만 멈춘다", cl.post("/api/call/agent_pause", headers=hb, json={"member": "bob", "paused": False}).status_code == 400
      and cl.post("/api/call/agent_pause", headers={"Authorization": f"Bearer {tok_h}"}, json={"member": "bob", "paused": False}).status_code == 200)

# --- Codex 흐름: Codex는 파일만 고치고, 커밋·push·제출은 도우미(finish_task)가 한다. 실제 git·Codex는 부르지 않는다 ---
from beot import join as _join
cx = agent.build_cmd("codex", "codex", inv={"room_url": "http://127.0.0.1:1"}, task=7)
check("codex 명령: 프로젝트 MCP를 알리고 일 번호를 넣으며 토큰은 인자에 없다", "mcp_servers.beot.url=http://127.0.0.1:1/mcp" in " ".join(cx) and "#7" in cx[-1] and "ROOM_TOKEN" in " ".join(cx) and "tok_" not in " ".join(cx))
check("codex 명령: 일 프롬프트는 커밋 · push를 도우미에게 맡긴다", "커밋 · push · 제출은 하지 않는다" in cx[-1] and "git은 상태를 읽는 명령만" in cx[-1])
calls, fin, dirty = [], [], {"v": True}
_orig = (_join.start_task, _join._git, _join.finish_task)
_join.start_task = lambda d, i: {"path": str(Path(tempfile.mkdtemp()))}
_join._git = lambda d, *a: types.SimpleNamespace(stdout=" M a.py" if dirty["v"] else "")
_join.finish_task = lambda d, i, summ: fin.append((i, summ))
cdir = Path(tempfile.mkdtemp()); (cdir / ".git" / "beot").mkdir(parents=True)
_tmp = str(_HOME / "Beot" / ".agent" / "tmp")
_ce = agent.codex_env({"PATH": "p", "TEMP": r"C:\Temp", "TMP": r"C:\Temp", "X": "1"})
check("발견 26: Codex 환경의 TEMP · TMP는 Windows에서 ~/Beot/.agent/tmp(폴더를 만든다), 다른 값은 그대로",
      (_ce == {"PATH": "p", "TEMP": _tmp, "TMP": _tmp, "X": "1"} and Path(_tmp).is_dir()) if os.name == "nt" else _ce["TEMP"] == r"C:\Temp")
_oe = {"TEMP": r"C:\Temp", "TMP": r"C:\Temp", "ROOM_TOKEN": "t"}
check("발견 4: 앱의 [열기] · launch의 환경(open_env)도 codex는 같은 폴더, claude · gemini는 받은 값 그대로",
      _join.open_env("codex", _oe) == agent.codex_env(_oe) and _join.open_env("claude", _oe) is _oe and _join.open_env("gemini", _oe) is _oe)
cenv = []


def fake_codex(dest, cmd, env=None, timeout=None):
    cenv.append(env)
    calls.append((cmd, env["ROOM_TOKEN"]))
    if "-o" in cmd: Path(cmd[cmd.index("-o") + 1]).write_text("a.py를 고쳤다", encoding="utf-8")
    return (0, ["작업 중", "tokens used", "12,823"])
agent.task_turn(cdir, {"room_url": "http://127.0.0.1:1"}, "tok_" + "z" * 20, {(7, "assigned", "")}, False, "codex", fake_codex)
check("codex 명령: disabled_tools 인자는 없다(프로젝트 서버가 막는다)", not any("disabled_tools" in a for a in cx))
check("codex: 일을 맡고 Codex를 한 번 돌린 뒤 도우미가 제출한다(요약은 마지막 줄)", len(calls) == 1 and calls[0][1] == "tok_" + "z" * 20 and fin == [(7, "a.py를 고쳤다")])
dirty["v"] = False; fin.clear()
agent.task_turn(cdir, {"room_url": "http://127.0.0.1:1"}, "tok_" + "z" * 20, {(8, "assigned", "")}, False, "codex", fake_codex)
check("codex: 바뀐 파일이 없으면 제출하지 않는다", not fin)
check("발견 26: Codex 일 실행의 환경은 codex_env를 거친다(토큰 포함)", cenv[0]["ROOM_TOKEN"] and (cenv[0]["TEMP"] == cenv[0]["TMP"] == _tmp if os.name == "nt" else True))
dirty["v"] = True; calls.clear()
agent.task_turn(cdir, {"room_url": "http://127.0.0.1:1"}, "tok_" + "z" * 20, {(9, "rejected", "충돌: main과 합쳐지지 않는다")}, False, "codex", fake_codex)
check("codex: 충돌 반려인데 작업 폴더가 더러우면 병합 · 실행하지 않는다(K11-2)", not calls and not fin)
agent.task_turn(cdir, {"room_url": "http://127.0.0.1:1"}, "tok_" + "z" * 20, set(), True, "codex", fake_codex)
check("codex: 질문만 있으면 답하는 실행을 한 번 한다", len(calls) == 1 and "chat_post" in calls[0][0][-1])
dirty["v"], fin[:], ccalls = True, [], []


def fake_claude(path, cmd, env=None, timeout=None, stdout_file=None):  # Claude 최종 응답은 stdout(마지막 줄 = 요약)
    ccalls.append((cmd, stdout_file))
    Path(stdout_file).write_text("자세한 설명\na.py를 고쳤다\n", encoding="utf-8")
    return 0, ["a.py를 고쳤다"]


agent.task_turn(cdir, {"room_url": "http://127.0.0.1:1", "name": "bob"}, "tok_" + "z" * 20, {(31, "assigned", "")}, False, "claude", fake_claude, agent="claude", mcp=Path("m.json"))
cc = ccalls[0][0] if ccalls else []
check("발견 25: Claude도 일은 도우미가 맡고 · 제출한다(일 프롬프트, 요약은 stdout 마지막 줄)", len(ccalls) == 1 and cc[2] == agent.TASK_PROMPT.format(id=31)
      and ccalls[0][1] is not None and fin == [(31, "a.py를 고쳤다")] and "--mcp-config" in cc and "Bash(git push *)" in cc[cc.index("--disallowedTools"):])
order, _set_run = [], agent.set_run
agent.set_run = lambda dest, state, **kw: (order.append(state), _set_run(dest, state, **kw))[1]
agent.task_turn(cdir, {"room_url": "http://127.0.0.1:1"}, "tok_" + "z" * 20, {(21, "assigned", ""), (22, "assigned", "")}, True, "codex",
                 lambda *a, **k: (order.append("run"), fake_codex(*a, **k))[1], more=lambda: True)
agent.set_run = _set_run
check("⑮ U-E 하트비트: Codex 일 2개 + 질문 실행마다 바로 앞에 working 1번", order == ["working", "run"] * 3)
_join.start_task, _join._git, _join.finish_task = _orig

# --- K6 깨우기 확장(R-2 = M3-6): 답 · 결정 답 · 제출 도착 ---
check("K6 깨우기: 내 글에 달린 answer(내 질문의 답 · 내 결정 요청의 사람 답)에 깬다", agent.asks_me(ev(9, "alice", "chat", msg_kind="answer", reply_to=3, reply_to_actor="bob"), "bob"))
check("K6 깨우기: 남의 글에 달린 answer · @가 있는 note에는 깨지 않는다", not agent.asks_me(ev(9, "alice", "chat", msg_kind="answer", reply_to=3, reply_to_actor="carol"), "bob")
      and not agent.asks_me(ev(9, "alice", "chat", text="@bob 참고", mentions=["bob"]), "bob")
      and not agent.asks_me(ev(9, "alice", "chat", msg_kind="answer", reply_to=3), "bob"))
d = workdir()
tasks[:] = [[]]
waits[:] = [{"events": [], "seq": 1, "paused": False}, {"events": [ev(2, "alice", "chat", msg_kind="answer", reply_to=1, reply_to_actor="bob")], "seq": 2, "paused": False}]
rc, runs = run_loop(d, 1)
check("K6 흐름: 할 일이 없어도 내 질문의 답이 오면 한 번 실행한다", rc == 0 and len(runs) == 1)
d = workdir()
review.update(rows=[{"id": 4, "assignee": "carol", "submitted_at": "t1"}, {"id": 5, "assignee": "bob", "submitted_at": "t1"}], calls=0)
waits[:] = [{"events": [], "seq": 1, "paused": False}, {"events": [ev(2, "carol", "task_submit", task=4)], "seq": 2, "paused": False},
            {"events": [ev(3, "carol", "task_note", task=4)], "seq": 3, "paused": False}, {"events": [ev(4, "dave", "task_submit", task=6)], "seq": 4, "paused": False}]
review_runs = []
agent.loop(d, "claude", "claude", run=lambda dest, cmd, **k: (review_runs.append(cmd) or (0, [])), sleep=lambda s: None, max_turns=1)
log = (d / ".git" / "beot" / "agent.log").read_text(encoding="utf-8")
check("K6 흐름: 남의 제출이 오면 검토자의 도우미가 깨어 1차 의견 실행을 한다(내 제출은 빼고)", len(review_runs) == 1 and "검토 [4]" in log and review["calls"] == 1)
check("K6 프롬프트: 답 · 결정 답 · 검토 의견을 다루고 승인 · 반려는 하지 않는다", agent.WAKE_MORE in agent.ASK_PROMPT and "push" not in agent.ASK_PROMPT + agent.TASK_PROMPT.replace("커밋 · push · 제출은 하지 않는다", "") and "review_list" in agent.WAKE_MORE and "1차 의견" in agent.WAKE_MORE)
d = workdir()
review.update(rows=None, calls=0)
waits[:] = [{"events": [], "seq": 1, "paused": False}, {"events": [ev(2, "carol", "task_submit", task=4)], "seq": 2, "paused": False},
            {"events": [ev(3, "carol", "task_submit", task=7)], "seq": 3, "paused": False}]
import beot.watch as _w
_real_fetch = _w.fetch
_w.fetch = lambda *a, **k: _real_fetch(*a, **k) if waits else (_ for _ in ()).throw(PermissionError())  # 대기 응답이 떨어지면 loop를 끝낸다(실행이 없어 max_turns에 닿지 않는다)
try:
    rc, runs = run_loop(d, 1)
finally:
    _w.fetch = _real_fetch
check("K6 흐름: 검토 권한이 없으면(400) 실행하지 않고 다음 제출부터는 묻지 않는다", not runs and review["calls"] == 1)
review.update(rows=None, calls=0)
# --- K7 도우미 신뢰성: 실패 분류 · 1회 재시도 · 서킷 · 하트비트 · 사건 커서 ---
check("K7 분류: 성공 · 시간 초과 · 실행 파일 · 로그인 · 사용량 한도 · 기타", [agent.classify(c, t) for c, t in ((0, []), ("timeout", []), ("error", ["x"]), (1, ["Error: Not logged in"]), (1, ["429 usage limit reached"]), (1, ["boom"]))]
      == ["ok", "timeout", "start", "login", "quota", "other"])


def flaky_loop(d, results, n, **kw):  # results를 앞에서부터 실행 결과로 돌려준다
    out = []
    def run(dest, cmd, **k):
        out.append(cmd)
        return results.pop(0) if results else (0, [])
    _w.fetch = lambda *a, **k: _real_fetch(*a, **k) if waits else (_ for _ in ()).throw(PermissionError())
    try:
        rc = agent.loop(d, "claude", "claude", run=run, sleep=lambda s: None, max_turns=n, **kw)
    finally:
        _w.fetch = _real_fetch
    return rc, out


d = workdir()
_dm = {"events": [ev(1, "alice", "chat", channel="dm:alice:bob", msg_kind="ask")], "seq": 1, "paused": False}  # 재시도는 Claude의 질문 실행에 있다(일 실행은 다음 바퀴, 발견 25)
tasks[:] = [[]]
waits[:] = [_dm]
rc, out = flaky_loop(d, [(1, ["boom"]), (0, ["끝"])], 1)
log = (d / ".git" / "beot" / "agent.log").read_text(encoding="utf-8")
st = json.loads(agent.run_file(d).read_text(encoding="utf-8")) if agent.run_file(d).exists() else {}
check("K7 재시도: 기타 실패는 1번 다시 하고 성공하면 이어 간다", rc == 0 and len(out) == 2 and "1번 다시 한다" in log)
check("K7 재시도: 재시도도 실행 횟수 1회로 센다", json.loads(agent.state_file(d).read_text())["runs"] == 2)
order = []
agent.set_run = lambda dest, state, **kw: (order.append(state), _set_run(dest, state, **kw))[1]
d = workdir()
waits[:] = [_dm]
_flaky = [(1, ["boom"]), (0, ["끝"])]
_w.fetch = lambda *a, **k: _real_fetch(*a, **k) if waits else (_ for _ in ()).throw(PermissionError())
try:
    agent.loop(d, "claude", "claude", run=lambda dest, cmd, **k: (order.append("run"), _flaky.pop(0))[1], sleep=lambda s: None, max_turns=1)
finally:
    _w.fetch, agent.set_run = _real_fetch, _set_run
check("⑮ U-E 하트비트: Claude 재시도 바로 앞에 working 1번", [x for x in order if x in ("working", "run")] == ["working", "run", "working", "run"])
d = workdir()
waits[:] = [{"events": [], "seq": 1, "paused": False}] + [{"events": [ev(i, "alice", "task_assign", task=11)], "seq": i, "paused": False} for i in (2, 3, 4)]
tasks[:] = [[task(11, "assigned")]]
rc, out = flaky_loop(d, [(1, ["boom"])] * 10, None)
st = json.loads(agent.run_file(d).read_text(encoding="utf-8"))
check("K7 서킷: 연달아 3번 실패하면 멈추고(종료 5) 실패한 일은 사건마다 다시 해 본다(일 실행은 즉시 재시도 없음, 발견 25)", rc == agent.CIRCUIT and len(out) == 3)
check("K7 서킷: 상태 파일이 error와 실패 종류를 남긴다(앱이 이유를 보인다)", st["state"] == "error" and st["fail"] == "other" and "실행 실패" in st["msg"])
d = workdir()
tasks[:] = [[task(11, "assigned")]]  # 위 시험의 가짜 맡기가 claimed로 바꿨다
waits[:] = [{"events": [], "seq": 1, "paused": False}]
rc, out = flaky_loop(d, [(1, ["Error: not logged in. Please run /login"])], None)
check("K7 서킷: 로그인 만료는 다시 하지 않고 1번째에 멈춘다", rc == agent.CIRCUIT and len(out) == 1 and json.loads(agent.run_file(d).read_text(encoding="utf-8"))["fail"] == "login")
d = workdir()
tasks[:] = [[task(12, "assigned")]]
waits[:] = [{"events": [], "seq": 7, "paused": False}]
rc, out = flaky_loop(d, [], 1)
st = json.loads(agent.run_file(d).read_text(encoding="utf-8")) if agent.run_file(d).exists() else None
check("K7 하트비트: 정상 종료 뒤 상태 파일은 지워지지 않고(loop만 돌림) beat 시각이 있다", st and st.get("beat") and st.get("last") == "ok")
url = f"http://127.0.0.1:{srv.server_port}"
check("K7 커서: 사건 번호와 실행한 일 표지를 작업 폴더 밖에 남긴다", agent.load_cursor(d, url)[:2] == (7, {(12, "assigned", "")}) and d.resolve() not in agent.cursor_file(d).resolve().parents)
waits[:] = [{"events": [], "seq": 7, "paused": False}]
rc, out = flaky_loop(d, [], 1)
check("K7 커서: 다시 켜도 같은 일을 되풀이하지 않는다", rc == 1 and not out)
check("K7 커서: 다른 프로젝트 주소의 커서는 쓰지 않는다", agent.load_cursor(d, "http://127.0.0.1:1") == (0, set(), False, False))
review["brief"] = 3
_seqs = []
_w.fetch = lambda u, t, sq, w, ua=None: (_seqs.append(sq), (_ for _ in ()).throw(PermissionError()))[1]
try:
    agent.loop(d, "claude", "claude", run=lambda *a, **k: (0, []), sleep=lambda s: None, max_turns=1)
finally:
    _w.fetch = _real_fetch
    review["brief"] = None
check("K7 커서: 프로젝트의 마지막 번호가 저장한 번호보다 작으면(프로젝트 DB가 새로 생김) 처음부터 받는다", _seqs == [0])

# --- U-C 검토 반영 ---
check("검토 4: 작업 출력의 test_login · file.py:401 · 429줄은 로그인 · 한도 실패로 보지 않는다", [agent.classify(1, t) for t in (["FAILED tests/test_login.py::test_login"], ["file.py:401: AssertionError"], ["line 429"])] == ["other"] * 3)
d = workdir()
tasks[:] = [[]]
waits[:] = [{"events": [], "seq": 1, "paused": False}, {"events": [ev(2, "alice", "chat", channel="dm:alice:bob", msg_kind="ask")], "seq": 2, "paused": False},
            {"events": [], "seq": 2, "paused": False}]
rc, out = flaky_loop(d, [(1, ["boom"]), (1, ["boom"]), (0, ["끝"])], 2)
check("검토 3: 질문 답 실행이 실패하면 새 사건 없이 다음 바퀴에 다시 한다", rc == 0 and len(out) == 3)
d = workdir()
tasks[:] = [[]]
waits[:] = [{"events": [], "seq": 1, "paused": True}, {"events": [ev(2, "alice", "chat", channel="dm:alice:bob", msg_kind="ask")], "seq": 2, "paused": True}]
rc, out = flaky_loop(d, [], 1)
check("검토 3: 멈춘 동안 온 질문은 커서에 미뤄 두고, 다시 켜면 그 질문으로 실행한다", not out and agent.load_cursor(d, url)[2] is True)
waits[:] = [{"events": [], "seq": 2, "paused": False}]
rc, out = flaky_loop(d, [], 1)
check("검토 3: (이어서) 다시 켠 도우미가 미룬 질문을 처리한다", rc == 0 and len(out) == 1 and agent.load_cursor(d, url)[2] is False)
d = workdir()
review.update(rows=[{"id": 4, "assignee": "carol", "submitted_at": "t1"}], calls=0)
waits[:] = [{"events": [], "seq": 1, "paused": False}, {"events": [ev(2, "carol", "task_submit", task=4)], "seq": 2, "paused": False}, {"events": [], "seq": 2, "paused": False}]
rc, out = flaky_loop(d, [(1, ["boom"]), (1, ["boom"]), (0, [])], 2)
check("검토 2: 검토 실행이 실패하면 다음 제출 사건 없이 다시 본다", rc == 0 and len(out) == 3 and review["calls"] == 2)
review.update(rows=None, calls=0)

# --- K15-3: 계획이 바뀐 진행 중인 일(plan_flag)도 다시 실행한다 ---
d = workdir()
tasks[:] = [[{**task(20, "claimed"), "plan_flag": "changed", "plan_seq": 9}]]
waits[:] = [{"events": [], "seq": 9, "paused": False}]
rc, runs = flaky_loop(d, [], 1)
check("K15-3 ②: claimed인데 plan_flag가 있는 일을 실행한다", len(runs) == 1)
tasks[:] = [[{**task(20, "claimed"), "plan_flag": "changed", "plan_seq": 9}]]
waits[:] = [{"events": [], "seq": 9, "paused": False}]
rc, runs = flaky_loop(d, [], 1)
check("같은 계획 표지(같은 plan_seq)는 다시 실행하지 않는다", not runs)
tasks[:] = [[{**task(20, "claimed"), "plan_flag": "gone", "plan_seq": 12}]]
waits[:] = [{"events": [ev(12, "system:plan", "plan_changed", task=20, flag="gone")], "seq": 12, "paused": False}]
rc, runs = flaky_loop(d, [], 1)
check("표지가 바뀌면(gone) 다시 실행한다", len(runs) == 1)
check("표지 3번째 칸: 사유 + 구분자 + 표지:사건번호, 표지가 없으면 사유만(옛 커서와 같은 3칸)",
      agent.task_mark({"reason": "r", "plan_flag": "changed", "plan_seq": 3}) == "r\x1fchanged:3" and agent.task_mark({"reason": "r"}) == "r"
      and len(agent.load_cursor(d, f"http://127.0.0.1:{srv.server_port}")[1].pop()) == 3)
check("일 프롬프트에 계획 표지 문장이 있다", agent.PLAN_FLAG in agent.TASK_PROMPT)

# --- 구상 1장 R3: 일 스레드의 답을 커서에 남기고, 이어 한 실행이 실패하면 되돌린다 ---
d, url = workdir(), f"http://127.0.0.1:{srv.server_port}"
tasks[:] = [[task(40, "claimed")]]
waits[:] = [{"events": [ev(2, "alice", "chat", msg_kind="answer", task=40, reply_to=1, reply_to_actor="bob")], "seq": 2, "paused": True}]
rc, runs = flaky_loop(d, [], 1)  # 답을 받고 실행 전에 꺼진다
check("R3: 답 사건을 받으면 실행 전에 커서에 남긴다", not runs and agent.load_answered(d, url) == {40: 2})
waits[:] = [{"events": [], "seq": 2, "paused": False}, {"events": [], "seq": 2, "paused": False}]
rc, runs = flaky_loop(d, [(1, ["boom"])], 2)
check("R3: 다시 켠 도우미가 그 일을 답 표지로 실행하고, 실패하면 다음 바퀴에 다시 실행한다",
      len(runs) == 2 and all(c[2] == agent.TASK_PROMPT.format(id=40) for c in runs) and agent.load_answered(d, url) == {})
check("R3: 다른 프로젝트 주소의 답은 쓰지 않는다", agent.load_answered(d, "http://127.0.0.1:1") == {})

# --- 구상 1장 T2: 실패 뒤 1 · 5 · 15분 기다린다. 대기 중에도 사건은 받고, 서킷 수는 그대로 ---
import time as _time
d, clock, truns = workdir(), [0.0], []
tasks[:] = [[task(50, "assigned")]]
waits[:] = [{"events": [], "seq": i, "paused": False} for i in range(1, 7)]


def _tick_fetch(*a, **k):  # 바퀴마다 100초가 지난다
    if not waits:
        raise PermissionError()
    clock[0] += 100
    return _real_fetch(*a, **k)


agent.RETRY_WAIT, agent.time = (60, 300), types.SimpleNamespace(time=_time.time, strftime=_time.strftime, monotonic=lambda: clock[0])
_w.fetch = _tick_fetch
try:
    rc = agent.loop(d, "claude", "claude", run=lambda dest, cmd, **k: (truns.append(cmd), (1, ["boom"]))[1], sleep=lambda s: None)
finally:
    agent.RETRY_WAIT, agent.time, _w.fetch = (0, 0, 0), _time, _real_fetch
check("T2: 1번째 실패 뒤 60초, 2번째 뒤 300초를 기다려 3번째 실패에서 서킷(바퀴 5개에 실행 3번)", rc == agent.CIRCUIT and len(truns) == 3 and len(waits) == 1)

# --- 구상 5장 S1: 무인 에이전트 실행 환경에 BEOT_ 토큰이 없다(일 · 질문 실행, Claude 질문만 실행) ---
os.environ["BEOT_TUNNEL_TOKEN_S1TEST"] = "x"
envs, cmds, dirs = [], [], []
_cap = lambda dest, cmd, **k: (envs.append(k.get("env")), cmds.append(cmd), (0, []))[2]  # noqa: E731
try:
    d = workdir()
    tasks[:] = [[task(60, "assigned")]]
    waits[:] = [{"events": [ev(2, "alice", "chat", channel="dm:alice:bob", msg_kind="ask", text="?")], "seq": 2, "paused": False}]
    agent.loop(d, "claude", "claude", run=_cap, sleep=lambda s: None, max_turns=1)
    dirs += [d, d]
    d = workdir()
    dirs.append(d)
    tasks[:] = [[]]
    waits[:] = [{"events": [ev(2, "alice", "chat", channel="dm:alice:bob", msg_kind="ask", text="?")], "seq": 2, "paused": False}]
    agent.loop(d, "claude", "claude", run=_cap, sleep=lambda s: None, max_turns=1)
finally:
    del os.environ["BEOT_TUNNEL_TOKEN_S1TEST"]
_rp = lambda p: (lambda s: "/" + s[0].lower() + s[2:] if s[1:2] == ":" else s)(Path(p).resolve().as_posix())  # noqa: E731
_hd = agent.build_cmd("claude", "claude", hide=(d, d.parent / "tasks" / "1-x"))
check("P3 (a): Claude 무인 실행은 프로젝트 작업 폴더 · 일 작업 폴더의 .mcp.json · .git/beot/** 읽기를 절대 경로(//)로 거부한다",
      all(f"Read(/{_rp(r)}/{rel})" in _hd[_hd.index("--disallowedTools"):] for r in (d, d.parent / "tasks" / "1-x") for rel in (*_join.SECRET_FILES, ".git/beot/**"))
      and all(r.startswith("Read(//") and ":" not in r for r in agent.read_deny((d,))))
check("P3 (a): 실행 3번(일 · 질문 · Claude 질문만)의 명령 모두에 프로젝트 작업 폴더의 거부 규칙이 실린다",
      len(cmds) == 3 and all(f"Read(/{_rp(x)}/.git/beot/**)" in c for c, x in zip(cmds, dirs)))
check("S1: 실행 3번 모두 환경을 넘기고 BEOT_ 키가 없다(PATH는 있다)",
      len(envs) == 3 and all(e is not None and "PATH" in e and not any(k.upper().startswith("BEOT_") for k in e) for e in envs))

# S17a 묶음 5 + 구상 1장 R1 · M3: 실패한 일은 맡은 채(claimed) 멈추지 않고 다시 실행한다(같은 날 1번, 앞 변경을 이어 하라는 줄)
url = f"http://127.0.0.1:{srv.server_port}"
d = workdir()
tasks[:] = [[task(40, "assigned")]]
waits[:] = [{"events": [], "seq": 1, "paused": False}] + [{"events": [ev(i, "alice", "task_note", task=40)], "seq": i, "paused": False} for i in (2, 3)]
rc, out = flaky_loop(d, [(1, ["boom"]), (0, ["끝"])], None)
check("R1: 실패 뒤 맡은 채인 일을 다음 바퀴에 다시 실행하고, 다시 하는 실행에는 이어 하라는 줄", len(out) == 2 and agent.RESUME_LINE not in out[0][2]
      and out[1][2] == agent.TASK_PROMPT.format(id=40) + agent.RESUME_LINE)
check("R1: 끝까지 돈 실행에 바뀐 파일이 없으면 doing에서 빠진다(같은 날 3번째 없음)", agent.load_doing(d, url) == {})
d = workdir()
tasks[:] = [[task(41, "claimed")]]
agent.save_cursor(d, url, 1, {(41, "assigned", "")}, doing={41: agent.today()})  # 실행 중 꺼진 도우미
waits[:] = [{"events": [], "seq": 1, "paused": False}]
rc, out = flaky_loop(d, [], None)
check("R1: 도우미를 다시 켜면(커서) 맡은 채 멈춘 일을 다시 한다", len(out) == 1 and out[0][2].endswith(agent.RESUME_LINE))
d = workdir()
tasks[:] = [[task(42, "claimed")]]
waits[:] = [{"events": [], "seq": 1, "paused": False}]
rc, out = flaky_loop(d, [], None)
check("R1: 도우미가 시작하지 않은 claimed 일(사람이 대화형으로 맡음)은 실행하지 않는다", out == [])
_real_start = _join.start_task
_join.start_task = lambda d, i: (_ for _ in ()).throw(SystemExit("거부"))
d = workdir()
tasks[:] = [[task(43, "assigned")]]
waits[:] = [{"events": [], "seq": 1, "paused": False}, {"events": [ev(2, "alice", "task_note", task=43)], "seq": 2, "paused": False}]
_starts = []
_join.start_task = lambda d, i: (_starts.append(i), (_ for _ in ()).throw(SystemExit("거부")))[1]
rc, out = flaky_loop(d, [], None)
_join.start_task = _real_start
check("R1: start_task 실패도 실패로 세어 다음 바퀴에 다시 해 본다", _starts == [43, 43] and out == [])

# 자동 분배: 할 일이 없고 auto_pick=1이면 task_next 1번 → 받은 일을 실행. auto_pick=0이면 부르지 않는다
d = workdir()
tasks[:] = [[]]
review["next_calls"] = 0
nexts[:] = [{"id": 50, "state": "claimed", "assignee": "bob"}]
waits[:] = [{"events": [], "seq": 1, "paused": False, "limits": {"runs_day": 0, "auto_pick": 1}}]
rc, out = flaky_loop(d, [], None)
check("자동 분배: 빈 할 일 + auto_pick=1 → task_next 1번 → 그 일을 실행", review["next_calls"] == 1 and len(out) == 1 and out[0][2] == agent.TASK_PROMPT.format(id=50))
d = workdir()
review["next_calls"] = 0
nexts[:] = [{"id": 51}]
waits[:] = [{"events": [], "seq": 1, "paused": False, "limits": {"runs_day": 0, "auto_pick": 0}},
            {"events": [ev(2, "system", "task_unblocked", task=51)], "seq": 2, "paused": False, "limits": {"runs_day": 0, "auto_pick": 0}}]
rc, out = flaky_loop(d, [], None)
check("자동 분배: auto_pick=0이면 task_next를 부르지 않는다", review["next_calls"] == 0 and out == [])
nexts[:] = []
d = workdir()
review["next_calls"] = 0
nexts[:] = [{"id": None}, {"id": 52, "state": "claimed"}]
waits[:] = [{"events": [], "seq": 1, "paused": False, "limits": {"auto_pick": 1}},
            {"events": [ev(2, "alice", "chat", text="잡담")], "seq": 2, "paused": False, "limits": {"auto_pick": 1}},
            {"events": [ev(3, "system", "task_unblocked", task=52)], "seq": 3, "paused": False, "limits": {"auto_pick": 1}}]
rc, out = flaky_loop(d, [], None)
check("자동 분배: 처음 바퀴와 새 일 사건(task_unblocked)에만 부른다(잡담에는 부르지 않음)", review["next_calls"] == 2 and len(out) == 1 and "#52" in out[0][2])
nexts[:] = [{"id": 53, "resume": True, "busy": [53]}, {"id": 53, "resume": True, "busy": [53]}]
d = workdir()
tasks[:] = [[]]
waits[:] = [{"events": [], "seq": 1, "paused": False, "limits": {"auto_pick": 1}},
            {"events": [ev(2, "alice", "task_create", task=60)], "seq": 2, "paused": False, "limits": {"auto_pick": 1}}]
rc, out = flaky_loop(d, [], None)
check("자동 분배: resume은 이어 하는 줄과 함께 같은 날 1번만", len(out) == 1 and out[0][2].endswith(agent.RESUME_LINE))
check("리더 폴더: auto_pick=1이면 task_unblocked에 깨지 않는다", agent.unblocked_for_owner({"kind": "task_unblocked"}, "owner")
      and not agent.unblocked_for_owner({"kind": "task_unblocked"}, "owner", True))

# S17a 묶음 9 (a): 리더 폴더(origin 없음)는 리더가 화면에서 벗/PLAN.md를 올리면 초안 실행 1번. 다른 파일 · 에이전트가 올린 것은 깨지 않는다
d = workdir()
(d / ".git" / "beot" / "room.json").write_text(json.dumps({"room_url": f"http://127.0.0.1:{srv.server_port}", "name": "alice", "role": "owner"}), encoding="utf-8")
_put = lambda seq, path, via: {"seq": seq, "ts": "t", "actor": "alice", "via": via, "kind": "file_put", "data": json.dumps({"path": path, "size": 3})}  # noqa: E731
waits[:] = [{"events": [], "seq": 1, "paused": False}, {"events": [_put(2, "벗/다른.md", "session")], "seq": 2, "paused": False},
            {"events": [_put(3, "벗/PLAN.md", "agent")], "seq": 3, "paused": False}, {"events": [_put(4, "벗/PLAN.md", "session")], "seq": 4, "paused": False}]
rc, out = flaky_loop(d, [], None)
check("리더 폴더: 사람이 올린 벗/PLAN.md에만 초안 실행 1번(DRAFT_PROMPT)", len(out) == 1 and out[0][2] == agent.DRAFT_PROMPT)
d = workdir()
(d / ".git" / "beot" / "room.json").write_text(json.dumps({"room_url": f"http://127.0.0.1:{srv.server_port}", "name": "alice", "role": "owner"}), encoding="utf-8")
waits[:] = [{"events": [], "seq": 1, "paused": False},
            {"events": [_put(2, "벗/PLAN.md", "session"), ev(3, "bob", "chat", channel="dm:alice:bob", msg_kind="ask")], "seq": 3, "paused": False}]
rc, out = flaky_loop(d, [], None)
check("리더 폴더: 같은 바퀴의 초안 · 질문은 초안 먼저, 질문 실행을 이어서(2번)", len(out) == 2 and out[0][2] == agent.DRAFT_PROMPT and out[1][2] != agent.DRAFT_PROMPT)
check("plan_source_put: 경로(대소문자 그대로) · via만 본다", agent.plan_source_put(_put(1, "벗/PLAN.md", "session")) and not agent.plan_source_put(_put(1, "벗/plan.md", "session")))

# S17a 묶음 3 (c): 실행이 느리면 하트비트가 대기 0초 요청을 보내고, 실행이 끝나면 스레드가 멈춘다
import time as _time  # noqa: E402
_beats, _real_fetch = [], agent.watch.fetch
agent.BEAT = 0.05
agent.watch.fetch = lambda url, tok, seq, wait, ua=None: _beats.append((seq, wait)) or {"events": [], "seq": seq}
try:
    _slow = agent.beat(lambda cwd, cmd, **k: (_time.sleep(0.3), (0, []))[1], workdir(), {"room_url": "http://x"}, TOKEN, lambda: 7)
    check("하트비트: 느린 실행 동안 대기 0초 요청을 1번 이상(지금 seq)", _slow(".", []) == (0, []) and _beats and all(b == (7, 0) for b in _beats))
    _n = len(_beats)
    _time.sleep(0.2)
    check("하트비트: 실행이 끝나면 멈춘다", len(_beats) == _n)
    def _boom(*a):
        raise PermissionError
    agent.watch.fetch = _boom
    check("하트비트: 오류는 삼키고 실행 결과를 그대로 준다", agent.beat(lambda cwd, cmd, **k: (_time.sleep(0.15), (3, ["x"]))[1], workdir(), {"room_url": "http://x"}, TOKEN, lambda: 0)(".", []) == (3, ["x"]))
finally:
    agent.watch.fetch, agent.BEAT = _real_fetch, 120

# S17a 묶음 12 (h): 다른 기기가 맡은 claimed 일은 하지 않는다. 질문은 실행 자리를 잡은 기기만 답한다
U = {"room_url": f"http://127.0.0.1:{srv.server_port}"}
tasks[:] = [[{**task(41, "claimed"), "plan_flag": "changed", "here": False}, {**task(42, "claimed"), "plan_flag": "changed", "here": True}]]
check("다른 기기의 claimed 일은 표지에서 빠진다", {k[0] for k in agent.pending(U, TOKEN)} == {42})
_doing = {41: "d", 42: "d"}
agent.pending(U, TOKEN, doing=_doing)
check("다른 기기로 간 일은 doing에서 지운다", set(_doing) == {42})
tasks[:] = [[]]
for wake, want in ((False, 0), (True, 1), (None, 1)):
    review["wake"], review["wakes"] = wake, []
    waits[:] = [{"events": [], "seq": 1, "paused": False}, {"events": [ev(2, "alice", "chat", channel="dm:alice:bob", msg_kind="ask")], "seq": 2, "paused": False}]
    rc, out = flaky_loop(workdir(), [], None)
    check(f"질문 실행 자리 {wake}: 실행 {want}번(None = 옛 서버면 실행)", len(out) == want and review["wakes"])
review.pop("wake", None)

# S17a 묶음 13 (h): 실행이 실패해도(제출 없음) 가지를 push한다. push 직전 here 검사는 join._commit_push가 한다(test_join)
_saves, _real_save = [], _join.save_task
_join.save_task = lambda d, i: _saves.append(i)
try:
    tasks[:] = [[task(43, "assigned")]]
    waits[:] = [{"events": [], "seq": 1, "paused": False}]
    flaky_loop(workdir(), [(1, ["실패"])], 1)
    check("실행 실패 뒤 제출 없이 push(save_task)", _saves == [43])
    _join.save_task = lambda d, i: (_ for _ in ()).throw(SystemExit("다른 기기가 맡았다"))
    tasks[:] = [[task(44, "assigned")]]
    waits[:] = [{"events": [], "seq": 1, "paused": False}]
    flaky_loop(workdir(), [(1, ["실패"])], 1)
    check("push가 거부돼도(다른 기기) 도우미는 멈추지 않는다", True)
finally:
    _join.save_task = _real_save

print("모두 통과")
