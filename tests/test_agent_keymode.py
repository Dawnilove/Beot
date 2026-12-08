"""52-a C4: 무인 도우미(agent)의 API 키 모드 연결 — main · loop · task_turn · review_turn · classify · 서킷 · 예산 멈춤 알림(설계 4.4 · 5.5 · 5.7 · 6절).
T-G1~T-G14 · T-C2. 가짜 프로젝트 서버(HTTP) · 가짜 run · 가짜 저장소(get_key)만 쓴다. 실제 claude와 실제 키는 쓰지 않는다. 실행: python test_agent_keymode.py"""
import _path  # noqa: F401
import ast
import contextlib
import io
import json
import os
import re
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from beot import agent, claude_cli, cost_ledger, key_mode, review_run, secret_store, start, watch
from beot import join as _join

agent.RETRY_WAIT = (0, 0, 0)
_HOME = Path(tempfile.mkdtemp())
os.environ["CLAUDE_CONFIG_DIR"] = tempfile.mkdtemp()  # 이 PC의 실제 전역 CLAUDE.md를 읽지 않는다
os.environ.pop("ANTHROPIC_API_KEY", None)
os.environ.pop(key_mode.MARK, None)
_join.beot_home = lambda: _HOME / "Beot"
_join.ensure_link = lambda d: None
STARTS = []
_join.start_task = lambda d, i: STARTS.append(i) or {"path": str(d)}
_join.finish_task = lambda d, i, summ, **k: None
_join.save_task = lambda d, i: None
start.lid_sleeps = lambda: False
review_run.sweep_copies = lambda d, env=None: None
REAL_LOOP = agent.loop
TOKEN = "tok_" + "k" * 20
KEY = "sk-ant-api03-" + "x" * 40  # 가짜 키
SET = {"v": None}
secret_store.get_key = lambda: dict(SET["v"]) if SET["v"] else None
S = {"tasks": [], "posts": [], "notes": [], "rows": [], "finals": [], "firsts": []}
NAMES = ("tasks", "posts", "notes", "rows", "finals", "firsts")


