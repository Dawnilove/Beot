"""1.2.4 묶음 A 안정성 시험(A1 ~ A5). 실행: python tests/test_stability_124.py
가짜 프로세스 목록 · 가짜 _kill_tree · 가짜 Popen만 쓴다. 이 PC의 프로세스 · 환경 변수 · 레지스트리는 건드리지 않는다."""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)
import contextlib
import io
import json
import os
import subprocess
import tempfile
import time
import traceback
from pathlib import Path

from beot import start

OUR = str(start.HERE / "tools" / "cloudflared.exe")


@contextlib.contextmanager
def patched(**fakes):
    """start의 이름을 잠시 바꿔 끼운다."""
    real = {k: getattr(start, k) for k in fakes}
    for k, v in fakes.items():
        setattr(start, k, v)
    try:
        yield
    finally:
        for k, v in real.items():
            setattr(start, k, v)


def room_dir():
    d = Path(tempfile.mkdtemp())
    (d / start.CONFIG).write_text(json.dumps({"room": "t4", "owner": "a", "git": "local", "port": 8791}), encoding="utf-8")
    return d


def run_stop(d, alive, started=None, listed=(), answers=False, owner=None):
    """stop_room을 가짜 프로세스 목록으로 돌린다. (반환 코드, 끝낸 pid 목록)."""
    killed, busy = [], [bool(answers)]
    with patched(_proc_name=lambda pid: alive.get(pid), _proc_started=lambda pid: (started or {}).get(pid, 1.0),  # 시작 시각을 모르면 터널을 끄지 않는다(D3): 기본은 아주 오래전에 켠 것
                 _answers_as=lambda data_dir: answers, _port_owner=lambda port: owner,
                 _kill_tree=lambda pid: (killed.append(pid), busy.__setitem__(0, False)),
                 port_busy=lambda port=start.PORT: busy[0], _list_cloudflared=lambda: list(listed)):
        with contextlib.redirect_stdout(io.StringIO()):
            rc = start.stop_room(d)
    return rc, killed


def a1_pid_overlap():
    """감시가 죽은 뒤: 이 프로젝트가 기록한 터널만 끝낸다. 같은 부모 번호를 가진 다른 프로젝트의 고아 터널은 그대로."""
    d = room_dir()
    (d / start.PIDFILE).write_text("4242")  # 감시(4242)는 이미 죽었다
    (d / start.TUNNEL_PID).write_text("10")  # 이 프로젝트의 터널. 감시가 pid 파일을 쓴 뒤에 다시 켰어도 기록은 따라간다
    listed = [(10, 4242, OUR), (11, 4242, OUR)]  # 11: 번호 4242를 나중에 받은 다른 프로젝트 감시가 죽고 남긴 고아 터널
    rc, killed = run_stop(d, {10: "cloudflared.exe", 11: "cloudflared.exe"}, listed=listed)
    assert rc == 0 and killed == [10], killed
    rc, killed = run_stop(d, {10: "chrome.exe", 11: "cloudflared.exe"}, listed=listed)  # 10번이 다른 프로그램에 재사용됐다
    assert killed == [], killed
    (d / start.TUNNEL_PID).write_text("10")
    now = time.time()
    rc, killed = run_stop(d, {10: "cloudflared.exe"}, started={10: now + 100}, listed=listed)  # 기록보다 늦게 켜진 같은 이름의 다른 터널
    assert killed == [], killed


def a2_cleanup_rechecks_name():
    names = {10: "chrome.exe", 11: "cloudflared.exe"}  # 10번: 목록을 읽은 뒤 끝나고 다른 프로그램이 번호를 받았다
    killed = []
    with patched(_proc_name=lambda pid: names.get(pid), _kill_tree=killed.append,
                 _list_cloudflared=lambda: [(10, 4242, OUR), (11, 4243, OUR)]):
        msg = start.cleanup_orphan_tunnels()
    assert killed == [11], killed
    assert msg and "1개" in msg, msg


