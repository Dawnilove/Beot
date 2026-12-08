"""start.py 단위·실행 시험. 실행: python test_start.py  (임시 폴더만 쓴다. 이 PC의 프로젝트 데이터와 환경 변수는 건드리지 않는다)"""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)
import builtins
import contextlib
import getpass
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from beot import app, start
start.lid_sleeps = lambda: False  # 이 PC의 powercfg를 부르지 않는다(A101은 test_tunnel_watch.py가 본다)
start.HERE = Path(tempfile.mkdtemp())  # 설치 폴더 흉내: 터널 프로그램이 없으면 켜지 않는다(#123 결함 2). 빈 파일만 두고 실행하지 않는다
(start.HERE / "tools").mkdir(); (start.HERE / "tools" / "cloudflared.exe").write_bytes(b"")

# 가짜를 정하지 않은 시험이 진짜 입력을 기다려 멈추거나 사용자 환경 변수에 쓰지 않게, 진짜 대신 실패하는 함수를 둔다
def _no_real(*_a, **_k):
    raise AssertionError("시험이 가짜 입력·저장 함수를 정하지 않았다")

builtins.input = getpass.getpass = start.persist_secret = _no_real

# 프로세스 이름 조회(Windows는 tasklist 대신 직접 읽는다): 내 프로세스는 python, 없는 번호는 None
assert "python" in (start._proc_name(os.getpid()) or ""), start._proc_name(os.getpid())
assert start._proc_name(2_000_000_000) is None
print("PASS 프로세스 이름 조회")

SECRET_G, SECRET_T, HT = "ghp_" + "G" * 30, "T" * 40, "bh_" + "a" * 32
ok = dict(room="r1", owner="alice", git="github", repo="o/r")
assert start.validate(ok) == []
for bad in ({**ok, "room": "bad name"}, {**ok, "owner": ""}, {**ok, "git": "x"}, {**ok, "repo": "nope"},
            {**ok, "tunnel": True}, {**ok, "tunnel": True, "public_host": "https://a.com"}):
    assert start.validate(bad), bad
assert start.validate({**ok, "tunnel": True, "public_host": "room.example.com"}) == []
assert any("git 방식은" in m for m in start.validate({**ok, "git": "svn"})), "알 수 없는 git 설정은 이유를 알린다"
assert start.secret_name("GITHUB_TOKEN", "my-room") == "BEOT_GITHUB_TOKEN_MY_ROOM"

# 환경 변수·단계 구성
tun = {**ok, "tunnel": True, "public_host": "room.example.com"}
env = start.build_env(tun, {"github": SECRET_G, "tunnel": SECRET_T}, "/d")
assert env["ROOM_TUNNEL"] == "1" and env["ROOM_PUBLIC_URL"] == "https://room.example.com" and env["ROOM_GIT"] == "github"
assert "room.example.com" in env["ROOM_ALLOWED_HOSTS"] and "ROOM_BIND_IP" not in env and "ROOM_REQUIRE_TS" not in env
assert SECRET_T not in json.dumps(env), "터널 토큰은 서버 환경에 넣지 않는다"
srv_env = start.build_env({**tun, "server": "beot.space", "room_code": "amber-river-moss-123"}, {"github": SECRET_G}, "/d")
assert srv_env["ROOM_ENTRY"] == "beot.space" and srv_env["ROOM_CODE"] == "amber-river-moss-123" and "ROOM_ENTRY" not in env, "프로젝트 서버에 입구와 프로젝트 코드를 넘긴다"
local = start.build_env(ok, {"github": SECRET_G}, "/d")
assert "ROOM_WEBHOOK_URL" not in start.build_env(ok, {"github": SECRET_G, "webhook": "x"}, "/d"), "웹훅은 더 이상 서버 환경에 넘기지 않는다(Discord 알림 제거)"
assert local["ROOM_PROJECT"] == "r1" and start.build_env({**ok, "project": "capstone-robot"}, {"github": SECRET_G}, "/d")["ROOM_PROJECT"] == "capstone-robot", "프로젝트 이름(없으면 프로젝트 이름)을 프로젝트 서버에 넘긴다"
assert start.validate({**ok, "project": "a b"}), "프로젝트 이름 형식 검사"
_old = {**ok, "notion_parent": "not-an-id"}  # M3 B5: 옛 설정 파일의 Notion 값은 읽지 않고 무시한다(멈추지 않는다)
_old_env = start.build_env(_old, {"github": SECRET_G, "notion": "secret_x"}, "/d")
assert start.validate(_old) == [] and not any(k.startswith("ROOM_NOTION") for k in _old_env), "옛 Notion 설정이 있어도 프로젝트가 켜진다"
assert not hasattr(start, "set_notion")
assert local["ROOM_PUBLIC_URL"] == "http://127.0.0.1:8780" and "ROOM_TUNNEL" not in local
steps = start.plan(tun, {"github": SECRET_G, "tunnel": SECRET_T}, "/d", init_needed=True)
names = [s[0] for s in steps]
assert names[0].startswith("GitHub") and "프로젝트와 리더" in names[1] and names[2] == "터널 연결" and names[-1] == "프로젝트 서버"
assert all(SECRET_T not in " ".join(s[1]) and SECRET_G not in " ".join(s[1]) for s in steps), "토큰이 명령줄에 없다"
assert steps[2][2] == {"TUNNEL_TOKEN": SECRET_T} and steps[2][3] and steps[-1][3] and not steps[0][3]
assert "127.0.0.1" in steps[-1][1] and "0.0.0.0" not in steps[-1][1], "서버는 이 PC에만 연다"
assert [s[0] for s in start.plan(ok, {"github": SECRET_G}, "/d", init_needed=False)] == ["GitHub 저장소 점검과 규칙 세트", "프로젝트 서버"]
assert SECRET_G not in json.dumps(start.mask(env)) and start.mask(env)["ROOM_GITHUB_TOKEN"] == "<숨김>"

# H2: 잠자기 방지는 켜고 끄는 플래그가 정확하다(실제 잠자기 여부는 시험하지 않았다)
if os.name == "nt":
    import ctypes
    calls = []
    real_k = ctypes.windll.kernel32.SetThreadExecutionState
    class K:
        SetThreadExecutionState = staticmethod(lambda f: calls.append(f) or 1)
    ctypes.windll.kernel32 = K
    assert start.keep_awake(True) and start.keep_awake(False) and calls == [0x80000001, 0x80000000], calls
    ctypes.windll.kernel32 = type("R", (), {"SetThreadExecutionState": staticmethod(real_k)})

# A2: 마법사를 지웠다. 설정이 없는 프로젝트는 2로 끝나고 벗 앱으로 보낸다. 마법사·프로젝트 트레이 함수는 없다
home = Path(tempfile.mkdtemp())
_err = io.StringIO()
with contextlib.redirect_stderr(_err):
    assert start.main(["--home", str(home), "--room", "r1"]) == 2 and start.main(["--home", str(home)]) == 2
assert "벗 앱" in _err.getvalue() and not (home / "r1").exists(), _err.getvalue()
assert not any(hasattr(start, n) for n in ("wizard", "gui_wizard", "parse_form", "run_tray", "confirm_stop", "confirm_close", "request_close"))
print("PASS: 설정이 없으면 2로 끝나고 벗 앱 안내(A2)")
cfg = {**tun, "initialized": False}
(home / "r1").mkdir()
(home / "r1" / start.CONFIG).write_text(json.dumps(cfg), encoding="utf-8")
assert SECRET_G not in (home / "r1" / start.CONFIG).read_text(encoding="utf-8")
assert start.find_room(home, None) == "r1" and start.find_room(home, "zz") == "zz"
(home / "r2").mkdir(); (home / "r2" / start.CONFIG).write_text("{}", encoding="utf-8")
try:
    start.find_room(home, None)
    raise SystemExit("프로젝트가 둘이면 --room이 필요하다")
