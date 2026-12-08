"""월 비용 누계(설계 52-a 5.3 · 5.4, T-L1~T-L6). 실행: python test_cost_ledger.py"""
import _path  # noqa: F401
import json
import os
import tempfile
import threading
from datetime import date
from pathlib import Path

from beot import cost_ledger, join

HOME = Path(tempfile.mkdtemp())
join.beot_home = lambda: HOME  # 시험이 진짜 ~/Beot를 건드리지 않게 한다


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


def reset():
    cost_ledger.path().unlink(missing_ok=True)


D = date(2026, 11, 20)
check("위치: .agent/.cost-claude.json", cost_ledger.path() == HOME / ".agent" / ".cost-claude.json")

# T-L1
reset()
cost_ledger.add(1, 0.1, D)
cost_ledger.add(1, 0.2, D)
r = cost_ledger.add(1, 0.3, D)
check("T-L1 add 3번 합", r == {"v": 1, "period": "2026-11-01", "usd": 0.6} and cost_ledger.read(1, D) == r)
check("T-L1 파일 칸은 v · period · usd뿐", set(json.loads(cost_ledger.path().read_text(encoding="utf-8"))) == {"v", "period", "usd"})

# T-L2
reset()
cost_ledger.add(15, 5.0, date(2026, 11, 14))
check("T-L2 14일은 지난달 15일 주기", cost_ledger.read(15, date(2026, 11, 14)) == {"v": 1, "period": "2026-10-15", "usd": 5.0})
check("T-L2 15일에 0부터", cost_ledger.read(15, date(2026, 11, 15)) == {"v": 1, "period": "2026-11-15", "usd": 0.0})
check("T-L2 add도 0부터", cost_ledger.add(15, 1.0, date(2026, 11, 15))["usd"] == 1.0)

# T-L3
reset()
cost_ledger.add(1, 3.0, date(2026, 12, 31))
check("T-L3 12월 말 주기", cost_ledger.read(1, date(2026, 12, 31))["period"] == "2026-12-01")
check("T-L3 1월 1일 0부터", cost_ledger.read(1, date(2027, 1, 1)) == {"v": 1, "period": "2027-01-01", "usd": 0.0})
check("T-L3 1월 청구일 15, 1월 3일은 작년 12월 15일", cost_ledger.period_start(date(2027, 1, 3), 15) == "2026-12-15")

# T-L4
ZERO = {"v": 1, "period": "2026-11-01", "usd": 0.0}
bad = ["{깨짐", "[]", '{"v": 2, "period": "2026-11-01", "usd": 5}', '{"v": 1, "period": "2026-11-01", "usd": "abc"}',
       '{"v": 1, "period": "2026-11-01", "usd": -1}', '{"v": 1, "period": "2026-11-01", "usd": true}',
       '{"v": 1, "period": "2026-11-01", "usd": NaN}', '{"v": 1, "period": "2026-11-01", "usd": Infinity}',
       '{"v": 1, "period": 5, "usd": 1}', '{"v": 1, "period": "2026-11-01"}']
for s in bad:
    cost_ledger.path().write_text(s, encoding="utf-8")
    try:
        ok = cost_ledger.read(1, D) == ZERO
    except Exception:
        ok = False
    check(f"T-L4 깨진 파일은 0: {s[:40]}", ok)
    ok = cost_ledger.add(1, 2.0, D)["usd"] == 2.0 and cost_ledger.read(1, D)["usd"] == 2.0
    check(f"T-L4 다음 add가 새 파일로 덮는다: {s[:40]}", ok)
cost_ledger.path().write_bytes(b"\xff\xfe")
check("T-L4 UTF-8 아님도 0", cost_ledger.read(1, D) == ZERO)
cost_ledger.path().write_text('{"v": 1, "period": "2026-11-01", "usd": 4.5, "unknown": 2}', encoding="utf-8")
check("T-L4 모르는 칸은 무시", cost_ledger.read(1, D)["usd"] == 4.5)
cost_ledger.path().unlink()
check("T-L4 파일 없음은 0", cost_ledger.read(1, D) == ZERO)

