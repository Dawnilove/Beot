"""52-a C5: 앱의 api_key_*(저장 · 상태 · 지우기) · 키 모드 도우미 켜기 · helper_status의 cost 검사(설계 7.2 · 7.3 · 4.3 · 6.3, T-A1~A9 · T-M3 · T-M4 · T-C1).
실행: python tests\\test_app_key.py   (키는 모두 가짜. 실제 claude · 실제 키를 쓰지 않는다)"""
import _path  # noqa: F401
import http.client
import json
import os
import tempfile
import threading
import time
from datetime import date
from pathlib import Path

from beot import agent, app, cost_ledger, join, key_mode, secret_store


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


if os.name != "nt":
    print("SKIP 키 저장은 Windows에서만 된다(DPAPI)")
    raise SystemExit(0)

K1 = "sk-ant-api03-" + "Ab3dEf9h" * 5  # 가짜. 실제 키 모양 두 가지(접두어 api03 · usr)
K2 = "sk-ant-usr-" + "Zy8xWv7u" * 5
S = {"mode": "key", "budget_usd": 180.0, "run_usd": 1.0, "reset_day": 1}
os.environ.pop("ANTHROPIC_API_KEY", None)  # 사용자 환경 변수가 시험 결과를 흔들지 않게

root = Path(tempfile.mkdtemp()) / "Beot"
(root / "app").mkdir(parents=True)
join.beot_home = lambda: root  # run.json(~/Beot/.agent) · 누계 파일을 임시 폴더에 둔다
HD, HD2 = root / "proj-a", root / "proj-b"
for d in (HD, HD2):
    (d / ".git" / "beot").mkdir(parents=True)
c = app.Controller(root / "app")
c.do_join_list = lambda b: {"projects": [{"dest": str(HD), "name": "proj-a"}, {"dest": str(HD2), "name": "proj-b"}]}
app.start.room_running = lambda d: False
alive, killed = {}, []
app.start._proc_name = lambda pid: alive.get(pid)
app.start._kill_tree = lambda pid: killed.append(pid)
popens = []


class FakeP:
    def __init__(self, cmd, **kw):
        popens.append((cmd, kw))
        alive[4242] = "beot-cli.exe"
        agent._write(agent.run_file(HD), {"pid": 4242, "exe": "beot-cli.exe", "state": "waiting", "beat": time.strftime("%Y-%m-%d %H:%M:%S"), "agent": "claude"})

    def poll(self):
        return None


app.subprocess.Popen = FakeP
c.HELPER_WAIT = (2, 0)
save = lambda **kw: c.call("api_key_save", {**S, **kw})  # noqa: E731
text_of = lambda *paths: "".join(p.read_text(encoding="utf-8", errors="replace") for p in paths if p.is_file())  # noqa: E731
logs = lambda: text_of(root / "app" / "app.log", root / "app" / "helpers.json", secret_store.store_path())  # noqa: E731

# T-C1: 키를 저장하지 않음 → 지금과 같다(동의 필요, Popen의 env는 None)
check("T-A4/T-C1 키 없음: 상태는 저장 안 함", c.call("api_key_status", {}) == {"saved": False})
r = c.call("helper_start", {"dest": str(HD), "agent": "claude", "max_runs": 5})
check("T-C1 키 없음 → need=consent, Popen을 부르지 않는다", r.get("need") == "consent" and not popens)
r = c.call("helper_start", {"dest": str(HD), "agent": "claude", "max_runs": 5, "consent": True})
cmd, kw = popens[-1]
check("T-C1 동의하면 켠다: env=None, --accept-terms, helpers.json은 agent · max_runs만",
      r.get("ok") and kw.get("env", "없음") is None and cmd[-1] == "--accept-terms"
      and json.loads((root / "app" / "helpers.json").read_text(encoding="utf-8")) == {str(HD): {"agent": "claude", "max_runs": 5}})
c.call("helper_stop", {"dest": str(HD)})
popens.clear()

