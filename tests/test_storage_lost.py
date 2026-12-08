"""1.2.6 묶음 G 감시: 저장 위치를 잃으면 이유를 보이고 멈춘다(G1) · 5분 대기 중 [켜기]가 깨운다(G2). 실행: python tests\\test_storage_lost.py
임시 폴더와 가짜 프로세스 · 가짜 입구만 쓴다(실제 프로젝트 · 포트 · 입구를 건드리지 않는다)."""
import _path  # noqa: F401
import contextlib
import io
import json
import os
import shutil
import sqlite3
import tempfile
import threading
import time
from pathlib import Path

from beot import start

ROOT = Path(tempfile.mkdtemp())
HT, GH = "bh_" + "a" * 32, "ghp_" + "G" * 30
OTHER_PID = 2_000_000_001  # 이 PC에 없는 번호: 다른 감시 흉내


def check(name, ok, info=None):
    if not ok:
        raise SystemExit(f"FAIL {name} {info if info is not None else ''}")
    print("PASS " + name)


class Done:
    returncode, stdout, stderr = 0, "", ""


calls, wcalls = [], []  # 켜 보려 한 하위 프로세스 · 입구 호출 기록
start.read_secret = lambda n: HT if "HOST_TOKEN" in n else GH
start.persist_secret = lambda n, v: True
start.lid_sleeps = lambda: False
start.keep_awake = lambda on: False
start.worker_http = lambda method, url, token=None, body=None: (wcalls.append((method, url.split("beot.space")[-1])), (200, {}))[1]
def fake_run(cmd, env=None, **k):
    calls.append(cmd)
    if len(cmd) > 1 and cmd[-2] == "--owner":
        Path(env["ROOM_DB"]).write_bytes(b"x")  # 진짜 init처럼 room.db를 만든다
    return Done()


start.subprocess.run = fake_run
start.subprocess.Popen = lambda *a, **k: (_ for _ in ()).throw(AssertionError("서버 · 터널을 켜면 안 된다"))
woke, spawned, opens = [False], [False], [False]  # 깨웠는가 · 분리 자식을 띄웠는가 · 그 뒤 포트가 열리는가(그 전에는 늘 닫혀 있다)
start.port_busy = lambda port=None: (woke[0] or spawned[0]) and opens[0]
_real_wake = start.wake_waiting
start.wake_waiting = lambda d: (woke.__setitem__(0, _real_wake(d)), woke[0])[1]
_rs = time.sleep  # 시험 안의 기다림은 진짜로, 감시 코드의 sleep만 없앤다
start.time.sleep = lambda s: None


def mk(name, db=b"x", **cfg):
    """프로젝트 1개: (home, 프로젝트 폴더). db가 None이면 room.db를 만들지 않는다."""
    home = ROOT / name
    room = home / "r1"
    room.mkdir(parents=True)
    c = {**dict(room="r1", owner="alice", git="github", repo="o/r", initialized=True, login_ask=False), **cfg}
    (room / start.CONFIG).write_text(json.dumps(c), encoding="utf-8")
    if db is not None:
        (room / "room.db").write_bytes(db)
    return home, room


def go(home, *args):
    """main을 돌려 종료 코드 또는 SystemExit 글을 돌려준다."""
    woke[0] = spawned[0] = False
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return start.main(["--home", str(home), "--room", "r1", "--no-browser", *args])
    except SystemExit as e:
        return str(e)


def log(room):
    p = room / "server.log"
    return p.read_text(encoding="utf-8") if p.exists() else ""


# ---- G1: storage_problem(경계 경우) ----
home, room = mk("sp", db=None)
check("room.db가 없으면 문제", "room.db가 없다" in start.storage_problem({"initialized": True}, room))
(room / "room.db").write_bytes(b"")
check("room.db가 0바이트여도 문제", "room.db가 없다" in start.storage_problem({"initialized": True}, room))
check("initialized가 없으면(새 프로젝트) room.db가 없어도 통과", start.storage_problem({}, room) is None)
check("저장 폴더가 없으면 문제", "찾지 못했다" in start.storage_problem({"storage_dir": str(ROOT / "gone")}, room))
(room / "room.db").write_bytes(b"x")
check("room.db가 있으면 통과", start.storage_problem({"initialized": True}, room) is None)


class NoAccess:
    def is_dir(self):
        raise PermissionError(13, "Access denied")


