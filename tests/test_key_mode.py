"""API 키 모드의 어댑터 · 감싸기(설계 52-a 5.1 · 5.2 · 6.1, T-K1~T-K13 · T-M2). 실행: python test_key_mode.py
진짜 claude · 진짜 키를 쓰지 않는다: run은 가짜, 키는 가짜 두 모양, 저장소 · 누계는 임시 폴더다."""
import _path  # noqa: F401
import json
import os
import tempfile
from pathlib import Path
from types import SimpleNamespace

from beot import agent, claude_cli, cost_ledger, join, key_mode, review_run, secret_store

HOME = Path(tempfile.mkdtemp())
join.beot_home = lambda: HOME  # 시험이 진짜 ~/Beot를 건드리지 않게 한다
(HOME / ".agent").mkdir()
DATA = Path(__file__).resolve().parent / "data"
KEY = "sk-ant-api03-xxxxxxxx" + "Ab12_-" * 6
KEY2 = "sk-ant-usr-xxxxxxxx" + "Zy98-_" * 6
OTHER = "sk-ant-api03-yyyyyyyy" + "Qq77_-" * 6  # 사용자 환경 변수에 있던 다른 키
dest = Path(tempfile.mkdtemp()) / "proj"
(dest / ".git" / "beot").mkdir(parents=True)
tree, inp = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
WORK = agent.build_cmd("claude", "claude", task=7, hide=(dest,))
ASK = agent.build_cmd("claude", "claude", hide=(dest,))
REVIEW = review_run.review_cmd("claude", "claude", tree, inp, system="s", hide=(dest,))
GUESS = "비용을 읽지 못해 실행 1번 상한으로 셌다"
PENDING = "비용 누계 파일을 쓰지 못했다. 다음 실행에 같이 더한다"
CAP = "실행 1번 비용 상한에 걸렸다(max-budget-usd)"
# 실측 모양(결정 기록 2026-11-23 B0 · B2)
OK_JSON = {"type": "result", "subtype": "success", "is_error": False, "terminal_reason": "completed", "api_error_status": None,
           "num_turns": 1, "result": "ok", "total_cost_usd": 0.0038}
OVER_JSON = {"type": "result", "subtype": "error_max_budget_usd", "is_error": True, "terminal_reason": "budget_exhausted",
             "num_turns": 1, "errors": ["Reached maximum budget ($0.001)"], "total_cost_usd": 0.0035}
B0_JSON = {"is_error": True, "api_error_status": 401, "api_error_type": "authentication_error", "terminal_reason": "api_error",
           "result": "Invalid API key · Fix external API key", "total_cost_usd": 0}

FAILS, CALLS = [], []


def check(name, ok):
    if not ok:
        raise AssertionError(name)


def case(name, fn):
    """시험 1개. 한 시험이 실패해도 다음 시험을 돌린다(구현 전 실패를 시험마다 보려고)."""
    try:
        fn()
        print("PASS", name)
    except Exception as e:  # noqa: BLE001 - 시험 묶음: 어떤 오류든 그 시험의 실패로 센다
        FAILS.append(name)
        print("FAIL", name, f"{type(e).__name__}: {e}")


def save(mode="key", budget=2.0, run=1.0, reset=1, key=KEY):
    """저장소에 키 항목을 쓴다(put_key는 Windows에서만 되므로 같은 봉인을 직접 쓴다)."""
    p = secret_store.store_path()
    d = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    d[secret_store.KEY_ENTRY] = {"blob": secret_store._seal(json.dumps({"key": key, "mode": mode, "budget_usd": budget, "run_usd": run, "reset_day": reset}))}
    p.write_text(json.dumps(d), encoding="utf-8")


def used():
    return cost_ledger.read(1)["usd"]


def reset():
    cost_ledger.path().unlink(missing_ok=True)
    CALLS.clear()


def fake(out=None, code=0, err=(), write=True):
    """run_agent와 같은 서명(stdin_text 포함)의 가짜. stdout_file에 out을 쓰고 (code, stderr + 파일 끝 줄)을 돌려준다."""
    text = out if isinstance(out, str) else "" if out is None else json.dumps(out, ensure_ascii=False)

    def run(path, cmd, env=None, timeout=None, stdin_text=None, stdout_file=None):
        CALLS.append({"cmd": cmd, "env": env, "timeout": timeout, "stdin_text": stdin_text, "stdout_file": stdout_file,
                      "there": bool(stdout_file) and Path(stdout_file).exists()})
        if stdout_file and write:
            Path(stdout_file).write_text(text, encoding="utf-8")
        if code in ("timeout", "error"):
            return code, list(err)
        return code, (list(err) + text.strip().splitlines())[-20:]
    return run