# T-A6 · T-M3: 입력 검사. 문구는 표(7.3) 그대로, 입력 값을 되풀이하지 않는다
BAD_KEYS = [
    (None, "API 키를 넣는다"), ("", "API 키를 넣는다"), ("   ", "API 키를 넣는다"),
    ("sk-ant-api03-" + "x" * 20 + " " + "y" * 20, "API 키에 공백이 있다. Console에서 다시 복사한다"),
    ("sk-ant-api03-" + "x" * 20 + "\n" + "y" * 20, "API 키에 공백이 있다. Console에서 다시 복사한다"),
    ("sk-ant-oat01-" + "z" * 40, "이것은 구독 로그인 토큰이다. Console의 API 키를 넣는다"),
    ("sk-ant-" + "x" * 31, "Claude API 키 모양이 아니다(sk-ant-로 시작한다)"), ("sk-proj-" + "x" * 40, "Claude API 키 모양이 아니다(sk-ant-로 시작한다)"),
    ("sk-ant-api03-" + "x" * 40 + "!", "Claude API 키 모양이 아니다(sk-ant-로 시작한다)"), (12345, "Claude API 키 모양이 아니다(sk-ant-로 시작한다)"),
]
for k, msg in BAD_KEYS:
    check(f"T-A6 키 거부: {str(k)[:22]!r}", save(key=k) == {"error": msg} and secret_store.get_key() is None)
BUDGET = "월 예산은 0보다 크고 10000 이하인 달러 금액이다"
RUN = "실행 1번 상한은 0.01~100달러이고 월 예산보다 크지 않다"
DAY = "청구일은 1~28 사이의 정수다"
MODE = "모드는 API 키 모드 또는 구독 모드다"
for field, vals, msg in [("budget_usd", ["12", True, float("nan"), float("inf"), 0, -1, 0.004, 10000.01, None], BUDGET),
                         ("run_usd", ["1", True, float("nan"), 0.004, 100.01, 181], RUN),
                         ("reset_day", [0, 29, 1.5, "1", True, None], DAY), ("mode", ["x", None, True], MODE)]:
    for v in vals:
        check(f"T-A6 {field} 거부: {v!r}", save(key=K1, **{field: v}) == {"error": msg} and secret_store.get_key() is None)
check("T-A6 거부한 입력은 저장하지 않는다", not secret_store.key_saved())

# T-A1: 저장 → 응답에 키 없음, last4만. 파일 · 로그에도 없다
r = save(key="  " + K1 + "  ")  # 앞뒤 공백은 지운다
check("T-A1 저장: 응답 모양", r == {"saved": True, "broken": False, "last4": K1[-4:], "mode": "key", "budget_usd": 180.0, "run_usd": 1.0, "reset_day": 1,
                                  "cost": {"used": 0.0, "budget": 180.0, "period": cost_ledger.period_start(date.today(), 1)}})
check("T-A1 응답 · tokens.json · helpers · app.log에 키가 없다", K1 not in json.dumps(r) and K1 not in logs() and K1[-8:] not in logs() and secret_store.get_key()["key"] == K1)
r = c.call("api_key_status", {})
check("T-A1 상태도 같은 모양이고 키가 없다", r["saved"] and r["last4"] == K1[-4:] and K1 not in json.dumps(r))
r = save(key=K2, budget_usd=90.126, run_usd=2.0, reset_day=15)
check("T-A1 usr 접두어 키도 받고 금액은 소수 둘째 자리로 자른다", r["last4"] == K2[-4:] and r["budget_usd"] == 90.13 and r["reset_day"] == 15 and K2 not in json.dumps(r) and K2 not in logs())
r = save(budget_usd=50.0, mode="sub")  # 키를 비우면 키는 그대로, 설정만 바꾼다
check("T-A1 키 없이 저장하면 있던 키를 두고 설정만 바꾼다", r["last4"] == K2[-4:] and r["mode"] == "sub" and r["budget_usd"] == 50.0 and secret_store.get_key()["key"] == K2)

# T-A4: mode=sub → 지금처럼 need=consent
r = c.call("helper_start", {"dest": str(HD), "agent": "claude", "max_runs": 5})
check("T-A4 구독 모드 → need=consent, Popen 없음", r.get("need") == "consent" and not popens)

# T-A2: 키 모드로 켜기
save(mode="key", budget_usd=50.0, reset_day=15)
r = c.call("helper_start", {"dest": str(HD), "agent": "claude", "max_runs": 5})
cmd, kw = popens[-1]
env = kw["env"]
check("T-A2 키 모드: need 없음, MARK만 env에 있고 키는 없다, --accept-terms 없음", r.get("ok") and env[key_mode.MARK] == "1" and "ANTHROPIC_API_KEY" not in env
      and K2 not in json.dumps(env) and K2 not in json.dumps(cmd) and "--accept-terms" not in cmd)