_sd, start.storage_data = start.storage_data, lambda c, d: NoAccess()
why = start.storage_problem({"initialized": True}, room)
start.storage_data = _sd
check("권한 오류(OSError)는 '읽지 못했다'", "읽지 못했다" in why and "Access denied" in why)

env_new = start.build_env({"room": "r", "owner": "a", "git": "local"}, {}, "/d")
env_old = start.build_env({"room": "r", "owner": "a", "git": "local", "initialized": True}, {}, "/d")
check("initialized 프로젝트에만 ROOM_DB_EXISTING=1", "ROOM_DB_EXISTING" not in env_new and env_old["ROOM_DB_EXISTING"] == "1")

# ---- G1: 1겹 검사 3곳(main) ----
home, room = mk("m1", db=None)
calls.clear()
r = go(home)
check("GitHub + initialized + room.db 없음 → setup-git을 부르지 않고 이유 글로 멈춤", "room.db가 없다" in r and calls == [], (r, calls))
home, room = mk("m2", db=None, server="beot.space")
wcalls.clear()
r = go(home)
check("닫힌 프로젝트(room_code 없음) + 위치 잃음 → 입구 get_room을 부르지 않음", "room.db가 없다" in r and wcalls == [], (r, wcalls))
home, room = mk("m3", db=None, server="beot.space", room_code="amber-river-moss-123", tunnel=True, public_host="r-0123456789.beot.space")
wcalls.clear()
r = go(home, "--close")
check("위치 잃음 + --close → 닫기는 지금처럼 됨", r == 0 and ("DELETE", "/api/rooms/amber-river-moss-123") in wcalls, (r, wcalls))
home, room = mk("m4", db=b"")
check("room.db 0바이트 → 같은 이유 글", "room.db가 없다" in go(home))
home, room = mk("m5", storage_dir=str(ROOT / "m5gone"))
check("저장 폴더 없음 → 같은 이유 글", "찾지 못했다" in go(home))
home, room = mk("m6", db=None)
cfgp = room / start.CONFIG
c = json.loads(cfgp.read_text(encoding="utf-8")); c.pop("initialized"); cfgp.write_text(json.dumps(c), encoding="utf-8")
calls.clear()
r = go(home, "--dry-run")
check("--dry-run은 1겹 검사를 하지 않는다(새 프로젝트도 통과)", r == 0)
home, room = mk("m6b", db=None)
c = json.loads((room / start.CONFIG).read_text(encoding="utf-8")); c.pop("initialized"); (room / start.CONFIG).write_text(json.dumps(c), encoding="utf-8")
_cs = start.call_server
start.call_server = lambda *a, **k: 0
calls.clear()
r = go(home)
start.call_server = _cs
check("initialized 없음 + room.db 없음 → 통과(새 프로젝트: init을 돌려 만든다)", r == 0 and any(x[-2:-1] == ["--owner"] for x in calls) and (room / "room.db").exists(), (r, calls))
home, room = mk("m7", db=None)
calls.clear()
_stdin, start.sys.stdin = start.sys.stdin, io.StringIO("pw-secret-1\n")
try:
    r = go(home, "--owner-password")
finally:
    start.sys.stdin = _stdin
check("--owner-password + 위치 잃음 → 멈춤(빈 room.db를 만들지 않음)", "room.db가 없다" in r and calls == [] and not (room / "room.db").exists(), (r, calls))

# ---- G1: 실행 중 감시 ----
class Proc:
    pid = 777

    def __init__(self):
        self.dead = threading.Event()

    def poll(self):
        return 1 if self.dead.is_set() else None


d = ROOT / "watch"
d.mkdir()
holder, lost, p, killed, runs = [None], [False], Proc(), [], []
_kt, start._kill_tree = start._kill_tree, lambda pid: (killed.append(pid), p.dead.set())
stop = threading.Event()
th = threading.Thread(target=start.watch_storage, args=(lambda: "저장 위치를 잃었다" if lost[0] else None, holder, d, stop, 0.05), daemon=True)
th.start()


def serve_once():
    runs.append(1)
    holder[0] = p
    lost[0] = True  # 서버가 도는 중에 폴더가 사라졌다
    p.dead.wait(5)
    holder[0] = None
    return 1