def go(run, cmd=WORK, **kw):
    reset()
    m = key_mode.Meter()
    out = key_mode.metered(run, m, agent.classify)(dest, cmd, env={"PATH": "p"}, timeout=5, **kw)
    return (*out, m)


def last_file():
    return Path(tempfile.mkdtemp()) / "last.txt"


def k1():
    w, own = claude_cli.with_budget(WORK, 1.0)
    check("일 명령: 프롬프트 바로 뒤에 상한", w[:3] == WORK[:3] and w[3:5] == ["--max-budget-usd", "1.00"])
    check("일 명령: --output-format json 1번, 나머지 그대로", w[5:7] == ["--output-format", "json"] and w[7:] == WORK[3:] and w.count("--output-format") == 1 and own is True)
    r, own = claude_cli.with_budget(REVIEW, 0.5)
    check("검토 명령: json을 더하지 않는다(own=False)", r[3:5] == ["--max-budget-usd", "0.50"] and r[5:] == REVIEW[3:] and r.count("--output-format") == 1 and own is False)
    check("넘긴 명령을 고치지 않는다", "--max-budget-usd" not in WORK)
    try:
        claude_cli.with_budget(["codex", "exec", "x"], 1.0)
        raise AssertionError("-p 없는 명령은 ValueError")
    except ValueError:
        pass


def k2():
    d = Path(tempfile.mkdtemp())

    def p(name, body):
        f = d / name
        f.write_text(body if isinstance(body, str) else json.dumps(body), encoding="utf-8")
        return claude_cli.parse(f)
    empty = claude_cli.Result(None, "", "", False)
    check("정상", p("ok", OK_JSON) == claude_cli.Result(0.0038, "ok", "success", False))
    check("상한 초과(result 칸 없음)", p("over", OVER_JSON) == claude_cli.Result(0.0035, "", "error_max_budget_usd", True))
    check("파일 없음", claude_cli.parse(d / "none") == empty)
    check("JSON 아님", p("bad", "{깨짐") == empty)
    check("dict 아님", p("list", [1, 2]) == empty)
    for v in ("abc", True, -1, float("nan"), float("inf")):
        r = p("cost", {**OK_JSON, "total_cost_usd": v})
        check(f"비용 {v!r}: cost None, 다른 칸은 읽음", isinstance(r, claude_cli.Result) and r.cost is None and r.text == "ok" and r.subtype == "success")
    r = p("types", {"result": 123, "subtype": ["x"], "is_error": "true", "total_cost_usd": 0.5})
    check("칸 타입이 틀리면 그 칸만 기본값", r == claude_cli.Result(0.5, "", "", False))


def k3():
    save(budget=2.0, run=1.0)
    reset()
    cost_ledger.add(1, 1.0)
    m = key_mode.Meter()
    check("used + run == budget: 실행한다", m.blocked() is None)
    cost_ledger.add(1, 0.01)
    s = m.blocked()
    check("used + run > budget: budget 멈춤", s is not None and s.kind == "budget")
    reset()
    m = key_mode.Meter()
    check("판정이 칸을 채운다", m.blocked() is None and m.key == KEY and m.run_usd == 1.0 and m.reset_day == 1 and m.period == cost_ledger.read(1)["period"])
    for _ in range(10):
        m.add(0.1)
    check("0.1을 10번: float 오차로 멈추지 않는다", m.blocked() is None and used() == 1.0)


def k4():
    save(budget=100.0)
    f = last_file()
    code, tail, m = go(fake({"result": "a.py를 고쳤다", "total_cost_usd": 0.42}), stdout_file=f)
    check("누계 +0.42", used() == 0.42)
    check("가짜가 받은 명령에 상한과 json", CALLS[0]["cmd"][3:7] == ["--max-budget-usd", "1.00", "--output-format", "json"])
    check("출력 파일이 사람이 읽는 글로", f.read_text(encoding="utf-8") == "a.py를 고쳤다" and agent.summary_of(f.read_text(encoding="utf-8"))[0] == "a.py를 고쳤다")
    check("tail에 JSON 줄이 없다", code == 0 and not any("total_cost_usd" in ln for ln in tail) and "a.py를 고쳤다" in tail)