except SystemExit as e:
    assert "--room" in str(e)

# 설정이 있는 프로젝트: 비밀값을 읽어 dry-run
start.read_secret = lambda n: {"BEOT_GITHUB_TOKEN_R1": SECRET_G, "BEOT_TUNNEL_TOKEN_R1": SECRET_T}.get(n)
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    assert start.main(["--home", str(home), "--room", "r1", "--dry-run"]) == 0
assert "프로젝트와 리더" in buf.getvalue() and "터널 연결" in buf.getvalue() and SECRET_G not in buf.getvalue() and SECRET_T not in buf.getvalue()
start.read_secret = lambda n: None
try:
    start.main(["--home", str(home), "--room", "r1", "--dry-run"])
    raise SystemExit("토큰이 없으면 멈춰야 한다")
except SystemExit as e:
    assert "GitHub 토큰이 없다" in str(e)

# 브라우저 열기: 공개 주소가 응답하면 그 주소에 토큰을 실어 열고, 응답하지 않으면 이 PC 주소로 연다
ob = []
real_reach, real_open, real_sleep = start.reachable, start.open_url, start.time.sleep
start.open_url = ob.append; start.time.sleep = lambda s: None
real_wh, tickets = start.worker_http, []
LT = "lt_" + "c" * 32
start.worker_http = lambda m, u, tok=None, body=None: (tickets.append((m, u, tok)), (200, {"ticket": LT}) if tok != "bad" else (401, {}))[1]
start.reachable = lambda u: True
start.open_browser({"tunnel": True, "public_host": "r-0123456789.beot.space"}, "a-b-c-d-e")
start.reachable = lambda u: u.startswith("http://127.0.0.1")
start.open_browser({"tunnel": True, "public_host": "r-0123456789.beot.space"}, None, wait=0)
start.open_browser({}, "x", wait=0)
start.open_browser({}, "bad", wait=0)
assert ob == [f"https://r-0123456789.beot.space/ui/k/{LT}", "http://127.0.0.1:8780/ui", f"http://127.0.0.1:8780/ui/k/{LT}", "http://127.0.0.1:8780/ui"], ob
assert tickets[0] == ("POST", "http://127.0.0.1:8780/api/login/ticket_new", "a-b-c-d-e"), "표는 이 PC 주소에서 받는다(토큰이 주소 · 명령줄에 없다)"
assert not any("a-b-c-d-e" in u for u in ob)
start.worker_http = real_wh
# #9 프로젝트 서버가 답하기 전에는 공개 주소를 묻지도 열지도 않는다(터널이 먼저 붙으면 Cloudflare 502가 보인다). 둘 다 두 번 연달아 답해야 연다
ob.clear(); asked = []; polls = [0]
def reach(u):
    asked.append(u)
    if u.startswith("http://127.0.0.1"):
        polls[0] += 1
        return polls[0] >= 3  # 세 번째 확인부터 프로젝트 서버가 답한다
    return True
start.reachable = reach
start.open_browser({"tunnel": True, "public_host": "r-0123456789.beot.space"}, None)
first_public = next(i for i, u in enumerate(asked) if u.startswith("https://"))
assert ob == ["https://r-0123456789.beot.space/ui"] and all(u.startswith("http://127.0.0.1") for u in asked[:first_public]) and first_public == 3, (ob, asked)
ob.clear(); start.reachable = lambda u: False
start.open_browser({"tunnel": True, "public_host": "r-0123456789.beot.space"}, None, wait=0)
assert ob == [], "프로젝트 서버가 끝내 답하지 않으면 아무것도 열지 않는다"
start.reachable, start.open_url, start.time.sleep = real_reach, real_open, real_sleep
print("PASS: 브라우저 자동 열기(공개 주소+자동 로그인, 터널이 늦으면 이 PC 주소)")

# S3: 서버장 Worker로 프로젝트 만들기·생존 알림·닫기·터널 토큰 복구(가짜 Worker, 가짜 하위 프로세스)
wlog = []
state = {"full": False}


bodies = []
def fake_worker(method, url, token=None, body=None):
    wlog.append((method, url.split("beot.space")[1]))
    bodies.append((method, url.split("beot.space")[1], body))
    if method == "GET" and "/api/rooms/" in url and url.count("/") == 5 and token is None:  # 공개 조회
        return (200, {"host": "r-9999999999.beot.space"}) if url.endswith("kite-river-moss-245") else (404, {"error": "x"})
    assert token == HT, "Worker 호출에 리더 열쇠가 있다"
    if method == "POST" and url.endswith("/api/rooms"):
        return (409, {"error": "x"}) if state["full"] else (200, {"code": "amber-river-moss-123", "host": "r-0123456789.beot.space", "tunnel_token": "TUN-" + "x" * 20, "expire_days": 14})
    if url.endswith("/alive"):
        return 200, {"ok": True}
    if url.endswith("/tunnel-token"):
        return 200, {"tunnel_token": "TUN-" + "y" * 20}
    if method == "DELETE":
        return 200, {"closed": True}
    raise AssertionError(url)


class Done:
    returncode = 0


ran = []
SERVE = [lambda cmd, env=None, **k: 0]  # 서버(serve) 대역. 종료 코드를 돌려준다. 1.2.6: call이 아니라 Popen으로 받는다(call_server가 Popen을 쓴다)
class FakeProc:
    pid = 4321  # 1.2.4: 감시가 터널 번호를 tunnel.pid에 적는다
    def __init__(self, cmd, env=None, **k):
        if "serve" in cmd: self.rc = SERVE[0](cmd, env, **k)  # 서버 갈래
        else: ran.append(("popen", cmd[-1], env.get("TUNNEL_TOKEN"))); self.rc = None  # 터널 갈래: 살아 있다
    def wait(self): return self.rc
    def poll(self): return self.rc
    def kill(self): pass
    def terminate(self): pass
    def __enter__(self): return self
    def __exit__(self, *a): return False
_orig_sub = (subprocess.run, subprocess.Popen, subprocess.call)
start.worker_http = fake_worker
class Out:
    returncode, stderr = 0, ""
    def __init__(self, out=""): self.stdout = out
def fake_sub_run(cmd, env=None, **k):
    ran.append(("run", cmd[-2] if len(cmd) > 1 else cmd[-1], None))
    if cmd[-2] == "--owner":
        assert k.get("capture_output"), "리더 만들기 출력은 받아서 다시 보여 준다"
        Path(env["ROOM_DB"]).write_bytes(b"x")  # 1.2.6 G1: 진짜 init처럼 room.db를 만든다(initialized 프로젝트는 0바이트가 아닌 room.db가 있어야 켜진다)
        return Out("로그인 토큰 (다시 볼 수 없다): lolu-dilo-bufo-fusu-sido\n")
    return Done()
