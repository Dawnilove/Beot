"""앱 알림 대기 스레드 시험(M5a 묶음 C · D · E). 프로젝트 서버는 가짜 local_http다. 실행: python tests\\test_app_watch.py"""
import _path  # noqa: F401
import json
import tempfile
import threading
import time
from pathlib import Path

from beot import app


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


def until(cond, sec=5):
    end = time.monotonic() + sec
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


class Icon:
    def __init__(self):
        self.got = []

    def notify(self, text, title):
        self.got.append((title, text))


tmp = Path(tempfile.mkdtemp())
(tmp / "host" / "p1").mkdir(parents=True)
(tmp / "host" / "p1" / app.start.CONFIG).write_text(json.dumps({"owner": "kim", "port": 18999}), encoding="utf-8")
stream, paths_seen = [], []


def ev(seq, text, **d):
    return {"seq": seq, "kind": "chat", "actor": "bob", "ts": "2026-11-19T10:00:00", "data": json.dumps({"msg_kind": "decide", "text": text, "to": ["kim"], **d})}


def fake_local(method, path, token=None, body=None, raw=None, timeout=90, port=None):
    paths_seen.append(path)
    if path == "/api/login":
        return 200, {"token": "rs_x"}
    if path == "/api/state":
        return 200, {"me": {"name": "kim", "role": "owner", "can_review": True}, "my_tasks": [], "limits": {"first_gate": True}, "git": {"provider": "local"}}
    if path.startswith("/api/events/wait"):
        q = dict(x.split("=") for x in path.split("?")[1].split("&"))
        evs = [e for e in stream if e["seq"] > int(q["seq"])]
        if not evs and int(q["timeout"]):
            time.sleep(0.2)  # 가짜 대기
        return 200, {"events": evs, "seq": evs[-1]["seq"] if evs else int(q["seq"])}
    raise AssertionError(path)