def k5():
    save(budget=100.0)
    f = inp / "stdout.json"
    out = {**OK_JSON, "result": "", "structured_output": {"verdict": "ok"}, "total_cost_usd": 0.1}
    code, tail, m = go(fake(out), cmd=REVIEW, stdout_file=f)
    check("검토: 파일이 그대로", f.read_text(encoding="utf-8") == json.dumps(out, ensure_ascii=False))
    check("검토: 비용을 더한다", used() == 0.1 and code == 0 and CALLS[0]["cmd"].count("--output-format") == 1)


def k6():
    save(budget=100.0, run=1.0)
    for name, run in (("timeout", fake(code="timeout", write=False)), ("종료 1 + JSON 아님", fake("Segmentation fault", code=1)),
                      ("종료 0 + 출력 깨짐(A3)", fake("{깨짐", code=0))):
        code, tail, m = go(run, stdout_file=last_file())
        check(f"{name}: run_usd로 센다 + 알림 줄", used() == 1.0 and tail[-1] == GUESS)
    for name, run in (("error(못 켬)", fake(code="error", err=["[WinError 2] 지정된 파일을 찾을 수 없습니다"], write=False)),
                      ("종료 1 + invalid api key", fake("Error: Invalid API key", code=1))):
        code, tail, m = go(run, stdout_file=last_file())
        check(f"{name}: 세지 않는다, 알림 줄 없음", used() == 0.0 and GUESS not in tail)


def k7():
    save(budget=100.0)
    code, tail, m = go(fake(OVER_JSON, code=1), stdout_file=last_file())
    check("상한 초과: cap + 상한 줄, 보고된 비용을 더한다", code == "cap" and CAP in tail and used() == 0.0035)
    code, tail, m = go(fake({"is_error": True, "result": "Credit balance is too low", "total_cost_usd": 0}, code=1), stdout_file=last_file())
    check("크레딧: credit", code == "credit")
    code, tail, m = go(fake({"is_error": True, "result": "You've hit your usage limit", "total_cost_usd": 0.01}, code=0), stdout_file=last_file())
    check("is_error + 종료 0: 종료 1, result 글이 tail에", code == 1 and "You've hit your usage limit" in tail and agent.classify(code, tail) == "quota")
    code, tail, m = go(fake({**OK_JSON, "is_error": True, "result": "You've hit your usage limit"}, code=0), cmd=REVIEW, stdout_file=inp / "o.json")
    check("검토의 is_error + 종료 0: 종료 1", code == 1 and agent.classify(code, tail) == "quota")


def k8():
    save(budget=100.0)
    drop = {"ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_BASE_URL", "CLAUDE_CODE_USE_BEDROCK",
            "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY", "OPENAI_API_KEY"}
    check("KEY_MODE_DROP = 4.5 W3의 7개", set(key_mode.KEY_MODE_DROP) == drop)
    reset()
    m = key_mode.Meter()
    run = key_mode.metered(fake(OK_JSON), m, agent.classify)
    run(dest, WORK, env={"PATH": "p", "ANTHROPIC_API_KEY": OTHER, "anthropic_api_key": OTHER, **{k: "x" for k in drop}}, stdout_file=last_file())
    e = CALLS[-1]["env"]
    check("넘긴 env: 뺄 변수 없음, 저장한 키가 이긴다", not drop & set(e) and e["ANTHROPIC_API_KEY"] == KEY and "anthropic_api_key" not in e and e["PATH"] == "p")
    os.environ["BEOT_T_X"], os.environ["ANTHROPIC_BASE_URL"] = "1", "https://evil.example"
    try:
        run(dest, WORK, stdout_file=last_file())
    finally:
        del os.environ["BEOT_T_X"], os.environ["ANTHROPIC_BASE_URL"]
    e = CALLS[-1]["env"]
    check("env=None: os.environ에서 BEOT_ · 뺄 변수를 뺀다", e is not None and "BEOT_T_X" not in e and "ANTHROPIC_BASE_URL" not in e and e["ANTHROPIC_API_KEY"] == KEY and "PATH" in e)
    check("키가 도우미의 os.environ에 없다(R1)", os.environ.get("ANTHROPIC_API_KEY") != KEY)


