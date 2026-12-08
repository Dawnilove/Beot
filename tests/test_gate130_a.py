"""1.3.0 사람 관문 점검 지적 D1 · U7 · U5 · D3 · U4 시험. 실행: python tests\\test_gate130_a.py"""
import _path  # noqa: F401
import json
import os
import socket
import sys
import tempfile
from pathlib import Path

from beot import app, join, start


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


def fails(fn, *a, **kw):
    """fn이 SystemExit로 끝나면 그 글, 아니면 예외 이름을 돌려준다(추적 글이 새는지 본다)."""
    try:
        fn(*a, **kw)
    except SystemExit as e:
        return str(e)
    except Exception as e:  # noqa: BLE001
        return "예외:" + type(e).__name__
    return ""


root = Path(tempfile.mkdtemp())
real_preflight = join.preflight

# ---- D1: git이 UTF-8이 아닌 글(한국어 Windows의 오류)을 내도 run()이 죽지 않는다 ----
bad_bytes = [sys.executable, "-c", "import sys; sys.stderr.buffer.write(b'\\xb0\\xa1\\xb3\\xaa fatal \\xff'); sys.exit(3)"]
msg = fails(join.run, *bad_bytes)
check("D1 run: UTF-8이 아닌 오류 글도 '실패:' 안내로 끝난다", msg.startswith("실패:") and "fatal" in msg)
check("D1 run: check=False면 읽은 결과를 돌려준다", join.run(*bad_bytes, check=False).returncode == 3)

# ---- U7: 입장 중 예기치 못한 예외는 추적 글 없이 한국어 1줄 + 초대 코드 안내, 추적 글은 기록 파일로 ----
join.beot_home = lambda: root
os.environ["BEOT_INVITE"] = "invite-code-x"
join.find_room = lambda *a: "http://127.0.0.1:1"
join.room_info = lambda *a: {"project": "p"}
join.ask_password = lambda: "pw-test-1234"
join.setup_account = lambda inv: None
join.redeem = lambda *a: {"room_url": "http://127.0.0.1:1", "room_token": "tk", "name": "m"}
join.preflight = lambda d: Path(d)


def boom(*a, **kw):
    raise AttributeError("'NoneType' object has no attribute 'strip'")


ARGS = ["--room", "http://127.0.0.1:1", "--dest", str(root / "dest"), "--no-browser"]
join.join = boom
msg = fails(join.main, ARGS)
check("U7: 서버 등록 뒤 예외 → '입장하지 못했다' + 원인 1줄", msg.startswith("입장하지 못했다: ") and "NoneType" in msg and "Traceback" not in msg)
check("U7: 초대 코드가 쓰였다고 알리고 새 코드를 안내한다", "초대 코드는 이미 쓰였다. 리더에게 새 초대 코드를 받는다." in msg)
log = (root / "app" / "app.log").read_text(encoding="utf-8") if (root / "app" / "app.log").exists() else ""  # app.py의 self.file.parent와 같은 폴더(기록 폴더 열기가 여는 곳)
check("U7: 추적 글은 app.log로 간다", "Traceback" in log and "AttributeError" in log)

join.redeem = lambda *a: (_ for _ in ()).throw(RuntimeError("연결 끊김"))
msg = fails(join.main, ARGS)
check("U7: 초대 코드를 내기 전 예외에는 '쓰였다'를 말하지 않는다", msg.startswith("입장하지 못했다: ") and "이미 쓰였다" not in msg)
check("U7: 입장이 아닌 하위 명령(--open 등)의 오류 처리는 그대로다", fails(join.main, ["--finish", "1"]).startswith("--summary"))

# ---- U5: 화면에서는 다음 행동을 말하는 글, CLI는 --dest 안내 그대로 ----
(root / "full").mkdir()
(root / "full" / "f.txt").write_text("x", encoding="utf-8")
cli = fails(real_preflight, root / "full")
check("U5: CLI 글은 --dest 안내를 둔다", "다른 --dest를 쓴다" in cli and cli.startswith("폴더가 비어 있지 않다: "))
home = root / "Beot"
(home / "app").mkdir(parents=True)
(home / "mine" / ".git" / "beot").mkdir(parents=True)
(home / "mine" / ".git" / "beot" / "room.json").write_text(json.dumps({"room_url": "http://x"}), encoding="utf-8")
c = app.Controller(home / "app")
c.profile_pw = "pw-test-1234"
c._profile = lambda: {"nick": "bob"}
J = {"server": "beot.example.com", "code": "amber-river-moss-123", "invite": "invite-code-x", "confirm_server": "beot.example.com"}
c._join = lambda args, env=None: {"error": join.DEST_BUSY.format(dest=home / "mine")}
r = c.do_join_room(J)
check("U5: 이미 들어온 프로젝트면 [들어온 프로젝트]에서 열라고 한다", r["error"] == "이미 들어온 프로젝트다. [들어온 프로젝트]에서 연다" and "--dest" not in r["error"])
c._join = lambda args, env=None: {"error": join.DEST_BUSY.format(dest=home / "other")}
(home / "other").mkdir()
r = c.do_join_room(J)
check("U5: 다른 파일이 있는 폴더면 빈 폴더를 고르라고 한다", r["error"] == "그 폴더에 다른 파일이 있다. 빈 폴더를 고른다")
c._join = lambda args, env=None: {"error": "입장하지 못했다: 원인."}
check("U5: 다른 오류 글은 건드리지 않는다", c.do_join_room(J)["error"] == "입장하지 못했다: 원인.")

