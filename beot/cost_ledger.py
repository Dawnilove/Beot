"""월 비용 누계 파일(설계 52-a 5.3 · 5.4): PC 전체 1개, 청구일 기준 주기마다 0부터. 돈 · 날짜만 안다."""
import json
import math
import os
from datetime import date

from beot import join, secret_store

LOCK_WAIT = 15.0  # 죽은 잠금 판정(10초)보다 길게: 죽은 도우미의 .lock이 기다리는 동안 풀린다


def path():
    # 이름이 '.'으로 시작해 프로젝트 이름(영숫자 시작)의 <프로젝트>.json과 겹치지 않는다
    return join.beot_home() / ".agent" / ".cost-claude.json"


def period_start(today, reset_day):
    """오늘이 reset_day(1~28) 이상이면 이번 달의 그날, 아니면 지난달의 그날(ISO 글)."""
    y, m = (today.year, today.month) if today.day >= reset_day else (
        (today.year - 1, 12) if today.month == 1 else (today.year, today.month - 1))
    return date(y, m, reset_day).isoformat()


def _fresh(period):
    return {"v": 1, "period": period, "usd": 0.0}


def read(reset_day, today=None):
    """잠금 없이 읽는다(쓰기가 원자적). 없거나 깨졌거나 주기가 다르면 0부터. 파일은 고치지 않는다.
    그 밖의 읽기 실패는 OSError: Windows에서 쓰기(os.replace)와 겹친 PermissionError를 0으로 보면 예산 판정이 열린다(검토 52-a 🟡1)."""
    period = period_start(today or date.today(), reset_day)
    try:
        d = json.loads(secret_store.retry_busy(path().read_text, encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return _fresh(period)
    if not isinstance(d, dict):
        return _fresh(period)
    usd = d.get("usd")
    if (d.get("v") != 1 or d.get("period") != period or isinstance(usd, bool)
            or not isinstance(usd, (int, float)) or not math.isfinite(usd) or usd < 0):
        return _fresh(period)
    return {"v": 1, "period": period, "usd": round(float(usd), 6)}


def add(reset_day, usd, today=None):
    """누계에 usd를 더하고 새 누계를 돌려준다. 잠금 · 쓰기 실패는 OSError(호출자가 pending에 쌓는다)."""
    f = path()
    with secret_store.file_lock(f.with_suffix(".lock"), wait=LOCK_WAIT):
        cur = read(reset_day, today)
        cur["usd"] = round(cur["usd"] + usd, 6)
        tmp = f.with_name(f.name + ".tmp")
        tmp.write_text(json.dumps(cur), encoding="utf-8")
        secret_store.retry_busy(os.replace, tmp, f)  # Windows: 누가 읽는 중이면 PermissionError
    return cur