class H(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        name = urlparse(self.path).path.rsplit("/", 1)[-1]
        out = {"ok": True}
        if name == "my_tasks":
            out = S["tasks"]
        elif name == "chat_post":
            S["posts"].append(body)
        elif name == "task_note":
            S["notes"].append(body)
        elif name == "review_list":
            out = S["rows"]
        elif name == "review_diff":
            out = {"task": body["task_id"], "sha": "abc", "branch": "b", "stats": {}, "files": [], "cut_any": False}
        elif name == "review_final":
            S["finals"].append(body)
        elif name == "review_first":
            S["firsts"].append(body)
        data = json.dumps(out, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
URL = f"http://127.0.0.1:{srv.server_port}"
INFO = {"room_url": URL, "name": "bob"}
TEXTS = []  # 프로젝트로 간 글 전부(T-G14의 금액 검사)
CAP_OUT = {"type": "result", "subtype": "error_max_budget_usd", "is_error": True, "result": "", "total_cost_usd": 0.3}
CREDIT_OUT = {"type": "result", "is_error": True, "result": "Credit balance is too low", "total_cost_usd": 0}


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


def workdir(role=None):
    d = Path(tempfile.mkdtemp())
    (d / ".git" / "beot").mkdir(parents=True)
    (d / ".git" / "beot" / "room.json").write_text(json.dumps({**INFO, **({"role": role} if role else {})}), encoding="utf-8")
    (d / ".git" / "beot" / "env.sh").write_text(f"export ROOM_TOKEN='{TOKEN}'\n", encoding="utf-8")
    return d


def reset(budget=12.34, run=0.56, used=0.0, mode="key", reset_day=1):
    grab()
    for k in NAMES:
        S[k] = []
    STARTS.clear()
    SET["v"] = {"key": KEY, "mode": mode, "budget_usd": budget, "run_usd": run, "reset_day": reset_day}
    cost_ledger.path().unlink(missing_ok=True)
    if used:
        cost_ledger.add(reset_day, used)


def grab():
    TEXTS.extend([p.get("text", "") for p in S["posts"]] + [n.get("note", "") for n in S["notes"]]
                 + [f.get("reason", "") + f.get("conclusion", "") for f in S["finals"]])


def ask(seq):
    return {"seq": seq, "ts": "t", "actor": "alice", "kind": "chat", "data": json.dumps({"channel": "dm:alice:bob", "msg_kind": "ask", "text": "?"})}


def resp(seq, *events):
    return {"events": list(events), "seq": seq, "paused": False}


def fake_run(calls, outs=None, code=0, then=None):
    """가짜 claude: stdout_file에 JSON을 쓴다. outs: 실행마다 dict(떨어지면 비용 0.01). then: 실행 뒤 부를 함수."""
    outs = list(outs or [])

    def run(cwd, cmd, timeout=None, env=None, stdin_text=None, stdout_file=None):
        calls.append({"cmd": list(cmd), "env": env, "file": stdout_file})
        o = outs.pop(0) if outs else {"type": "result", "result": "고쳤다", "total_cost_usd": 0.01}
        if stdout_file:
            Path(stdout_file).write_text(json.dumps(o, ensure_ascii=False), encoding="utf-8")
        if then:
            then()
        return code, ["끝"]
    return run


def script_fetch(script):
    items = list(script)

    def fetch(*a, **k):
        while items and callable(items[0]):
            items.pop(0)()
        if not items:
            raise PermissionError()
        return items.pop(0)
    return fetch


@contextlib.contextmanager
def fetching(script):
    orig, watch.fetch = watch.fetch, script_fetch(script)
    try:
        yield
    finally:
        watch.fetch = orig


def run_loop(d, script, run, meter, agent_name="claude"):
    with fetching(script):
        return REAL_LOOP(d, agent_name, "claude", run=run, sleep=lambda s: None, out=lambda s: None, meter=meter)


def real_loop(run, script):
    """main이 부를 loop: 진짜 loop에 가짜 run · 대기 응답을 넣는다."""
    def go(*a, **k):
        with fetching(script):
            return REAL_LOOP(*a, run=run, sleep=lambda s: None, out=lambda s: None, **k)
    return go


CLI = {"ok": True}


def run_main(d, loop=None, mark=True, argv=()):
    """main을 부른다. loop: 바꿀 loop(없으면 0을 돌려준다). (종료 코드, stderr, loop가 받은 kw + 그때의 환경)."""
    seen = {}
    real = (agent.loop, agent.shutil.which, claude_cli.cli_ok)
    agent.shutil.which = lambda n: "claude"
    claude_cli.cli_ok = lambda exe, run=None: CLI["ok"]

    def fake(*a, **k):
        seen.update(k, env=dict(os.environ))
        return (loop or (lambda *a, **k: 0))(*a, **k)
    agent.loop = fake
    if mark:
        os.environ[key_mode.MARK] = "1"
    err = io.StringIO()
    try:
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            rc = agent.main(["--agent", "claude", "--room", str(d), *argv])
    finally:
        agent.loop, agent.shutil.which, claude_cli.cli_ok = real
        os.environ.pop(key_mode.MARK, None)
    return rc, err.getvalue(), seen


def has_budget(c):
    return "--max-budget-usd" in c["cmd"]


# --- T-G7: classify ---
check("T-G7 classify: cap · credit은 그대로, 종료 1 + credit balance 글은 other(지금과 같다)",
      agent.classify("cap", []) == "cap" and agent.classify("credit", []) == "credit" and agent.classify(1, ["Credit balance is too low"]) == "other"
      and agent.classify(1, ["Invalid API key"]) == "login")
check("T-G7 cap · credit은 첫 실패에 멈추는 종류다", {"cap", "credit", "login", "start"} <= set(agent.STOP_KINDS))
check("BUDGET = 6, 다른 종료 코드와 겹치지 않는다", agent.BUDGET == 6 and agent.BUDGET not in (0, 1, 2, agent.ALREADY, agent.TAMPERED, agent.CIRCUIT))

# --- T-G1: main + MARK + 예산 도달(시작 경로) ---
d = workdir()
reset(used=11.89)
rc, err, seen = run_main(d)
st = agent._read(agent.run_file(d))
check("T-G1 종료 6, run.json error · fail=budget · 예산 문구 · key_mode", rc == 6 and st.get("state") == "error" and st.get("fail") == "budget" and "예산" in st.get("msg", "")
      and st.get("key_mode") is True)
check("T-G1 loop를 부르지 않고 구독 주의를 내지 않고 프로젝트에 글이 없다", not seen and "[주의]" not in err and not S["posts"] and not S["notes"])
check("T-G1 run.json에 키가 없다", KEY not in agent.run_file(d).read_text(encoding="utf-8"))

# --- T-G2: 항목 없음 ---
d = workdir()
reset()
SET["v"] = None
rc, err, seen = run_main(d)
st = agent._read(agent.run_file(d))
check("T-G2 저장한 키 없음: 종료 6, fail=key, key_mode", rc == 6 and st.get("fail") == "key" and st.get("key_mode") is True and not seen and not S["posts"])

# --- T-G3: cli_ok 거짓 ---
d = workdir()
reset()
CLI["ok"] = False
rc, err, seen = run_main(d)
CLI["ok"] = True
st = agent._read(agent.run_file(d))
check("T-G3 --max-budget-usd 없는 claude: 종료 6, fail=key, key_mode", rc == 6 and st.get("fail") == "key" and st.get("key_mode") is True
      and "max-budget-usd" in st.get("msg", "") and not seen)

# --- T-G4: 정상 시작 ---
d = workdir()
reset()
rc, err, seen = run_main(d)
check("T-G4 --accept-terms 없이 loop까지 간다(meter를 넘긴다)", rc == 0 and isinstance(seen.get("meter"), key_mode.Meter) and "[주의]" not in err)
check("T-G4 loop 시점의 os.environ에 키가 없다", "ANTHROPIC_API_KEY" not in seen["env"] and KEY not in json.dumps(seen["env"]))
check("T-G4 약관 동의 횟수를 남기지 않는다", "terms" not in agent._read(agent.state_file(d)))

# --- T-C2: MARK 없이 사용자 환경 변수 키만 → metered 없음, 명령이 지금과 같다 ---
d = workdir()
reset()
S["tasks"] = [{"id": 1, "state": "assigned"}]
calls, built = [], []
_bc = agent.build_cmd
agent.build_cmd = lambda *a, **k: built.append(_bc(*a, **k)) or built[-1]
os.environ["ANTHROPIC_API_KEY"] = "sk-ant-api03-" + "u" * 40
try:
    rc, err, seen = run_main(d, mark=False, loop=real_loop(fake_run(calls), [resp(1)]))
finally:
    os.environ.pop("ANTHROPIC_API_KEY", None)
    agent.build_cmd = _bc
check("T-C2 표지가 없으면 meter가 없고 명령이 build_cmd 그대로다(--max-budget-usd 없음)", seen.get("meter") is None and len(calls) == 1
      and calls[0]["cmd"] == built[0] and not has_budget(calls[0]) and "--output-format" not in calls[0]["cmd"])
check("T-C2 run.json에 key_mode가 없다", "key_mode" not in agent._read(agent.run_file(d)))

# --- T-G8: 감싸기 1곳 — 일 · 질문 실행 모두 상한이 붙고 키는 실행 환경에만 ---
d = workdir()
reset()
S["tasks"] = [{"id": 1, "state": "assigned"}]
calls = []
m = key_mode.Meter()
rc = run_loop(d, [resp(1, ask(1))], fake_run(calls), m)
check("T-G8 일 · 질문 실행 2번 모두 --max-budget-usd가 있다", len(calls) == 2 and all(has_budget(c) for c in calls))
check("T-G8 키는 실행 env에만 있고 도우미 환경에는 없다", all(c["env"].get("ANTHROPIC_API_KEY") == KEY for c in calls) and "ANTHROPIC_API_KEY" not in os.environ)
check("T-G8 누계에 2번의 비용이 들어간다", abs(cost_ledger.read(1)["usd"] - 0.02) < 1e-9)
check("T-G8 agent.log에 키가 없다", KEY not in (d / ".git" / "beot" / "agent.log").read_text(encoding="utf-8"))

# --- T-G5: 바퀴 맨 앞에서 예산 도달 ---
d = workdir()
reset(used=11.89)
S["tasks"] = [{"id": 1, "state": "assigned"}]
calls = []
try:
    run_loop(d, [resp(3, ask(3))], fake_run(calls), key_mode.Meter())
    got = None
except key_mode.KeyStop as e:
    got = e
cur = agent._read(agent.cursor_file(d))
check("T-G5 (가) KeyStop(budget), run을 부르지 않고 그날 횟수가 그대로다", got is not None and got.kind == "budget" and not calls
      and agent._read(agent.state_file(d)).get("runs", 0) == 0 and not STARTS)
check("T-G5 (가) 커서에 그 바퀴의 사건 번호와 미룬 질문이 있다", cur.get("seq") == 3 and cur.get("ask") is True and "answered" in cur)
d = workdir(role="owner")
reset(used=11.89)
put = {"seq": 4, "ts": "t", "actor": "bob", "kind": "file_put", "via": "session", "data": json.dumps({"path": agent.PLAN_SOURCE})}
review_run.review_support, _sup = (lambda a, e: (False, "x")), review_run.review_support
try:
    run_loop(d, [resp(4, put)], fake_run(calls), key_mode.Meter())
    got = None
except key_mode.KeyStop as e:
    got = e
finally:
    review_run.review_support = _sup
cur = agent._read(agent.cursor_file(d))
check("T-G5 (나) 리더 폴더의 초안 차례도 KeyStop, 실행 없음, 커서에 draft가 없다(지금의 shortcut)", got is not None and not calls and cur.get("seq") == 4 and "draft" not in cur)
# (다) 검토 52-a 🟡2: 바퀴 맨 앞 KeyStop도 리더가 명령한 최종 검토를 사람에게 돌린다(허가가 소리 없이 만료되지 않게)
d = workdir(role="owner")
reset(used=11.89)
S["rows"] = [{"id": 4, "title": "일 4", "assignee": "carol", "branch": "b", "summary": "다 했다", "pr": 4, "sha": "abc", "submitted_at": "t4",
              "first": {"verdict": "pass"}, "kind": "task", "final_grant": {"seq": 7, "left": 3600}, "final_want": {"model": "claude-opus-5-5", "effort": "xhigh"}}]
sub = {"seq": 5, "ts": "t", "actor": "carol", "kind": "task_submit", "data": json.dumps({"task": 4})}
try:
    run_loop(d, [resp(5, sub)], fake_run(calls), key_mode.Meter())
    got = None
except key_mode.KeyStop as e:
    got = e
fin = S["finals"]
check("T-G5 (다) 최종 검토 명령: KeyStop 전에 final_back(verdict=human) 1번, 실행 없음", got is not None and got.kind == "budget" and not calls
      and [(f["task_id"], f["verdict"]) for f in fin] == [(4, "human")] and agent.KEY_STOP_WHY["budget"] in fin[0]["reason"])
words = "".join(f["reason"] + f["conclusion"] for f in fin) + "".join(n.get("note", "") + n.get("text", "") for n in S["notes"] + S["posts"])
check("T-G5 (다) 그 글에 금액 · 키가 없다", KEY not in words and not re.search(r"\d+\.\d+|달러|\$", words))

# --- T-G6: 일 실행이 cap → 서킷(다시 하지 않는다), 글에 한국어 이름 ---
d = workdir()
reset()
S["tasks"] = [{"id": 1, "state": "assigned"}]
calls = []
rc = run_loop(d, [resp(1), resp(2, ask(2)), resp(3)], fake_run(calls, [CAP_OUT], code=1), key_mode.Meter())
st = agent._read(agent.run_file(d))
check("T-G6 서킷(종료 CIRCUIT), run.json msg = STOP_TEXT[cap], 실행 1번", rc == agent.CIRCUIT and st.get("msg") == agent.STOP_TEXT["cap"] and st.get("fail") == "cap" and len(calls) == 1)
check("T-G6 서킷 글 · 막힘 보고에 'cap = 실행 1번 비용 상한'", any("cap = 실행 1번 비용 상한" in p["text"] for p in S["posts"])
      and S["notes"] and all("cap = 실행 1번 비용 상한" in n["note"] and n.get("stuck") for n in S["notes"]))
check("T-G6 상한 누계: cap 실행의 비용을 더한다", abs(cost_ledger.read(1)["usd"] - 0.3) < 1e-9)

# --- T-G9 · T-G14 (라): 도는 중에 키를 지우면 다음 바퀴 전에 fail=key, 글 없음 ---
d = workdir()
reset()
S["tasks"] = [{"id": 1, "state": "assigned"}]
calls = []
rc, err, seen = run_main(d, loop=real_loop(fake_run(calls, then=lambda: SET.__setitem__("v", None)), [resp(1), resp(2, ask(2))]))
st = agent._read(agent.run_file(d))
check("T-G9 키를 지우면 다음 바퀴 전에 멈춘다: 종료 6, fail=key, 실행 1번", rc == 6 and st.get("fail") == "key" and st.get("state") == "error" and len(calls) == 1
      and st.get("key_mode") is True)
check("T-G9 · T-G14 (라) kind=key 멈춤은 프로젝트에 글을 쓰지 않는다", not S["posts"] and not S["notes"])

# --- T-G14: 예산 멈춤 알림(바퀴 경로) — 프로젝트 · 청구 주기마다 1번, 일 메모는 멈출 때마다 ---


def stop_loop(rd):
    """loop 대신: 누계를 11.89로 올리고 meter 판정으로 KeyStop을 낸다(바퀴 경로와 같은 예외)."""
    def go(*a, **k):
        cost_ledger.add(rd, round(11.89 - cost_ledger.read(rd)["usd"], 6))
        raise key_mode.KeyStop(k["meter"].blocked())
    return go


d = workdir()
reset(used=11.0)
agent.save_cursor(d, URL, 0, set(), doing={5: "2999-01-01"})
rc, err, seen = run_main(d, loop=stop_loop(1))
st = agent._read(agent.run_file(d))
noted = agent._read(agent.state_file(d)).get("budget_noted")
check("T-G14 (가) 종료 6, fail=budget, chat_post 1번(BUDGET_NOTE), task_note 1번(stuck)", rc == 6 and st.get("fail") == "budget"
      and [p["text"] for p in S["posts"]] == [agent.BUDGET_NOTE] and S["posts"][0].get("kind") == "note"
      and [(n["task_id"], n["note"], n.get("stuck")) for n in S["notes"]] == [(5, agent.BUDGET_TASK_NOTE, True)])
check("T-G14 (가) 횟수 파일에 budget_noted = 이번 주기", noted == cost_ledger.read(1)["period"])
reset(used=11.0)
rc, err, seen = run_main(d, loop=stop_loop(1))
check("T-G14 (나) 같은 주기에 다시 멈추면 chat_post 0번, task_note 1번", rc == 6 and not S["posts"] and len(S["notes"]) == 1)
reset(used=0.0, reset_day=15)
rc, err, seen = run_main(d, loop=stop_loop(15))
check("T-G14 (다) 주기가 바뀌면 다시 1번 쓴다", rc == 6 and len(S["posts"]) == 1 and agent._read(agent.state_file(d)).get("budget_noted") == cost_ledger.read(15)["period"]
      and cost_ledger.read(15)["period"] != noted)

# --- T-G11: task_turn 일마다 판정 · 병합 일의 merge --abort ---
d = workdir()
reset(used=11.0)
calls, doing, saves = [], {}, []
m = key_mode.Meter()
m.blocked()
run = key_mode.metered(fake_run(calls, [{"type": "result", "result": "끝", "total_cost_usd": 0.89}]), m, agent.classify)
try:
    agent.task_turn(d, INFO, TOKEN, {(1, "assigned", ""), (2, "assigned", "")}, False, "claude", run, agent="claude", doing=doing, meter=m,
                    save=lambda: saves.append(sorted(doing)))
    got = None
except key_mode.KeyStop as e:
    got = e
check("T-G11 둘째 일: doing에 들어가지 않고 start_task를 부르지 않은 채 KeyStop", got is not None and got.kind == "budget" and STARTS == [1] and saves == [[1]]
      and 2 not in doing and len(calls) == 1)
reset(used=11.0)
gits, _git, _mm, _cf = [], _join._git, agent.merge_main, agent.conflicted
_join._git = lambda path, *a, **k: gits.append(a) or _git(path, *a, **k)
agent.merge_main = lambda dest, tid, path: (cost_ledger.add(1, 0.89), "conflict")[1]  # 판정 뒤 다른 도우미가 누계를 더한다
agent.conflicted = lambda path: ["a.txt"]
calls = []
m = key_mode.Meter()
try:
    agent.task_turn(d, INFO, TOKEN, {(3, "rejected", "충돌: 기본 가지와 겹친다")}, False, "claude", key_mode.metered(fake_run(calls), m, agent.classify), agent="claude", meter=m)
    got = None
except key_mode.KeyStop as e:
    got = e
finally:
    _join._git, agent.merge_main, agent.conflicted = _git, _mm, _cf
check("T-G11 병합 일: metered의 KeyStop이면 merge --abort를 부른 뒤 KeyStop", got is not None and ("merge", "--abort") in gits and not calls)

# --- T-G12 · T-G13 (나)(다): review_turn · final_turn ---


@contextlib.contextmanager
def fake_copy(*a, **k):
    tree, inp = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
    yield tree, inp


_copy, review_run.review_copy = review_run.review_copy, fake_copy


def row(i, **kw):
    return {"id": i, "title": f"일 {i}", "assignee": "carol", "branch": "b", "summary": "다 했다", "pr": i, "sha": "abc", "submitted_at": f"t{i}", "first": None,
            "kind": "task", **kw}


def review(final, outs=None, used=0.0, code=1):
    d = workdir(role="owner")
    reset(used=used)
    calls = []
    m = key_mode.Meter()
    run = key_mode.metered(fake_run(calls, outs, code=code), m, agent.classify)
    r = row(4, final_grant={"seq": 7, "left": 3600}, final_want={"model": "claude-opus-5-5", "effort": "xhigh"}) if final else row(4)
    try:
        if final:
            res = agent.final_turn(d, {**INFO, "role": "owner"}, TOKEN, r, "claude", "claude", run, (True, ""), [], lambda: True)
        else:
            res = agent.review_turn(d, {**INFO, "role": "owner"}, TOKEN, r, "claude", "claude", run, (True, ""), [], lambda: True)
        return res, None, calls
    except key_mode.KeyStop as e:
        return None, e, calls


res, e, calls = review(False, used=11.89)
check("T-G12 (가) 1차 검토 차례의 KeyStop: FIRST_SKIP_NOTE에 KEY_STOP_WHY[budget] 1번, 그 뒤 KeyStop", e is not None and e.kind == "budget" and not calls
      and [p["text"] for p in S["posts"]] == [agent.FIRST_SKIP_NOTE.format(why=agent.KEY_STOP_WHY["budget"])] and S["posts"][0].get("task") == 4)
res, e, calls = review(True, used=11.89)
check("T-G12 (나) 최종 검토 차례의 KeyStop: review_final verdict=human 1번(final_back), 그 뒤 KeyStop", e is not None and not calls
      and [f["verdict"] for f in S["finals"]] == ["human"] and agent.KEY_STOP_WHY["budget"] in S["finals"][0]["reason"])
res, e, calls = review(False, [CAP_OUT])
check("T-G13 1차 검토 cap: 그 검토만 사람에게(REVIEW_CAP_WHY), 실행 종류 None · done", e is None and res == (None, "done") and len(calls) == 1
      and [p["text"] for p in S["posts"]] == [agent.FIRST_SKIP_NOTE.format(why=agent.REVIEW_CAP_WHY)])
res, e, calls = review(True, [CAP_OUT])
check("T-G13 (나) 최종 검토 cap: final_back에 REVIEW_CAP_WHY, 서킷 없음", e is None and res == "done" and [f["verdict"] for f in S["finals"]] == ["human"]
      and agent.REVIEW_CAP_WHY in S["finals"][0]["reason"] and not any("무인 도우미를 멈췄다" in p["text"] for p in S["posts"]))
res, e, calls = review(True, [CREDIT_OUT])
check("T-G13 (다) 최종 검토 credit: final_back에 credit, 서킷 없음", e is None and res == "done" and [f["verdict"] for f in S["finals"]] == ["human"]
      and "credit" in S["finals"][0]["reason"] and not any("무인 도우미를 멈췄다" in p["text"] for p in S["posts"]))

# --- T-G13 (가) loop: 1차 검토 cap이면 reviewed에 들어가고 서킷 없이 다음 바퀴로 간다 ---
d = workdir(role="owner")
reset()
S["rows"] = [row(4)]
sub = {"seq": 2, "ts": "t", "actor": "carol", "kind": "task_submit", "data": "{}"}
calls = []
review_run.review_support, _sup = (lambda a, e: (True, "")), review_run.review_support
try:
    rc = run_loop(d, [resp(1), resp(2, sub), resp(3, sub), resp(4)], fake_run(calls, [CAP_OUT], code=1), key_mode.Meter())
finally:
    review_run.review_support = _sup
cur = agent._read(agent.cursor_file(d))
st = agent._read(agent.run_file(d))
check("T-G13 (가) loop: cap 검토 1번, 서킷 없음(종료 1 = 대기 끝), reviewed에 들어감, 같은 제출을 다시 돌리지 않는다",
      rc == 1 and len(calls) == 1 and st.get("state") != "error" and ["4", "t4"] in [[str(x) for x in k] for k in cur.get("reviewed", [])]
      and not any("무인 도우미를 멈췄다" in p["text"] for p in S["posts"]) and any(agent.REVIEW_CAP_WHY in p["text"] for p in S["posts"]))
review_run.review_copy = _copy

# --- T-G14: 모든 글에 금액 · 한도 숫자가 없다 ---
grab()
TEXTS.extend([agent.BUDGET_NOTE, agent.BUDGET_TASK_NOTE, agent.REVIEW_CAP_WHY, *agent.KEY_STOP_WHY.values(), *agent.KIND_NAME.values()])
bad = [t for t in TEXTS if re.search(r"\d+\.\d+", t) or any(w in t for w in ("달러", "$", "12.34", "0.56", "11.89", "bob", KEY))]
check(f"T-G14 프로젝트로 간 글 {len(TEXTS)}개에 금액 · 한도 숫자 · 이름 · 키가 없다", TEXTS and not bad)

# --- T-G10: 구조 시험 — run을 거치지 않는 claude 호출이 새로 생기지 않는다 ---
BEOT = Path(agent.__file__).parent
ALLOW_P = {("agent.py", "build_cmd"), ("review_run.py", "review_cmd")}
SUBPROC = ("agent.py", "review_run.py", "key_mode.py", "claude_cli.py")
outside = []


def scan(f, node, name):
    """node 아래를 훑는다. name = 가장 가까운 바깥 최상위 함수 이름(중첩 함수는 바깥 함수로 센다)."""
    for n in ast.iter_child_nodes(node):
        inner = n.name if name == "<모듈>" and isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) else name
        if isinstance(n, ast.List) and len(n.elts) > 1 and isinstance(n.elts[1], ast.Constant) and n.elts[1].value == "-p" and (f.name, inner) not in ALLOW_P:
            outside.append(f"{f.name}:{n.lineno} {inner}: [.., '-p', ..]")
        if isinstance(n, ast.Constant) and n.value == "--print":
            outside.append(f"{f.name}:{n.lineno} '--print'")
        if (f.name in SUBPROC and isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name)
                and n.func.value.id == "subprocess" and n.func.attr in ("Popen", "run", "call", "check_output", "check_call") and (f.name, inner) != ("agent.py", "run_agent")):
            outside.append(f"{f.name}:{n.lineno} {inner}: subprocess.{n.func.attr}")
        scan(f, n, inner)


for f in sorted(BEOT.glob("*.py")):
    scan(f, ast.parse(f.read_text(encoding="utf-8")), "<모듈>")
check("T-G10 claude -p 명령 · subprocess 호출은 허용 목록(build_cmd · review_cmd · run_agent) 안에만 있다" + (f": {sorted(set(outside))}" if outside else ""), not outside)

# --- 문서 글 3곳(설계 12.3) · NOTICE_AGY 파생 ---
check("문서 글: 모듈 설명 · NOTICE · check_auth의 '저장하지 않는다'류를 바꿨다",
      "읽지도 저장하지도" not in agent.__doc__ and "앱이 저장한 Claude API 키는 키 모드에서만" in agent.__doc__
      and "키는 벗이 출력하지 않는다. 앱 설정의 API 키 칸에 저장할 수도 있다" in agent.NOTICE and "저장하거나 출력하지" not in agent.NOTICE
      and "환경 변수의 키 값은 읽지 않는다" in agent.check_auth.__doc__)
check("NOTICE_AGY에 키 문장이 없다(파생이 깨지지 않는다)", "{env}" not in agent.NOTICE_AGY and "API 키" not in agent.NOTICE_AGY and "[주의]" in agent.NOTICE_AGY)
print("모두 통과")