real = (app.local_http, app.start.room_running)
app.local_http, app.start.room_running = fake_local, lambda d: Path(d).name == "p1"
done = threading.Event()
try:
    c = app.Controller(tmp / "app", host_home=tmp / "host", beot_home=tmp)
    c._ensure_owner_pw = lambda name: None
    ic = Icon()
    c.notifier.icon = ic
    stream.append(ev(1, "지난 결정"))
    check("M5a-2: 로그인 전 + 켜진 프로젝트 → 트레이 제목에 로그인 필요", c.login_needed() and "로그인 필요" in app.tray_title(c.login_needed()))
    c.start_watch(done)
    time.sleep(0.3)
    check("로그인 전에는 리더 대기를 하지 않는다", not any(p.startswith("/api/events/wait") for p in paths_seen))
    c.profile_pw = "profile-pw-1"
    check("로그인하면 로그인 필요가 풀린다", not c.login_needed() and app.tray_title(False) in ("벗", "벗(포터블)"))
    check("첫 훑기를 마친다", until(lambda: c._dec.get("p1", {}).get("init")))
    check("첫 훑기의 지난 결정은 알리지 않는다", ic.got == [])
    stream.append(ev(2, "새 결정\n1) 예\n2) 아니오"))
    check("M5a-1: 창 없이 스레드만으로 결정 요청 알림 1건", until(lambda: len(ic.got) == 1) and "결정 요청" in ic.got[0][0] and ic.got[0][1].startswith("새 결정"))
    check("대기 요청 주소에 client=tray가 있다", any(p.startswith("/api/events/wait") and "client=tray" in p for p in paths_seen))
    c.token = "ws_" + "a" * 32
    r = c.do_decide_wait({})
    check("창의 do_decide_wait는 스레드의 결과를 같은 모양으로 돌려준다", [i["seq"] for i in r["items"]] == [1, 2] and r["new"] == [2] and r["room"] == "p1")
    t0 = time.monotonic()
    r = c.do_decide_wait({})
    check("창이 1번 읽으면 new가 비고, 다음 호출은 바뀔 때까지 기다린다", r["new"] == [] and time.monotonic() - t0 >= 0.1)
    v = r["ver"]
    stream.append(ev(3, "또 결정"))
    r1, r2 = c.do_decide_wait({"since": v}), c.do_decide_wait({"since": v})
    check("창이 둘이어도(since를 따로 보냄) 새 결정을 각자 받는다", r1["new"] == [3] and r2["new"] == [3])
    stream.append({"seq": 4, "kind": "chat", "actor": "kim", "ts": "2026-11-19T10:01:00", "data": json.dumps({"msg_kind": "answer", "reply_to": 3, "text": "예"})})
    check("답이 달린 결정은 new에서도 빠진다(창 없이 쌓이지 않게)", until(lambda: 3 not in c._dec["p1"]["new"]))
    n = paths_seen.count("/api/state")
    c._pw_bad.add("p1")
    c._life.setdefault("p1", {"started": None, "down": None, "told": False, "check": True})["check"] = True
    c._life_check(time.monotonic(), {"p1"})
    check("비밀번호가 다른 프로젝트는 꺼짐 확인에서 /api/state를 읽지 않는다(다시 로그인하지 않는다)", paths_seen.count("/api/state") == n)
    c._pw_bad.discard("p1")
    with c._cond:
        c._dec["zz"] = {"seq": 0, "init": True, "open": {}, "new": {}, "err": {"error": "프로젝트 서버 오류(503)", "room": "zz"}}
    real_rr = app.start.room_running
    app.start.room_running = lambda d: Path(d).name in ("p1", "zz")
    (tmp / "host" / "zz").mkdir(exist_ok=True)
    (tmp / "host" / "zz" / app.start.CONFIG).write_text(json.dumps({"owner": "kim", "port": 18998}), encoding="utf-8")
    r = c.do_decide_wait({"since": 0})
    check("한 프로젝트의 잠깐 오류가 다른 프로젝트의 결정을 가리지 않는다", "error" not in r and 1 in [i["seq"] for i in r["items"]])
    (tmp / "host" / "zz" / app.start.CONFIG).unlink()
    app.start.room_running = real_rr
    with c._cond:
        c._dec.pop("zz", None)
    c.profile_pw = None
    check("프로필 로그아웃(지움) 뒤 스레드는 _rs · _dec를 비운다", until(lambda: not c._dec and not c._rs))
    check("창에는 need_profile을 돌려준다", c.do_decide_wait({}).get("need_profile") is True)
finally:
    done.set()
    app.local_http, app.start.room_running = real

# ---- 묶음 D: 팀원 대기(프로필 로그인 없이 작업 폴더의 프로젝트 토큰으로) ----
from beot import app_chat  # noqa: E402
from beot.untrusted import as_data  # noqa: E402

home = Path(tempfile.mkdtemp())


def folder(name, url, member="bob", token="tok_12345678", broken=False):
    d = home / name / ".git" / "beot"
    d.mkdir(parents=True)
    (d / "room.json").write_text("{깨짐" if broken else json.dumps({"room_url": url, "name": member}), encoding="utf-8")
    (d / "env.sh").write_text(f"export ROOM_TOKEN='{token}'\n", encoding="utf-8")


folder("a", "https://t1.example.com")
folder("a2", "https://t1.example.com")  # 같은 (주소, 멤버): 1개만 기다린다
folder("bad", "", broken=True)
folder("down", "https://down.example.com")
fetched, tstream = [], []


def fake_fetch(url, token, seq, wait, ua=None, client=None):
    fetched.append((url, client))
    if "down" in url:
        raise OSError("연결 실패")
    evs = [e for e in tstream if e["seq"] > seq]
    return {"events": evs, "seq": evs[-1]["seq"] if evs else seq, "wrapped": True}


