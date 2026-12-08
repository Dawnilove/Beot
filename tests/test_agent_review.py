"""M5b-7 묶음 3: 리더 도우미의 무인 1차 검토 연결(가짜 프로젝트 서버 HTTP · 가짜 실행 함수 · 진짜 git 사본). 실제 claude · codex는 부르지 않는다.
실행: python test_agent_review.py"""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)
import json
import os
import subprocess
import sys
import tempfile
import threading
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from beot import agent, review_run, watch
from beot import join as _join

agent.RETRY_WAIT = (0, 0, 0)  # 실패 뒤 대기(T2)는 test_agent_helper가 본다

_HOME = Path(tempfile.mkdtemp())
_join.beot_home = lambda: _HOME / "Beot"
TOKEN = "tok_" + "r" * 20
S = {"waits": [], "rows": [], "diff": {}, "first": [], "notes": [], "first_err": None, "first_5xx": 0}


class H(BaseHTTPRequestHandler):
    def _send(self, body, code=200):
        data = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self._send(S["waits"].pop(0) if S["waits"] else {"events": [], "seq": 99, "paused": False})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        name = urlparse(self.path).path.rsplit("/", 1)[-1]
        if name == "review_list":
            return self._send(S["rows"])
        if name == "review_diff":
            return self._send(S["diff"][body["task_id"]])
        if name == "review_first":
            if S["first_5xx"]:
                S["first_5xx"] -= 1
                return self._send({"error": "잠김", "retry": True}, 503)
            if S["first_err"]:
                return self._send({"error": S["first_err"]}, 400)
            S["first"].append(body)
            return self._send({"id": body["task_id"], "first": body["verdict"]})
        if name == "wake_claim" and S.get("wake_no"):
            S["wakes"].append(body["key"])
            return self._send({"ok": body["key"] not in S["wake_no"]})
        if name == "review_final":
            S["final"].append(body)
            if S.get("final_err") and body["verdict"] != "human":
                return self._send({"error": S["final_err"]}, 400)
            return self._send({"id": body["task_id"], "final": body["verdict"]})
        if name == "chat_post":
            S["notes"].append(body)
            return self._send({"id": 1})
        if name == "my_tasks":
            return self._send([])
        self._send({"error": "알 수 없는 동작"}, 404)

    def log_message(self, *a):
        pass


srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
URL = f"http://127.0.0.1:{srv.server_port}"


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