start.subprocess.run = fake_sub_run
busy = [False]
start.port_busy = lambda port=start.PORT: busy[0]
browsed = []
start.open_browser = lambda cfg, tok=None, wait=90: browsed.append((cfg.get("public_host"), tok))
start.subprocess.Popen = FakeProc
regs, asked = {}, []  # 가짜 레지스트리·확인 창: 이 PC의 레지스트리와 화면을 건드리지 않는다
app.reg_write = lambda n, v: regs.__setitem__(n, v)  # set_login_ask가 함수 안에서 app의 것을 import한다
app.reg_delete = lambda n: regs.pop(n, None)
login_yes = [False]
start.confirm_login_ask = lambda room: (asked.append(room), login_yes[0])[1]
SERVE[0] = lambda cmd, env=None, **k: (ran.append(("serve", env["ROOM_PUBLIC_URL"], env.get("ROOM_TUNNEL"))) or 0)
persisted = {}
start.persist_secret = lambda n, v: persisted.setdefault(n, v) is not None
start.read_secret = lambda n: persisted.get(n)
def app_room(h, name):  # 앱(do_room_new)이 쓰는 설정과 토큰을 미리 둔다(A2: 마법사를 지웠다). login_ask는 비워 처음 켤 때 묻는 흐름을 본다
    (h / name).mkdir(parents=True, exist_ok=True)
    (h / name / start.CONFIG).write_text(json.dumps({"room": name, "owner": "alice", "git": "github", "repo": "o/r", "server": "beot.space"}), encoding="utf-8")
    persisted.update({start.secret_name("GITHUB_TOKEN", name): SECRET_G, start.secret_name("HOST_TOKEN", name): HT})
hs = Path(tempfile.mkdtemp())
app_room(hs, "s1")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    assert start.main(["--home", str(hs)]) == 0
out = buf.getvalue()
cfg_s = json.loads((hs / "s1" / start.CONFIG).read_text(encoding="utf-8"))
assert cfg_s["server"] == "beot.space" and cfg_s["room_code"] == "amber-river-moss-123" and cfg_s["public_host"] == "r-0123456789.beot.space" and cfg_s["tunnel"] and cfg_s["initialized"], cfg_s
cfg_text = (hs / "s1" / start.CONFIG).read_text(encoding="utf-8")
assert SECRET_G not in cfg_text and HT not in cfg_text and "TUN-" not in cfg_text, "설정 파일에 비밀값이 없다"
assert persisted["BEOT_HOST_TOKEN_S1"] == HT and persisted["BEOT_GITHUB_TOKEN_S1"] == SECRET_G and persisted["BEOT_TUNNEL_TOKEN_S1"].startswith("TUN-")
assert [w[0] + " " + w[1] for w in wlog[:2]] == ["POST /api/rooms", "POST /api/rooms/amber-river-moss-123/alive"], wlog
assert "프로젝트 코드: amber-river-moss-123" in out and "입구: https://beot.space" in out
assert HT not in out and SECRET_G not in out and "TUN-" not in out, "출력에 비밀값이 없다"
assert [r[0] for r in ran] == ["run", "run", "popen", "serve"] and ran[2][2] == persisted["BEOT_TUNNEL_TOKEN_S1"] and ran[3][1:] == ("https://r-0123456789.beot.space", "1"), ran
assert "로그인 토큰 (다시 볼 수 없다): lolu-dilo-bufo-fusu-sido" in out, "로그인 토큰은 화면에 그대로 보인다(백업용)"
import time as _t
for _ in range(50):
    if browsed: break
    _t.sleep(0.02)
assert browsed == [("r-0123456789.beot.space", "lolu-dilo-bufo-fusu-sido")], browsed
assert ("POST", "/api/rooms", {"name": "s1"}) in bodies and ("POST", "/api/rooms/amber-river-moss-123/alive", {"name": "s1"}) in bodies, "프로젝트 이름을 보낸다(입구 목록 표시용)"
print("PASS S3: 처음 실행 — Worker에서 프로젝트 만들기, 토큰은 저장 함수로만, 설정 파일에 비밀값 없음, 프로젝트 코드 출력, 생존 알림, 터널·서버 실행")

# 두 번째 실행: 프로젝트를 다시 만들지 않는다
wlog.clear(); ran.clear()
with contextlib.redirect_stdout(io.StringIO()):
    assert start.main(["--home", str(hs)]) == 0
assert [w[1] for w in wlog if w[0] == "POST"] == ["/api/rooms/amber-river-moss-123/alive"] and [r[0] for r in ran] == ["run", "popen", "serve"], (wlog, ran)
for _ in range(50):
    if len(browsed) > 1: break
    _t.sleep(0.02)
assert browsed[-1] == ("r-0123456789.beot.space", None), "두 번째 실행은 로그인 토큰을 모르므로 로그인 화면을 연다"
print("PASS S3: 두 번째 실행 — 프로젝트를 다시 만들지 않고 생존 알림만, 리더를 다시 만들지 않는다")

# 터널 토큰을 잃으면 서버장에게서 다시 받는다
del persisted["BEOT_TUNNEL_TOKEN_S1"]; wlog.clear(); ran.clear()
with contextlib.redirect_stdout(io.StringIO()):
    assert start.main(["--home", str(hs)]) == 0
assert ("GET", "/api/rooms/amber-river-moss-123/tunnel-token") in wlog and persisted["BEOT_TUNNEL_TOKEN_S1"] == "TUN-" + "y" * 20 and ran[1][2] == "TUN-" + "y" * 20, (wlog, ran)
print("PASS S3: 터널 토큰 복구")

# dry-run은 Worker를 부르지 않는다
wlog.clear()
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    assert start.main(["--home", str(hs), "--dry-run"]) == 0
assert wlog == [] and "TUN-" not in buf.getvalue() and HT not in buf.getvalue()
print("PASS S3: dry-run은 Worker를 부르지 않고 비밀값을 출력하지 않는다")

# 닫기
wlog.clear(); ran.clear()
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    assert start.main(["--home", str(hs), "--close"]) == 0
cfg_c = json.loads((hs / "s1" / start.CONFIG).read_text(encoding="utf-8"))
assert wlog == [("DELETE", "/api/rooms/amber-river-moss-123")] and not any(k in cfg_c for k in ("tunnel", "public_host", "room_code")) and cfg_c["server"] == "beot.space" and ran == [], (wlog, cfg_c)
try:
    start.main(["--home", str(hs), "--close"])
    raise SystemExit("닫은 프로젝트를 다시 닫으면 거부해야 한다")
except SystemExit as e:
    assert "닫을 프로젝트가 없다" in str(e)
print("PASS S3: 닫기 — Worker에서 삭제, 설정에서 프로젝트 정보 제거(서버 주소는 유지), 다시 닫으면 거부")

# 닫은 뒤 다시 켜면 새 프로젝트를 만든다
wlog.clear(); ran.clear()
with contextlib.redirect_stdout(io.StringIO()):
    assert start.main(["--home", str(hs)]) == 0
assert wlog[0] == ("POST", "/api/rooms") and "initialized" and [r[0] for r in ran] == ["run", "popen", "serve"], (wlog, ran)
print("PASS S3: 닫은 프로젝트는 다시 켜면 새 프로젝트(새 코드)를 만든다")

# 오류 안내
state["full"] = True
cfg_c = json.loads((hs / "s1" / start.CONFIG).read_text(encoding="utf-8"))
for k in ("tunnel", "public_host", "room_code"):
    cfg_c.pop(k, None)
(hs / "s1" / start.CONFIG).write_text(json.dumps(cfg_c), encoding="utf-8")
try:
    start.main(["--home", str(hs)])
    raise SystemExit("한도를 넘으면 거부해야 한다")
except SystemExit as e:
    assert "동시에 열 수 있는 프로젝트" in str(e) and "--close" in str(e)
state["full"] = False
assert start.validate({**ok, "server": "https://beot.space"}) and start.validate({**ok, "room_code": "Bad Code"}) and start.validate({**ok, "server": "beot.space", "room_code": "a-b-c-123"}) == []
print("PASS S3: 한도 초과 안내(409), 설정 검사")
# --code: 입구의 리더 화면에서 만든 프로젝트를 켠다(새로 만들지 않는다)
hc = Path(tempfile.mkdtemp()); wlog.clear(); ran.clear(); persisted.clear()
app_room(hc, "c1")
with contextlib.redirect_stdout(io.StringIO()):
    assert start.main(["--home", str(hc), "--code", "Kite-River-Moss-245", "--no-browser"]) == 0