rc = start.run_with_restart(serve_once, d, sleep=lambda s: None, check=lambda: "저장 위치를 잃었다" if lost[0] else None)
stop.set(); th.join(5); start._kill_tree = _kt
check("실행 중 폴더가 사라지면 watch_storage가 서버를 끄고 STORAGE_LOST", rc == start.STORAGE_LOST == 6 and killed == [777] and len(runs) == 1, (rc, killed, runs))
check("'다시 켠다' 줄이 없고 '서버를 끈다'가 남는다", "다시 켠다" not in log(d) and "서버를 끈다" in log(d), log(d))
holder[0] = None  # 5분 대기 중에는 holder[0]이 None이라 아무것도 하지 않는다
killed.clear(); lost[0] = True; stop = threading.Event()
th = threading.Thread(target=start.watch_storage, args=(lambda: "x", holder, d, stop, 0.02), daemon=True); th.start()
_rs(0.2); stop.set(); th.join(5)
check("서버가 없는 동안(대기 중)은 감시가 아무것도 끄지 않는다", killed == [])

# 5분 대기 뒤 다시 켜기 전에도 check()가 돈다
d2 = ROOT / "wait5"
d2.mkdir()
state, rl = {"lost": False}, []
checks = []
rc = start.run_with_restart(lambda: (rl.append(1), 1)[1], d2, sleep=lambda s: None,
                            check=lambda: (checks.append(1), "잃음" if state["lost"] else None)[1],
                            wait_long=lambda s: state.__setitem__("lost", True))
check("5분 대기 뒤 다시 켜기 전에도 check()가 돈다: 서버를 더 켜지 않고 STORAGE_LOST",
      rc == start.STORAGE_LOST and len(rl) == 4 and "다시 켜기" not in log(d2), (rc, len(rl)))

# main: 서버가 돌다 위치를 잃으면 6, "다시 켠다" 줄 없음
home, room = mk("m8")
_cs = start.call_server
start.call_server = lambda *a, **k: ((room / "room.db").unlink(), 1)[1]
buf = io.StringIO()
with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(buf):
    rc = start.main(["--home", str(home), "--room", "r1", "--no-browser"])
start.call_server = _cs
check("main: 서버가 돌다 위치를 잃으면 종료 코드 6 · stderr에 이유 · '다시 켠다' 없음",
      rc == 6 and "room.db가 없다" in buf.getvalue() and "다시 켠다" not in log(room), (rc, buf.getvalue(), log(room)))

# 분리 켜기의 부모: 자식이 6이면 이유로 멈춘다
class Child:
    def __init__(self, rc): self.rc = rc
    def poll(self): return self.rc


home, room = mk("m9")
_spawn = start.spawn_detached
start.spawn_detached = lambda *a, **k: Child(6)
_orig_sp, n = start.storage_problem, [0]
start.storage_problem = lambda c, d: None if (n.__setitem__(0, n[0] + 1) or n[0] == 1) else "저장 위치에 room.db가 없다: X"  # 처음(1겹)엔 통과, 자식이 잃은 뒤엔 문제
r = go(home, "--background")
start.storage_problem = _orig_sp
check("분리 켜기의 부모: 자식이 STORAGE_LOST면 이유 글로 멈춤", "room.db가 없다: X" in r, r)

# ---- G2 ----
def waiting(name, wait_id="ab" * 8, pid=OTHER_PID, **cfg):
    """5분 대기 중인 다른 감시가 있는 프로젝트."""
    home, room = mk(name, **cfg)
    (room / start.PIDFILE).write_text(str(pid), encoding="utf-8")
    (room / start.WAIT_FILE).write_text(json.dumps({"pid": pid, "wait": wait_id}), encoding="utf-8")
    return home, room


_pn = start._proc_name
start._proc_name = lambda pid: "python.exe"
home, room = waiting("g1")
check("5분 대기 중 wake_waiting → 깨움 표지(그 번호)를 쓰고 True",
      start.wake_waiting(room) is True and json.loads((room / start.WAKE_REQ).read_text(encoding="utf-8")) == {"wait": "ab" * 8})
(room / start.WAKE_REQ).unlink()
# F5: 쓰기는 임시 파일 + os.replace(반쯤 쓴 표지가 보이지 않는다)
home, room = waiting("g1b")
_rep, reps = os.replace, []
start.os.replace = lambda a, b: (reps.append((Path(a).name, Path(b).name)), _rep(a, b))[1]
try:
    ok_w = start.wake_waiting(room)
finally:
    start.os.replace = _rep
