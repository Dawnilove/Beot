"""API 키 모드의 감싸기(설계 52-a 5.1 · 5.2 · 6.1): 실행 전 예산 판정 + 실행 환경에 키 넣기 + 비용 누계.
beot.agent를 불러오지 않는다(agent가 이 모듈을 불러온다). classify는 인수로 받는다."""
import os
import tempfile
from collections import namedtuple
from pathlib import Path

from beot import claude_cli, cost_ledger, secret_store

MARK = "BEOT_KEY_MODE"  # 앱이 저장한 키로 켰다는 표지. BEOT_로 시작해 agent_env가 claude에 넘기기 전에 뺀다
# 키보다 우선하거나 구독 경로(토큰 2개), 키를 다른 주소로 보내는 길, 크레딧 밖 과금, claude에 필요 없는 키(설계 4.5 W3)
KEY_MODE_DROP = ("ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_BASE_URL", "CLAUDE_CODE_USE_BEDROCK",
                 "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY", "OPENAI_API_KEY")
KEY_VAR = "ANTHROPIC_API_KEY"
NO_KEY = "저장한 API 키가 없거나 풀지 못해 멈췄다. 설정에서 키를 다시 저장한 뒤 다시 켠다"
LEDGER_FAIL = "비용 누계 파일을 읽지 못해 멈췄다. 잠시 뒤 [무인 도우미 켜기]를 다시 누른다"
SUB_MODE = "API 키 모드를 꺼 멈췄다. 다시 켜면 구독 모드로 켠다"
OVER = ("이번 달 API 예산에 거의 닿아 멈췄다(이 PC에서 벗이 센 추정 {used:.2f}달러 + 실행 1번 상한 {run:.2f}달러 > 예산 {budget:.2f}달러). "
        "설정에서 예산을 올리거나 구독 모드로 바꾼 뒤 다시 켠다")
CAP_LINE = "실행 1번 비용 상한에 걸렸다(max-budget-usd)"
GUESS_LINE = "비용을 읽지 못해 실행 1번 상한으로 셌다"
PENDING_LINE = "비용 누계 파일을 쓰지 못했다. 다음 실행에 같이 더한다"
CAP_PREFIX = "error_max_budget"  # B2 실측: subtype = error_max_budget_usd

UNREAD = claude_cli.Result(None, "", "", False)  # parse가 JSON을 읽지 못했을 때의 값
Stop = namedtuple("Stop", "kind msg")  # kind: "budget" 또는 "key"


class KeyStop(Exception):
    """멈출 이유(Stop)를 싣고 loop · metered에서 main으로 나간다."""

    def __init__(self, stop):
        super().__init__(stop.msg)
        self.kind, self.msg = stop


class Meter:
    """키 · 설정은 판정마다 저장소에서 다시 푼다(앱에서 예산을 내리거나 키를 바꾸면 다음 실행부터 먹는다). 메모리에만 쥔다."""

    def __init__(self):
        self.key, self.run_usd, self.reset_day, self.period = None, 0.0, 1, None
        self.pending = 0.0  # 누계 파일에 쓰지 못한 달러(설계 5.3)
        self.last = 0.0  # 이번 실행 1번의 달러(pending을 섞지 않는다). 사용량 보고(B1)가 읽는다

    def blocked(self):
        """멈출 이유 Stop 또는 None. 식: round(누계 + pending + run_usd, 6) > budget_usd면 멈춘다(같으면 실행)."""
        k = secret_store.get_key()
        if k is None:
            return Stop("key", NO_KEY)
        if k["mode"] != "key":
            return Stop("key", SUB_MODE)
        self.key, self.run_usd, self.reset_day = k["key"], float(k["run_usd"]), k["reset_day"]
        try:
            led = cost_ledger.read(self.reset_day)
        except OSError:  # 0으로 보면 예산을 넘은 실행이 시작된다: 멈춤 쪽
            return Stop("key", LEDGER_FAIL)
        self.period, used = led["period"], led["usd"] + self.pending
        if round(used + self.run_usd, 6) > k["budget_usd"]:
            return Stop("budget", OVER.format(used=used, run=self.run_usd, budget=k["budget_usd"]))
        return None

    def add(self, cost):
        """cost(None이면 run_usd)를 누계에 더한다. 쓰지 못하면 pending에 쌓고 False."""
        usd = self.run_usd if cost is None else cost
        self.last = usd
        try:
            cost_ledger.add(self.reset_day, usd + self.pending)
        except OSError:
            self.pending = round(self.pending + usd, 6)
            return False
        self.pending = 0.0
        return True