cc = json.loads((hc / "c1" / start.CONFIG).read_text(encoding="utf-8"))
assert cc["room_code"] == "kite-river-moss-245" and cc["public_host"] == "r-9999999999.beot.space" and cc["tunnel"], cc
assert ("POST", "/api/rooms") not in wlog and ("GET", "/api/rooms/kite-river-moss-245") in wlog and ("GET", "/api/rooms/kite-river-moss-245/tunnel-token") in wlog, wlog
assert persisted["BEOT_TUNNEL_TOKEN_C1"].startswith("TUN-")
for argv, expect in ((["--home", str(hc), "--code", "ember-lantern-jelly-011"], "다른 프로젝트"), (["--home", str(hs), "--code", "Bad Code"], "형식")):
    try:
        start.main(argv)
        raise SystemExit("거부해야 한다")
    except SystemExit as e:
        assert expect in str(e), (argv, e)
hz = Path(tempfile.mkdtemp())
app_room(hz, "z1")
try:
    start.main(["--home", str(hz), "--code", "nope-nope-nope-000", "--no-browser"])
    raise SystemExit("없는 프로젝트 코드는 거부해야 한다")
except SystemExit as e:
    assert "찾지 못했다" in str(e), e
print("PASS: --code — 웹에서 만든 프로젝트를 켠다(프로젝트 주소·터널 토큰을 받고 새로 만들지 않는다), 다른 프로젝트·형식 오류·없는 코드 거부")
start.persist_secret = lambda n, v: True  # 진짜 persist_secret은 사용자 환경 변수에 시험 값을 남긴다. 가짜 입력 · 저장 함수를 두는 위 안전장치(_no_real)와 함께 쓰려고 바꿨다
import importlib
busy[0] = True  # 한 PC 프로젝트 둘: 포트가 쓰이면 아무것도 하지 않고 이유를 말한다
try:
    start.main(["--home", str(hs)])
    raise AssertionError("포트가 쓰이면 멈춘다")
except SystemExit as e:
    assert "다른 프로그램이 이미 포트" in str(e) and "\n" not in str(e), e  # 켜진 프로젝트가 없으면 다른 프로그램이 쓰는 것
_rr_busy = start.room_running
start.room_running = lambda d: Path(d).name == "s1"
for argv in ([], ["--room", "s1"]):  # 앱은 마지막 줄만 보인다: 한 줄에 켜진 프로젝트 이름과 끄는 길이 있어야 한다
    try:
        start.main(["--home", str(hs), *argv])
        raise AssertionError("다른 프로젝트가 켜져 있으면 멈춘다")
    except SystemExit as e:
        assert str(e).startswith("s1 프로젝트가 이미 켜져 있다") and "\n" not in str(e) and "--room s1 --stop" in str(e) and "[끄기]" in str(e), e
start.room_running = _rr_busy
busy[0] = False
print("PASS: 한 PC 프로젝트 둘 — 포트 8780이 쓰이면 어느 프로젝트(또는 다른 프로그램)가 쓰는지 한 줄로 말하고 멈춘다")

# 분리 실행·종료 코드·로그인 때 묻기 (가짜 Popen·가짜 레지스트리)
persisted.update({start.secret_name("GITHUB_TOKEN", "s1"): SECRET_G, start.secret_name("HOST_TOKEN", "s1"): HT})  # --code 시험이 비웠다
class DetProc(FakeProc):
    def __init__(self, cmd, env=None, **k):
        if "serve" in cmd: super().__init__(cmd, env, **k)  # 서버는 FakeProc의 서버 갈래(SERVE)
        else: ran.append(("popen", cmd, k.get("creationflags"))); self.rc = 0  # 분리 자식이 할 일을 마치고 정상으로 끝났다(부모는 실패로 보지 않는다)
def cfg_with(**kw):
    c = json.loads((hs / "s1" / start.CONFIG).read_text(encoding="utf-8"))
    c.update(room_code="amber-river-moss-123", tunnel=True, public_host="r-0123456789.beot.space"); c.update(kw) if kw else c.setdefault("login_ask", False); c["login_ask"] = kw.get("login_ask", False)
    (hs / "s1" / start.CONFIG).write_text(json.dumps(c), encoding="utf-8")
def quiet(argv):
    with contextlib.redirect_stdout(io.StringIO()):
        return start.main(["--home", str(hs), *argv])
start.subprocess.Popen = DetProc
SERVE[0] = lambda cmd, env=None, **k: (ran.append(("serve", k.get("creationflags"))) or 0)
cfg_with(); ran.clear(); browsed.clear()
assert quiet(["--background"]) == 0
pops = [r for r in ran if r[0] == "popen"]
assert len(pops) == 1 and "--detached" in pops[0][1] and "--no-browser" in pops[0][1] and not {"--tray", "--no-tray"} & set(pops[0][1]) and pops[0][2] == start.DETACH, ran
assert not any(r[0] == "serve" for r in ran) and len(browsed) == 1, (ran, browsed)  # 터널·서버는 자식이 켠다. 부모는 프로젝트 화면만 연다
assert start.DETACH & 0x08 and start.DETACH & 0x200 and start.DETACH & 0x08000000 or os.name != "nt"
ran.clear(); assert quiet(["--background", "--detached"]) == 0  # 자식은 다시 분리하지 않고 직접 켠다
assert [r[0] for r in ran] == ["run", "popen", "serve"] and ran[1][2] == start.NOWIN and ran[2] == ("serve", start.NOWIN), ran  # 터널·서버 모두 창 없이
print("PASS: 분리 실행 — 부모는 분리 자식을 띄우고 프로젝트 화면만 열며, 자식은 다시 분리하지 않고 창 없이 켠다")
# #123 결함 2: 터널 프로그램이 없으면 분리 자식을 띄우지 않고 이유를 말한다. 분리 자식이 곧 죽으면 "켰다" 대신 실패와 마지막 기록을 돌려준다
_tool = start.HERE / "tools" / "cloudflared.exe"; _tool.unlink(); cfg_with(); ran.clear()
try:
    quiet(["--background"]); raise AssertionError("cloudflared.exe가 없으면 켜지 않는다")
except SystemExit as e:
    assert "cloudflared.exe" in str(e) and "\n" not in str(e), e
assert not any(r[0] == "popen" for r in ran), ran
_tool.write_bytes(b"")
class DeadProc(DetProc):
    def __init__(self, cmd, env=None, **k):
        super().__init__(cmd, env, **k)
        (hs / "s1" / "tunnel.log").write_text("시작 줄\nERR 가짜 실패 줄 eyJ" + "a" * 30 + "\n", encoding="utf-8")  # 자식이 죽기 전에 남긴 기록
    def poll(self): return 1
start.subprocess.Popen = DeadProc; browsed.clear()
try:
    quiet(["--background"]); raise AssertionError("분리 자식이 곧 죽으면 실패로 답한다")
except SystemExit as e:
    assert "켜지 못했다" in str(e) and "가짜 실패 줄" in str(e) and "\n" not in str(e) and "eyJ" not in str(e) and browsed == [], e