check("F5: wake_waiting은 임시 파일을 os.replace로 바꿔 쓴다", ok_w is True and len(reps) == 1 and reps[0][0].startswith(start.WAKE_REQ + ".") and reps[0][0].endswith(".tmp") and reps[0][1] == start.WAKE_REQ and [p.name for p in room.glob("wake*")] == [start.WAKE_REQ], reps)
(room / start.WAKE_REQ).unlink()
# S4: 임시 파일 이름이 호출마다 다르다
_rep, reps = os.replace, []
start.os.replace = lambda a, b: (reps.append(Path(a).name), _rep(a, b))[1]
try:
    start.wake_waiting(room); (room / start.WAKE_REQ).unlink()
    start.wake_waiting(room); (room / start.WAKE_REQ).unlink()
finally:
    start.os.replace = _rep
check("S4: 두 호출의 임시 파일 이름이 겹치지 않는다", len(reps) == 2 and reps[0] != reps[1], reps)
(room / start.STOP_REQ).write_text("stop", encoding="utf-8")
check("끝나는 중(stop.request 새 것) → 깨우지 않는다", start.wake_waiting(room) is False and not (room / start.WAKE_REQ).exists())
(room / start.STOP_REQ).unlink()
(room / start.CLOSE_REQ).write_text(json.dumps({"ts": time.time(), "by": "o"}), encoding="utf-8")
check("끝나는 중(close.request 새 것) → 깨우지 않는다", start.wake_waiting(room) is False)
(room / start.CLOSE_REQ).unlink()
(room / start.PIDFILE).write_text("12345", encoding="utf-8")
check("대기 표지의 번호가 감시 pid 파일과 다르면 깨우지 않는다", start.wake_waiting(room) is False)
(room / start.PIDFILE).write_text(str(OTHER_PID), encoding="utf-8")
start._proc_name = lambda pid: "chrome.exe"
check("그 프로세스가 벗이 아니면 깨우지 않는다", start.wake_waiting(room) is False)
start._proc_name = lambda pid: "python.exe"
(room / start.WAIT_FILE).unlink()
check("대기 표지가 없으면(켜는 중) 깨우지 않는다", start.wake_waiting(room) is False)
(room / start.WAIT_FILE).write_text("{깨짐", encoding="utf-8")
check("깨진 대기 표지도 오류 없이 거부", start.wake_waiting(room) is False)

# wait_or_wake: 가짜 시계 · 가짜 sleep
d3 = ROOT / "wow"
d3.mkdir()
now = [0.0]


def mk_sleep(on_tick):
    def sl(s):
        now[0] += s
        on_tick(int(now[0] / s))
    return sl


def my_id():
    return json.loads((d3 / start.WAIT_FILE).read_text(encoding="utf-8"))["wait"]


def wake_at(n, wait_id=None):
    return lambda i: (d3 / start.WAKE_REQ).write_text(json.dumps({"wait": wait_id or my_id()}), encoding="utf-8") if i == n else None


now[0] = 0.0
res = start.wait_or_wake(d3, 300, sleep=mk_sleep(wake_at(3)), tick=1.0, clock=lambda: now[0])
check("대기 중 같은 번호의 깨움 표지가 오면 True(바로 끝남)", res is True and now[0] == 3.0 and not (d3 / start.WAKE_REQ).exists() and not (d3 / start.WAIT_FILE).exists(), (res, now[0]))
now[0] = 0.0
res = start.wait_or_wake(d3, 5, sleep=mk_sleep(wake_at(2, "ff" * 8)), tick=1.0, clock=lambda: now[0])
check("번호가 다른 옛 깨움 표지는 대기를 끝내지 않고 지운다", res is False and now[0] == 5.0 and not (d3 / start.WAKE_REQ).exists(), (res, now[0]))
now[0] = 0.0
res = start.wait_or_wake(d3, 3, sleep=mk_sleep(lambda i: (d3 / start.WAKE_REQ).write_text("{깨짐", encoding="utf-8") if i == 1 else None), tick=1.0, clock=lambda: now[0])
check("깨진 깨움 표지는 '표지 없음'으로 보고 지운다", res is False and now[0] == 3.0 and not (d3 / start.WAKE_REQ).exists())
# F5: 읽는 사이에 새로 쓴 깨움 표지를 지우지 않는다(가져간 뒤 읽는다)
now[0], fired, _rt = 0.0, [], Path.read_text


def rt_race(self, *a, **k):
    t = _rt(self, *a, **k)
    if self.name.startswith(start.WAKE_REQ) and not fired:
        fired.append(1)
        (self.parent / start.WAKE_REQ).write_text(json.dumps({"wait": "next"}), encoding="utf-8")  # 읽는 사이 [켜기]가 새로 쓴다
    return t


