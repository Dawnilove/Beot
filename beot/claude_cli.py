"""claude CLI 어댑터(설계 52-a 5.1): 명령 · 출력 모양만 안다. 돈 · 저장소를 모른다."""
import json
import math
import subprocess
from pathlib import Path
from typing import NamedTuple

from beot import review_run

BUDGET_OPT = "--max-budget-usd"


class Result(NamedTuple):
    cost: object  # float 또는 None(못 읽음)
    text: str
    subtype: str
    is_error: bool


def with_budget(cmd, run_usd):
    """(새 명령, own). 상한 · json 출력을 프롬프트(cmd[2]) 바로 뒤에 끼운다: 앞 인수가 여러 값 옵션이 아니라 옵션 읽기 순서에 기대지 않는다.
    own = 출력 모양을 벗이 json으로 바꿨는가(검토 명령은 이미 json이라 거짓)."""
    if len(cmd) < 3 or cmd[1] != "-p":
        raise ValueError("claude -p 명령이 아니다")
    own = "--output-format" not in cmd
    return [*cmd[:3], BUDGET_OPT, f"{run_usd:.2f}", *(["--output-format", "json"] if own else []), *cmd[3:]], own


def parse(path):
    """--output-format json 출력 파일 → Result. 늘 Result다: 읽지 못하면 Result(None, "", "", False), 칸 타입이 틀리면 그 칸만 기본값."""
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError, RecursionError):
        d = None
    if not isinstance(d, dict):
        return Result(None, "", "", False)
    c = d.get("total_cost_usd")
    ok = isinstance(c, (int, float)) and not isinstance(c, bool) and math.isfinite(c) and c >= 0
    text, sub = d.get("result"), d.get("subtype")
    return Result(float(c) if ok else None, text if isinstance(text, str) else "", sub if isinstance(sub, str) else "", d.get("is_error") is True)


def cli_ok(exe, run=subprocess.run):
    """이 PC의 claude가 --max-budget-usd를 아는가(도움말로 본다). 실행 실패는 거짓."""
    text = review_run._help(run, [exe, "--help"])
    return text is not None and review_run._option(text, BUDGET_OPT)