# ---- D3 · U4: 5분 대기(포트를 다른 프로그램이 쥠)는 "켜짐"이 아니다 ----
srv = socket.socket()
srv.bind(("127.0.0.1", 0))
srv.listen(1)
port = srv.getsockname()[1]
hh = home / "host"
d = hh / "amber"
d.mkdir(parents=True)
(d / start.CONFIG).write_text(json.dumps({"room": "amber", "owner": "a", "git": "local", "port": port}), encoding="utf-8")
(d / start.PIDFILE).write_text(str(os.getpid()), encoding="utf-8")
start.supervisor_alive = lambda dd: True
start._answers_as = lambda dd: False
check("D3: 대기 표지가 없으면 지금처럼 켜짐(감시가 살아 있음)", start.room_running(d) is True)
(d / start.WAIT_FILE).write_text(json.dumps({"pid": os.getpid() + 1, "wait": "x"}), encoding="utf-8")
check("D3: 다른 감시의 옛 대기 표지는 무시한다", start.room_running(d) is True)
(d / start.WAIT_FILE).write_text(json.dumps({"pid": os.getpid(), "wait": "x"}), encoding="utf-8")
check("D3: 대기 중이고 포트를 다른 프로그램이 쥐면 켜짐이 아니다", start.room_running(d) is False and start.waiting_for_port(d) is True)
start._answers_as = lambda dd: True
check("D3: 우리 서버가 답하면 대기 표지가 남아 있어도 켜짐", start.room_running(d) is True and start.waiting_for_port(d) is False)
start._answers_as = lambda dd: False
c2 = app.Controller(home / "app", host_home=hh)
c2._storage_problem = lambda f, cfg: None
row = c2.do_local_rooms({})["rooms"][0]
check("U4: 프로젝트 목록 줄에 대기 포트 번호가 실린다", row["on"] is False and row["waiting_port"] == port)
srv.close()
check("D3: 포트가 비면 대기 표지가 있어도 대기가 아니다", start.waiting_for_port(d) is False and "waiting_port" not in c2.do_local_rooms({})["rooms"][0])

# ---- U4 화면: 상태 글 · [지금 다시 켜기], 거부 글은 줄에 남는다 ----
html = (Path(__file__).resolve().parent.parent / "ui" / "app-shell.html").read_text(encoding="utf-8")
check("U4: 화면에 상태 글 · [지금 다시 켜기]가 있다", "을 다른 프로그램이 쓴다. 5분마다 다시 본다." in html and "지금 다시 켜기" in html)
check("U4: 거부 글(keep)은 목록을 다시 그려도 지우지 않는다", "keep:1" in html)

# ---- 낮음3: join.log_crash는 app.py와 같은 기록 폴더 · 같은 로테이션을 쓴다 ----
src = (Path(__file__).resolve().parent.parent / "beot" / "join.py").read_text(encoding="utf-8")
body = src[src.index("def log_crash("):src.index("def main(")]
check("log_crash: 기록 폴더를 app.py와 맞춘다(beot_home 직하 아님)", 'beot_home() / "app.log"' not in body)
check("log_crash: 같은 로테이션", "rotate_log(" in body)
# ---- N1: git 오류는 화면에 원인 문장으로, 원문은 기록 폴더에만 ----
import subprocess  # noqa: E402

n1_root = Path(tempfile.mkdtemp())
join.beot_home = lambda: n1_root
RAW = (b"fatal: unable to access 'https://r-x.gate.localtest.me/git/room/origin.git/': schannel: SEC_E_UNTRUSTED_ROOT (0x80090325) - "
       + "인증서 체인".encode("cp949"))  # 한국어 Windows git의 CP949 오류(UTF-8로는 읽히지 않는다)
real_sub_run = join.subprocess.run
join.subprocess.run = lambda cmd, **kw: subprocess.CompletedProcess(cmd, 128, b"", RAW)
try:
    n1 = fails(join.run, "git", "-c", "credential.helper=", "clone", "-q", "--", "https://x")
finally:
    join.subprocess.run = real_sub_run
check("N1: 화면 글은 명령줄 조각으로 시작하지 않는다", n1 and not n1.startswith("실패:") and "git -c" not in n1 and "credential.helper" not in n1)
check("N1: 인증서 원인을 문장으로 알린다", "인증서" in n1 and "SEC_E" not in n1 and "�" not in n1)
check("N1: 원문은 기록 폴더 app.log에 남는다", "SEC_E_UNTRUSTED_ROOT" in (n1_root / "app" / "app.log").read_text(encoding="utf-8"))
check("N1: 원인 분류(연결 · 권한 · 알 수 없음)", "연결" in join.git_cause("fatal: Could not resolve host: x") and "권한" in join.git_cause("remote: Permission denied 403")
      and "알 수 없" in join.git_cause("???"))
check("N1: 읽기 인코딩 — UTF-8은 그대로, 못 읽는 바이트는 대체 문자로 죽지 않는다", join.decode_out("한글 경로".encode("utf-8")) == "한글 경로" and isinstance(join.decode_out(b"\xb0\xa1\xff"), str))
check("N1: 'reinvite'는 화면 글에 없다", "reinvite" not in src[src.index("def _main("):] and "초대를 다시 받는다" in src[src.index("def _main("):])
print("ALL PASS")