start.subprocess.Popen = DetProc; (hs / "s1" / "tunnel.log").unlink()
print("PASS: #123 결함 2 — 터널 프로그램이 없거나 분리 자식이 곧 죽으면 켰다고 하지 않고 이유를 말한다")
# 런처용: 감독 pid 파일(켜는 동안만), --stop
pf = hs / "s1" / start.PIDFILE; seen = []
SERVE[0] = lambda cmd, env=None, **k: (seen.append(pf.exists() and pf.read_text() == str(os.getpid())) or 0)
assert quiet(["--background", "--detached"]) == 0 and seen == [True] and not pf.exists(), (seen, pf.exists())
killed = []; real_pn, real_kt = start._proc_name, start._kill_tree
start._kill_tree = lambda pid: (killed.append(pid), busy.__setitem__(0, False))
start._proc_name = lambda pid: "beot.exe"; busy[0] = True; pf.write_text("4242")
assert quiet(["--stop"]) == 0 and killed == [4242] and not pf.exists(), (killed, pf.exists())
start._proc_name = lambda pid: "chrome.exe"; killed.clear(); pf.write_text("4242")
assert quiet(["--stop"]) == 1 and killed == [] and not pf.exists()  # 번호가 다른 프로그램에 넘어갔으면 끝내지 않는다
busy[0] = False; assert quiet(["--stop"]) == 0 and killed == []  # 켜진 프로젝트가 없다
_rr0, start.room_running, ran[:] = start.room_running, lambda d: True, []  # D6: 이미 켜진 프로젝트(포트 검사 뒤 경쟁으로 들어온 두 번째 감시)
pf.write_text("4242"); SERVE[0] = lambda cmd, env=None, **k: (ran.append("serve") or 0)
assert quiet(["--background", "--detached"]) == 0 and ran == [] and pf.read_text() == "4242" and "이미 켜져 있어" in (hs / "s1" / "server.log").read_text(encoding="utf-8"), ran
start.room_running = _rr0; pf.unlink()
# 1.2.4 D4: 포트가 닫혀 있는데 다른 감시가 있으면(끝나는 중) 분리 자식은 4로 끝나고, 부모는 "켰다" 대신 안내를 낸다
_rr0, _cp0, ran[:] = start.room_running, start.claim_pidfile, []
start.room_running, start.claim_pidfile = (lambda d: False), (lambda d: False)
assert quiet(["--background", "--detached"]) == start.CLAIM_REFUSED == 4 and ran == [], ran
class RefusedProc(DetProc):
    def poll(self): return 4  # 분리 자식(터널 갈래가 아닌 start --detached)만 쓴다
start.subprocess.Popen = RefusedProc; browsed.clear()
try:
    quiet(["--background"]); raise AssertionError("분리 자식이 거부되면 켰다고 하지 않는다")
except SystemExit as e:
    assert "켜는 중이거나 끝나는 중" in str(e) and "\n" not in str(e) and browsed == [], e
start.subprocess.Popen, start.room_running, start.claim_pidfile = DetProc, _rr0, _cp0
print("PASS: D4 — 감시가 끝나는 중에 누른 [켜기]는 4로 끝나고 부모가 이유를 말한다")
start._proc_name, start._kill_tree = real_pn, real_kt
print("PASS: 런처용 — pid 파일은 켜진 동안만, --stop은 벗 프로세스만 끝낸다")
# #5 이 프로젝트는 꺼져 있고 포트 8780은 다른 프로젝트가 쓰는 경우: 이 프로젝트 기준으로 "켜진 프로젝트가 없다"(성공 0)
busy[0] = True; _b = io.StringIO()
with contextlib.redirect_stdout(_b):
    assert start.main(["--home", str(hs), "--stop"]) == 0
assert "켜진 프로젝트가 없다" in _b.getvalue() and "이 프로젝트는 그대로 꺼져 있다" in _b.getvalue() and "벗이 켠 프로젝트가 아니다" not in _b.getvalue(), _b.getvalue()
busy[0] = False
print("PASS: #5 이 프로젝트 기준 --stop 문구")
# --open-ui: 이 프로젝트가 켜져 있을 때만 로그인 화면(/ui)을 연다(M0a-14: 로그인 링크는 지웠다)
class TkRun:
    def __init__(self, rc, out): self.returncode, self.stdout = rc, out
_runs, _real_run, _real_rr, _real_open = [], start.subprocess.run, start.room_running, start.open_url
_opened = []; start.open_url = _opened.append
start.room_running = lambda d: False
_b = io.StringIO()
with contextlib.redirect_stdout(_b):
    assert start.main(["--home", str(hs), "--open-ui"]) == 1
assert _opened == [] and "켜져 있지 않다" in _b.getvalue(), (_opened, _b.getvalue())
start.room_running = lambda d: True
start.subprocess.run = lambda cmd, **k: (_runs.append(cmd) or TkRun(0, ""))
assert quiet(["--open-ui"]) == 0 and _opened[-1].endswith("/ui") and _runs == [], (_opened, _runs)
for gone in (["--ui-url"], ["--open-ui", "--view", "members"]):  # 지운 인자
    with contextlib.redirect_stderr(io.StringIO()):
        try:
            quiet(gone); raise AssertionError(gone)
        except SystemExit:
            pass
# M0a-10 · 11 --owner-password: 켜진 프로젝트에서도 server set-password … --stdin --if-unset 을 표준 입력과 함께 부른다(비밀번호는 인수에 없다)
_pw_runs = []
start.subprocess.run = lambda cmd, **k: (_pw_runs.append((cmd, k.get("input"), k.get("env", {}).get("ROOM_DB"))) or TkRun(0, "바꿨다"))
_real_stdin, start.sys.stdin = start.sys.stdin, io.StringIO("owner-secret-1\n")
busy[0] = True  # 프로젝트가 켜져 있어도 "이미 켜져 있다"로 멈추지 않는다
try:
    assert quiet(["--owner-password"]) == 0, _pw_runs
finally:
    start.sys.stdin, busy[0] = _real_stdin, False
assert _pw_runs[-1][0][-5:] == ["server", "set-password", "alice", "--stdin", "--if-unset"] and _pw_runs[-1][1] == "owner-secret-1\n" \
    and _pw_runs[-1][2].endswith("room.db") and not any("owner-secret-1" in str(x) for x in _pw_runs[-1][0]), _pw_runs
start.subprocess.run, start.room_running, start.open_url = _real_run, _real_rr, _real_open
print("PASS: --open-ui — 꺼진 프로젝트는 안 열고 켜진 프로젝트는 로그인 화면, --ui-url · login-ticket 은 없다, --owner-password 는 표준 입력으로")
# 프로젝트 닫기는 종료 코드가 아니라 표지(close.request)로 안다: 서버가 신호로 죽어도 3을 낼 수 있어서 코드 3만으로 프로젝트를 닫으면 리더가 누르지 않았는데 닫힌다
_real_rwr, start.run_with_restart = start.run_with_restart, lambda run, d, **kw: run()  # 재시작은 test_restart.py가 본다. 여기서는 서버 1회의 종료 코드만 본다(D5로 반복 꺼짐에 포기하지 않는다)
CR = hs / "s1" / start.CLOSE_REQ
def marker_call(rc, ts=None, by="server", before=False):
    """서버가 rc로 끝나며(프로젝트 닫기를 눌렀다면 그 전에) 표지를 쓰는 것을 흉내 낸다. before=True면 서버를 켜기 전에 있던 옛 표지"""
    def call(cmd, env=None, **k):
        assert env["ROOM_CLOSE_FILE"] == str(CR), env  # 서버가 표지를 쓸 경로를 받는다
        if ts is not None:
            CR.write_text(json.dumps({"ts": time.time() + ts, "by": by}), encoding="utf-8")
        return rc
    return call