Path.read_text = rt_race
try:
    res = start.wait_or_wake(d3, 300, sleep=mk_sleep(wake_at(1)), tick=1.0, clock=lambda: now[0])
finally:
    Path.read_text = _rt
check("F5: 읽는 사이 새로 쓴 깨움 표지는 남는다", res is True and fired and json.loads((d3 / start.WAKE_REQ).read_text(encoding="utf-8")) == {"wait": "next"})
(d3 / start.WAKE_REQ).unlink()
check("F5: 가져간 임시 이름 파일은 남지 않는다", not list(d3.glob(start.WAKE_REQ + "*")))
now[0] = 0.0
res = start.wait_or_wake(d3, 2, sleep=mk_sleep(lambda i: (d3 / start.WAIT_FILE).write_text(json.dumps({"pid": 1, "wait": "other"}), encoding="utf-8")), tick=1.0, clock=lambda: now[0])
check("끝날 때 남의 대기 표지는 지우지 않는다", res is False and (d3 / start.WAIT_FILE).exists())
(d3 / start.WAIT_FILE).unlink()
# 대기 표지도 임시 파일 + os.replace로 쓴다(빈 파일을 읽는 틈 없음)
now[0], rep, seen, _or = 0.0, [], [], os.replace
os.replace = lambda s, t, *a, **k: (rep.append((str(s), str(t))), _or(s, t, *a, **k))[1]
try:
    start.wait_or_wake(d3, 2, sleep=mk_sleep(lambda i: seen.append(json.loads((d3 / start.WAIT_FILE).read_text(encoding="utf-8")))), tick=1.0, clock=lambda: now[0])
finally:
    os.replace = _or
