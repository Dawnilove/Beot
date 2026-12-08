"""1.2.6 B1: 팀원 PC 사용량 보고 — 실행 1번마다 usage.runs +1, 키 모드 usd = Meter.last 합, 보내는 인수 4칸, --no-usage, 404 뒤 중단, room_url이 다르면 0부터.
가짜 프로젝트 서버(HTTP) · 가짜 run만 쓴다. 실제 claude · 실제 키는 쓰지 않는다. 실행: python test_agent_usage.py"""
import _path  # noqa: F401
import json
import os
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from beot import agent, key_mode
from beot import join as _join

_HOME = Path(tempfile.mkdtemp())
_join.beot_home = lambda: _HOME / "Beot"
agent.today = lambda: "2026-12-02"
SENT, MODE = [], {"status": 200}


class H(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        name = urlparse(self.path).path.rsplit("/", 1)[-1]
        if name == "agent_usage":
            SENT.append(body)
        data = json.dumps({"ok": True} if MODE["status"] == 200 else {"error": "x"}).encode()
        self.send_response(MODE["status"] if name == "agent_usage" else 200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
URL = f"http://127.0.0.1:{srv.server_port}"


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


def folder(name):
    d = _HOME / "Beot" / name
    (d / ".git" / "beot").mkdir(parents=True)
    return d


def stored(d):
    return json.loads(agent.state_file(d).read_text(encoding="utf-8"))["usage"]


def chain(d, name="claude", meter=None, url=URL):
    """counted를 가짜 run에 감싼다. run은 meter가 있으면 실행마다 meter.last를 정한다."""
    cost = []

    def fake(cwd, cmd, **kw):
        if meter:
            meter.last = cost.pop(0) if cost else 0.0
        return 0, []
    return agent.counted(fake, d, {"room_url": url}, "tok_" + "u" * 20, name, meter), cost


def reset():
    SENT.clear()
    MODE["status"] = 200


# 1. 실행 1번마다 +1(Claude 구독 · Codex 모두). 켤 때 1번(runs 0) 보내고 실행마다 1번 보낸다
reset()
d = folder("a")
run, _ = chain(d)
check("켤 때 1번 보낸다(0번)", SENT == [{"period": "2026-12-01", "mode": "sub", "runs": 0, "usd": None}])
for _ in range(3):
    run(d, ["x"])
check("Claude 구독: 실행 3번 = runs 3", stored(d)["runs"] == 3 and SENT[-1] == {"period": "2026-12-01", "mode": "sub", "runs": 3, "usd": None})
check("보내는 인수는 4칸뿐", all(set(s) == {"period", "mode", "runs", "usd"} for s in SENT) and len(SENT) == 4)
reset()
d2 = folder("b")
run, _ = chain(d2, "codex")
run(d2, ["x"])
check("Codex: mode other, runs 1, usd null", SENT[-1] == {"period": "2026-12-01", "mode": "other", "runs": 1, "usd": None})

# 2. 키 모드: usd = Meter.last 합. pending이 있어도 두 번 세지 않는다
reset()
d3 = folder("c")
m = key_mode.Meter()
m.period = "2026-12-01"
m.pending = 5.0  # 누계 파일에 못 쓴 달러: 보고에 섞이면 안 된다
run, cost = chain(d3, "claude", m)
cost += [0.1, 0.25]
run(d3, ["x"])
run(d3, ["x"])
check("키 모드: usd = last 합(0.35), pending 5.0은 섞이지 않는다", SENT[-1] == {"period": "2026-12-01", "mode": "key", "runs": 2, "usd": 0.35} and stored(d3)["usd"] == 0.35)

# 3. KeyStop(실행 전 멈춤)은 세지 않는다
reset()
d4 = folder("d")


def stop_run(cwd, cmd, **kw):
    raise key_mode.KeyStop(key_mode.Stop("budget", "x"))


w = agent.counted(stop_run, d4, {"room_url": URL}, "tok_" + "u" * 20, "claude", None)
try:
    w(d4, ["x"])
except key_mode.KeyStop:
    pass
check("KeyStop은 runs에 세지 않는다", stored(d4)["runs"] == 0)

# 4. 404 뒤 이 실행 동안 보내지 않는다(세기는 계속)
reset()
d5 = folder("e")
MODE["status"] = 404
run, _ = chain(d5)
n = len(SENT)
MODE["status"] = 200
run(d5, ["x"])
run(d5, ["x"])
check("404 뒤에는 보내지 않는다(1번 시도 뒤)", n == 1 and len(SENT) == 1 and stored(d5)["runs"] == 2)

# 5. 다른 오류는 다음 실행에서 다시 보낸다
reset()
d6 = folder("f")
run, _ = chain(d6)
MODE["status"] = 500
run(d6, ["x"])
MODE["status"] = 200
run(d6, ["x"])
check("500은 다음 실행에서 누계로 다시 보낸다", SENT[-1]["runs"] == 2)

# 6. room_url이 다르면 0부터
reset()
d7 = folder("g")
run, _ = chain(d7)
run(d7, ["x"])
run(d7, ["x"])
run, _ = chain(d7, url=URL + "/")  # 다른 프로젝트(같은 이름의 폴더)
run(d7, ["x"])
check("room_url이 다르면 0부터 센다", stored(d7)["runs"] == 1 and stored(d7)["room_url"] == URL + "/")
check("mode가 바뀌면 0부터", agent.usage_bump(d7, URL + "/", "other", "2026-12-01", 1, 0.0)["runs"] == 1)
check("주기가 바뀌면 0부터", agent.usage_bump(d7, URL + "/", "other", "2027-01-01", 1, 0.0)["runs"] == 1)

# 7. --no-usage면 loop가 보내지 않는다(counted를 감싸지 않는다) · 인수 파싱
reset()
d8 = folder("h")
(d8 / ".git" / "beot" / "room.json").write_text(json.dumps({"room_url": URL, "name": "bob"}), encoding="utf-8")
(d8 / ".git" / "beot" / "env.sh").write_text("export ROOM_TOKEN='tok_" + "u" * 20 + "'\n", encoding="utf-8")
seen = []
orig = agent.counted
agent.counted = lambda run, *a: seen.append(1) or run
try:
    for flag in (False, True):
        try:
            agent.loop(d8, "claude", "claude", run=lambda *a, **k: (0, []), sleep=lambda s: None, out=lambda s: None, max_turns=0, usage=flag)
        except Exception:
            pass
finally:
    agent.counted = orig
check("loop(usage=False)는 counted를 쓰지 않는다", seen == [1])

# main이 --no-usage를 loop의 usage=False로 넘긴다
got = []
real = {k: getattr(agent, k) for k in ("loop", "check_auth", "trusted_hooks", "may_use_subscription", "global_claude_md", "set_run")}
agent.loop = lambda *a, **k: got.append(k.get("usage")) or 0
agent.check_auth, agent.trusted_hooks, agent.may_use_subscription, agent.global_claude_md = (lambda *a: True), (lambda d: d), (lambda *a, **k: False), (lambda: None)
agent.set_run = lambda *a, **k: None
_join.ensure_link = lambda d: None
which, agent.shutil.which = agent.shutil.which, (lambda n: "codex")
env_before = dict(os.environ)
try:
    for extra in ([], ["--no-usage"]):
        agent.main(["--agent", "codex", "--room", str(d8), *extra])
finally:
    agent.shutil.which = which
    for k, v in real.items():
        setattr(agent, k, v)
    os.environ.clear()
    os.environ.update(env_before)
check("main: 기본은 usage=True, --no-usage면 False", got == [True, False])
print("OK")
