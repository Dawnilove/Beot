"""프로젝트 서버 자동 재시작(start.run_with_restart): 예기치 않은 꺼짐만 다시 켜고(반복되면 긴 간격으로), 리더가 끈 것은 켜지 않는다. 실행: python tests\\test_restart.py"""
import _path  # noqa: F401
import json
import tempfile
import time
from pathlib import Path

from beot import start


def check(name, ok):
    if not ok:
        raise SystemExit("FAIL " + name)
    print("PASS " + name)


def drive(codes, d, sleeps=None):
    """codes를 차례로 종료 코드로 내는 가짜 서버를 돌리고 (돌려준 코드, 서버를 켠 횟수)를 낸다."""
    it, runs = iter(codes), []

    def run():
        runs.append(1)
        return next(it)
    rc = start.run_with_restart(run, d, sleep=(sleeps.append if sleeps is not None else lambda _s: None))
    return rc, len(runs)


busy = []  # 차례로 port_busy가 낼 값. 비면 False(포트 비어 있음)
start.port_busy = lambda port=None: busy.pop(0) if busy else False
d = Path(tempfile.mkdtemp())
log = lambda: (d / "server.log").read_text(encoding="utf-8") if (d / "server.log").exists() else ""  # noqa: E731

check("종료 코드 0(리더가 끔)은 다시 켜지 않는다", drive([0], d) == (0, 1))
sl = []
check("예기치 않게 꺼지면 다시 켠다", drive([0xC0000005, 0], d, sl) == (0, 2) and sl == [start.RESTART_DELAY])
check("다시 켠 이유가 기록된다", "다시 켠다(1/3)" in log())
sl = []
check("3번 다시 켠 뒤에도 꺼지면 포기하지 않고 긴 간격으로 다시 켠다(D5)", drive([1, 1, 1, 1, 1, 0], d, sl) == (0, 6)
      and sl == [start.RESTART_DELAY] * 3 + [start.RESTART_LONG] * 2 and "5분 뒤 다시 켠다" in log())
sl, busy[:] = [], [True, True, False]
check("포트가 차 있으면 켜지 않고 기다리며 횟수에 세지 않는다(D5)", drive([1, 0], d, sl) == (0, 2)
      and sl == [start.RESTART_DELAY, start.RESTART_LONG, start.RESTART_LONG] and log().count("사용 중이라 켜지 않는다") == 2)

# 1.2.6 G2: 5분 대기 2곳(10분 안 3번 · 포트 차 있음)은 wait_long으로, 3초 쉼은 sleep으로 간다
it, short, longw = iter([1, 1, 1, 1, 0]), [], []
rc = start.run_with_restart(lambda: next(it), d, sleep=short.append, wait_long=longw.append)
check("5분 대기는 wait_long, 3초 쉼은 sleep을 쓴다", rc == 0 and short == [start.RESTART_DELAY] * 3 and longw == [start.RESTART_LONG])
busy[:] = [True, False]
it, short, longw = iter([1, 0]), [], []
rc = start.run_with_restart(lambda: next(it), d, sleep=short.append, wait_long=longw.append)
check("포트 대기도 wait_long", rc == 0 and short == [start.RESTART_DELAY] and longw == [start.RESTART_LONG])
# 1.2.6 G1: check()가 글을 주면 켜기 전 · 꺼진 직후 모두 STORAGE_LOST, '다시 켠다' 줄 없음
d2 = Path(tempfile.mkdtemp())
runs = []
rc = start.run_with_restart(lambda: (runs.append(1), 1)[1], d2, sleep=lambda s: None, check=lambda: "잃음" if runs else None)
check("꺼진 직후 check()가 글을 주면 STORAGE_LOST(다시 켜지 않음)", rc == start.STORAGE_LOST and len(runs) == 1 and "다시 켠다" not in (d2 / "server.log").read_text(encoding="utf-8"))
runs.clear()
rc = start.run_with_restart(lambda: (runs.append(1), 0)[1], d2, sleep=lambda s: None, check=lambda: "처음부터 잃음")
check("켜기 전 check()가 글을 주면 서버를 켜지 않고 STORAGE_LOST", rc == start.STORAGE_LOST and runs == [])

(d / start.CLOSE_REQ).write_text(json.dumps({"ts": time.time(), "by": "owner"}), encoding="utf-8")
check("프로젝트 닫기 표지가 있으면 다시 켜지 않는다", drive([3], d) == (3, 1))
(d / start.CLOSE_REQ).unlink()

(d / start.STOP_REQ).write_text("stop", encoding="utf-8")
check("start --stop 표지가 있으면 다시 켜지 않는다", drive([1], d) == (1, 1))
old = time.time() - start.CLOSE_FRESH - 60
import os  # noqa: E402
os.utime(d / start.STOP_REQ, (old, old))
check("옛 stop 표지는 무시한다(다시 켠다)", drive([1, 0], d) == (0, 2))
print("ALL PASS")