check("T-A2 helpers.json은 {agent, max_runs}만(key_mode를 쓰지 않는다)", json.loads((root / "app" / "helpers.json").read_text(encoding="utf-8")) == {str(HD): {"agent": "claude", "max_runs": 5}})
c.call("helper_stop", {"dest": str(HD)})
popens.clear()
r = c.call("helper_start", {"dest": str(HD), "agent": "codex", "max_runs": 5})
check("T-A2 키 모드는 claude만: codex는 키가 있어도 동의가 필요하다", r.get("need") == "consent" and not popens)

# T-A9: helper_status의 cost — run.json의 key_mode가 참일 때만, 봉인 풀기는 호출 1번에 1번
cost_ledger.add(15, 14.3456)
row = lambda d: next(h for h in c.call("helper_status", {})["helpers"] if h["dest"] == str(d))  # noqa: E731
agent._write(agent.run_file(HD), {"pid": 4242, "exe": "beot-cli.exe", "state": "waiting", "beat": time.strftime("%Y-%m-%d %H:%M:%S"), "agent": "claude", "key_mode": True})
agent._write(agent.run_file(HD2), {"pid": 4243, "exe": "beot-cli.exe", "state": "waiting", "beat": time.strftime("%Y-%m-%d %H:%M:%S"), "agent": "claude"})
alive[4242] = alive[4243] = "beot-cli.exe"
calls = []
real_get = secret_store.get_key
secret_store.get_key = lambda: (calls.append(1), real_get())[1]
try:
    c.call("helper_status", {})
    check("T-A9 봉인 풀기는 호출 1번에 1번(프로젝트 수와 무관)", len(calls) == 1)
    agent._write(agent.run_file(HD2), {**agent._read(agent.run_file(HD2)), "key_mode": True})
    calls.clear()
    c.call("helper_status", {})
    check("T-A9 key_mode 프로젝트가 둘이어도 1번", len(calls) == 1)
    agent._write(agent.run_file(HD2), {k: v for k, v in agent._read(agent.run_file(HD2)).items() if k != "key_mode"})
    calls.clear()
    agent.run_file(HD).unlink()
    agent.run_file(HD2).unlink()
    c.call("helper_status", {})
    check("T-A9 key_mode 프로젝트가 없으면 풀지 않는다", not calls)
finally:
    secret_store.get_key = real_get
agent._write(agent.run_file(HD), {"pid": 4242, "exe": "beot-cli.exe", "state": "waiting", "beat": time.strftime("%Y-%m-%d %H:%M:%S"), "agent": "claude", "key_mode": True})
agent._write(agent.run_file(HD2), {"pid": 4243, "exe": "beot-cli.exe", "state": "waiting", "beat": time.strftime("%Y-%m-%d %H:%M:%S"), "agent": "claude"})
a, b2 = row(HD), row(HD2)
check("T-A9 key_mode가 있는 프로젝트만 cost가 있다", a["cost"] == {"used": 14.35, "budget": 50.0, "period": cost_ledger.period_start(date.today(), 15)} and "cost" not in b2)
check("T-A9 기존 칸(leader_orca 등)은 그대로", all(k in a for k in ("state", "text", "remembered", "agent", "max_runs", "owner_room", "room_on", "leader_orca")))
agent._write(agent.run_file(HD), {"state": "error", "msg": "예산", "key_mode": True})
check("T-A9 오류로 멈춘 키 모드 도우미도 cost를 보인다(멈춘 이유 옆의 금액)", row(HD)["state"] == "error" and row(HD)["cost"]["used"] == 14.35)

# T-A3: blob 깨짐 → 켜기 거부, 상태는 broken
f = secret_store.store_path()
good = f.read_text(encoding="utf-8")
d = json.loads(good)
d[secret_store.KEY_ENTRY]["blob"] = "!!!"
f.write_text(json.dumps(d), encoding="utf-8")
agent.run_file(HD).unlink()
popens.clear()
r = c.call("helper_start", {"dest": str(HD), "agent": "claude", "max_runs": 5, "consent": True})
check("T-A3 blob 깨짐 → 오류, Popen 없음, 구독으로 바꾸지 않는다", "풀지 못했다" in r.get("error", "") and "need" not in r and not popens)
check("T-A3 상태: broken", c.call("api_key_status", {}) == {"saved": True, "broken": True})
check("T-A3 깨진 키에 키 없이 저장하면 오류 응답(앱 오류 아님)", save(mode="key").get("error", "").startswith("API 키를 저장하지 못했다: "))
f.write_text(good, encoding="utf-8")