def closed_after(rc, **kw):
    cfg_with(); wlog.clear(); SERVE[0] = marker_call(rc, **kw)
    if kw.get("before"):
        CR.write_text(json.dumps({"ts": time.time(), "by": "server"}), encoding="utf-8")
    ret = quiet([]); c = json.loads((hs / "s1" / start.CONFIG).read_text(encoding="utf-8"))
    assert (("DELETE", "/api/rooms/amber-river-moss-123") in wlog) == ("room_code" not in c), (wlog, c)
    return ret, ("room_code" not in c), CR.exists()
for rc in (0, 1, 3, -9, 149, 0xC0000005):  # 표지가 없으면 어떤 종료 코드로도(3 포함) 닫지 않고, 코드 그대로 돌려준다
    assert closed_after(rc) == (rc, False, False), rc
    assert "예기치 않게" in (hs / "s1" / "server.log").read_text(encoding="utf-8").splitlines()[-1] or rc == 0
for rc in (0, 3, 1):  # 리더가 누른 표지가 최근이면 종료 코드와 상관없이 닫고 표지를 지운다
    assert closed_after(rc, ts=-5) == (0, True, False), rc
assert closed_after(3, ts=-(start.CLOSE_FRESH + 30)) == (3, False, False)  # 오래된 표지(서버가 끝난 뒤 2분 넘게 지난 것으로 본다)는 무시하고 지운다
assert closed_after(3, before=True) == (3, False, False)  # 서버를 켜기 전에 있던 옛 표지는 켤 때 지워서 이번 종료와 섞이지 않는다
cfg_with(); wlog.clear(); SERVE[0] = marker_call(0, ts=-1); CR.write_text("{깨짐"); CR.unlink()
for bad in ("{깨짐", json.dumps({"ts": "어제"}), json.dumps([1]), json.dumps({"by": "x"})):
    SERVE[0] = lambda cmd, env=None, bad=bad, **k: (CR.write_text(bad, encoding="utf-8"), 3)[1]
    cfg_with(); wlog.clear(); _r = quiet([]); assert _r == 3 and not any(w[0] == "DELETE" for w in wlog), (bad, _r, wlog)  # 표지 내용이 이상하면 닫지 않는다
    CR.unlink(missing_ok=True)
cfg_with(); wlog.clear(); SERVE[0] = marker_call(3, ts=-1)  # 서버장 없이 이 PC에서만 쓰는 프로젝트면 닫을 Worker 프로젝트가 없다: 서버만 끝내고 정상(0)이다
c = json.loads((hs / "s1" / start.CONFIG).read_text(encoding="utf-8")); c_full = dict(c); [c.pop(k) for k in ("server", "room_code", "tunnel", "public_host")]; (hs / "s1" / start.CONFIG).write_text(json.dumps(c), encoding="utf-8")
assert quiet([]) == 0 and not any(w[0] == "DELETE" for w in wlog) and not CR.exists() and "서버만 끝낸다" in (hs / "s1" / "server.log").read_text(encoding="utf-8")
(hs / "s1" / start.CONFIG).write_text(json.dumps(c_full), encoding="utf-8"); cfg_with(); CR.write_text(json.dumps({"ts": time.time(), "by": "tray"}), encoding="utf-8"); wlog.clear()  # 앱의 --close 는 감시와 따로: 바로 닫고 남은 표지도 치운다
assert quiet(["--close"]) == 0 and ("DELETE", "/api/rooms/amber-river-moss-123") in wlog and not CR.exists()
print("PASS: 프로젝트 닫기 표지 — 표지가 최근일 때만 Worker 프로젝트 닫기, 종료 코드 3·신호는 닫지 않는다(예기치 않은 종료로 기록), 옛·깨진 표지는 무시, --close 는 표지도 치운다")
# server.log: 분리 자식은 서버 출력을 server.log에 덧붙이고, 감시가 종료 사유를 남긴다(비밀값은 가린다)
slog = hs / "s1" / "server.log"; slog.unlink(missing_ok=True)
_calls = []
def fake_call(rc):
    def call(cmd, env=None, **k):
        _calls.append(k); k["stdout"].write("서버 출력 줄\n") if k.get("stdout") else None
        return rc
    return call
for rc, want in ((0, "끝났다(종료 코드 0)"), (-9, "예기치 않게 꺼졌다(신호 9로 종료)"), (149, "종료 신호로 종료(신호 21)"), (0xC0000005, "0xC0000005"), (7, "종료 코드 7")):
    cfg_with(); _calls.clear(); SERVE[0] = fake_call(rc)
    assert quiet(["--background", "--detached"]) == (0 if rc == 0 else rc)
    txt = slog.read_text(encoding="utf-8")
    assert want in txt and "[감시] 감시 시작" in txt and "서버 출력 줄" in txt, (rc, txt)
    assert (rc == 0) == ("예기치 않게" not in txt.splitlines()[-1]), txt
    assert _calls[-1]["stdout"].name == str(slog) and _calls[-1]["stderr"] == subprocess.STDOUT, _calls
    assert not [c for c in hs.glob("s1/*") if c.name.startswith("server.log.")]
    slog.unlink()
cfg_with(); _calls.clear(); quiet(["--no-browser"])  # 터미널에서 직접 켠 프로젝트: 출력은 창에 그대로 보이고 파일로 돌리지 않는다
assert "stdout" not in _calls[-1] if _calls else True
start.run_with_restart = _real_rwr
_leak = "ws_" + "a" * 32; start.log_note(hs / "s1", f"x #k={'tk_' + 'b' * 32} {_leak} {HT} ghp_{'G' * 30} y")
last = slog.read_text(encoding="utf-8").splitlines()[-1]
assert last.endswith("x <숨김> <숨김> <숨김> <숨김> y") and "tk_" not in last and HT not in last and "ghp_" not in last, last
slog.write_bytes(b"x" * (start.LOG_MAX + 1)); start.rotate_log(slog)
assert not slog.exists() and (hs / "s1" / "server.log.1").stat().st_size == start.LOG_MAX + 1
slog.write_text("작다"); start.rotate_log(slog); assert slog.read_text() == "작다"
(hs / "s1" / "server.log.1").unlink(); slog.unlink()
start.rotate_log(hs / "s1" / "없는파일")  # 없어도 오류 없이 지나간다
print("PASS: server.log — 분리 자식의 서버 출력·종료 사유(코드·신호·시각)를 덧붙이고, 비밀값은 가리고, 5MB 넘으면 .1 로 돌린다")
cfg_with(login_ask=None); c = json.loads((hs / "s1" / start.CONFIG).read_text(encoding="utf-8")); c["login_ask"] = None
(hs / "s1" / start.CONFIG).write_text(json.dumps(c), encoding="utf-8")
SERVE[0] = lambda cmd, env=None, **k: 0
asked.clear(); quiet([]); quiet([])
assert asked == ["s1"] and regs == {} and json.loads((hs / "s1" / start.CONFIG).read_text(encoding="utf-8"))["login_ask"] is False, (asked, regs)  # 아니요: 한 번만 묻고 등록 안 함
c["login_ask"] = None; (hs / "s1" / start.CONFIG).write_text(json.dumps(c), encoding="utf-8")
_pf, _pp = start.paths.env_prefix, start.paths.PORTABLE
start.paths.PORTABLE, start.paths.env_prefix = hs / "pdata", lambda: "BEOT_"  # 비밀 이름은 그대로 두고 포터블 판정만 켠다
asked.clear(); quiet([])
start.paths.PORTABLE, start.paths.env_prefix = _pp, _pf
assert asked == [] and regs == {}, asked  # 포터블은 등록하지 못하므로 묻지 않는다(1.1.8 묶음 검토)
c["login_ask"] = None; (hs / "s1" / start.CONFIG).write_text(json.dumps(c), encoding="utf-8"); login_yes[0] = True
quiet([])
reg = regs.get("Beot_s1", "")
assert "--ask" in reg and "--room s1" in reg and "ghp_" not in reg and HT not in reg, regs
assert quiet(["--no-ask-at-login"]) == 0 and regs == {}
assert quiet(["--ask-at-login"]) == 0 and "Beot_s1" in regs
print("PASS: 로그인 때 묻기 — 처음 한 번만 묻고, 예일 때만 등록, 끄기·다시 켜기, 값에 비밀값 없음")
ran.clear(); start.subprocess.Popen = DetProc
start.confirm_start = lambda room: False
assert quiet(["--ask"]) == 0 and ran == []
start.confirm_start = lambda room: True; cfg_with()
assert quiet(["--ask"]) == 0 and len([r for r in ran if r[0] == "popen" and "--detached" in r[1]]) == 1, ran
busy[0] = True; ran.clear(); start.confirm_start = lambda room: 1 / 0
assert quiet(["--ask"]) == 0 and ran == []  # 이미 켜져 있으면 묻지 않는다
busy[0] = False
s1_cfg = (hs / "s1" / start.CONFIG).read_text(encoding="utf-8")
noted = []; start.notify_no_git = lambda: noted.append(1); start.confirm_start = lambda room: 1 / 0; cfg_with(git="none")
assert quiet(["--ask"]) == 2 and noted == [1] and ran == []  # git 없는 프로젝트는 묻지 않고 창으로 알린다
(hs / "s1" / start.CONFIG).write_text(s1_cfg, encoding="utf-8")
print("PASS: --ask — 아니요면 아무것도 안 하고, 예면 분리 실행, 이미 켜져 있으면 묻지 않는다")
start.subprocess.Popen = FakeProc
subprocess.run, subprocess.Popen, subprocess.call = _orig_sub
importlib.reload(start)  # 아래 실제 실행 시험은 진짜 하위 프로세스를 쓴다

