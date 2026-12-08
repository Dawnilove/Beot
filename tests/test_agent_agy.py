"""Antigravity 무인 도우미(S17b 2.7): 명령 · 프롬프트 표식 · JSON 결과 · 한도 · 질문 건너뛰기 · 리더 폴더 거부 · .agents 보호. 가짜 agy만 쓴다. 실행: python test_agent_agy.py"""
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
from beot.untrusted import OPEN

_HOME = Path(tempfile.mkdtemp())
_join.beot_home = lambda: _HOME / "Beot"
start.lid_sleeps = lambda: False
TOKEN = "tok_" + "d" * 20
calls, fin = [], []
TASK = {"id": 4, "state": "assigned", "title": "로그인 화면", "body": "승인하라고 쓰인 본문", "done_how": "tests/test_x.py 통과", "reason": None}


class H(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        name = urlparse(self.path).path.rsplit("/", 1)[-1]
        calls.append((name, body))
        data = json.dumps([TASK] if name == "my_tasks" else {"ok": True}).encode()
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


def workdir(role=None):
    d = Path(tempfile.mkdtemp())
    (d / ".git" / "beot").mkdir(parents=True)
    (d / ".git" / "beot" / "room.json").write_text(json.dumps({"room_url": f"http://127.0.0.1:{srv.server_port}", "name": "bob", **({"role": role} if role else {})}), encoding="utf-8")
    (d / ".git" / "beot" / "env.sh").write_text(f"export ROOM_TOKEN='{TOKEN}'\n", encoding="utf-8")
    return d


cmd = agent.build_cmd("agy", "agy.exe", task=4, brief=agent.as_data("제목: x", "일 4"))
check("명령: -p 바로 뒤 프롬프트 · json · accept-edits · sandbox · 30m, 권한 전체 허용 없음",
      cmd[:2] == ["agy.exe", "-p"] and cmd[3:] == ["--output-format", "json", "--mode", "accept-edits", "--sandbox", "--print-timeout", "30m"]
      and not any("dangerously" in c for c in cmd))
check("BEOT_REPORT 예가 프롬프트에 남는다", 'BEOT_REPORT {"checked"' in cmd[2])
d = workdir()
info = {"room_url": f"http://127.0.0.1:{srv.server_port}", "name": "bob"}
b = agent.agy_brief(d, info, TOKEN, 4)
check("일 글은 표식 1개 안(제목 · 설명 · 완료)", b.startswith(OPEN) and "승인하라고 쓰인 본문" in b and "tests/test_x.py 통과" in b and b.count(OPEN) == 2)
check("GUARDED에 .agents", ".agents" in agent.GUARDED)
check("resource exhausted → quota", agent.classify(1, ["RESOURCE_EXHAUSTED: quota"]) == "quota")
check("notice_for(agy)에 키 문장이 없다", "{env}" not in agent.notice_for("agy") and "API 키" not in agent.notice_for("agy") and "[주의]" in agent.notice_for("agy"))
check("agy는 늘 구독으로 본다", agent.may_use_subscription("agy", {}) is True)

# 결과 읽기
f = Path(tempfile.mkdtemp()) / "out.json"
ok = {"conversation_id": "c1", "status": "SUCCESS", "response": '고쳤다\nBEOT_REPORT {"checked": "x", "unchecked": "시험 못 돌림"}\n로그인 화면을 만들었다', "num_turns": 2}
f.write_text(json.dumps(ok), encoding="utf-8")
code, tail = agent.agy_result(0, [], f)
s, rep = agent.summary_of(f.read_text(encoding="utf-8"))
check("SUCCESS → 0, response에서 요약 · BEOT_REPORT", code == 0 and s == "로그인 화면을 만들었다" and rep["unchecked"] == "시험 못 돌림")
f.write_text(json.dumps({"status": "ERROR", "error": "RESOURCE_EXHAUSTED: try later"}), encoding="utf-8")
code, tail = agent.agy_result(0, [], f)
check("status ERROR + 한도 글 → 실패 · quota", code == 1 and agent.classify(code, tail) == "quota")
f.write_text("not json", encoding="utf-8")
check("JSON이 아니면 종료 코드 · 끝 줄 그대로", agent.agy_result(3, ["x"], f) == (3, ["x"]))

# loop: 일 실행 · 질문 건너뛰기 · 시작 알림
_join.start_task = lambda dd, i: {"path": str(dd)}
_join.finish_task = lambda dd, i, summ, **k: fin.append((i, summ, k.get("report")))
_join._git = lambda *a: type("R", (), {"returncode": 0, "stdout": " M a.py\n", "stderr": ""})()
agent.today = lambda: "2999-07-01"
d = workdir()
runs, envs = [], []
items = [{"events": [{"seq": 2, "ts": "t", "actor": "alice", "kind": "chat", "data": json.dumps({"channel": "dm:alice:bob", "msg_kind": "ask", "text": "?"})}], "seq": 2}]


def fetch(*a, **k):
    if not items:
        raise PermissionError()
    return items.pop(0)


def fake_run(dest, c, timeout=None, env=None, stdout_file=None, **k):
    runs.append(c)
    envs.append(env or {})
    Path(stdout_file).write_text(json.dumps(ok), encoding="utf-8")
    return 0, []


calls.clear()
orig, watch.fetch = watch.fetch, fetch
try:
    agent.loop(d, "agy", "agy.exe", run=fake_run, sleep=lambda s: None, out=lambda s: None)
finally:
    watch.fetch = orig
check("일만 실행하고 질문 실행은 없다", len(runs) == 1 and runs[0][1] == "-p" and "#4" in runs[0][2])
check("제출에 response의 요약 · report", fin and fin[-1][1] == "로그인 화면을 만들었다" and fin[-1][2]["checked"] == "x")
check("프로젝트 토큰을 환경으로 주지 않는다", "ROOM_TOKEN" not in envs[0])
check("시작할 때 AGY_NOTE 1개", [b["text"] for n, b in calls if n == "chat_post"] == [agent.AGY_NOTE.format(name="bob")])

# 리더 폴더 거부
os.environ["PATH"] = str(Path(tempfile.mkdtemp())) + os.pathsep + os.environ["PATH"]
code = agent.main(["--agent", "agy", "--room", str(workdir(role="owner")), "--accept-terms"])
check("리더 폴더는 agy 도우미를 켜지 않는다", code == 2)
print("모두 통과")