def _env(env, key):
    """실행 1번의 환경. 키는 여기에만 넣는다(도우미의 os.environ에는 넣지 않는다, 설계 R1 · 4.4)."""
    base = os.environ if env is None else env
    drop = {*KEY_MODE_DROP, KEY_VAR}
    return {**{k: v for k, v in base.items() if not k.upper().startswith("BEOT_") and k.upper() not in drop}, KEY_VAR: key}


def metered(run, meter, classify):
    """run과 같은 서명의 함수를 돌려준다: 실행 전 판정 → 상한 · json 옵션 → 키 환경 → 비용 누계 → 종료 코드 고침(cap · credit).
    약속: claude 실행은 모두 loop의 run을 지난다. run을 거치지 않는 claude 호출이 새로 생기면 누계가 조용히 빠진다(T-G8 · T-G10이 지킨다)."""
    def go(cwd, cmd, env=None, stdout_file=None, **kw):
        if stop := meter.blocked():
            raise KeyStop(stop)
        meter.last = 0.0  # 비용을 세지 않는 실행(못 켬 · 인증 실패)이 앞 실행의 값을 물려받지 않게 한다
        cmd2, own = claude_cli.with_budget(cmd, meter.run_usd)
        tmp = None
        if stdout_file is None:  # 질문 실행. shortcut: 정전으로 남은 임시 파일은 지우지 않는다(키는 출력에 없다), 시스템 임시 폴더 정리에 맡긴다
            fd, tmp = tempfile.mkstemp(prefix="beot-cost-", suffix=".json")
            os.close(fd)
        f = stdout_file or tmp
        try:
            code, tail = run(cwd, cmd2, env=_env(env, meter.key), stdout_file=f, **kw)
            try:
                raw = Path(f).read_text(encoding="utf-8", errors="replace").strip().splitlines()
            except OSError:
                raw = []
            r = claude_cli.parse(f)
            notes = []
            if r.cost is not None:
                ok = meter.add(r.cost)
            elif code == "error" or classify(code, tail) == "login":  # 못 켬 · 인증 실패: API를 부르지 않았다(결정 Q2의 좁힌 뜻)
                ok = True
            else:  # 시간 초과 · 비정상 종료 · 출력이 깨짐: API를 불렀을 수 있다
                ok = meter.add(None)
                notes.append(GUESS_LINE)
            if not ok:
                notes.append(PENDING_LINE)
            tail = list(tail)
            if r.subtype.startswith(CAP_PREFIX):
                code = "cap"
                tail.append(CAP_LINE)
            elif r.is_error and "credit balance" in r.text.lower():
                code = "credit"
            elif r.is_error and code == 0:  # 한도 오류가 종료 0으로 끝나는 사례(agent._is_error와 같다). classify가 quota 낱말을 읽게 글을 붙인다
                code = 1
                tail += [] if own else r.text.splitlines()  # own이면 아래에서 붙인다
            if own:  # 사람이 읽는 꼴로 되돌린다: summary_of가 지금처럼 마지막 줄을 요약으로 읽는다
                # 읽지 못한 출력(종료 0 + JSON 깨짐 등)은 사람이 보게 그대로 둔다. r.text로 가르면 result가 빈 JSON 원문(금액 포함)이 요약이 된다
                if stdout_file and r != UNREAD:
                    Path(stdout_file).write_text(r.text, encoding="utf-8")
                tail = ([ln for ln in tail if not raw or ln.strip() != raw[-1].strip()] + r.text.splitlines())[-20:]
            return code, tail + notes
        finally:
            if tmp:
                Path(tmp).unlink(missing_ok=True)
    return go