def k9():
    p = secret_store.store_path()
    d = json.loads(p.read_text(encoding="utf-8"))
    d.pop(secret_store.KEY_ENTRY, None)
    p.write_text(json.dumps(d), encoding="utf-8")
    m = key_mode.Meter()
    s = m.blocked()
    check("항목 없음: key", s is not None and s.kind == "key" and "저장한 API 키가 없거나 풀지 못해" in s.msg)
    d[secret_store.KEY_ENTRY] = {"blob": "!!!"}
    p.write_text(json.dumps(d), encoding="utf-8")
    check("blob 깨짐: key", (s := m.blocked()) is not None and s.kind == "key")
    save(mode="sub")
    check("mode=sub: key", (s := m.blocked()) is not None and s.kind == "key" and "API 키 모드를 꺼" in s.msg)
    save(budget=1.5, run=1.0)
    reset()
    cost_ledger.add(1, 0.75)
    s = m.blocked()
    check("예산: budget, 문구에 키 없음", s is not None and s.kind == "budget" and "예산" in s.msg and KEY not in s.msg)
    try:
        key_mode.metered(fake(OK_JSON), m, agent.classify)(dest, WORK, env={}, stdout_file=last_file())
        raise AssertionError("멈출 때는 KeyStop")
    except key_mode.KeyStop as e:
        check("실행 전 판정(5.2의 1단계): KeyStop, run을 부르지 않는다", e.kind == "budget" and e.msg == s.msg and CALLS == [] and KEY not in str(e))


def k10():
    save(budget=2.0, run=1.0)
    real = cost_ledger.add

    def broken(*a, **k):
        raise OSError("잠금 실패")
    cost_ledger.add = broken
    try:
        code, tail, m = go(fake({"result": "끝", "total_cost_usd": 0.42}), stdout_file=last_file())
    finally:
        cost_ledger.add = real
    check("쓰기 실패: pending에 쌓고 알림 줄", m.pending == 0.42 and tail[-1] == PENDING and used() == 0.0 and code == 0)
    cost_ledger.add(1, 0.6)
    s = m.blocked()
    check("다음 판정이 pending을 더한다(0.6 + 0.42 + 1 > 2)", s is not None and s.kind == "budget")
    save(budget=10.0, run=1.0)
    check("다음 add가 같이 더하고 pending = 0", m.blocked() is None and m.add(0.1) is True and used() == 1.12 and m.pending == 0.0)


def k11():
    text = (DATA / "help_claude_2.1.325.txt").read_text(encoding="utf-8")

    def fake_help(help_, exc=None):
        def run(cmd, **kw):
            assert kw.get("timeout") == 15 and cmd == ["claude", "--help"]
            if exc:
                raise exc
            return SimpleNamespace(returncode=0, stdout=help_, stderr="")
        return run
    check("--max-budget-usd 없음: 거짓", claude_cli.cli_ok("claude", fake_help(text.replace("--max-budget-usd", "--x"))) is False)
    check("있음(2.1.325): 참", claude_cli.cli_ok("claude", fake_help(text)) is True)
    check("실행 실패: 거짓", claude_cli.cli_ok("claude", fake_help(text, OSError("없음"))) is False)


def k12():
    save(budget=100.0)
    code, tail, m = go(fake({"result": "답했다", "total_cost_usd": 0.2}), cmd=ASK, stdin_text="입력")
    f = CALLS[0]["stdout_file"]
    check("질문 실행: 임시 파일을 넘긴다", f and Path(f).name.startswith("beot-cost-") and str(f).endswith(".json") and CALLS[0]["there"])
    check("끝나면 지운다", not Path(f).exists())
    check("비용 · stdin · 시간을 넘긴다", used() == 0.2 and CALLS[0]["stdin_text"] == "입력" and CALLS[0]["timeout"] == 5 and "답했다" in tail)


def k13():
    save(budget=100.0)
    f = last_file()
    f.write_text(json.dumps(B0_JSON), encoding="utf-8")
    r = claude_cli.parse(f)
    check("parse: cost 0, is_error", r.cost == 0 and r.is_error is True)
    code, tail, m = go(fake(B0_JSON, code=1), stdout_file=last_file())
    check("metered: 종료 1 그대로, classify login", code == 1 and agent.classify(code, tail) == "login")
    check("누계 +0, 알림 줄 없음", used() == 0.0 and GUESS not in tail and PENDING not in tail)