# 실제 실행: 로컬 보관 프로젝트(시험용). 서버가 켜지고 리더가 만들어지고, 두 번째 실행은 리더를 다시 만들지 않는다
h2 = Path(tempfile.mkdtemp()); (h2 / "t1").mkdir()
def _free(p):
    with __import__("socket").socket() as _s:
        try:
            _s.bind(("127.0.0.1", p))
            return True
        except OSError:
            return False


# 프로젝트 포트는 8780~8799만 받는다. 다른 프로그램·같은 PC에서 동시에 도는 다른 시험이 쓸 수 있어 빈 것을 무작위로 고른다(8780은 실제 프로젝트가 쓸 수 있어 뺀다)
PORT2 = __import__("random").choice([p for p in range(8781, 8800) if _free(p)])
CFG2 = dict(room="t1", owner="alice", git="local", login_ask=False, port=PORT2, project=f"q{os.getpid()}")  # project: 응답한 서버가 이 시험의 것인지 /api/info로 가린다
(h2 / "t1" / start.CONFIG).write_text(json.dumps(CFG2), encoding="utf-8")


RUN_LOG = h2 / "run.log"  # 읽지 않는 PIPE는 버퍼가 차면 서버가 쓰다 멈춘다(흔들림 원인 후보). 파일로 받아 실패 때 보인다


def run_once():
    for _ in range(20):  # 앞 실행을 강제로 끝낸 뒤 포트가 풀리기 전에 켜면 서버가 몇 분을 기다린다(run_with_restart)
        if _free(PORT2):
            break
        time.sleep(0.5)
    else:
        raise AssertionError(f"포트 {PORT2}를 다른 프로그램이 잡았다")
    with open(RUN_LOG, "a", encoding="utf-8") as log:
        pr = subprocess.Popen([sys.executable, "-m", "beot", "start", "--home", str(h2), "--no-browser"], stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
    try:
        for _ in range(40):
            if start._is_this_room(f"http://127.0.0.1:{PORT2}", CFG2, 2):  # 남의 서버가 같은 포트에서 200을 줘도 통과시키지 않는다
                try:
                    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(f"http://127.0.0.1:{PORT2}/ui", timeout=2) as r:
                        return r.status == 200
                except OSError:  # 켜지는 중의 연결 끊김(WinError 10053 등)은 다시 시도한다
                    pass
            time.sleep(1)
        return False
    finally:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(pr.pid)], capture_output=True)
        pr.wait()


def run_log():
    return RUN_LOG.read_text(encoding="utf-8", errors="replace")[-2000:]


assert run_once(), "서버가 켜지지 않았다\n" + run_log()
c = json.loads((h2 / "t1" / start.CONFIG).read_text(encoding="utf-8"))
assert c.get("initialized") is True and (h2 / "t1" / "room.db").exists(), c
assert run_once(), "두 번째 실행(리더 다시 만들지 않음)도 켜진다\n" + run_log()
# 고아 터널: 부모가 없는 우리 cloudflared만 끝낸다. 가짜 프로세스 목록만 쓴다(이 PC의 프로세스는 건드리지 않는다)
OUR = str(start.HERE / "tools" / "cloudflared.exe")
real_lc, real_pn, real_kt = start._list_cloudflared, start._proc_name, start._kill_tree
alive, killed = {900: "beot-cli.exe", 901: "cmd.exe", 10: "cloudflared.exe"}, []  # 부모로 살아 있는 프로세스 + 끄기 직전에 이름을 다시 보는 터널(1.2.4 A2)
start._proc_name = lambda pid: alive.get(pid)
start._kill_tree = killed.append
start._list_cloudflared = lambda: [(10, 800, OUR), (11, 900, OUR), (12, 800, r"C:\Users\me\cf\cloudflared.exe"), (13, 901, OUR), (14, 800, None)]
lg = Path(tempfile.mkdtemp()) / "cleanup.log"
msg = start.cleanup_orphan_tunnels(lg)
assert killed == [10], killed  # 부모가 죽은 우리 것만. 부모가 산 것·다른 경로·경로를 모르는 것은 그대로
assert "1개를 정리했다" in msg and "출처를 알 수 없는 cloudflared 1개" in msg, msg
log = lg.read_text(encoding="utf-8")
assert "pid=10" in log and OUR in log and "pid=14" in log and "정리 안 함" in log and "pid=12" not in log and "pid=11" not in log, log
start._list_cloudflared = lambda: [(11, 900, OUR), (12, 800, r"C:\Users\me\cf\cloudflared.exe")]
killed.clear(); lg.unlink()
assert start.cleanup_orphan_tunnels(lg) is None and killed == [] and not lg.exists()  # 정리할 것이 없으면 알림도 로그도 없다
start._list_cloudflared, start._proc_name, start._kill_tree = real_lc, real_pn, real_kt
if os.name == "nt":  # 프로세스 목록 해석: 깨진 줄·부모 없음(0)·경로 없음을 견딘다
    real_run = start.subprocess.run
    start.subprocess.run = lambda cmd, **k: Out("10|800|C:\\x\\cloudflared.exe\r\n11|0|\r\n깨진 줄\r\n|1|x\r\n")
    assert start._list_cloudflared() == [(10, 800, "C:\\x\\cloudflared.exe"), (11, 0, None)]
    start.subprocess.run = lambda cmd, **k: (_ for _ in ()).throw(OSError("powershell 없음"))
    assert start._list_cloudflared() == []  # 목록을 못 얻으면 정리하지 않는다
    start.subprocess.run = real_run