real_d = (app_chat.watch.fetch, app_chat.state_of, app.start.room_running)
app_chat.watch.fetch = fake_fetch
app_chat.state_of = lambda url, token: {"me": {"name": "bob", "role": "member", "can_review": False}, "my_tasks": [], "limits": {"first_gate": True}, "git": {"provider": "github"}}
app.start.room_running = lambda d: False
try:
    t = app.Controller(home / "app", host_home=home / "host", beot_home=home)
    tic = Icon()
    t.notifier.icon = tic
    check("첫 바퀴: 로그인 없이 기다린다(깨진 폴더는 건너뛴다)", t.profile_pw is None and t._watch_pass())
    check("같은 (주소, 멤버)는 1번만 기다리고 client=tray를 붙인다", [f for f in fetched if "t1" in f[0]] == [("https://t1.example.com", "tray")])
    check("실패한 프로젝트는 60초 건너뛴다", any("down" in k[0] for k in t._skip if isinstance(k, tuple)))
    fetched.clear()
    tstream.append({"seq": 5, "kind": "chat", "actor": "kim", "ts": "x", "data": json.dumps({"msg_kind": "decide", "text": as_data("팀원 결정?", "kim"), "to": ["bob"]})})
    t._watch_pass()
    check("M5a-3: 팀원 토큰만으로 결정 요청 알림 1건(감싼 글은 풀어서)", len(tic.got) == 1 and tic.got[0][1].startswith("팀원 결정?") and "a" in tic.got[0][0])
    check("건너뛰는 동안은 다시 부르지 않는다", not any("down" in f[0] for f in fetched))
finally:
    app_chat.watch.fetch, app_chat.state_of, app.start.room_running = real_d

# ---- 묶음 E: 꺼짐 · 재시작(감시 프로세스 기준) ----
up, sup, started = [True], [True], ["2026-11-19T09:00:00"]
real_e = (app.local_http, app.start.room_running, app.start.supervisor_alive)
app.local_http = lambda m, p, *a, **k: (200, {"token": "rs_x"}) if p == "/api/login" else (200, {"started": started[0]})
app.start.room_running, app.start.supervisor_alive = (lambda d: up[0]), (lambda d: sup[0])
try:
    e = app.Controller(tmp / "app", host_home=tmp / "host", beot_home=tmp)
    e._ensure_owner_pw, e.profile_pw = (lambda name: None), "profile-pw-1"
    eic = Icon()
    e.notifier.icon = eic
    life = lambda t: e._life_check(t, {n for n, _ in e._running_rooms()})  # noqa: E731 _watch_pass가 넘기는 것과 같게
    life(0)
    check("처음 본 서버는 알리지 않는다", eic.got == [] and e._life["p1"]["started"] == started[0])
    up[0] = False
    life(10)
    life(41)
    check("감시 살아 있음 + 31초 꺼짐 → 꺼짐 1건", [t for t, _ in eic.got] == ["p1 · 프로젝트 서버가 꺼졌다"])
    life(100)
    check("같은 꺼짐이 길게 이어져도 1건", len(eic.got) == 1)
    up[0], started[0] = True, "2026-11-19T09:05:00"
    life(110)
    check("다시 켜지면(started 바뀜) 재시작 1건", [t for t, _ in eic.got][-1] == "p1 · 프로젝트 서버가 다시 켜졌다" and len(eic.got) == 2)
    eic.got.clear()
    up[0] = False
    life(200)
    up[0], started[0] = True, "2026-11-19T09:06:00"
    life(229)
    check("29초 안에 다시 켜짐 → 재시작 1건만(꺼짐 알림 없음)", [t for t, _ in eic.got] == ["p1 · 프로젝트 서버가 다시 켜졌다"])
    eic.got.clear()
    up[0], sup[0] = False, False
    life(300)
    life(400)
    up[0], sup[0], started[0] = True, True, "2026-11-19T10:00:00"
    life(410)
    check("감시 없음(의도한 종료) + 꺼짐 → 0건, 다시 켜도 재시작으로 보지 않는다", eic.got == [])
finally:
    app.local_http, app.start.room_running, app.start.supervisor_alive = real_e