check("대기 표지는 임시 파일에서 os.replace로 restart.wait가 된다", any(t.endswith(start.WAIT_FILE) and not s.endswith(start.WAIT_FILE) for s, t in rep), rep)
check("대기 표지 내용은 {pid, wait} JSON이고 임시 파일이 남지 않는다", seen and set(seen[0]) == {"pid", "wait"} and not list(d3.glob(start.WAIT_FILE + "*")), (seen, list(d3.glob("*"))))
# 실제 스레드 + wake_waiting(이 프로세스가 감시인 것처럼)
(d3 / start.PIDFILE).write_text(str(os.getpid()), encoding="utf-8")
start._proc_name = _pn
out = []
t = threading.Thread(target=lambda: out.append(start.wait_or_wake(d3, 30, tick=0.05)), daemon=True)
t.start()
def _wait_marker_ready():
    # 존재만 보면 안 된다: write_text는 파일을 만든 뒤 내용을 쓰므로 빈 파일을 읽는 틈이 있다
    try:
        return "wait" in json.loads((d3 / start.WAIT_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False


for _ in range(100):
    if _wait_marker_ready():
        break
    _rs(0.02)
ok_wake = _real_wake(d3)
t.join(10)
check("실제 대기 스레드를 wake_waiting이 깨운다", ok_wake is True and out == [True] and not (d3 / start.WAIT_FILE).exists(), (ok_wake, out))
start._proc_name = lambda pid: "python.exe"

# main: [켜기]의 새 감시
home, room = waiting("g2")
opens[0] = True
check("분리 자식은 대기 중 감시를 깨운 뒤 5(CLAIM_WOKE)로 끝난다", go(home, "--detached") == start.CLAIM_WOKE == 5)
check("깨운 기록이 남고 깨움 표지가 있다", "[켜기]로 기다리던 감시를 깨웠다" in log(room) and (room / start.WAKE_REQ).exists())
(room / start.WAKE_REQ).unlink()
r = go(home)
check("터미널 켜기는 깨운 뒤 wait_woken을 지나 포트가 열리면 0", r == 0, r)
buf = io.StringIO()
woke[0] = False
with contextlib.redirect_stdout(buf):
    start.main(["--home", str(home), "--room", "r1", "--no-browser"])
check("'다시 켰다'는 포트가 열린 뒤에만 쓴다", "다시 켰다" in buf.getvalue())
opens[0] = False
r = go(home)
check("깨웠는데 포트가 안 열리면 '15초 안에 켜지지 않았다'", "15초 안에 켜지지 않았다" in str(r), r)
home, room = mk("g3")
(room / start.PIDFILE).write_text(str(OTHER_PID), encoding="utf-8")
opens[0] = True
check("켜는 중(대기 표지 없음) → CLAIM_REFUSED", go(home, "--detached") == start.CLAIM_REFUSED == 4 and not (room / start.WAKE_REQ).exists())
home, room = waiting("g4")
(room / start.STOP_REQ).write_text("stop", encoding="utf-8")
check("끝나는 중(stop.request 새 것) → CLAIM_REFUSED", go(home, "--detached") == start.CLAIM_REFUSED)
# 분리 켜기의 부모: 자식이 5면 wait_woken
home, room = mk("g5")
start.spawn_detached = lambda *a, **k: (spawned.__setitem__(0, True), Child(5))[1]
opens[0] = True
check("분리 켜기의 부모: 자식이 5이고 포트가 열리면 0", go(home, "--background") == 0)
opens[0] = False
r = go(home, "--background")
check("분리 켜기의 부모: 자식이 5인데 포트가 안 열리면 '15초 안에 켜지지 않았다'", "15초 안에 켜지지 않았다" in str(r), r)
start.spawn_detached, start._proc_name = _spawn, _pn

# ---- 다시 가리키기 ----
def relink_room(name, **cfg):
    home, room = mk(name, db=None, git="local", **cfg)
    return home, room, json.loads((room / start.CONFIG).read_text(encoding="utf-8"))


def data_dir(name, files=True):
    p = ROOT / name
    p.mkdir()
    (p / "room.db").write_bytes(b"x")
    if files:
        (p / "files").mkdir()
    return p


def refused(fn):
    try:
        fn()
    except SystemExit as e:
        return str(e)
    return None


home, room, cfg = relink_room("rl1")
new = data_dir("rl1new")
nc = start.set_storage_dir(cfg, room / start.CONFIG, str(new), home)
saved = json.loads((room / start.CONFIG).read_text(encoding="utf-8"))
check("다시 가리키기: 설정에 storage_dir · initialized를 쓰고 새 폴더 안을 바꾸지 않는다",
      nc["storage_dir"] == str(new) and saved["storage_dir"] == str(new) and saved["initialized"] is True and sorted(x.name for x in new.iterdir()) == ["files", "room.db"], (nc, saved))
check("다시 가리킨 뒤 storage_problem이 통과", start.storage_problem(saved, room) is None)
check("check_storage_dir(relink): 폴더를 만들지 않는다 · 비었으면 거부",
      start.check_storage_dir(ROOT / "nodir", home, "r1", relink=True) and not (ROOT / "nodir").exists())
home, room, cfg = relink_room("rl2")
(room / "room.db").write_bytes(b"x")
new = data_dir("rl2new")
why = refused(lambda: start.set_storage_dir(cfg, room / start.CONFIG, str(new), home))
check("다시 가리키기 거부: 지금 위치에 데이터가 있으면('직접 옮기' 안내)", why and "직접 옮기" in why and "storage_dir" not in json.loads((room / start.CONFIG).read_text(encoding="utf-8")), why)
home, room, cfg = relink_room("rl3")
other = home / "other"
other.mkdir()
(other / start.CONFIG).write_text(json.dumps(dict(room="other", owner="x", git="local")), encoding="utf-8")
inside = other / "x"
inside.mkdir()
(inside / "room.db").write_bytes(b"x"); (inside / "files").mkdir()
why = refused(lambda: start.set_storage_dir(cfg, room / start.CONFIG, str(inside), home))
check("다시 가리키기 거부: 다른 프로젝트 폴더와 겹치면", why and "다른 프로젝트" in why, why)
home, room, cfg = relink_room("rl4")
new = data_dir("rl4new")
(room / start.PIDFILE).write_text(str(OTHER_PID), encoding="utf-8")
start._proc_name = lambda pid: "python.exe"
why = refused(lambda: start.set_storage_dir(cfg, room / start.CONFIG, str(new), home))
check("다시 가리키기 거부: 감시가 살아 있으면(5분 대기 중 포함)", why and "켜져 있거나 감시가" in why, why)
start._proc_name = _pn
home, room, cfg = relink_room("rl5")
new = data_dir("rl5new", files=False)
why = refused(lambda: start.set_storage_dir(cfg, room / start.CONFIG, str(new), home))
check("다시 가리키기 거부: 로컬 방식인데 files/가 없으면", why and "files" in why, why)
# GitHub 방식은 files/가 없어도 된다
home, room = mk("rl6", db=None)
cfg = json.loads((room / start.CONFIG).read_text(encoding="utf-8"))
new = data_dir("rl6new", files=False)
check("GitHub 방식은 files/ 없이 다시 가리킬 수 있다", start.set_storage_dir(cfg, room / start.CONFIG, str(new), home)["storage_dir"] == str(new))
# 명령줄 --storage-dir: 바꾸되 켜지 않는다
home, room, cfg = relink_room("rl7")
new = data_dir("rl7new")
_cs = start.call_server
start.call_server = lambda *a, **k: (_ for _ in ()).throw(AssertionError("켜면 안 된다"))
calls.clear()
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    r = start.main(["--home", str(home), "--room", "r1", "--no-browser", "--storage-dir", str(new)])
start.call_server = _cs
check("--storage-dir 다시 가리키기는 바꾼 뒤 켜지 않고 0으로 끝난다",
      r == 0 and "다시 가리켰다" in buf.getvalue() and calls == [] and json.loads((room / start.CONFIG).read_text(encoding="utf-8"))["storage_dir"] == str(new), (r, buf.getvalue(), calls))

# F3: 겹침 검사는 심볼릭 링크 · 연결 지점(junction)을 따라간다
home, room, cfg = relink_room("f3")
real_other = data_dir("f3_real")
(home / "other").mkdir()
(home / "other" / start.CONFIG).write_text(json.dumps({"room": "other", "storage_dir": str(real_other)}), encoding="utf-8")
link = ROOT / "f3_link"
try:
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(real_other), str(link))  # 관리자 권한 없이 만든다
    else:
        os.symlink(real_other, link)
except OSError:
    print("SKIP F3: 링크를 만들 수 없는 환경")
else:
    f3 = start.check_storage_dir(link, home, "r1", relink=True)
    check("F3: 다른 프로젝트 저장 위치로 가는 링크는 겹침으로 거부", "다른 프로젝트" in (f3 or ""), f3)

# F4: relink_preview는 열기 전에 검사한다
home, room, cfg = relink_room("f4")
pv = start.relink_preview(cfg, str(ROOT / "none"), home)
check("F4: 데이터가 없는 위치는 열지 않고 검사 글을 돌려준다", set(pv) == {"error"} and "room.db" in pv["error"], pv)
check("F4: 상대 경로는 거부", "전체 경로" in start.relink_preview(cfg, "rel/dir", home).get("error", ""))
unc = start.relink_preview(cfg, "\\\\evil-host\\share\\x", home)
check("F4: UNC 경로는 열지 않는다", "네트워크" in unc.get("error", ""), unc)
# S1: 앞 두 글자가 모두 \ 또는 / 이면 UNC. 두 함수 모두 realpath(네트워크에 닿는 호출) 전에 거부한다
_rp, _seen = os.path.realpath, []
start.os.path.realpath = lambda x: (_seen.append(x), _rp(x))[1]
try:
    for u in ("\\/host/share", "/\\host/share", "\\\\?\\UNC\\host\\s", "//host/s", "\\\\.\\C:\\x", "//?/UNC/h/s"):
        e1 = start.relink_preview(cfg, u, home).get("error", "")
        e2 = start.check_storage_dir(u, home, "r1", create=False, relink=True) or ""
        check(f"S1: {u!r} 거부(미리보기 · 검사 둘 다, realpath 전)", "네트워크" in e1 and "네트워크" in e2 and not _seen, (e1, e2, _seen))
finally:
    start.os.path.realpath = _rp
check("S1: 일반 경로(D:\\x · 상대)는 UNC로 거부하지 않는다", "네트워크" not in (start.check_storage_dir("D:\\x", home, "r1", create=False) or "") and "전체 경로" in start.check_storage_dir("rel/x", home, "r1", create=False))
# 1.2.6 후속 #1: beot start --storage-dir UNC는 has_data(접속) 전에 거른다
_hd, _hd_seen = start.has_data, []
start.has_data = lambda f: (_hd_seen.append(f), _hd(f))[1]
try:
    home_u, _room_u, _cfg_u = relink_room("s1main")
    r_u = go(home_u, "--storage-dir", "\\\\host\\share")
finally:
    start.has_data = _hd
check("S1: --storage-dir UNC는 has_data를 부르지 않고 거부한다", "네트워크" in str(r_u) and "\\\\host\\share" not in _hd_seen, (r_u, _hd_seen))

# 1.2.6 후속 #2: 저장된 UNC 저장 위치는 접속(stat · realpath · has_data) 없이 거부하고 [저장 위치 바꾸기]를 안내한다
_U = "\\\\host\\share"
_calls = []
_orig = (Path.is_dir, Path.is_file, Path.stat, os.stat, os.path.realpath, start.has_data)
def _rec(name, f):
    def w(*a, **k):
        if any(isinstance(x, (str, Path)) and "host" in str(x) for x in a):
            _calls.append(name)
        return f(*a, **k)
    return w
Path.is_dir, Path.is_file, Path.stat = _rec("is_dir", _orig[0]), _rec("is_file", _orig[1]), _rec("stat", _orig[2])
os.stat, os.path.realpath = _rec("os.stat", _orig[3]), _rec("realpath", _orig[4])
try:
    # a. storage_problem
    why = start.storage_problem({"storage_dir": _U, "initialized": True}, ROOT)
    check("U2-a: 저장된 UNC는 접속 없이 문제 글(저장 위치 바꾸기 안내)", bool(why) and "저장 위치 바꾸기" in why and _U in why and not _calls, (why, _calls))
    # b. set_storage_dir: UNC cur에서 새 위치로 바꾸기
    _calls.clear()
    home_b, _rb, cfg_b = relink_room("u2b")
    cfg_b = {**cfg_b, "storage_dir": _U}
    start.has_data = _rec("has_data", _orig[5])
    nb = str(data_dir("u2b_new"))
    out_b = start.set_storage_dir(cfg_b, home_b / "r1" / start.CONFIG, nb, home_b, dry_run=True)
    check("U2-b: UNC 설정에서 [저장 위치 바꾸기]는 접속 없이 동작", out_b["storage_dir"] == nb and not _calls, (out_b, _calls))
    start.has_data = _orig[5]
    # c. 다른 프로젝트 설정이 UNC
    _calls.clear()
    home_c, _rc, _cc = relink_room("u2c")
    (home_c / "other").mkdir()
    (home_c / "other" / start.CONFIG).write_text(json.dumps({"room": "other", "storage_dir": _U}), encoding="utf-8")
    start.check_storage_dir(str(data_dir("u2c_new")), home_c, "r1", create=False)
    check("U2-c: 다른 프로젝트의 UNC 값에 realpath를 부르지 않는다", "realpath" not in _calls, _calls)
    # d. has_data
    _calls.clear()
    check("U2-d: has_data(UNC)=False, 접속 없음", start.has_data("\\\\h\\s") is False and start.has_data("//host/s") is False and not _calls, _calls)
finally:
    Path.is_dir, Path.is_file, Path.stat, os.stat, os.path.realpath, start.has_data = _orig
# e. review_run: 섞은 UNC 모양도 SOURCE_BAD, Path.is_file 전에 거부
from beot import review_run
_pf, _pf_seen = Path.is_file, []
Path.is_file = lambda self: (_pf_seen.append(str(self)), _pf(self))[1]
try:
    for u in ("\\/h/s", "/\\h\\s"):
        try:
            review_run.source_arg(u, "http://127.0.0.1:1")
            err = None
        except review_run.ReviewCopyError as ex:
            err = ex
        check(f"U2-e: source={u!r}는 SOURCE_BAD, is_file 안 부름", err is not None and review_run.SOURCE_BAD in str(err) and not _pf_seen, (err, _pf_seen))
finally:
    Path.is_file = _pf

# relink_preview
db = ROOT / "prev" / "room.db"
db.parent.mkdir()
con = sqlite3.connect(db)
con.execute("CREATE TABLE members(name TEXT PRIMARY KEY, role TEXT NOT NULL, token_hash TEXT, last_seen TEXT)")
con.execute("INSERT INTO members VALUES('alice','owner','h1',NULL),('bob','member','h2',NULL)")
con.commit(); con.close()
pv = start.relink_preview({"owner": "alice"}, str(db.parent), home)
check("relink_preview: 경로 · 시각 · 크기 · 리더가 있으면 owner_ok", set(pv) == {"path", "mtime", "size", "owner_ok"} and pv["owner_ok"] is True and pv["size"] == db.stat().st_size and pv["mtime"] == db.stat().st_mtime)
check("relink_preview: 리더가 아닌 이름이면 False", start.relink_preview({"owner": "bob"}, str(db.parent), home)["owner_ok"] is False)
(ROOT / "junk").mkdir()
(ROOT / "junk" / "room.db").write_bytes(b"not a database")
check("relink_preview: DB가 아니면 owner_ok None", start.relink_preview({"owner": "alice"}, str(ROOT / "junk"), home)["owner_ok"] is None)

start.time.sleep = time.sleep
shutil.rmtree(ROOT, ignore_errors=True)
print("ALL PASS")