print("PASS: 고아 터널 — 부모가 없는 우리 cloudflared만 끝내고 기록, 다른 경로·부모가 산 것은 그대로, 경로 불명은 알리기만")
# ROOM_GIT=local 프로젝트는 켜기 전에 git을 점검한다. 가짜 subprocess.run만 쓴다. --dry-run은 점검까지만 하고 아무것도 켜지 않는다
real_run, git_calls, git_rc = start.subprocess.run, [], [0]
def fake_git(cmd, **k):
    git_calls.append(cmd)
    if git_rc[0] is None:
        raise FileNotFoundError("git")
    return type("R", (), {"returncode": git_rc[0], "stdout": "", "stderr": ""})()
start.subprocess.run = fake_git
hg = Path(tempfile.mkdtemp())
def room_cfg(name, git):
    (hg / name).mkdir(); (hg / name / start.CONFIG).write_text(json.dumps(dict(room=name, owner="alice", git=git, login_ask=False)), encoding="utf-8")
room_cfg("loc", "local"); room_cfg("non", "none")
def dry(room):
    with contextlib.redirect_stdout(io.StringIO()):
        return start.main(["--home", str(hg), "--room", room, "--dry-run"])
for rc in (None, 1):  # git이 없다(실행 실패) / git이 오류로 끝난다
    git_rc[0] = rc; git_calls.clear()
    try:
        dry("loc")
        raise AssertionError("git이 없으면 켜지 않는다")
    except SystemExit as e:
        assert "git이 필요하다" in str(e) and "winget install --id Git.Git" in str(e) and "다시 켠다" in str(e), e
    assert git_calls == [["git", "--version"]], git_calls
git_rc[0] = 0; git_calls.clear()
assert dry("loc") == 0 and git_calls == [["git", "--version"]]  # git이 있으면 그대로 진행
git_rc[0] = None; git_calls.clear(); _pops = []
_real_popen, start.subprocess.Popen = start.subprocess.Popen, lambda *a, **k: _pops.append(a) or 1 / 0
try:  # M1-5 · A6: git 없는 프로젝트는 켜기 직전에 멈추고 저장소 연결을 안내한다. 프로젝트 서버 프로세스는 생기지 않는다
    dry("non")
    raise AssertionError("git 없는 프로젝트는 켜지 않는다")
except SystemExit as e:
    assert str(e) == start.NO_GIT_MSG and "ROOM_GIT=local" in str(e) and git_calls == [] and _pops == [], (e, git_calls)
with contextlib.redirect_stdout(io.StringIO()):
    assert start.main(["--home", str(hg), "--room", "non", "--stop"]) == 0  # 끄기는 된다
start.subprocess.Popen = _real_popen
start.subprocess.run = real_run
print("PASS: git 점검 — local 프로젝트는 git이 없으면 안내하고 멈추고, none 프로젝트는 켜지 않고 안내한다(--stop은 된다)")
# 외부 연결: --connect / --connect-off / build_env / mask
import secrets as _secrets
CT = _secrets.token_urlsafe(24)  # 시험 안에서 만든 연결 토큰
store, fail = {}, [False]
start.persist_secret = lambda n, v: (not fail[0]) and (store.__setitem__(n, v) or True)  # 덮어쓰고, 실패를 흉내 낸다
start.read_secret = lambda n: store.get(n)
hc = Path(tempfile.mkdtemp())
(hc / "c1").mkdir()
(hc / "c1" / start.CONFIG).write_text(json.dumps({"room": "c1", "owner": "alice", "git": "none", "port": 8791}), encoding="utf-8")
ccfg = lambda: json.loads((hc / "c1" / start.CONFIG).read_text(encoding="utf-8"))


def conn_main(args, ans, secs):
    global answers, secrets_in
    answers, secrets_in = iter(ans), iter(secs)
    builtins.input = lambda prompt="": next(answers)
    getpass.getpass = lambda prompt="": next(secrets_in)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = start.main(["--home", str(hc), "--room", "c1"] + args)
    return rc, buf.getvalue()


busy[0] = True  # 방이 켜져 있어도 된다
rc, out = conn_main(["--connect", "fake"], ["http://127.0.0.1:8766/api/", "loops", ""], ["short", CT])
assert rc == 0 and ccfg()["connections"] == {"fake": {"title": "fake", "url": "http://127.0.0.1:8766/api", "start": "loops"}}, ccfg()
assert store["BEOT_CONNECT_FAKE_C1"] == CT and CT not in (hc / "c1" / start.CONFIG).read_text(encoding="utf-8") and CT not in out
rc, _ = conn_main(["--connect", "fake"], ["http://127.0.0.1:8767", "loops", "가짜"], [CT + "x"])
assert ccfg()["connections"]["fake"] == {"title": "가짜", "url": "http://127.0.0.1:8767", "start": "loops"} and store["BEOT_CONNECT_FAKE_C1"] == CT + "x", "같은 이름은 덮어쓴다"
busy[0] = False
before = ccfg()
rc, out = conn_main(["--connect", "two", "--dry-run"], ["http://127.0.0.1:8768", "loops", ""], [CT])
assert rc == 0 and ccfg() == before and "BEOT_CONNECT_TWO_C1" not in store and CT not in out and "<숨김>" in out, "--dry-run은 저장하지 않고 토큰을 숨긴다"
fail[0] = True
try:
    conn_main(["--connect", "two"], ["http://127.0.0.1:8768", "loops", ""], [CT])
    raise AssertionError("저장 실패면 끝낸다")
except SystemExit:
    pass
fail[0] = False
assert ccfg() == before, "토큰 저장에 실패하면 설정을 저장하지 않는다"
for bad_args, ans in ((["--connect", "Bad!"], []), (["--connect", "x"], ["http://10.0.0.1:1", "loops", ""])):
    try:
        conn_main(bad_args, ans, [CT])
        raise AssertionError(bad_args)
    except SystemExit as e:
        assert CT not in str(e)
assert ccfg() == before
for args in (["--connect", "a", "--connect-off", "a"], ["--connect-off", "nope"]):
    try:
        conn_main(args, [], [])
        raise AssertionError(args)
    except SystemExit:
        pass
try:
    start.main(["--home", str(Path(tempfile.mkdtemp())), "--room", "zz", "--connect", "fake"])
    raise AssertionError("방 설정이 없으면 끝낸다")
except SystemExit as e:
    assert "먼저 프로젝트를 만든다" in str(e)
# 켜는 환경: 토큰이 있는 연결만 넘기고, 깨진 설정을 견딘다
env_c = start.build_env({**ok, "connections": {**ccfg()["connections"], "nok": {"url": "x", "start": "s"}, "bad": 3}}, {"github": SECRET_G, "connect": {"fake": CT}}, "/d")
assert json.loads(env_c["ROOM_CONNECTIONS"]) == {"fake": {"title": "가짜", "url": "http://127.0.0.1:8767", "start": "loops", "token": CT}}
for broken in ({**ok, "connections": [1]}, {**ok, "connections": "x"}, ok):
    assert "ROOM_CONNECTIONS" not in start.build_env(broken, {"github": SECRET_G}, "/d")
assert start.mask(env_c)["ROOM_CONNECTIONS"] == "<숨김>" and CT not in json.dumps(start.mask(env_c))
rc, out = conn_main(["--connect-off", "fake"], [], [])
assert rc == 0 and ccfg()["connections"] == {} and store["BEOT_CONNECT_FAKE_C1"] == "", "--connect-off는 지우고 토큰을 빈 값으로 저장한다"
print("PASS: 외부 연결 연결 — 등록·덮어쓰기·dry-run·저장 실패·지우기·build_env·mask")
print("OK: start 검사 통과")