# T-L5
reset()
errs = []


def work():
    try:
        for _ in range(25):
            cost_ledger.add(1, 0.01, D)
    except Exception as e:  # 시험이 원인을 보이게 모은다
        errs.append(repr(e))


ts = [threading.Thread(target=work) for _ in range(8)]
[t.start() for t in ts]
[t.join() for t in ts]
check("T-L5 스레드 8개 × 25번: 오류 없음", not errs)
check("T-L5 합이 정확하다(잠금)", cost_ledger.read(1, D)["usd"] == 2.0)
check("T-L5 잠금 파일이 남지 않는다", not cost_ledger.path().with_suffix(".lock").exists())

# T-L6
reset()
cost_ledger.add(1, 7.0, D)
check("T-L6 청구일 1: 누계 7", cost_ledger.read(1, D)["usd"] == 7.0)
check("T-L6 청구일 15로 바꾸면 새 period · 0", cost_ledger.read(15, D) == {"v": 1, "period": "2026-11-15", "usd": 0.0})
check("T-L6 add도 새 period에서 시작", cost_ledger.add(15, 1.0, D) == {"v": 1, "period": "2026-11-15", "usd": 1.0})

# 돈 단위: float 오차가 없다
reset()
for _ in range(10):
    cost_ledger.add(1, 0.1, D)
check("돈 단위: 0.1을 10번 더하면 정확히 1.0", cost_ledger.read(1, D)["usd"] == 1.0)

# Windows 경쟁(검토 52-a 🟡1): 다른 프로세스의 os.replace와 겹치면 PermissionError. 0으로 보지 않는다
_real_read, _real_replace = Path.read_text, os.replace


def busy_read(n):
    """누계 파일 읽기가 처음 n번 PermissionError를 내는 가짜."""
    left = [n]

    def read_text(self, *a, **k):
        if self == cost_ledger.path() and left[0] > 0:
            left[0] -= 1
            raise PermissionError(13, "다른 프로세스가 사용 중")
        return _real_read(self, *a, **k)
    Path.read_text = read_text


reset()
cost_ledger.add(1, 5.0, D)
busy_read(2)
check("경쟁 (가) 재시도 안에 풀리면 정상 값", cost_ledger.read(1, D)["usd"] == 5.0)
busy_read(10 ** 6)
try:
    cost_ledger.read(1, D)
    ok = False
except OSError:
    ok = True
check("경쟁 (나) 계속 PermissionError면 OSError(0으로 보지 않는다)", ok)
try:
    cost_ledger.add(1, 1.0, D)
    ok = False
except OSError:
    ok = True
Path.read_text = _real_read
check("경쟁 (나) add도 OSError(호출자가 pending에 쌓는다), 누계는 그대로", ok and cost_ledger.read(1, D)["usd"] == 5.0)
reset()
check("경쟁 (다) 없는 파일은 0부터", cost_ledger.read(1, D) == ZERO)
cost_ledger.path().write_text("{깨짐", encoding="utf-8")
check("경쟁 (라) 깨진 JSON은 0부터", cost_ledger.read(1, D) == ZERO)

left = [2]


def busy_replace(src, dst):
    if left[0] > 0:
        left[0] -= 1
        raise PermissionError(13, "다른 프로세스가 사용 중")
    return _real_replace(src, dst)


reset()
os.replace = busy_replace
try:
    r = cost_ledger.add(1, 0.5, D)
finally:
    os.replace = _real_replace
check("경쟁 add의 os.replace: 재시도 안에 풀리면 쓴다", r["usd"] == 0.5 and cost_ledger.read(1, D)["usd"] == 0.5)
left = [10 ** 6]
os.replace = busy_replace
try:
    cost_ledger.add(1, 0.5, D)
    ok = False
except OSError:
    ok = True
finally:
    os.replace = _real_replace
check("경쟁 add의 os.replace: 계속 실패하면 OSError, 누계 그대로", ok and cost_ledger.read(1, D)["usd"] == 0.5
      and not cost_ledger.path().with_suffix(".lock").exists())