# T-A8 · T-M3 · T-M4: 저장 오류 문구와 app.log에 키가 없다
real_put = secret_store.put_key
try:
    def boom(*a, **k):
        raise OSError("DPAPI 암호화에 실패했다")
    secret_store.put_key = boom
    r = save(key=K1)
    check("T-A8 put_key OSError → {error: API 키를 저장하지 못했다: …}", r == {"error": "API 키를 저장하지 못했다: DPAPI 암호화에 실패했다"} and K1 not in json.dumps(r))

    def crash(*a, **k):
        raise RuntimeError("내부 오류 " + K1)
    secret_store.put_key = crash
    r = save(key=K1)
    check("T-M4 내부 오류 → 앱 오류 문구, 응답에 키 없음", r == {"error": "앱 오류. app.log를 본다(설정 > 기록 폴더 열기)"} and K1 not in json.dumps(r))
    log = (root / "app" / "app.log").read_text(encoding="utf-8")
    check("T-M4 app.log에 api_key_save 기록은 있고 키는 없다", "api_key_save" in log and "RuntimeError" in log and K1 not in log and K1[-20:] not in log and "<숨김>" in log)
finally:
    secret_store.put_key = real_put
check("T-M3 모든 거부 문구에 입력 값이 없다", all(K1[-12:] not in json.dumps(save(key=k)) for k in (K1 + " x", "sk-ant-oat01-" + K1[-30:], K1[:-3] + "!!!")))

# T-A5: api_key_drop — 항목이 사라지고, key_mode가 참인 도우미만 끈다
agent._write(agent.run_file(HD), {"pid": 4242, "exe": "beot-cli.exe", "state": "waiting", "beat": time.strftime("%Y-%m-%d %H:%M:%S"), "agent": "claude", "key_mode": True})
agent._write(agent.run_file(HD2), {"pid": 4243, "exe": "beot-cli.exe", "state": "waiting", "beat": time.strftime("%Y-%m-%d %H:%M:%S"), "agent": "claude"})
alive[4242] = alive[4243] = "beot-cli.exe"
killed.clear()
r = c.call("api_key_drop", {})
check("T-A5 drop: 항목이 없고 키 모드 도우미 1개만 끈다", r == {"ok": True, "stopped": 1} and not secret_store.key_saved() and killed == [4242]
      and not agent.run_file(HD).exists() and agent.run_file(HD2).exists())
check("T-A5 다시 지워도 오류 없이 0개", c.call("api_key_drop", {}) == {"ok": True, "stopped": 0})
check("T-A5 drop 뒤 상태는 저장 안 함", c.call("api_key_status", {}) == {"saved": False})

# T-A7: 사람 화면만 — nonce 없이 · 다른 Origin이면 403, 저장하지 않는다
urls = []
home2 = Path(tempfile.mkdtemp()) / "app"
t = threading.Thread(target=app.serve, args=(home2, 30, urls.append), daemon=True)
t.start()
for _ in range(50):
    if urls:
        break
    time.sleep(0.1)
port = int(urls[0].rsplit(":", 1)[1].rstrip("/"))


def req(body, headers=None):
    h = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    h.request("POST", "/api", json.dumps(body), headers or {})
    r = h.getresponse()
    return r.status, r.read().decode("utf-8")


h = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
h.request("GET", "/")
nonce = h.getresponse().read().decode("utf-8").split('NONCE="', 1)[1].split('"', 1)[0]
payload = {"action": "api_key_save", "key": K1, **S}
check("T-A7 nonce 없이 api_key_save → 403", req(payload)[0] == 403)
check("T-A7 틀린 nonce → 403", req({**payload, "nonce": "x"})[0] == 403)
check("T-A7 다른 Origin → 403", req({**payload, "nonce": nonce}, {"Origin": "http://evil.example"})[0] == 403)
check("T-A7 위 요청들은 저장하지 않았다", not secret_store.key_saved())
st, body = req({"action": "api_key_status", "nonce": nonce})
check("T-A7 nonce가 맞으면 닿는다(api_key_status)", st == 200 and json.loads(body) == {"saved": False})
req({"action": "close", "nonce": nonce})
t.join(5)

# 검토 52-a 🟡1: 누계 파일을 읽지 못하면(OSError) 화면은 비용 글을 생략한다(0으로 보이지 않는다)
_real_read = cost_ledger.read
cost_ledger.read = lambda *a, **k: (_ for _ in ()).throw(PermissionError(13, "다른 프로세스가 사용 중"))
try:
    got = app.Controller._key_cost({"key": K1, **S})
finally:
    cost_ledger.read = _real_read
check("누계 읽기 실패: _key_cost는 None(비용 글 생략)", got is None)
print("test_app_key OK")