def a3_no_pidfile_orphan_tunnel():
    """pid 파일이 없어도 이 프로젝트가 기록한 터널은 끝낸다. 기록이 없으면 아무것도 끝내지 않는다."""
    d = room_dir()
    (d / start.TUNNEL_PID).write_text("10")
    rc, killed = run_stop(d, {10: "cloudflared.exe", 11: "cloudflared.exe"}, listed=[(11, 4242, OUR)])
    assert rc == 0 and killed == [10], (rc, killed)
    assert not (d / start.TUNNEL_PID).exists()
    rc, killed = run_stop(d, {11: "cloudflared.exe"}, listed=[(11, 4242, OUR)])  # 기록이 없다: 11번이 누구 것인지 모른다
    assert rc == 0 and killed == [], killed


def a3_double_start_refused():
    d = room_dir()
    pf = d / start.PIDFILE
    with patched(_proc_name=lambda pid: "python.exe" if pid == 555 else None, _proc_started=lambda pid: None):
        pf.write_text("555")  # 다른 감시가 켜는 중(포트는 아직 안 열렸다)
        assert start.claim_pidfile(d) is False and pf.read_text() == "555"
        pf.write_text("556")  # 죽은 감시의 낡은 파일
        assert start.claim_pidfile(d) is True and pf.read_text() == str(os.getpid())
        assert start.claim_pidfile(d) is True  # 같은 프로세스가 다시 불러도 막지 않는다
    d2 = room_dir()
    assert start.claim_pidfile(d2) is True and (d2 / start.PIDFILE).read_text() == str(os.getpid())  # 파일이 없다


def a4_start_err():
    d = Path(tempfile.mkdtemp())
    t0 = time.time()
    tok = "tk_" + "0123456789abcdef" * 2
    (d / "start.err").write_text(f"Traceback (most recent call last):\nValueError: 토큰 {tok} 이 틀렸다\n", encoding="utf-8")
    line = start.last_log_line(d, t0)
    assert "start.err" in line and "ValueError" in line and tok not in line and "<숨김>" in line, line
    assert "start.err" not in start.last_log_line(d, t0 + 100)  # 이번 켜기 이전의 파일은 무관하다
    # 분리 자식의 stderr가 start.err 파일로 간다
    seen = {}

    class FakePopen:
        def __init__(self, cmd, **kw):
            seen.update(kw)
    real = subprocess.Popen
    subprocess.Popen = FakePopen
    try:
        start.spawn_detached(["x"], d, "t4")
    finally:
        subprocess.Popen = real
    assert Path(seen["stderr"].name).name == "start.err" and seen["stdout"] == subprocess.DEVNULL, seen


def a5_child_env():
    me, other = "t5", "nova"
    mine = start.secret_name("TUNNEL_TOKEN", me)
    theirs = [start.secret_name(k, other) for k in ("TUNNEL_TOKEN", "HOST_TOKEN", "GITHUB_TOKEN", "ROOM_TOKEN")]
    plain = "BEOT_NICK"
    names = [mine, plain, *theirs]
    saved = {n: os.environ.get(n) for n in names}
    try:
        for n in names:
            os.environ[n] = "fake"
        env = start.child_env(me, {"X": "1"})
        assert mine in env and plain in env and env["X"] == "1", sorted(k for k in env if k.startswith("BEOT"))
        assert not any(t in env for t in theirs), [t for t in theirs if t in env]
        assert "PATH" in env or "Path" in env
    finally:
        for n, v in saved.items():
            os.environ.pop(n, None) if v is None else os.environ.__setitem__(n, v)


fails = 0
for fn in (a1_pid_overlap, a2_cleanup_rechecks_name, a3_no_pidfile_orphan_tunnel, a3_double_start_refused, a4_start_err, a5_child_env):
    try:
        fn()
        print("PASS:", fn.__name__)
    except Exception:
        fails += 1
        print("FAIL:", fn.__name__)
        traceback.print_exc(limit=-2)
if fails:
    raise SystemExit(f"{fails}개 실패")
print("OK: 1.2.4 묶음 A 안정성 시험 통과")