def git(d, *a):
    r = subprocess.run(["git", *a], cwd=d, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def owner_dir(role="owner", origin=True):
    """리더 작업 폴더: 진짜 git 저장소, 팀원 가지 member/carol/t4 · t5(제출 커밋). origin=False면 앱이 만드는 리더 폴더(origin 없음)."""
    d = Path(tempfile.mkdtemp())  # 이름이 폴더마다 달라야 커서 · 횟수 파일(~/Beot/.agent/<이름>.*)을 같이 쓰지 않는다
    git(d, "init", "-q", "-b", "main")
    if origin:
        git(d, "remote", "add", "origin", str(d))
    git(d, "config", "user.email", "t@t")
    git(d, "config", "user.name", "t")
    (d / "a.txt").write_text("a\n")
    git(d, "add", "a.txt")
    git(d, "commit", "-qm", "1")
    shas = {}
    for i in (4, 5):
        git(d, "checkout", "-q", "-b", f"member/carol/t{i}", "main")
        (d / "a.txt").write_text(f"a{i}\n")
        git(d, "commit", "-qam", str(i))
        shas[i] = git(d, "rev-parse", "HEAD")
    git(d, "checkout", "-q", "main")
    if not origin:  # 리더 폴더: 제출 가지는 서버의 원본 bare 저장소에 있다. review_diff가 그 경로(source)를 준다
        src = Path(tempfile.mkdtemp()) / "origin.git"
        git(d, "init", "-q", "--bare", str(src))
        git(d, "push", "-q", str(src), "member/carol/t4", "member/carol/t5")
        shas["source"] = str(src)
    b = d / ".git" / "beot"
    b.mkdir(parents=True)
    (b / "room.json").write_text(json.dumps({"room_url": URL, "name": "alice", "role": role}), encoding="utf-8")
    (b / "env.sh").write_text(f"export ROOM_TOKEN='{TOKEN}'\n", encoding="utf-8")
    return d, shas


def row(i, sha, **kw):
    return {"id": i, "title": f"일 {i}", "assignee": "carol", "branch": f"member/carol/t{i}", "summary": "다 했다", "pr": i, "sha": sha,
            "check_cmd": "", "checks": "", "submitted_at": f"t{i}", "first": None, "kind": "task", **kw}


def setup(rows, shas, diff_sha=None):
    S.update(rows=rows, first=[], notes=[], first_err=None, first_5xx=0, final=[], final_err=None, wake_no=None, wakes=[],
             diff={r["id"]: {"task": r["id"], "sha": diff_sha or shas[r["id"]], "branch": r["branch"], "stats": {"files": 1}, "files": [], "cut_any": False,
                                 **({"source": shas["source"]} if "source" in shas else {})} for r in rows})
    S["waits"][:] = [{"events": [], "seq": 1, "paused": False}, {"events": [{"seq": 2, "ts": "t", "actor": "carol", "kind": "task_submit", "data": "{}"}], "seq": 2, "paused": False}]


def verdict(v="pass", **kw):
    return {"verdict": v, "conclusion": "기준 충족", "files_read": "a.txt", "checks": "a.txt:1", "risks": "없음", "look": "a.txt", **kw}


def go(d, outs, agent_name="claude", support=(True, ""), day_max=10, touch=None):
    """outs: 실행마다 (종료 코드, 출력 dict | None). 대기 응답이 떨어지면 loop가 끝난다(PermissionError → 1).
    touch: 실행 안에서 바꿀 작업 폴더의 파일(Tampered 시험)."""
    calls = []

    def run(cwd, cmd, timeout=None, env=None, stdin_text=None, stdout_file=None):
        if touch:
            (d / touch).parent.mkdir(parents=True, exist_ok=True)
            (d / touch).write_text("x", encoding="utf-8")
        calls.append({"cwd": Path(cwd), "cmd": cmd, "env": env, "stdin": stdin_text, "input": json.loads((Path(cmd[cmd.index("--add-dir") + 1]) / "review.json").read_text(encoding="utf-8")) if "--add-dir" in cmd else None})
        code, out = outs.pop(0) if outs else (0, verdict())
        if out is not None:
            if agent_name == "claude":
                Path(stdout_file).write_text(json.dumps({"type": "result", "structured_output": out}), encoding="utf-8")
            else:
                Path(cmd[cmd.index("-o") + 1]).write_text(json.dumps(out), encoding="utf-8")
        return code, ["끝"]
    real_sup, real_fetch = review_run.review_support, watch.fetch
    review_run.review_support = lambda a, e: support
    watch.fetch = lambda *a, **k: real_fetch(*a, **k) if S["waits"] else (_ for _ in ()).throw(PermissionError())
    os.environ["ROOM_TOKEN"] = TOKEN  # 도우미 프로세스에는 프로젝트 토큰이 있다: 검토 실행의 환경에서 빠지는지 본다
    try:
        rc = agent.loop(d, agent_name, agent_name, run=run, sleep=lambda s: None, day_max=day_max)
    finally:
        review_run.review_support, watch.fetch = real_sup, real_fetch
        os.environ.pop("ROOM_TOKEN", None)
    return rc, calls


def runs_today(d):
    return json.loads(agent.state_file(d).read_text())["runs"] if agent.state_file(d).exists() else 0


def worktrees(d):
    return git(d, "worktree", "list").count("\n") + 1


# --- run_agent: stdin 글 · stdout 파일(끝 줄 = stderr + stdout 파일 끝) ---
_out = Path(tempfile.mkdtemp()) / "o.json"
_code, _tail = agent.run_agent(Path(tempfile.mkdtemp()), [sys.executable, "-c", "import sys; d = sys.stdin.read(); print(d.upper()); print('경고', file=sys.stderr)"],
                               stdin_text="abc", stdout_file=_out)
check("run_agent: stdin 글을 주고 stdout을 파일에 쓰며 끝 줄에 stderr · stdout을 합친다", _code == 0 and _out.read_text(encoding="utf-8").strip() == "ABC" and _tail == ["경고", "ABC"])

# --- ① pass: 프로젝트에 review_first(sha 포함), 읽기 도구만 주는 명령, 사본에서 실행, 토큰 없음 ---
d, shas = owner_dir()
setup([row(4, None)], shas)
S["rows"][0]["sha"] = shas[4]
before = worktrees(d)
rc, calls = go(d, [(0, verdict())])
c = calls[0] if calls else {}
check("① pass: review_first를 sha와 함께 1번 부른다", rc == 1 and len(S["first"]) == 1 and S["first"][0]["verdict"] == "pass" and S["first"][0]["sha"] == shas[4] and S["first"][0]["task_id"] == 4)
check("① 명령: Claude 도구는 Read,Glob,Grep뿐이고 MCP · 허용 목록이 없다", c["cmd"][c["cmd"].index("--tools") + 1] == "Read,Glob,Grep" and "--restricted" in c["cmd"]
      and not any(x in c["cmd"] for x in ("--mcp-config", "--allowedTools")) and c["cmd"][c["cmd"].index("--append-system-prompt") + 1] == agent.UNATTENDED)
check("① 실행 자리: 작업 폴더가 아니라 제출 커밋의 사본이고, 나간 뒤 사본이 없다", c["cwd"] != d and review_run.copy_root(d) in c["cwd"].parents and not c["cwd"].exists() and worktrees(d) == before)
check("① 환경: ROOM_TOKEN이 없다", "ROOM_TOKEN" not in c["env"])
check("① 입력: review.json에 일 번호 · 바뀐 줄 칸이 있다", c["input"]["task"] == 4 and "files" in c["input"])
check("① 실행 1회 = 하루 실행 1회, 글은 쓰지 않는다", runs_today(d) == 1 and not S["notes"])

# --- ② reject ---
d, shas = owner_dir()
setup([row(4, shas[4])], shas)
go(d, [(0, verdict("reject"))])
check("② reject: review_first verdict=reject", [f["verdict"] for f in S["first"]] == ["reject"])

# --- ③ opinion · 프로젝트가 거부 → L1 글(판정 없음) ---
d, shas = owner_dir()
setup([row(4, shas[4])], shas)
go(d, [(0, verdict("opinion", conclusion="x" * 3000))])
check("③ opinion: review_first 0번, L1 글 1개(2000자 이하, 일 스레드)", not S["first"] and len(S["notes"]) == 1 and S["notes"][0]["text"].startswith("[1차 의견 · 판정 없음")
      and len(S["notes"][0]["text"]) <= 2000 and S["notes"][0]["task"] == 4)
d, shas = owner_dir()
setup([row(4, shas[4])], shas)
S["first_err"] = "보호 파일 · 계획서를 바꾼 제출은 1차 통과를 주지 않는다"  # 옛 서버의 거부 글. 이유를 그대로 옮기는지만 본다
go(d, [(0, verdict())])
check("③ 프로젝트가 거부(보호 파일): L1 글에 프로젝트의 이유가 있다", len(S["notes"]) == 1 and "보호 파일" in S["notes"][0]["text"] and S["notes"][0]["text"].startswith("[1차 의견 · 판정 없음"))

# --- ④ 옵션 확인 실패 → 실행 0번, L2 ---
d, shas = owner_dir()
setup([row(4, shas[4])], shas)
rc, calls = go(d, [], support=(False, "--restricted 없음"))
check("④ 옵션 없음: 에이전트 실행 0번 · 실행 횟수 0 · L2 글 1개", not calls and runs_today(d) == 0 and len(S["notes"]) == 1 and "--restricted 없음" in S["notes"][0]["text"] and S["notes"][0]["text"].startswith("[무인 도우미]"))

# --- ⑤ 검토 중 재제출(diff sha ≠ row sha) · 사본 실패 → L2 ---
d, shas = owner_dir()
setup([row(4, shas[4])], shas, diff_sha=shas[5])
rc, calls = go(d, [])
check("⑤ 검토 중 재제출: 실행 0번 · L2", not calls and runs_today(d) == 0 and len(S["notes"]) == 1 and "재제출" in S["notes"][0]["text"])
d, shas = owner_dir()
setup([row(4, "f" * 40)], shas, diff_sha="f" * 40)
rc, calls = go(d, [])
check("⑤ 사본 실패(없는 커밋): 실행 0번 · L2", not calls and runs_today(d) == 0 and len(S["notes"]) == 1 and S["notes"][0]["text"].startswith("[무인 도우미]"))

# --- ⑥ 검토 2건 + 하루 한도 1 → 1번 실행, 다음 날 남은 1건 ---
d, shas = owner_dir()
setup([row(4, shas[4]), row(5, shas[5])], shas)
rc, calls = go(d, [], day_max=1)
check("⑥ 한도 1: 실행 1번, 남은 1건은 실행하지 않는다", len(calls) == 1 and [f["task_id"] for f in S["first"]] == [4])
_today = agent.today
agent.today = lambda: "2999-01-01"
try:
    S["first"] = []
    S["waits"][:] = [{"events": [], "seq": 2, "paused": False}]
    rc, calls = go(d, [], day_max=1)
finally:
    agent.today = _today
check("⑥ 다음 날: 남은 1건(#5)만 검토한다", len(calls) == 1 and [f["task_id"] for f in S["first"]] == [5])

# --- ⑦ 다시 켜도 검토한 제출 · 1차 통과가 있는 제출은 다시 하지 않는다 ---
d, shas = owner_dir()
setup([row(4, shas[4]), row(5, shas[5], first={"verdict": "pass"})], shas)
rc, calls = go(d, [])
check("⑦ first가 있는 제출은 건너뛴다", len(calls) == 1 and [f["task_id"] for f in S["first"]] == [4])
setup([row(4, shas[4]), row(5, shas[5], first={"verdict": "pass"})], shas)
rc, calls = go(d, [])
check("⑦ 다시 켜면 reviewed(커서 파일)에 있는 제출은 실행하지 않는다", not calls and not S["first"])
check("⑦ reviewed는 커서 파일에 남는다", [4, "t4"] in json.loads(agent.cursor_file(d).read_text(encoding="utf-8"))["reviewed"])

# --- ⑧ 종료 코드 1 → 글 없이 1번 더 ---
d, shas = owner_dir()
setup([row(4, shas[4])], shas)
S["waits"].append({"events": [], "seq": 2, "paused": False})
rc, calls = go(d, [(1, None), (0, verdict())])
check("⑧ 실패(종료 1)는 다음 바퀴에 1번 더 하고 글은 쓰지 않는다", len(calls) == 2 and len(S["first"]) == 1 and not S["notes"])

# --- 2026-11-19 결재 "올라오는 모든걸 다 1차 검토해": 계획 · 리더 본인 제출도 1차 검토, PR 없는 계획 행만 뺀다. 출력 모양이 틀리면 L2 ---
d, shas = owner_dir()
setup([row(4, shas[4], kind="plan")], shas)
rc, calls = go(d, [(0, verdict())])
check("계획 변경 제안(PR 있음): 제한 실행 1번 · 1차 통과", len(calls) == 1 and [f["verdict"] for f in S["first"]] == ["pass"])

d, shas = owner_dir()
setup([row(4, shas[4], kind="plan", pr=None)], shas)
rc, calls = go(d, [])
check("PR 없는 계획 행(초안 · 프로젝트 밖 병합 대기)은 실행 · 글 모두 없다", not calls and not S["notes"] and not S["first"])

d, shas = owner_dir()
setup([row(4, shas[4], kind="plan")], shas)
S["first_err"] = "계획 변경 제안은 1차 반려하지 않는다. 의견을 남기고 리더가 반려한다"
rc, calls = go(d, [(0, verdict("reject"))])
check("계획 1차 반려를 프로젝트가 거부하면 판정 없이 의견 글 1개", len(calls) == 1 and not S["first"] and len(S["notes"]) == 1 and "1차 반려하지 않는다" in S["notes"][0]["text"])

d, shas = owner_dir()
setup([row(4, shas[4], assignee="alice")], shas)
S["waits"][1]["events"][0]["actor"] = "alice"  # 리더 본인의 제출 사건이 리더 도우미를 깨운다
rc, calls = go(d, [(0, verdict())])
check("리더 본인 제출(assignee = 리더, 사건 행위자 = 리더): 제한 실행 1번 · 1차 통과", len(calls) == 1 and [f["verdict"] for f in S["first"]] == ["pass"])

d, shas = owner_dir()
setup([row(4, shas[4], kind="plan", assignee="bob")], shas)
S["waits"][1]["events"][0].update(kind="plan_propose", actor="bob")
rc, calls = go(d, [(0, verdict())])
check("plan_propose 사건도 리더 도우미를 깨운다: 제한 실행 1번 · 1차 통과", len(calls) == 1 and [f["verdict"] for f in S["first"]] == ["pass"])

d, shas = owner_dir(role="member")
setup([row(4, shas[4])], shas)
S["waits"][1]["events"][0]["actor"] = "alice"
rc, calls = go(d, [(0, None)])
check("팀원 검토자는 자기 제출 사건으로 깨지 않는다", not calls)
d, shas = owner_dir()
setup([row(4, shas[4])], shas)
rc, calls = go(d, [(0, {"verdict": "pass"})])
check("출력 모양이 틀리면 판정 없이 L2 글 1개(실행 1회는 센다)", len(calls) == 1 and not S["first"] and len(S["notes"]) == 1 and "정해진 모양" in S["notes"][0]["text"] and runs_today(d) == 1)

# --- Codex: 프롬프트 + review.json을 stdin으로, 판정은 -o 파일에서 ---
d, shas = owner_dir()
setup([row(4, shas[4])], shas)
rc, calls = go(d, [(0, verdict("reject"))], agent_name="codex")
c = calls[0]
check("Codex: read-only · 셸 끔 · 프로젝트 MCP 없음, stdin에 프롬프트와 입력이 있다", c["cmd"][:4] == ["codex", "exec", "-s", "read-only"] and "shell_tool" in c["cmd"]
      and not any("mcp_servers" in x for x in c["cmd"]) and c["stdin"].startswith(review_run.REVIEW_PROMPT) and '"task": 4' in c["stdin"] and [f["verdict"] for f in S["first"]] == ["reject"])
check("발견 26: Codex 검토 실행도 TEMP · TMP가 ~/Beot/.agent/tmp이고 ROOM_TOKEN이 없다", "ROOM_TOKEN" not in c["env"]
      and (c["env"]["TEMP"] == c["env"]["TMP"] == str(_HOME / "Beot" / ".agent" / "tmp") if os.name == "nt" else True))

# --- 검토 반영: 재시도 상한 · 판정 쓰기 5xx · 처리된 일 · Tampered · 리더 폴더 ---
d, shas = owner_dir()
setup([row(4, shas[4])], shas)
S["waits"] += [{"events": [], "seq": 2, "paused": False}] * 3
rc, calls = go(d, [(1, None), (1, None), (0, verdict())])
check("재시도 상한: 같은 제출은 2번 실패하면 L2 글로 끝내고 3번째는 실행하지 않는다", len(calls) == 2 and len(S["notes"]) == 1 and "2번 실패" in S["notes"][0]["text"] and not S["first"])
d, shas = owner_dir()
setup([row(4, shas[4])], shas)
S["first_5xx"] = 1
rc, calls = go(d, [(0, verdict())])
check("판정 쓰기 503: 에이전트를 다시 돌리지 않고 REST만 1번 더 한다", len(calls) == 1 and len(S["first"]) == 1 and not S["notes"])
d, shas = owner_dir()
setup([row(4, shas[4])], shas)
S["first_err"] = "1차 검토는 제출 중인 일만 한다: #4는 approved"
rc, calls = go(d, [(0, verdict())])
check("사람이 이미 처리한 일: 프로젝트의 거부에 글을 남기지 않는다", len(calls) == 1 and not S["notes"])
d, shas = owner_dir()
setup([row(4, shas[4])], shas)
rc, calls = go(d, [(0, verdict())], touch=".claude/settings.json")
check("Tampered: 검토 실행 뒤 작업 폴더 설정이 바뀌면 도우미를 멈추고(종료 4) 사본을 지운다", rc == agent.TAMPERED and not S["first"] and not calls[0]["cwd"].exists()
      and "훅 · 설정 파일" in S["notes"][0]["text"])
d, shas = owner_dir(origin=False)
setup([row(4, shas[4])], shas)
snap = lambda: [git(d, *a) for a in (("config", "--list", "--local"), ("remote",), ("worktree", "list"), ("count-objects",))]
s0 = snap()
rc, calls = go(d, [(0, verdict())])
check("리더 폴더(origin 없음): source에서 받은 혼자 서는 사본에서 제한 실행 1번 → 1차 통과",
      len(calls) == 1 and "--json-schema" in calls[0]["cmd"] and calls[0]["cwd"].is_relative_to(review_run.copy_root(d)) and not calls[0]["cwd"].exists()
      and [f["verdict"] for f in S["first"]] == ["pass"] and S["first"][0]["sha"] == shas[4])
check("리더 폴더(origin 없음): config · remote · worktree · 객체 수가 전후 같다", snap() == s0)
check("리더 폴더의 질문 실행 프롬프트는 1차 검토를 도우미에게 맡긴다", agent.FIRST_BY_HELPER in agent.OWNER_PROMPT)

# --- 리더가 아니면 검토 실행을 하지 않는다(지금처럼 질문 실행에 합친다) ---
d, shas = owner_dir(role="member")
setup([row(4, shas[4])], shas)
rc, calls = go(d, [(0, None)])
check("⑨ 팀원 검토자: 제한 실행 없이 질문 실행 1번(넓은 명령), review_first 없음", len(calls) == 1 and "--allowedTools" in calls[0]["cmd"] and not S["first"])

check("프롬프트: 리더의 일 · 질문 실행은 review_first를 쓰지 않는다", "review_first`를 쓰지 않는다" in agent.WAKE_MORE and "review_list" in agent.WAKE_MORE and "1차 의견" in agent.WAKE_MORE)

# --- 1.1.8 검토 관문(설계_검토관문_118 T1 · T6 · T8 · T9 도우미 쪽) ---
WANT = {"model": "claude-opus-5-5", "effort": "high"}
d, shas = owner_dir()
setup([row(4, shas[4], first_want=WANT)], shas)
rc, calls = go(d, [(0, verdict())])
c = calls[0]["cmd"] if calls else []
check("T1 명령: 프로젝트가 정한 --model · --effort", c[c.index("--model") + 1] == "claude-opus-5-5" and c[c.index("--effort") + 1] == "high")
check("T1 판정에 model · effort를 함께 보낸다", S["first"] and S["first"][0]["model"] == "claude-opus-5-5" and S["first"][0]["effort"] == "high")
check("T1 review_support는 --model · --effort도 본다", "--model" in review_run.CLAUDE_OPTS and "--effort" in review_run.CLAUDE_OPTS)

d, shas = owner_dir()
setup([row(4, shas[4])], shas)
rc, calls = go(d, [(0, verdict())])
check("T8 옛 서버(first_want 없음): 플래그 없이 지금처럼 실행하고 판정에 모델을 넣지 않는다",
      calls and "--model" not in calls[0]["cmd"] and S["first"] and "model" not in S["first"][0])

d, shas = owner_dir()
setup([row(4, shas[4], first_want=WANT, risky=["firmware/m.c"])], shas)
rc, calls = go(d, [(0, verdict())])
check("T6 보호 경로 제출: 정한 모델로 실행 1번 · 1차 통과(2026-11-19 결재 '모두 1차 검토', 사람 승인은 confirm_protected 그대로)",
      len(calls) == 1 and calls[0]["cmd"][calls[0]["cmd"].index("--model") + 1] == "claude-opus-5-5"
      and [f["verdict"] for f in S["first"]] == ["pass"] and not S["notes"])

d, shas = owner_dir()
setup([row(4, shas[4], first_want=WANT)], shas)
rc, calls = go(d, [(0, verdict())], agent_name="codex")
check("Codex 도우미: 모델 · 노력 플래그 없이 1차 검토 1번 · 판정에 model=codex(약한 검토, 사용자 2026-11-19)",
      len(calls) == 1 and "--model" not in calls[0]["cmd"] and S["first"] and S["first"][0]["model"] == "codex" and "effort" not in S["first"][0])

d, shas = owner_dir()
setup([row(4, shas[4], first_want=WANT, risky=["firmware/m.c"])], shas)
rc, calls = go(d, [(0, verdict())], agent_name="codex")
check("Codex 도우미: 보호 경로 제출도 Claude와 같이 판정한다",
      len(calls) == 1 and [f["verdict"] for f in S["first"]] == ["pass"] and not S["notes"])

d, shas = owner_dir()
setup([row(4, shas[4], first_want=WANT)], shas)
S["diff"][4]["cut_any"] = True
rc, calls = go(d, [(0, verdict())])
check("T9 M4: 잘린 diff의 pass는 판정 없이 의견 글로 내린다", len(calls) == 1 and not S["first"] and len(S["notes"]) == 1 and "잘려" in S["notes"][0]["text"])

d, shas = owner_dir(role="member")
setup([row(4, shas[4], risky=["firmware/m.c"])], shas)
rc, calls = go(d, [(0, None)])
check("T6 팀원 검토 도우미: 보호 경로 제출에도 의견 실행 1번(2026-11-19 결재 '모두 검토')", len(calls) == 1 and not S["first"])

d, shas = owner_dir(role="member")
setup([row(4, shas[4], assignee="alice")], shas)
rc, calls = go(d, [(0, None)])
check("팀원 검토 도우미: 자기 제출은 검토하지 않는다", not calls)

# --- 서버 에이전트의 최종 검토(2026-11-20 결재) ---
FIN = {"model": "claude-opus-5-5", "effort": "xhigh"}
FIRST = {"verdict": "pass", "by": "alice", "model": "claude-sonnet-5-5", "effort": "medium", "report": {"conclusion": "1차 충족"}}


def grant(minutes=30, seq=7):
    return {"seq": seq, "by": "alice", "expires": (datetime.now() + timedelta(minutes=minutes)).isoformat(timespec="seconds"), "left": minutes * 60}


d, shas = owner_dir()
setup([row(4, shas[4], first=FIRST, first_want=WANT, final_want=FIN, final_grant=grant())], shas)
rc, calls = go(d, [(0, verdict())])
check("최종: 허가 행은 1차 통과가 있어도 실행 1번 · Opus xhigh · 최종 프롬프트 · 1차 보고 입력",
      len(calls) == 1 and calls[0]["cmd"][calls[0]["cmd"].index("--model") + 1] == "claude-opus-5-5"
      and calls[0]["cmd"][calls[0]["cmd"].index("--effort") + 1] == "xhigh" and "최종 검토" in calls[0]["cmd"][2]
      and calls[0]["input"]["first"]["report"]["conclusion"] == "1차 충족" and not S["first"])
check("최종: pass → approve, 문구 = 결론, 모델 · 노력 · sha",
      [f["verdict"] for f in S["final"]] == ["approve"] and S["final"][0]["reason"] == "기준 충족" and S["final"][0]["model"] == "claude-opus-5-5"
      and S["final"][0]["sha"] == shas[4])

d, shas = owner_dir()
setup([row(4, shas[4], first=FIRST, final_want=FIN, final_grant=grant())], shas)
rc, calls = go(d, [(0, verdict("opinion"))])
check("최종: opinion → human + 일 스레드 글", [f["verdict"] for f in S["final"]] == ["human"] and len(S["notes"]) == 1 and "사람에게" in S["notes"][0]["text"])

d, shas = owner_dir()
setup([row(4, shas[4], first=FIRST, final_want=FIN, final_grant=grant())], shas)
S["diff"][4]["cut_any"] = True
rc, calls = go(d, [(0, verdict())])
check("최종: 잘린 diff의 pass는 human", [f["verdict"] for f in S["final"]] == ["human"] and "잘려" in S["final"][0]["reason"])

d, shas = owner_dir()
setup([row(4, shas[4], first=FIRST, final_want=FIN, final_grant=grant())], shas)
S["final_err"] = "바뀐 줄이 잘렸거나 제출 뒤 가지가 바뀌어 승인하지 않는다"
rc, calls = go(d, [(0, verdict())])
check("최종: 서버가 승인을 거부하면 이유와 함께 human", [f["verdict"] for f in S["final"]] == ["approve", "human"] and "받지 않았다" in S["final"][1]["reason"])

d, shas = owner_dir()
setup([row(4, shas[4], first=FIRST, final_want=FIN, final_grant=grant(minutes=5))], shas)
rc, calls = go(d, [(0, verdict())])
check("최종: 허가가 10분 미만 남았으면 실행하지 않고 human", not calls and [f["verdict"] for f in S["final"]] == ["human"])

d, shas = owner_dir()
setup([row(4, shas[4], first=FIRST, final_want=FIN, final_grant=grant())], shas)
rc, calls = go(d, [(1, None)])
check("최종: 실행 실패는 다시 돌리지 않고 human", len(calls) == 1 and [f["verdict"] for f in S["final"]] == ["human"])

d, shas = owner_dir()
setup([row(4, shas[4], first=FIRST, final_want=FIN, final_grant=grant())], shas)
rc, calls = go(d, [(0, verdict())], agent_name="codex")
check("최종: Codex 도우미는 실행하지 않고 human", not calls and [f["verdict"] for f in S["final"]] == ["human"])

d, shas = owner_dir()
setup([row(4, shas[4], first=FIRST, final_want=FIN, final_grant=grant(seq=9))], shas)
S["wake_no"] = {"final:4:9"}
rc, calls = go(d, [(0, verdict())], agent_name="codex")
check("최종: 다른 기기가 잡았으면(허가 seq 키) Codex 기기도 허가를 쓰지 않는다", not calls and not S["final"] and "final:4:9" in S["wakes"])

d, shas = owner_dir(origin=False)
setup([row(4, shas[4], first=FIRST, final_want=FIN, final_grant=grant())], shas)
rc, calls = go(d, [(0, verdict())])
check("최종: 리더 폴더(origin 없음)도 혼자 서는 사본에서 최종 검토(Opus 플래그) → approve",
      len(calls) == 1 and "--json-schema" in calls[0]["cmd"] and calls[0]["cwd"].is_relative_to(review_run.copy_root(d))
      and [f["verdict"] for f in S["final"]] == ["approve"] and S["final"][0]["model"] == "claude-opus-5-5")
print("모두 통과")
