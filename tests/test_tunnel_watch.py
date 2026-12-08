"""A100 · A101: 터널이 죽으면 다시 켜고, 외부 자기 확인의 변화를 기록하고, 덮개 설정을 읽는다. 실행: python test_tunnel_watch.py"""
import _path  # noqa: F401
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

from beot import start


class FakeTunnel:  # 진짜 cloudflared를 켜지 않는다
    def __init__(self):
        self.returncode = None

    def poll(self):
        return self.returncode


data = Path(tempfile.mkdtemp())
cfg = {"room": "t", "tunnel": True, "public_host": "r-0000000000.example.com"}
started = []


def start_tunnel():
    started.append(FakeTunnel())
    return started[-1]


real = (start.TUNNEL_POLL, start.TUNNEL_RESTART_GAP, start.SELF_CHECK, start._public_ok)
reach = [True]
start.TUNNEL_POLL, start.TUNNEL_RESTART_GAP, start.SELF_CHECK = 0.02, 0.3, 0.05
start._public_ok = lambda c: reach[0]
procs, stop = [start_tunnel()], threading.Event()
th = threading.Thread(target=start.watch_tunnel, args=(procs, 0, start_tunnel, cfg, data, stop), daemon=True)
th.start()


def wait_for(cond, sec=3):
    end = time.time() + sec
    while time.time() < end and not cond():
        time.sleep(0.01)
    return cond()


def log():
    p = data / "server.log"
    return p.read_text(encoding="utf-8") if p.exists() else ""


try:
    time.sleep(0.2)
    assert len(started) == 1 and "자기 확인" not in log(), "살아 있고 닿으면 아무것도 하지 않는다"
    procs[0].returncode = 1
    assert wait_for(lambda: len(started) == 2), "터널이 죽으면 다시 켠다"
    assert procs[0] is started[1] and "터널이 꺼졌다(종료 코드 1)" in log()
    procs[0].returncode = 1  # 곧바로 다시 죽어도
    time.sleep(0.15)
    assert len(started) == 2, "TUNNEL_RESTART_GAP 안에는 다시 켜지 않는다"
    assert wait_for(lambda: len(started) == 3), "간격이 지나면 다시 켠다"
    reach[0] = False
    assert wait_for(lambda: "연결하지 못했다" in log())
    time.sleep(0.2)
    assert log().count("연결하지 못했다") == 1, "같은 상태는 1번만 적는다"
    reach[0] = True
    assert wait_for(lambda: "다시 연결된다" in log())
    stop.set()
    th.join(2)
    assert not th.is_alive(), "stop이 서면 돌아온다"
    n = len(started)
    procs[0].returncode = 1
    time.sleep(0.1)
    assert len(started) == n, "멈춘 뒤에는 다시 켜지 않는다"
finally:
    stop.set()
    start.TUNNEL_POLL, start.TUNNEL_RESTART_GAP, start.SELF_CHECK, start._public_ok = real

# A101: powercfg 출력에서 덮개 동작을 읽는다(가짜 출력)
real_run = start.subprocess.run
try:
    for out, want in (("  현재 AC 전원 설정 인덱스: 0x00000001\n  현재 DC 전원 설정 인덱스: 0x00000001\n", True),
                      ("  Current AC Power Setting Index: 0x00000000\n  Current DC Power Setting Index: 0x00000000\n", False),
                      ("전원 구성표 GUID: 381b4222-f694-41f0-9685-ff5bb260df2e  (균형 조정)\n", False)):  # 데스크톱: 덮개 설정이 없다
        start.subprocess.run = lambda *a, out=out, **k: SimpleNamespace(stdout=out, returncode=0)
        assert start.lid_sleeps() is want or start.os.name != "nt", out
finally:
    start.subprocess.run = real_run
print("test_tunnel_watch OK")