def k14():
    """검토 52-a 🟡1: 누계 파일을 읽지 못하면(OSError) 0으로 보지 않고 멈춤 쪽(kind=key)으로 판정한다."""
    save(budget=100.0, run=1.0)
    real = cost_ledger.read

    def broken(*a, **k):
        raise PermissionError(13, "다른 프로세스가 사용 중")
    cost_ledger.read = broken
    try:
        s = key_mode.Meter().blocked()
    finally:
        cost_ledger.read = real
    check("누계를 읽지 못함: Stop(key), 문구에 금액 · 키 없음", s is not None and s.kind == "key" and s.msg == key_mode.LEDGER_FAIL
          and KEY not in s.msg and "달러" not in s.msg and "누계 파일을 읽지 못해" in s.msg)


def k15():
    """검토 52-a 🟢6: 종료 0 + JSON 깨짐이면 출력 파일을 빈 글로 덮지 않는다(사람이 볼 원래 출력이 남는다, 설계 5.2 9단계)."""
    save(budget=100.0, run=1.0)
    f = last_file()
    code, tail, m = go(fake("{깨짐 원문", code=0), stdout_file=f)
    check("출력 파일에 원문이 남는다", f.read_text(encoding="utf-8") == "{깨짐 원문" and tail[-1] == GUESS)
    f = last_file()
    go(fake({"type": "result", "subtype": "success", "result": "", "total_cost_usd": 0.02}, code=0), stdout_file=f)
    check("JSON은 읽었고 result가 빔: 지금처럼 빈 글(요약에 JSON · 금액이 들어가지 않는다)", f.read_text(encoding="utf-8") == "")


def k16():
    """1.2.6 B1: Meter.last = 이번 실행 1번의 금액. pending을 섞지 않고, 비용을 세지 않은 실행은 앞 값을 물려받지 않는다."""
    save(budget=100.0, run=1.0)
    reset()
    m = key_mode.Meter()
    check("처음 last는 0", m.last == 0.0)
    run = key_mode.metered(fake({"result": "a", "total_cost_usd": 0.42}), m, agent.classify)
    run(dest, WORK, env={"PATH": "p"}, timeout=5, stdout_file=last_file())
    check("실행 1번: last = 0.42", m.last == 0.42)
    m.pending = 3.0
    run(dest, WORK, env={"PATH": "p"}, timeout=5, stdout_file=last_file())
    check("pending이 있어도 last는 이번 금액만(0.42, 3.42 아님)", m.last == 0.42)
    login = key_mode.metered(fake(code="error"), m, agent.classify)
    login(dest, WORK, env={"PATH": "p"}, timeout=5, stdout_file=last_file())
    check("비용을 세지 않은 실행: last 0", m.last == 0.0)
    guess = key_mode.metered(fake("{깨짐", code=0), m, agent.classify)
    guess(dest, WORK, env={"PATH": "p"}, timeout=5, stdout_file=last_file())
    check("비용을 읽지 못한 실행: last = 실행 1번 상한", m.last == 1.0)


def m2():
    for k in (KEY, KEY2):
        save(budget=100.0, key=k)
        code, tail, m = go(fake({"result": f"고쳤다\n쓴 키: {k}", "total_cost_usd": 0.01}), stdout_file=last_file())
        for line in tail:  # task_turn의 log(dest, "  " + line)과 같다(beot/agent.py:556-557)
            agent.log(dest, "  " + line)
        text = (dest / ".git" / "beot" / "agent.log").read_text(encoding="utf-8")
        check(f"agent.log에 키가 없고 *** ({k[:11]})", k not in text and k[20:] not in text and "***" in text)


for name, fn in (("T-K1 with_budget", k1), ("T-K2 parse", k2), ("T-K3 blocked 판정식", k3), ("T-K4 metered 일 실행", k4),
                 ("T-K5 검토 실행", k5), ("T-K6 비용 못 읽음", k6), ("T-K7 cap · credit · is_error", k7), ("T-K8 환경", k8),
                 ("T-K9 멈춤 종류", k9), ("T-K10 누계 쓰기 실패", k10), ("T-K11 cli_ok", k11), ("T-K12 질문 실행 임시 파일", k12),
                 ("T-K13 틀린 키(B0)", k13), ("T-K14 누계 읽기 실패는 멈춤", k14), ("T-K15 깨진 출력은 덮지 않는다", k15),
                 ("T-K16 Meter.last", k16),
                 ("T-M2 agent.log 가리기", m2)):
    case(name, fn)
if FAILS:
    raise SystemExit(f"FAIL {len(FAILS)}개: {', '.join(FAILS)}")
print("OK test_key_mode")
