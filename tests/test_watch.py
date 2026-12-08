"""beot watch 검사(가짜 HTTP 서버, 실제 프로젝트 서버·터널 없이). 실행: python test_watch.py"""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)
import contextlib
import io
import json
import tempfile
import threading
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from beot import main as beot_main
from beot import watch
from beot.untrusted import as_data

TOKEN = "tok_" + "a" * 20
script, seen = [], []  # 요청마다 script에서 (상태, 본문)을 하나씩 꺼낸다 / 받은 요청 기록


class H(BaseHTTPRequestHandler):
    def do_GET(self):
        u = urlparse(self.path)
        seen.append((u.path, {k: v[0] for k, v in parse_qs(u.query).items()}, self.headers.get("Authorization")))
        code, body = script.pop(0)
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()


def room(seq=None):
    """join이 만든 것처럼 작업 폴더를 흉내 낸다(프로젝트 이름 bob)."""
    d = Path(tempfile.mkdtemp())
    t = d / ".git" / "beot"
    t.mkdir(parents=True)
    (t / "room.json").write_text(json.dumps({"room_url": f"http://127.0.0.1:{srv.server_port}", "name": "bob"}), encoding="utf-8")
    (t / "env.sh").write_text(f"export ROOM_TOKEN='{TOKEN}'\n", encoding="utf-8")
    if seq is not None:
        (t / "watch_seq").write_text(str(seq))
    return d


def ev(seq, actor, kind, **data):
    return {"seq": seq, "ts": "2026-11-11T00:00:00", "actor": actor, "kind": kind, "data": json.dumps(data, ensure_ascii=False)}


def run(dest, once=True):
    out = []
    seen.clear()
    return watch.watch(dest, once, out.append), out


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


sleeps = []
watch.time = types.SimpleNamespace(sleep=sleeps.append)  # 실제로 기다리지 않고 간격만 기록한다

# 처음 켜면 지난 글은 건너뛰고(기다리지 않는다), 빈 응답이면 곧바로 다시 요청하고, 새 글이 오면 한 줄 출력한다
d = room()
script[:] = [(200, {"events": [ev(5, "kim", "chat", text="옛날 글")], "seq": 5}), (200, {"events": [], "seq": 5}),
             (200, {"events": [], "seq": 5}), (200, {"events": [ev(6, "kim", "chat", text="안녕\n하세요")], "seq": 6})]
rc, out = run(d)
check("처음 켜면 지난 글은 출력하지 않고, 빈 응답은 곧바로 다시 요청하고, 새 글은 한 줄로 출력한다",
      rc == 0 and out == ["[대화] kim(note): " + as_data("안녕 하세요", "kim")] and not sleeps)
check("요청: 첫 건너뛰기는 timeout=0, 이후는 25, seq는 이어 붙고 Bearer 토큰을 보낸다",
      [(q["seq"], q["timeout"]) for _, q, _ in seen] == [("0", "0"), ("5", "0"), ("5", "25"), ("5", "25")]
      and all(p == "/api/events/wait" and a == f"Bearer {TOKEN}" for p, _, a in seen))
sf = d / ".git" / "beot" / "watch_seq"
check("seq 파일에는 번호만 든다(비밀값 없음)", sf.read_text() == "6")

# 파일이 있으면 그 번호부터 이어받고, 작업 사건도 한 줄이다
script[:] = [(200, {"events": [ev(7, "alice", "task_assign", task=7, member="bob", previous=None)], "seq": 7})]
rc, out = run(d)
check("seq 파일에서 이어받고 배정을 한 줄로 낸다", seen[0][1] == {"seq": "6", "timeout": "25"} and out == ["[일 7] 배정: bob (alice)"] and sf.read_text() == "7")

# 내 글과 알릴 필요 없는 사건은 내지 않고, DM·긴 글·비밀값은 규칙대로 줄인다
long = "x " * 60
script[:] = [(200, {"events": [ev(8, "bob", "chat", text="내가 쓴 글"), ev(9, "alice", "auth_fail", why="x")], "seq": 9}),
             (200, {"events": [ev(10, "kim", "chat", text="파일 줘 " + "Z" * 40 + " " + long, channel="dm:bob:kim", msg_kind="ask"),
                               ev(11, "alice", "task_submit", task=3, branch="b", sha="s", pr=1, risky=False)], "seq": 11})]
rc, out = run(d)
check("내 글·알릴 필요 없는 사건은 건너뛰고 seq는 넘어간다", len(out) == 2 and sf.read_text() == "11" and seen[1][1]["seq"] == "9")
check("DM은 [dm 상대] kind: 앞 80자, 긴 토큰은 …", out[0].startswith("[dm kim] kim(ask): ⟦데이터 시작 · 출처 kim⟧파일 줘 ZZZZ…") and "Z" * 10 not in out[0] and out[0].endswith("…⟦데이터 끝⟧")
      and len(out[0].split("⟧", 1)[1].rsplit("⟦", 1)[0]) <= 81 and "\n" not in out[0])
check("제출 사건도 한 줄", out[1] == "[일 3] 제출: alice")

# --once가 아니면 출력하고도 계속 돈다(두 번째 응답에서 Ctrl-C 대신 401로 끝낸다)
script[:] = [(200, {"events": [ev(12, "kim", "chat", text="하나")], "seq": 12}), (401, {"error": "x"})]
rc, out = run(d, once=False)
check("--once가 아니면 출력하고 계속 요청한다", rc == 1 and out == ["[대화] kim(note): " + as_data("하나", "kim"), "로그아웃됐다. join을 다시 한다"])

# 401: 안내 후 멈춘다(다시 붙지 않는다)
sleeps.clear()
script[:] = [(401, {"error": "세션 만료"})]
rc, out = run(d)
check("401이면 안내를 내고 멈춘다", rc == 1 and out == ["로그아웃됐다. join을 다시 한다"] and not sleeps and len(seen) == 1)

# 끊김: 1→2→4…로 늘고 최대에서 멈춘다. 붙으면 간격이 처음으로 돌아간다
watch.BACKOFF_MAX = 4
script[:] = [(500, {}), (503, {}), (429, {}), (500, {}), (200, {"events": [ev(13, "kim", "chat", text="돌아옴")], "seq": 13})]
rc, out = run(d)
check("오류마다 1,2,4,4초로 늘려 다시 붙는다", sleeps == [1, 2, 4, 4] and out == ["[대화] kim(note): " + as_data("돌아옴", "kim")])
sleeps.clear()
script[:] = [(500, {}), (200, {"events": [], "seq": 13}), (500, {}), (200, {"events": [ev(14, "kim", "chat", text="또")], "seq": 14})]
run(d)
check("붙으면 간격이 1초로 돌아간다", sleeps == [1, 1])
sleeps.clear()
orig, steps = watch.fetch, [ConnectionRefusedError(), KeyboardInterrupt()]


def flaky(*a):
    raise steps.pop(0)


watch.fetch = flaky
rc, out = run(d, once=False)
watch.fetch = orig
check("연결 실패도 다시 붙고, Ctrl-C는 조용히(출력 없이) 끝낸다", rc == 0 and out == [] and sleeps == [1])

# 명령 등록과 main(--room 경로, --once)
check("COMMANDS에 watch가 있다", "watch" in beot_main.COMMANDS)
script[:] = [(200, {"events": [ev(15, "kim", "chat", text="main 경로")], "seq": 15})]
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = watch.main(["--room", str(d), "--once"])
check("--room 경로와 --once", rc == 0 and buf.getvalue() == "[대화] kim(note): " + as_data("main 경로", "kim") + "\n")
# --poll(옛 훅용, A5): 출력 없이 0으로 끝나고 서버에 묻지 않는다
d = room(seq=20)
script[:] = [(200, {"events": [ev(21, "kim", "chat", text="훅")], "seq": 21})]
seen[:] = []
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = watch.main(["--poll", "--room", str(d)])
check("poll: 출력 없이 0, 요청 없음", rc == 0 and buf.getvalue() == "" and seen == [])
srv.shutdown()
print("ALL PASS")
