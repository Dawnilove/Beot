"""앱 화면(beot app) 시험. 서버(Worker) 응답은 가짜다. 실행: python tests\test_app.py"""
import _path  # noqa: F401
import http.client
import json
import tempfile
import threading
import time
from pathlib import Path

from beot import app, owner

calls = []
state = {"accounts": {"kim": "password-1"}, "version": (200, {"latest": None})}


def fake_http(method, url, headers=None, data=None, timeout=60):
    calls.append((method, url, headers or {}, data))
    path = url.split("example.com", 1)[1]
    b = json.loads(data) if data else {}
    if path == "/api/version":
        return state["version"]
    if path == "/api/account/login":
        ok = state["accounts"].get(b["nick"]) == b["password"]
        return (200, {"token": "ws_" + "a" * 32, "nick": b["nick"], "kind": "host", "name": b["nick"]}) if ok else (401, {"error": "닉네임 또는 비밀번호가 올바르지 않다"})
    if path == "/api/account/register":
        if b["key"] != "bh_" + "b" * 32:
            return 401, {"error": "리더 열쇠 또는 서버장 관리 토큰이 올바르지 않다"}
        state["accounts"][b["nick"]] = b["password"]
        return 200, {"token": "ws_" + "c" * 32, "nick": b["nick"], "kind": "host", "name": b["nick"]}
    if path == "/api/account/logout":
        return 200, {"ok": True}
    if path == "/api/rooms":
        if (headers or {}).get("Authorization") != "Bearer " + "ws_" + "a" * 32 and (headers or {}).get("Authorization") != "Bearer " + "ws_" + "c" * 32:
            return 401, {"error": "권한 없음"}
        return 200, {"name": "kim", "max_rooms": 2, "rooms": []}
    raise AssertionError("예상 밖 호출 " + path)


owner.http = fake_http
n = 0


def check(name, ok):
    global n
    n += 1
    print(("PASS " if ok else "FAIL ") + name)
    if not ok:
        raise SystemExit(f"FAIL: {name}")


home = Path(tempfile.mkdtemp())
c = app.Controller(home)
check("처음에는 서버도 로그인도 없다", c.do_state({}) == {"domain": None, "signed_in": False, "nick": None, "kind": None, "last_nick": None})
check("프로필이 없으면 만들어야 한다", c.do_profile_state({}) == {"exists": False, "nick": None, "unlocked": False})
check("프로필 닉네임·비밀번호 검사", all("error" in c.do_profile_create(x) for x in (
    {"nick": "a", "password": "password-1"}, {"nick": "-bad", "password": "password-1"}, {"nick": "x" * 11, "password": "password-1"},
    {"nick": "kim", "password": "short"}, {"nick": "kimkim12", "password": "kimkim12"})) and not (home / "profile.json").exists())
check("프로필을 만들면 잠금이 풀린 상태다", c.do_profile_create({"nick": "dawni", "password": "password-1"}) == {"exists": True, "nick": "dawni", "unlocked": True})
pf = (home / "profile.json").read_text(encoding="utf-8")
check("파일에는 닉네임과 해시만 있고 비밀번호 글자가 없다", "password-1" not in pf and set(json.loads(pf)) == {"nick", "salt", "hash"})
check("이미 있으면 다시 만들지 않는다", "이미 있다" in c.do_profile_create({"nick": "other", "password": "password-1"})["error"])
c2 = app.Controller(home)
check("다시 열면 잠겨 있다(비밀번호는 메모리에만 있다)", c2.do_profile_state({}) == {"exists": True, "nick": "dawni", "unlocked": False} and c2.profile_pw is None)
check("틀린 비밀번호는 거부한다", "올바르지 않다" in c2.do_profile_login({"password": "wrong-pass"})["error"] and not c2.profile_pw)
check("맞는 비밀번호로 풀린다", c2.do_profile_login({"password": "password-1"})["unlocked"] and c2.profile_pw == "password-1")
check("프로필 지우기는 프로필만 지운다", c2.do_profile_reset({}) == {"exists": False, "nick": None, "unlocked": False} and not (home / "profile.json").exists() and c2.profile_pw is None)
check("프로필 없이 로그인하면 안내", "먼저 만든다" in c2.do_profile_login({"password": "x"})["error"])
check("서버 주소 형식 검사", "error" in c.do_server({"domain": "not a domain"}) and not c.domain)
state["version"] = (200, {"x": 1})
check("벗 서버가 아니면 거부하고 저장하지 않는다", "벗 입구(서버장의 접속 창구)가 아니다" in c.do_server({"domain": "a.example.com"})["error"] and not (home / "app.json").exists())
state["version"] = (200, {"latest": None})
r = c.do_server({"domain": "https://A.example.com/"})
check("주소를 정리해 저장한다(https://·대문자·끝 /)", r["domain"] == "a.example.com" and json.loads((home / "app.json").read_text(encoding="utf-8")) == {"domain": "a.example.com"})
check("다시 열면 서버를 기억한다", app.Controller(home).domain == "a.example.com")
check("틀린 비밀번호는 오류", "올바르지 않다" in c.do_login({"nick": "kim", "password": "x"})["error"] and not c.token)
r = c.do_login({"nick": "kim", "password": "password-1"})
check("로그인하면 닉네임·종류가 보이고 파일에는 세션이 없다", r["signed_in"] and r["nick"] == "kim" and "ws_" not in (home / "app.json").read_text(encoding="utf-8"))
check("내 프로젝트 목록", c.do_rooms({})["max_rooms"] == 2)
c.do_logout({})
check("로그아웃하면 프로젝트 목록은 expired", c.do_rooms({}).get("expired") is True)
check("로그인 유지를 끄면 세션 파일이 없고 닉네임만 남는다", not (home / "session.dat").exists() and c.do_state({})["last_nick"] == "kim" and app.Controller(home).last_nick == "kim")
c.do_login({"nick": "kim", "password": "password-1", "remember": True})
sd = home / "session.dat"
check("로그인 유지: 세션 파일이 생기고 비밀번호·세션 글자가 그대로 들어 있지 않다", sd.exists() and b"password-1" not in sd.read_bytes() and b"ws_" not in sd.read_bytes())
c2 = app.Controller(home)
check("다시 열면 비밀번호 없이 로그인된 상태이고 프로젝트 목록을 받는다", c2.do_state({})["signed_in"] and c2.do_rooms({})["max_rooms"] == 2)
c2.do_logout({})
check("로그아웃하면 저장된 세션 파일이 지워지고 다시 열어도 로그아웃이다", not sd.exists() and not app.Controller(home).token)
c.do_login({"nick": "kim", "password": "password-1", "remember": True})
c3 = app.Controller(home); c3.token = "ws_expired"; c3._remember(True)
check("저장된 세션이 만료되면(401) 파일이 지워진다", app.Controller(home).do_rooms({}).get("expired") and not sd.exists())
check("틀린 초대 코드는 오류", "올바르지 않다" in c.do_register({"nick": "new", "password": "password-2", "code": "bh_bad"})["error"])
r = c.do_register({"nick": "new", "password": "password-2", "code": "bh_" + "b" * 32})
check("초대 코드로 계정을 만들면 로그인된다", r["signed_in"] and r["nick"] == "new")
c.token = "ws_expired"
r = c.do_rooms({})
check("세션이 끝나면(401) 로그인 상태가 풀린다", r.get("expired") and not c.token)
check("다른 서버로 바꾸면 로그인이 풀린다", c.do_login({"nick": "lee", "password": "password-1"}) and c.do_server({"domain": "b.example.com"})["signed_in"] is False)
check("서버 잊기", c.do_forget({})["domain"] is None and not (home / "app.json").exists())
check("서버 없이 로그인하면 오류", "입구를 먼저" in c.do_login({"nick": "a", "password": "b"})["error"])
c3 = app.Controller(Path(tempfile.mkdtemp()))
c3.domain = "a.example.com"
state["accounts"]["lee"] = "profile-pw-1"
check("프로필 비밀번호 재사용: 프로필이 잠겨 있으면 빈 비밀번호는 오류", "올바르지 않다" in c3.do_login({"nick": "lee", "password": "", "profile": True})["error"])
c3.do_profile_create({"nick": "leelee", "password": "profile-pw-1"})
check("비밀번호를 비우고 profile이면 프로필 비밀번호로 로그인한다", c3.do_login({"nick": "lee", "password": "", "profile": True})["signed_in"])
c3.do_logout({})
check("profile이 없으면 빈 비밀번호는 오류(프로필 값을 몰래 쓰지 않는다)", "올바르지 않다" in c3.do_login({"nick": "lee", "password": ""})["error"] and not c3.token)
check("직접 넣은 비밀번호가 프로필보다 먼저다", "올바르지 않다" in c3.do_login({"nick": "lee", "password": "other-pw-9", "profile": True})["error"])
r = c3.do_register({"nick": "leelee", "password": "", "profile": True, "code": "bh_" + "b" * 32})
check("계정 만들기도 프로필 비밀번호를 쓴다", r["signed_in"] and state["accounts"]["leelee"] == "profile-pw-1")
check("없는 동작", "error" in c.call("_x", {}) and "error" in c.call("nope", {}))
c.do_boom = lambda b: (_ for _ in ()).throw(ValueError("ws_" + "z" * 32))
r = c.call("boom", {})
log = (c.file.parent / "app.log").read_text(encoding="utf-8")
check("L1 앱 예외는 app.log에 남고(토큰은 가림) 화면에는 오류로 간다", "app.log" in r["error"] and "ValueError" in log and "boom" in log and "z" * 32 not in log)
del c.do_boom

# 3b: 서버 설치·서버장 계정·비밀번호 다시 정하기(설치 동작은 ownersetup.Controller 에 맡긴다)
class FakeOwner:
    domain = None
    prog = {"steps": [], "done": False, "error": None, "log": ""}
    reply = {}

    def call(self, action, b):
        calls_o.append((action, dict(b), self.domain))
        return self.prog if action == "progress" else self.reply.get(action, {"ok": True})


calls_o = []
c = app.Controller(Path(tempfile.mkdtemp()))
c.owner = FakeOwner()
check("verify·check·setup은 서버 설치 컨트롤러로 간다", [c.call(a, {"x": 1}) for a in ("verify", "check", "setup")] == [{"ok": True}] * 3 and [x[0] for x in calls_o] == ["verify", "check", "setup"])
c.owner.prog = {"steps": [], "done": True, "error": "Cloudflare 오류", "log": ""}
c.owner.domain = "a.example.com"
check("설치가 실패하면 서버를 정하지 않는다", c.call("progress", {})["error"] and c.domain is None)
c.owner.prog = {"steps": [], "done": True, "error": None, "log": "끝"}
c.call("progress", {})
check("설치가 끝나면 그 서버가 연결 서버가 되고 저장된다", c.domain == "a.example.com" and (c.file.read_text(encoding="utf-8") == '{"domain": "a.example.com"}'))
c.owner.reply["account"] = {"error": "이미 있는 닉네임이다"}
check("서버장 계정 오류는 그대로 보인다", c.call("owner_account", {"nick": "kim", "password": "password-1"})["error"] == "이미 있는 닉네임이다" and not c.token)
c.owner.reply["account"] = {"ok": True, "entry": "https://a.example.com"}
r = c.call("owner_account", {"nick": "kim", "password": "password-1"})
check("서버장 계정을 만들면 바로 로그인된다", r["signed_in"] and r["nick"] == "kim" and c.owner.domain == "a.example.com")
c.do_logout({})
c.do_profile_create({"nick": "ben", "password": "profile-pw-1"})
state["accounts"]["ben"] = "profile-pw-1"
r = c.call("owner_account", {"nick": "ben", "password": "", "profile": True})
check("서버장 계정: 비밀번호를 비우면 프로필 비밀번호로 만들고 로그인한다", calls_o[-1][0] == "account" and calls_o[-1][1]["password"] == "profile-pw-1" and r["signed_in"])
c.do_logout({})
c.owner.reply["reset"] = {"error": "서버장 관리 토큰이 없다"}
check("관리 토큰이 없으면 오류", "관리 토큰" in c.call("reset", {"password": "password-1"})["error"] and not c.token)
c.owner.reply["reset"] = {"ok": True, "nick": "kim"}
r = c.call("reset", {"password": "password-1"})
check("비밀번호를 다시 정하면 바로 로그인된다", r["signed_in"] and r["nick"] == "kim")
import webbrowser
opened = []
webbrowser.open = lambda u: opened.append(u)
check("토큰 만들기는 기본 브라우저로 연다", c.call("open_token", {})["ok"] and opened and opened[0].startswith("https://"))
check("서버 없이는 계정 만들기·비밀번호 다시 정하기가 안 된다", all("입구를 먼저" in app.Controller(Path(tempfile.mkdtemp())).call(a, {})["error"] for a in ("owner_account", "reset")))

# 3c: 이 PC의 프로젝트(만들기·켜기·끄기·닫기·열기). `beot start` 실행과 환경 변수 저장은 가짜다
saved, runs = {}, []


class Run:
    returncode, stdout, stderr = 0, "프로젝트를 켰다", ""


def fake_run(cmd, **kw):
    runs.append(cmd)
    return Run


real_run, real_ps, real_rr = app.subprocess.run, app.start.persist_secret, app.start.room_running
app.subprocess.run, app.start.room_running = fake_run, lambda d: Path(d).name == "alpha"
real_pb = app.start.port_busy
app.start.port_busy = lambda port=8780: False  # 이 PC에 켜진 실제 프로젝트가 있어도 시험이 흔들리지 않게
app.start.persist_secret = lambda n, v: saved.__setitem__(n, v) or True
try:
    hh = Path(tempfile.mkdtemp())
    c = app.Controller(Path(tempfile.mkdtemp()), host_home=hh)
    check("로그인하지 않으면 프로젝트를 못 만든다", c.do_room_new({"name": "alpha"}).get("expired") is True)
    c.domain, c.token, c.nick = "a.example.com", "ws_" + "a" * 32, "kim"
    check("프로젝트 이름 형식 검사", "프로젝트 이름" in c.do_room_new({"name": "bad name", "git": "local"})["error"] and not list(hh.iterdir()))
    check("GitHub 프로젝트는 토큰이 있어야 한다", "토큰" in c.do_room_new({"name": "alpha", "git": "github", "repo": "o/r", "github_token": "x"})["error"])
    r = c.do_room_new({"name": "alpha", "git": "local", "project": "proj"})
    cfg = json.loads((hh / "alpha" / "beot.config.json").read_text(encoding="utf-8"))
    check("프로젝트를 만들면 설정이 저장된다(비밀값 없음, 묻는 상자 끔, 첫 프로젝트는 포트 8780)", r["ok"] and cfg == {"room": "alpha", "owner": "kim", "git": "local", "server": "a.example.com", "login_ask": False, "port": 8780, "project": "proj"})
    check("리더 열쇠 자리에 로그인 세션이 저장된다", saved["BEOT_HOST_TOKEN_ALPHA"] == c.token and "ws_" not in json.dumps(cfg))
    check("바로 백그라운드로 켠다(브라우저 없이, 프로젝트 폴더 지정)", runs[-1][-7:] == ["start", "--room", "alpha", "--background", "--no-browser", "--home", str(hh)])
    check("같은 이름은 거부", "이미 있는" in c.do_room_new({"name": "alpha", "git": "local"})["error"])
    check("A6: git 없는 프로젝트는 새로 만들지 않는다", "github" in c.do_room_new({"name": "nogit", "git": "none"})["error"] and not (hh / "nogit").exists())
    r = c.do_room_new({"name": "beta", "git": "github", "repo": "o/r", "github_token": "g" * 30})
    check("GitHub 프로젝트: 저장소는 설정에, 토큰은 환경 변수에만", r["ok"] and saved["BEOT_GITHUB_TOKEN_BETA"] == "g" * 30 and json.loads((hh / "beta" / "beot.config.json").read_text(encoding="utf-8"))["repo"] == "o/r")
    check("프로젝트 목록은 켜짐 여부를 보인다", [(x["name"], x["on"]) for x in c.do_local_rooms({})["rooms"]] == [("alpha", True), ("beta", False)])
    for act, flag in (("room_close", "--close"), ("room_start", "--background")):  # room_open 은 명령을 부르지 않는다(M0a-9, 아래 (4))
        c.call(act, {"name": "alpha"})
        check(f"{act} 명령", flag in runs[-1] and "alpha" in runs[-1])
    c.call("room_stop", {"name": "alpha"})
    check("끄기는 로그인 없이도 된다", "--stop" in runs[-1])
    check("끄기도 이름 검사", "error" in c.do_room_stop({"name": "../x"}))
    c.domain = "other.example.com"
    check("다른 서버의 프로젝트는 켜지 않는다", "다른 입구" in c.do_room_start({"name": "alpha"})["error"])
    c.domain = "a.example.com"
    Run.returncode, Run.stderr = 1, "실패: 리더 열쇠가 없다"
    check("명령이 실패하면 마지막 줄을 오류로 보인다", c.do_room_start({"name": "alpha"})["error"] == "실패: 리더 열쇠가 없다")
    check("없는 프로젝트", "없는 프로젝트" in c.do_room_start({"name": "zzz"})["error"])
finally:
    app.start.port_busy = real_pb
    app.subprocess.run, app.start.persist_secret, app.start.room_running = real_run, real_ps, real_rr

# 3d: 서버장의 리더 초대·관리, 팀원 참여, 리더의 팀원 초대(멤버 화면)
adm_calls, join_runs = [], []


def fake_http2(method, url, headers=None, data=None, timeout=60):
    path = url.split("example.com", 1)[1]
    adm_calls.append((method, path, json.loads(data) if data else None))
    if path == "/api/admin/hosts" and method == "GET":
        return 200, {"hosts": [{"name": "kim", "rooms": 1, "max_rooms": 2, "revoked": False, "account": True, "self": True}]}
    if path == "/api/admin/hosts" and method == "POST":
        return 200, {"name": json.loads(data)["name"], "max_rooms": json.loads(data)["max_rooms"], "token": "bh_" + "d" * 32}
    if path.startswith("/api/admin/hosts/"):
        return (401, {"error": "권한 없음"}) if "expired" in (headers or {}).get("Authorization", "") else (200, {"revoked": 1})
    raise AssertionError(path)


real_http = owner.http
owner.http = fake_http2
try:
    c = app.Controller(Path(tempfile.mkdtemp()))
    c.domain = "a.example.com"
    check("로그인하지 않으면 리더 관리를 못 쓴다", c.do_host_list({}).get("expired") is True)
    c.token, c.nick, c.kind = "ws_" + "a" * 32, "bob", "host"
    check("서버장이 아니면 리더 관리를 못 쓰고 로그인은 유지된다", "서버장만" in c.do_host_list({})["error"] and c.token)
    c.kind = "admin"
    check("리더 목록", c.do_host_list({})["hosts"][0]["name"] == "kim")
    check("리더 초대 입력 검사", all("error" in c.do_host_invite({"name": n, "max": m}) for n, m in (("bad name", 2), ("ok", 0), ("ok", 21), ("", 2))))
    r = c.do_host_invite({"name": "lee", "max": 3})
    check("리더 초대: 열쇠는 이 응답에만, 서버에는 이름·프로젝트 수만 간다", r == {"name": "lee", "max": 3, "key": "bh_" + "d" * 32, "entry": "a.example.com"} and adm_calls[-1] == ("POST", "/api/admin/hosts", {"name": "lee", "max_rooms": 3}))
    c.do_host_revoke({"name": "lee"})
    c.do_host_unbind({"name": "lee"})
    check("폐기·계정 풀기 경로", adm_calls[-2][:2] == ("POST", "/api/admin/hosts/lee/revoke") and adm_calls[-1][:2] == ("POST", "/api/admin/hosts/lee/unbind"))
    check("이름 검사(경로 주입 방지)", "error" in c.do_host_revoke({"name": "../x"}) and "error" in c.do_host_unbind({"name": "a/b"}))
    c.token = "ws_expired"
    check("세션이 끝나면 로그인이 풀린다", c.do_host_revoke({"name": "lee"}).get("expired") and not c.token)
finally:
    owner.http = real_http

real_run = app.subprocess.run


class Run2:
    returncode, stdout, stderr = 0, "연결됨: kim (member)" + chr(10) + "작업 폴더: X", ""


join_envs = []


def fake_run2(cmd, **kw):
    join_runs.append((cmd, kw.get("env", {}).get("BEOT_INVITE")))
    join_envs.append(kw.get("env", {}))
    return Run2


app.subprocess.run = fake_run2
try:
    bh = Path(tempfile.mkdtemp())
    (bh / "proj" / ".git" / "beot").mkdir(parents=True)
    (bh / "proj" / ".git" / "beot" / "room.json").write_text(json.dumps({"room_url": "https://r-0123456789.a.example.com"}), encoding="utf-8")
    (bh / "host" / "x").mkdir(parents=True)
    c = app.Controller(bh / "app", beot_home=bh)
    check("들어온 프로젝트 목록(작업 폴더의 프로젝트 정보로 찾는다)", c.do_join_list({})["projects"] == [{"dest": str(bh / "proj"), "name": "proj", "room": "https://r-0123456789.a.example.com"}])
    check("참여 입력 검사", all("error" in c.do_join_room(x) for x in ({"server": "bad", "code": "amber-river-moss-123", "invite": "word-word-word"}, {"server": "a.example.com", "code": "x", "invite": "word-word-word"}, {"server": "a.example.com", "code": "amber-river-moss-123", "invite": ""})) and not join_runs)
    check("M0a-16: 프로필 비밀번호가 없으면 join 을 부르지 않는다", c.do_join_room({"server": "a.example.com", "code": "amber-river-moss-123", "invite": "tiger-lamp-oak"}) == {"error": "프로필에 로그인한다"} and not join_runs)
    c.do_profile_create({"nick": "dawni", "password": "profile-pw-1"})
    # F1: 처음 보는 입구 주소는 확인 없이 join(프로필 비밀번호 전달)을 돌리지 않는다. 확인하면 돌리고, 성공하면 기억해 다음부터 묻지 않는다
    J1 = {"server": "evil.example.org", "code": "amber-river-moss-123", "invite": "tiger-lamp-oak"}
    n0 = len(join_runs)
    r = c.do_join_room(J1)
    check("F1: 처음 보는 입구는 확인을 요구하고 join을 돌리지 않는다", r.get("confirm_server") == "evil.example.org" and "error" in r and len(join_runs) == n0)
    check("F1: 다른 주소로 확인해도 거부", "confirm_server" in c.do_join_room({**J1, "confirm_server": "other.example.org"}) and len(join_runs) == n0)
    r = c.do_join_room({**J1, "confirm_server": "https://Evil.example.org/"})
    check("F1: 확인하면 join을 돌린다", r.get("ok") and len(join_runs) == n0 + 1)
    n1 = len(join_runs)
    check("F1: 한 번 들어간 입구는 다시 묻지 않는다", c.do_join_room(J1).get("ok") and len(join_runs) == n1 + 1)
    (c.file.parent / "join_servers.json").write_text(json.dumps(["a.example.com"]), encoding="utf-8")  # 아래 시험이 쓰는 입구는 이미 들어간 곳이다
    r = c.do_join_room({"server": "https://A.example.com/", "code": "Amber-River-Moss-123", "invite": "tiger-lamp-oak"})
    cmd, inv = join_runs[-1]
    check("참여: 초대 코드는 환경 변수로만 넘기고 명령 인자에 없다", r["ok"] and inv == "tiger-lamp-oak" and "tiger-lamp-oak" not in " ".join(cmd) and cmd[-5:] == ["--server", "a.example.com", "--code", "amber-river-moss-123", "--no-browser"])
    check("참여 결과 글", "연결됨" in r["log"])
    ag = {x["id"]: x for x in c.do_agent_list({})["agents"]}
    check("에이전트 목록: 7개, Claude·Codex는 항상, 나머지는 실행 파일 유무로 기본 체크", list(ag) == ["claude", "codex", "gemini", "cursor", "vscode", "agy", "pi"] and ag["claude"]["always"] and not ag["gemini"]["always"])
    check("--apps 를 고르지 않으면 명령에 넣지 않는다", "--apps" not in join_runs[-1][0])
    c.do_join_room({"server": "a.example.com", "code": "amber-river-moss-123", "invite": "tiger-lamp-oak", "apps": ["gemini", "pi"]})
    check("고른 에이전트는 --apps gemini,pi 로 넘긴다", join_runs[-1][0][-2:] == ["--apps", "gemini,pi"])
    check("모르는 에이전트는 거부하고 join을 돌리지 않는다", "알 수 없는" in c.do_join_room({"server": "a.example.com", "code": "amber-river-moss-123", "invite": "tiger-lamp-oak", "apps": ["evil;rm"]})["error"])
    c.do_join_room({"server": "a.example.com", "code": "amber-river-moss-123", "invite": "tiger-lamp-oak"})
    check("프로필이 있으면 닉네임·비밀번호를 환경 변수로만 넘긴다", join_envs[-1].get("BEOT_NICK") == "dawni" and join_envs[-1].get("BEOT_PASSWORD") == "profile-pw-1" and "profile-pw-1" not in " ".join(join_runs[-1][0]))
    c.do_join_open({"dest": str(bh / "proj")})
    check("프로젝트 화면 열기는 들어온 프로젝트만", join_runs[-1][0][-3:] == ["--open", "--dest", str(bh / "proj")] and "들어온 프로젝트가 아니다" in c.do_join_open({"dest": str(bh / "host")})["error"])
    Run2.returncode, Run2.stderr = 1, "초대 코드가 올바르지 않다"
    check("참여가 실패하면 마지막 줄들을 오류로 보인다", "올바르지 않다" in c.do_join_room({"server": "a.example.com", "code": "amber-river-moss-123", "invite": "tiger-lamp-oak"})["error"])
finally:
    app.subprocess.run = real_run

runs3 = []
Run.returncode, Run.stderr = 0, ""
app.subprocess.run, app.start.persist_secret, app.start.room_running = lambda cmd, **kw: runs3.append(cmd) or Run, lambda n, v: True, lambda d: True
try:
    hh = Path(tempfile.mkdtemp())
    (hh / "alpha").mkdir()
    (hh / "alpha" / "beot.config.json").write_text(json.dumps({"room": "alpha", "server": "a.example.com"}), encoding="utf-8")
    c = app.Controller(Path(tempfile.mkdtemp()), host_home=hh)
    c.domain, c.token, c.profile_pw = "a.example.com", "ws_" + "a" * 32, "profile-pw-1"
    opened3, real_lh3, real_open3 = [], app.local_http, app.paths.open_url
    app.local_http = lambda m, p, t=None, b=None, *a, **k: (200, {"token": "rs_" + "e" * 32}) if p == "/api/login" else (200, [])
    app.paths.open_url = opened3.append
    c.do_room_members({"name": "alpha"})
    check("팀원 초대는 프로젝트 화면의 멤버 보기를 사람 세션으로 연다(start --open-ui 를 부르지 않는다)",
          opened3[-1].endswith("/ui#t=rs_" + "e" * 32 + "&v=members") and not any("--open-ui" in r for r in runs3))
finally:
    app.subprocess.run, app.start.persist_secret, app.start.room_running = real_run, real_ps, real_rr
    app.local_http, app.paths.open_url = real_lh3, real_open3

# 3e: 저장 폴더·같은 창 프로젝트 화면 주소·[파일] 탭·[결정] 목록. 프로젝트 서버(local_http)와 `beot start` 실행(_cli)은 가짜다
import os

from beot import start

RZ = "rs_" + "z" * 32
real = (app.start.persist_secret, app.start.room_running, app.local_http, app.pick_dialog)
app.start.persist_secret, app.start.room_running = lambda n, v: True, lambda d: True
try:
    # -- (1) 저장 폴더 --
    hh = Path(tempfile.mkdtemp())
    base = Path(tempfile.mkdtemp())
    check("저장 폴더 검사: 상대 경로 거부", "전체 경로" in start.check_storage_dir("data", hh))
    check("저장 폴더 검사: 드라이브 맨 위 거부", "맨 위" in start.check_storage_dir(os.path.abspath(os.sep), hh))
    check("저장 폴더 검사: 시스템 폴더 거부", "시스템" in start.check_storage_dir(os.path.join(os.environ.get("SystemRoot", "C:\\Windows"), "x"), hh))
    la = os.environ.get("LOCALAPPDATA")
    check("저장 폴더 검사: 벗 설치 폴더 거부", not la or "설치 폴더" in start.check_storage_dir(os.path.join(la, "Programs", "Beot", "data"), hh))
    (hh / "other").mkdir()
    (hh / "other" / start.CONFIG).write_text(json.dumps({"room": "other", "storage_dir": str(base / "taken")}), encoding="utf-8")
    check("저장 폴더 검사: 다른 프로젝트의 저장 폴더·그 안·그 위 거부", all("다른 프로젝트" in (start.check_storage_dir(p, hh, "mine") or "") for p in (base / "taken", base / "taken" / "sub", base)))
    check("저장 폴더 검사: 다른 프로젝트의 기본 폴더 안 거부", "다른 프로젝트" in start.check_storage_dir(hh / "other" / "x", hh, "mine"))
    (base / "used").mkdir()
    (base / "used" / "room.db").write_bytes(b"x")
    check("저장 폴더 검사: 이미 프로젝트 데이터가 있는 폴더 거부", "room.db" in start.check_storage_dir(base / "used", hh))
    check("저장 폴더 검사: 통과하면 폴더가 생기고 시험 파일은 남지 않는다", start.check_storage_dir(base / "new" / "d", hh) is None and (base / "new" / "d").is_dir() and not list((base / "new" / "d").iterdir()))
    check("저장 폴더 검사: create=False면 만들지 않는다", start.check_storage_dir(base / "dry", hh, create=False) is None and not (base / "dry").exists())
    env = start.build_env({"room": "r", "owner": "kim", "git": "local", "storage_dir": str(base / "d")}, {}, "/home/r")
    check("storage_dir 이 있으면 room.db·files 가 그 아래로 잡힌다", env["ROOM_DB"] == str(base / "d" / "room.db") and env["ROOM_FILES"] == str(base / "d" / "files"))
    env = start.build_env({"room": "r", "owner": "kim", "git": "local"}, {}, "/home/r")
    check("storage_dir 이 없으면 기존처럼 프로젝트 폴더에 두고 ROOM_FILES 는 정하지 않는다", env["ROOM_DB"] == str(Path("/home/r") / "room.db") and "ROOM_FILES" not in env)
    check("local git 방식은 ROOM_GIT=local", start.build_env({"room": "r", "owner": "kim", "git": "local"}, {}, "/h")["ROOM_GIT"] == "local" and not start.validate({"room": "r", "owner": "kim", "git": "local"}))
    check("설정 검사: 저장 폴더는 절대 경로", any("전체 경로" in x for x in start.validate({"room": "r", "owner": "kim", "git": "local", "storage_dir": "rel/x"})))
    # beot start --storage-dir (기존 프로젝트)
    cp = hh / "e1" / start.CONFIG
    cp.parent.mkdir()
    cp.write_text(json.dumps({"room": "e1", "owner": "kim", "git": "local"}), encoding="utf-8")
    c0 = json.loads(cp.read_text(encoding="utf-8"))
    nc = start.set_storage_dir(c0, cp, str(base / "e1d"), hh)
    check("start --storage-dir: 설정에 저장하고 폴더를 만든다", nc["storage_dir"] == str(base / "e1d") and json.loads(cp.read_text(encoding="utf-8"))["storage_dir"] == str(base / "e1d") and (base / "e1d").is_dir())
    (base / "e1d" / "room.db").write_bytes(b"x")
    try:
        start.set_storage_dir(nc, cp, str(base / "e1e"), hh)
        check("이미 데이터가 있는 프로젝트의 폴더는 옮기지 않는다", False)
    except SystemExit as e:
        check("이미 데이터가 있는 프로젝트의 폴더는 옮기지 않는다(직접 옮기는 안내)", "직접 옮기" in str(e) and json.loads(cp.read_text(encoding="utf-8"))["storage_dir"] == str(base / "e1d"))
    # 앱: 프로젝트 만들기
    runs4 = []
    app.subprocess.run = lambda cmd, **kw: runs4.append(cmd) or Run
    c = app.Controller(Path(tempfile.mkdtemp()), host_home=(hh2 := Path(tempfile.mkdtemp())))
    c.domain, c.token, c.nick = "a.example.com", "ws_" + "a" * 32, "kim"
    r = c.do_room_new({"name": "alpha", "git": "local", "storage_dir": "relative/x"})
    check("앱: 나쁜 저장 폴더는 오류이고 프로젝트 폴더도 만들지 않는다", "전체 경로" in r["error"] and not list(hh2.iterdir()))
    r = c.do_room_new({"name": "alpha", "git": "local", "storage_dir": str(base / "alpha-data")})
    cfg = json.loads((hh2 / "alpha" / "beot.config.json").read_text(encoding="utf-8"))
    check("앱: 저장 폴더는 설정에 들어가고 켜는 명령이 간다", r["ok"] and cfg["storage_dir"] == str(base / "alpha-data") and (base / "alpha-data").is_dir() and "--background" in runs4[-1])
    check("앱: 다른 프로젝트가 쓰는 폴더는 거부", "다른 프로젝트" in c.do_room_new({"name": "beta", "git": "local", "storage_dir": str(base / "alpha-data" / "x")})["error"] and not (hh2 / "beta").exists())
    r = c.do_room_new({"name": "gam", "git": "local"})
    check("앱: 로컬 보관 프로젝트 만들기", r["ok"] and json.loads((hh2 / "gam" / "beot.config.json").read_text(encoding="utf-8"))["git"] == "local")
    (base / "alpha-data" / "room.db").write_bytes(b"x" * 1000)
    (base / "alpha-data" / "files").mkdir()
    (base / "alpha-data" / "files" / "a.bin").write_bytes(b"y" * 500)
    rooms = {x["name"]: x for x in c.do_local_rooms({})["rooms"]}
    check("프로젝트 카드: 저장 폴더(사용자 지정/기본)", rooms["alpha"]["dir"] == str(base / "alpha-data") and rooms["alpha"]["custom_dir"] and rooms["gam"]["dir"] == str(hh2 / "gam") and not rooms["gam"]["custom_dir"])
    check("용량은 요청할 때만 센다(폴더 크기 합계)", c.do_room_size({"name": "alpha"}) == {"bytes": 1500, "dir": str(base / "alpha-data")} and "error" in c.call("room_size", {"name": "../x"}))
    # -- G 화면: 꺼진 줄의 problem · do_room_relink --
    import sqlite3
    app.start.room_running = lambda d: d.name == "alpha"  # alpha만 켜짐
    pr = {x["name"]: x for x in c.do_local_rooms({})["rooms"]}
    check("G 화면: 켜진 줄에는 problem이 없다", "problem" not in pr["alpha"])
    check("G 화면: 꺼진 줄에 저장 위치 문제가 있으면 problem을 넣는다", "problem" not in pr["gam"] and (hh2 / "gam" / start.CONFIG).exists())
    gcfg = json.loads((hh2 / "gam" / start.CONFIG).read_text(encoding="utf-8"))
    gcfg["storage_dir"] = str(base / "gone")
    (hh2 / "gam" / start.CONFIG).write_text(json.dumps(gcfg), encoding="utf-8")
    c._problems.clear()
    calls_p, real_sp = [], app.start.storage_problem
    app.start.storage_problem = lambda cfg, d: calls_p.append(1) or real_sp(cfg, d)
    check("G 화면: 꺼진 줄의 저장 위치가 없으면 problem 글", "찾지 못했다" in {x["name"]: x for x in c.do_local_rooms({})["rooms"]}["gam"]["problem"])
    c.do_local_rooms({})
    check("G 화면: 같은 프로젝트의 검사는 30초 동안 다시 하지 않는다", len(calls_p) == 1)
    c._problems.clear()
    app.start.storage_problem, c.PROBLEM_WAIT = lambda cfg, d: time.sleep(1) or "늦은 답", 0.1
    t0 = time.monotonic()
    slow = {x["name"]: x for x in c.do_local_rooms({})["rooms"]}["gam"]["problem"]
    check("G 화면: 2초 제한(시험은 0.1초)을 넘기면 답하지 않는다는 글", "답하지 않는다" in slow and time.monotonic() - t0 < 0.9)
    app.start.storage_problem = real_sp
    del c.PROBLEM_WAIT
    # do_room_relink
    new_dir = base / "moved"
    (new_dir / "files").mkdir(parents=True)
    with sqlite3.connect(str(new_dir / "room.db")) as con:
        con.execute("CREATE TABLE members(name TEXT, role TEXT)")
        con.execute("INSERT INTO members VALUES('kim','owner')")
    con.close()
    pv = c.do_room_relink({"name": "gam", "dir": str(new_dir)})
    check("G 화면: 확인 없이는 미리보기만(설정은 그대로)", pv["size"] > 0 and pv["owner_ok"] is True and json.loads((hh2 / "gam" / start.CONFIG).read_text(encoding="utf-8"))["storage_dir"] == str(base / "gone"))
    n_runs = len(runs4)
    rl = c.do_room_relink({"name": "gam", "dir": str(new_dir), "confirm": True})
    after = json.loads((hh2 / "gam" / start.CONFIG).read_text(encoding="utf-8"))
    check("G 화면: 확인하면 설정을 바꾸고 켜지 않는다", rl == {"ok": True, "dir": str(new_dir)} and after["storage_dir"] == str(new_dir) and after["initialized"] is True and len(runs4) == n_runs)
    check("G 화면: 없는 프로젝트 · SystemExit는 오류로 돌려준다", "error" in c.do_room_relink({"name": "../x", "dir": "x"}) and "error" in c.do_room_relink({"name": "gam", "dir": "relative", "confirm": True}))
    app.start.room_running = lambda d: True
    opened_dirs, _sf = [], getattr(app.os, "startfile", None)
    app.os.startfile = opened_dirs.append
    try:
        r = c.call("log_folder", {"which": "room", "name": "alpha"})
        check("L2 기록 열기: 저장 폴더를 따로 정해도 프로젝트 폴더(server.log · tunnel.log)", r["ok"] and (app.os.name != "nt" or opened_dirs == [hh2 / "alpha"]))
        check("L2 기록 열기: 앱 폴더(app.log)", c.call("log_folder", {"which": "app"})["dir"] == str(c.file.parent))
        check("L2 기록 열기: 없는 프로젝트 · 들어오지 않은 작업 폴더 · 모르는 값은 오류", all("error" in c.call("log_folder", x) for x in ({"which": "room", "name": "../x"}, {"which": "helper", "dest": str(base)}, {"which": "x"})))
        c.file = c.file.parent / "nope" / "app.json"
        check("L2 기록 열기: 폴더가 아직 없으면 오류", "아직 없다" in c.call("log_folder", {"which": "app"})["error"])
    finally:
        if _sf:
            app.os.startfile = _sf
        else:
            del app.os.startfile
    app.pick_dialog = lambda kind: "D:\\Data" if kind == "dir" else None
    check("폴더 고르기 대화 상자(가짜)", c.do_pick_dialog({"kind": "dir"}) == {"path": "D:\\Data"} and c.do_pick_dialog({"kind": "file"}) == {"path": None})

    def _no_tk(kind):
        raise RuntimeError("이 PC에서는 고르기 창을 쓸 수 없다. 경로를 직접 입력한다")
    app.pick_dialog = _no_tk
    check("tkinter가 없으면 입력칸만 쓰라는 오류", "직접 입력" in c.do_pick_dialog({"kind": "dir"})["error"])

    # -- (4) 같은 창에서 프로젝트 화면으로 --
    # M0a-9: 앱은 프로필 비밀번호로 /api/login 을 불러 리더의 사람 세션을 받고, 그 세션을 주소의 # 뒤에 싣는다(티켓·start --ui-url 없음)
    c.app_url = "http://127.0.0.1:5000/"
    cli_calls, logins, RC = [], [], "rs_" + "c" * 32

    def fake_cli(*args, timeout=180, input=None):
        cli_calls.append(args)
        return {"ok": True, "log": ""}

    def fake_login_http(method, path, token=None, body=None, raw=None, timeout=90, port=None):
        if path == "/api/ticket":
            raise AssertionError("/api/ticket 을 부르면 안 된다")
        if path == "/api/login":
            logins.append(body)
            return (200, {"token": RC}) if body["password"] == "profile-pw-1" else (401, {"error": "닉네임 또는 비밀번호가 올바르지 않다"})
        return (200, []) if token == RC else (401, {"error": "세션 끝"})
    c._cli, app.local_http, c.profile_pw, c._rs = fake_cli, fake_login_http, "profile-pw-1", {}
    ubase = start.public_url(json.loads((hh2 / "alpha" / start.CONFIG).read_text(encoding="utf-8"))) + "/ui#t=" + RC
    r = c.do_room_url({"name": "alpha"})
    check("프로젝트 화면 주소: 사람 세션과 돌아올 앱 주소가 # 뒤에만 있다", r["url"] == ubase + "&back=http%3A%2F%2F127.0.0.1%3A5000%2F" and "?" not in r["url"].split("#")[0])
    check("M0a-9: /api/login 에 리더 이름과 프로필 비밀번호를 낸다", logins == [{"name": "kim", "password": "profile-pw-1"}] and not any("--ui-url" in a for a in cli_calls))
    check("멤버 화면 주소", "&v=members&back=" in c.do_room_url({"name": "alpha", "view": "members"})["url"])
    check("M0a-9: do_room_url 을 여러 번 불러도 로그인은 1번", len(logins) == 1)
    check("화면 이름 검사", "error" in c.do_room_url({"name": "alpha", "view": "a;b"}))
    c._rs["alpha"] = "rs_" + "d" * 32  # 죽은 사람 세션(프로젝트 화면에서 로그아웃했다)
    check("M0a-9: 사람 세션이 죽었으면 do_room_url 이 다시 로그인한다", c.do_room_url({"name": "alpha"})["url"].startswith(ubase) and len(logins) == 2)
    opened, real_open = [], app.paths.open_url
    app.paths.open_url = opened.append
    try:
        check("새 창 열기(프로젝트 화면·파일·멤버)는 같은 사람 세션 주소를 연다",
              [c.do_room_open({"name": "alpha"}), c.do_room_files({"name": "alpha"}), c.do_room_members({"name": "alpha"})] == [{"ok": True}] * 3
              and opened == [ubase, ubase + "&v=files", ubase + "&v=members"])
        check("U-D 2.5: 앱 창의 [프로젝트 화면에서 보기]는 첫 화면(view=home)을 연다", c.do_room_open({"name": "alpha", "view": "home"}) == {"ok": True} and opened[-1] == ubase + "&v=home")
        check("U-D 2.5: do_room_open도 화면 이름을 검사한다", "error" in c.do_room_open({"name": "alpha", "view": "a;b"}))
    finally:
        app.paths.open_url = real_open
    c.app_url = None
    check("앱 주소를 모르면 back 없이 준다", "back=" not in c.do_room_url({"name": "alpha"})["url"])
    c.profile_pw, c._rs = None, {}
    check("프로필 비밀번호가 없으면 need_profile 이다(계정 서버 만료 expired 와 섞지 않는다)", c.do_room_url({"name": "alpha"}) == {"error": "프로필에 로그인한다", "need_profile": True})
    # M0a-12: 프로젝트 비밀번호가 프로필 비밀번호와 다르면 칸을 띄우게 하고, 또 틀리면 복구 명령을 준다
    c.profile_pw = "other-profile-1"
    check("M0a-12: 첫 호출의 응답에 need_password 가 있다", c.do_room_url({"name": "alpha"}).get("need_password") is True)
    r = c.do_room_password({"name": "alpha", "password": "still-wrong-1"})
    check("M0a-12: do_room_password 도 틀리면 set-password 가 든 recover 를 준다", "server set-password kim" in r.get("recover", "") and "ROOM_DB" in r.get("recover", ""))
    check("M0a-12: 맞는 프로젝트 비밀번호면 사람 세션만 받고 프로필 비밀번호는 그대로",
          c.do_room_password({"name": "alpha", "password": "profile-pw-1"}) == {"ok": True} and c._rs["alpha"] == RC and c.profile_pw == "other-profile-1")
    c._rs = {}
    r = c.do_decide_wait({})
    check("M0a-12: do_decide_wait 의 응답에도 need_password 가 그대로 있다(앱 화면이 프로젝트 이름으로 버튼을 띄운다)", r.get("need_password") is True and r.get("room"))
    c.profile_pw, c._rs, c._cli = "profile-pw-1", {}, fake_cli
    # M0a-10 · 11: 리더의 프로젝트 비밀번호가 없으면 프로필 비밀번호로 정한다(표준 입력으로만 넘긴다)
    pw_calls, saved_pw, c._owner_pw_ok = [], c.profile_pw, set()
    c._cli = lambda *a, timeout=180, input=None: (pw_calls.append((a, input)) or {"ok": True, "log": "바꿨다"})
    c.profile_pw = None
    c._ensure_owner_pw("alpha")
    check("프로필 비밀번호가 없으면 건너뛴다", pw_calls == [])
    c.profile_pw = "profile-pw-1"
    c._ensure_owner_pw("alpha"); c._ensure_owner_pw("alpha")
    check("M0a-10: 프로필 비밀번호가 _cli의 input으로 가고, 성공한 프로젝트는 다시 부르지 않는다",
          pw_calls == [(("--room", "alpha", "--owner-password"), "profile-pw-1\n")])
    c._cli = lambda *a, timeout=180, input=None: (pw_calls.append((a, input)) or {"error": "실패"})
    c._ensure_owner_pw("beta"); c._ensure_owner_pw("beta")
    check("실패하면 기억하지 않고 다음에 다시 부른다", len(pw_calls) == 3 and "beta" not in c._owner_pw_ok)
    order, real_ens = [], c._ensure_owner_pw
    c._ensure_owner_pw = lambda n: order.append(("pw", n))
    c._cli = lambda *a, timeout=180, input=None: (order.append(("cli", a[-1])) or {"error": "x"})
    c.profile_pw = None
    check("_room_login이 _ensure_owner_pw를 먼저 부른다", c._room_login("gamma")[1].get("need_profile") and order == [("pw", "gamma")])
    c._ensure_owner_pw, c.profile_pw, c._cli = real_ens, saved_pw, fake_cli

    # -- (2) [파일] 탭 --
    hh3 = Path(tempfile.mkdtemp())
    for nm, g in (("loc", "local"), ("plain", "none")):
        (hh3 / nm).mkdir()
        (hh3 / nm / "beot.config.json").write_text(json.dumps({"room": nm, "owner": "kim", "git": g}), encoding="utf-8")
    c = app.Controller(Path(tempfile.mkdtemp()), host_home=hh3)
    c._cli, c.profile_pw = fake_cli, "profile-pw-1"
    srv_calls, srv_state = [], {"expire_once": False}

    def fake_local(method, path, token=None, body=None, raw=None, timeout=90, port=None):
        srv_calls.append((method, path, token, body, raw))
        if path == "/api/login":
            return (200, {"token": RZ}) if body == {"name": "kim", "password": "profile-pw-1"} else (401, {"error": "x"})
        if token != RZ or srv_state["expire_once"]:
            srv_state["expire_once"] = False
            return 401, {"error": "세션 끝"}
        if path == "/api/files" and method == "GET":
            return 200, {"files": [{"path": "docs/a.txt", "size": 5}]}
        if path.startswith("/api/files?path=") and method == "POST":
            return 200, {"saved": path.split("path=", 1)[1].replace("%20", " "), "size": len(raw)}
        if path.startswith("/api/files?path=") and method == "DELETE":
            return 200, {"deleted": path.split("path=", 1)[1]}
        if path == "/api/call/review_list":
            return 200, {"data": [{"id": 3, "title": "표지", "assignee": "bob", "branch": "member/bob/t3", "summary": "고침", "risky": [".claude/x.md"], "pr": 1}]}
        if path == "/api/review/files?task=3":
            return 200, {"files": ["a.txt", ".claude/x.md"]}
        if path == "/api/call/review_decide":
            return (400, {"error": "보호 대상 파일을 바꾼 일이다"}) if body.get("approve") and not body.get("confirm_protected") else (200, {"state": "approved" if body["approve"] else "rejected"})
        raise AssertionError(f"예상 밖 호출 {method} {path}")
    app.local_http = fake_local
    check("로그인하지 않으면 파일 탭을 못 쓴다", c.do_files({"name": "loc"}).get("expired") is True)
    c.token = "ws_" + "a" * 32
    check("로컬 보관 프로젝트가 아니면 안내", "로컬" in c.do_files({"name": "plain"})["error"] and "없는 프로젝트" in c.do_files({"name": "zzz"})["error"])
    app.start.room_running = lambda d: False
    check("꺼진 프로젝트는 안내", "꺼져 있다" in c.do_files({"name": "loc"})["error"])
    app.start.room_running = lambda d: True
    r = c.do_files({"name": "loc"})
    check("원본 파일 목록(50MB 한도 포함)", r == {"files": [{"path": "docs/a.txt", "size": 5}], "limit_mb": 50})
    check("프로젝트 서버 로그인: 로그인은 한 번, 세션은 메모리에만", [x[1] for x in srv_calls].count("/api/login") == 1 and "rs_" not in json.dumps(c.do_files({"name": "loc"})) and "rs_" + "z" * 32 not in (hh3 / "loc" / "beot.config.json").read_text(encoding="utf-8"))
    srv_state["expire_once"] = True
    n_tk = [x[1] for x in srv_calls].count("/api/login")
    check("세션이 끝나면(401) 한 번 다시 로그인해서 이어 간다", "files" in c.do_files({"name": "loc"}) and [x[1] for x in srv_calls].count("/api/login") == n_tk + 1)
    f1 = Path(tempfile.mkdtemp()) / "내 파일.txt"
    f1.write_bytes(b"hello")
    r = c.do_file_put({"name": "loc", "src": str(f1), "dest": "docs\\내 파일.txt"})
    check("올리기: 본문은 파일 내용 그대로, 경로는 슬래시·퍼센트 인코딩", r["size"] == 5 and srv_calls[-1][0] == "POST" and srv_calls[-1][4] == b"hello" and "%EB%82%B4" in srv_calls[-1][1] and "\\" not in srv_calls[-1][1])
    check("올리기: 저장 경로를 비우면 파일 이름", c.do_file_put({"name": "loc", "src": str(f1)})["size"] == 5)
    n_calls = len(srv_calls)
    big = f1.parent / "big.bin"
    with open(big, "wb") as fh:
        fh.truncate(app.MAX_FILE_BYTES + 1)
    check("올리기: 50MB를 넘으면 읽지 않고 거절", "50MB" in c.do_file_put({"name": "loc", "src": str(big)})["error"] and len(srv_calls) == n_calls)
    check("올리기: 없는 파일·위험한 경로 거절", "찾지 못" in c.do_file_put({"name": "loc", "src": str(f1) + "x"})["error"] and "올바르지" in c.do_file_put({"name": "loc", "src": str(f1), "dest": "../x.txt"})["error"] and "올바르지" in c.do_file_put({"name": "loc", "src": str(f1), "dest": "C:/x.txt"})["error"])
    check("지우기", c.do_file_delete({"name": "loc", "path": "docs/a.txt"}) == {"deleted": "docs/a.txt"} and srv_calls[-1][0] == "DELETE" and "error" in c.do_file_delete({"name": "loc"}))
    r = c.do_reviews({"name": "loc"})
    check("검토 대기: 제출과 바뀐 파일·보호 파일 표시", r["reviews"][0]["id"] == 3 and r["reviews"][0]["files"] == ["a.txt", ".claude/x.md"] and r["reviews"][0]["risky"] == [".claude/x.md"])
    asked = []
    c.confirm_decide = lambda t, a: asked.append((t, a)) or False
    n_calls = len(srv_calls)
    check("승인 · 반려: 이 PC의 확인 창에서 [아니요]면 서버에 보내지 않는다", "취소" in c.do_review_decide({"name": "loc", "task_id": 3, "approve": False, "reason": "x"})["error"]
          and len(srv_calls) == n_calls and asked == [(3, False)])
    c.confirm_decide = lambda t, a: True
    check("승인: 보호 파일은 확인(confirm_protected) 없이는 서버가 거부", "보호 대상" in c.do_review_decide({"name": "loc", "task_id": 3, "approve": True})["error"] and "보호 대상" in c.do_review_decide({"name": "loc", "task_id": 3, "approve": True, "confirm_protected": "true"})["error"])
    check("승인: 확인했다고 true로 보내면 된다", c.do_review_decide({"name": "loc", "task_id": 3, "approve": True, "confirm_protected": True}) == {"state": "approved"} and srv_calls[-1][3]["confirm_protected"] is True)
    c.profile_pw = "profile-pw-test"
    check("승인 · 반려: 서버가 결정마다 보는 비밀번호로 프로필 비밀번호를 싣는다", c.do_review_decide({"name": "loc", "task_id": 3, "approve": False, "reason": "x"}) == {"state": "rejected"} and srv_calls[-1][3]["password"] == "profile-pw-test")
    check("반려: 확인 표시를 보내지 않는다", c.do_review_decide({"name": "loc", "task_id": 3, "approve": False, "reason": "고친다"}) == {"state": "rejected"} and "confirm_protected" not in srv_calls[-1][3] and srv_calls[-1][3]["reason"] == "고친다")
    check("일 번호 검사", "error" in c.do_review_decide({"name": "loc", "task_id": "x", "approve": True}))

    # -- (3) [결정] 목록 --
    def ev(seq, actor, text, kind="decide", **d):
        return {"seq": seq, "ts": f"2026-11-12T10:{seq:02d}:00", "actor": actor, "kind": "chat", "data": json.dumps({"text": text, "msg_kind": kind, **d})}
    stream = [
        {"seq": 1, "ts": "2026-11-12T10:00:00", "actor": "bob", "kind": "task_create", "data": "{}"},
        ev(2, "bob", "어느 쪽으로 할까?\n1) 가안\n- 나안\nA. 다안", mentions=["kim"]),   # 나를 @로 불렀다
        ev(3, "bob", "나와 상관없는 결정", channel="dm:bob:carol"),                         # 남의 DM(서버가 보내지 않지만 안전하게 거른다)
        ev(4, "kim", "내 에이전트가 나에게 묻는다"),
        ev(5, "bob", "멘션 없는 프로젝트 전체 결정"),
        ev(6, "bob", "DM으로 묻는다", channel="dm:bob:kim"),
        ev(7, "kim", "처리했다", kind="answer", reply_to=4),
        ev(8, "bob", "일반 글", kind="note"),
    ]
    c.token = "ws_" + "a" * 32
    srv_calls.clear()
    waits = []
    app.start.room_running = lambda d: Path(d).name == "loc"  # 이 구간은 프로젝트 loc만 켜져 있다

    def fake_local2(method, path, token=None, body=None, raw=None, timeout=90, port=None):
        if path == "/api/login":
            return 200, {"token": RZ}
        if path.startswith("/api/events/wait"):
            seq, to = (int(x.split("=")[1]) for x in path.split("?")[1].split("&")[:2])  # 셋째 인자는 client=tray(M5a)
            waits.append((seq, to))
            evs = [e for e in stream if e["seq"] > seq][:100]
            return 200, {"events": evs, "seq": evs[-1]["seq"] if evs else seq}
        srv_calls.append((method, path, body))
        if path == "/api/call/chat_post":
            return 200, {"posted": True}
        raise AssertionError(path)
    app.local_http = fake_local2
    r = c.do_decide_wait({})
    check("결정 목록: 내게 온 것만(@나·내 계정·내가 받는 DM), 답이 달린 것은 뺀다", [i["seq"] for i in r["items"]] == [2, 6] and r["new"] == [] and r["room"] == "loc")
    check("처음에는 기다리지 않고 지난 사건을 훑는다", waits[0] == (0, 0))
    it = r["items"][0]
    check("선택지 줄(1) -, A.)이 버튼이 된다", it["options"] == ["가안", "나안", "다안"] and r["items"][1]["options"] == [] and r["items"][1]["channel"] == "dm:bob:kim")
    stream.append(ev(9, "bob", "새 결정 하나?\n1) 예\n2) 아니오", channel="dm:bob:kim"))
    r = c.do_decide_wait({})
    check("새 결정이 오면 new에 담기고 이번에는 기다린다", r["new"] == [9] and [i["seq"] for i in r["items"]] == [2, 6, 9] and waits[-1][1] == app.DECIDE_WAIT)
    r = c.do_decide_answer({"seq": 2, "text": "가안"})
    check("답하기: answer 종류로 reply_to 번호와 함께 올린다(사람 계정의 /api/call)", r == {"ok": True} and srv_calls[-1] == ("POST", "/api/call/chat_post", {"text": "가안", "kind": "answer", "reply_to": 2}))
    c.do_decide_answer({"seq": 6, "text": "직접 답"})
    check("DM의 결정에는 같은 DM에 답한다", srv_calls[-1][2]["channel"] == "dm:bob:kim" and srv_calls[-1][2]["reply_to"] == 6)
    stream.append(ev(10, "kim", "가안", kind="answer", reply_to=2))
    stream.append(ev(11, "kim", "직접 답", kind="answer", reply_to=6))
    r = c.do_decide_wait({})
    check("답한 결정은 목록에서 빠진다", [i["seq"] for i in r["items"]] == [9])
    stream.append(ev(12, "kim", "@kim 남에게 온 것", mentions=["kim"], to=["carol"]))
    stream.append(ev(13, "bob", "서버가 정한 받는 사람\n1) 무시", to=["kim"], options=["서버안"]))
    r = c.do_decide_wait({})
    check("to가 있으면 to만 본다(M0a-7). 선택지는 사건의 options", [i["seq"] for i in r["items"]] == [9, 13] and r["items"][1]["options"] == ["서버안"])
    check("이미 답한 결정·빈 답·번호 오류", "이미" in c.do_decide_answer({"seq": 2, "text": "x"})["error"] and "답을" in c.do_decide_answer({"seq": 9, "text": " "})["error"] and "이미" in c.do_decide_answer({"seq": "x", "text": "x"})["error"])
    # 프로젝트가 둘 켜져 있으면 결정이 프로젝트 이름과 함께 모두 나오고, 답은 그 프로젝트로 간다
    app.start.room_running = lambda d: True
    r2 = c.do_decide_wait({})
    check("프로젝트가 둘이면 두 프로젝트의 결정이 모두 나온다(프로젝트 이름 포함)", {i["room"] for i in r2["items"]} == {"loc", "plain"} and r2["room"] == "loc, plain")
    check("켜져 있지 않은 프로젝트로는 답하지 못한다", "켜져 있지 않은" in c.do_decide_answer({"seq": 9, "text": "예", "room": "nope"})["error"])
    app.start.room_running = lambda d: False
    check("켜진 프로젝트가 없으면 빈 목록", c.do_decide_wait({}) == {"room": None, "items": [], "new": []})
    app.start.room_running = lambda d: True
    c.token = None
    check("로그인하지 않으면 expired", c.do_decide_wait({}).get("expired") is True)
finally:
    app.subprocess.run = real_run
    app.start.persist_secret, app.start.room_running, app.local_http, app.pick_dialog = real

import shutil
import subprocess
js = Path(app.paths.data_file("ui", "app-shell.html")).read_text(encoding="utf-8").split("<script>", 1)[1].split("</script>", 1)[0]
if shutil.which("node"):  # 화면 스크립트 문법(깨지면 화면이 통째로 비어 보인다)
    tmp = Path(tempfile.mkdtemp()) / "shell.js"
    tmp.write_text(js.replace("__NONCE__", "x"), encoding="utf-8")
    check("화면 스크립트 문법", subprocess.run(["node", "--check", str(tmp)], capture_output=True).returncode == 0)
    check("방 화면 스크립트 문법(ui/app.js)", subprocess.run(["node", "--check", app.paths.data_file("ui", "app.js")], capture_output=True).returncode == 0)

# HTTP: Host·Origin·nonce 확인
urls = []
home2 = Path(tempfile.mkdtemp()) / "app"  # 부모(~/Beot 자리)가 %TEMP% 전체가 되지 않게 한다
t = threading.Thread(target=app.serve, args=(home2, 30, urls.append), daemon=True)
t.start()
for _ in range(50):
    if urls:
        break
    time.sleep(0.1)
port = int(urls[0].rsplit(":", 1)[1].rstrip("/"))


def req(method, path, body=None, headers=None):
    h = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    h.request(method, path, json.dumps(body) if body is not None else None, headers or {})
    r = h.getresponse()
    return r.status, r.read().decode("utf-8")


st, html = req("GET", "/")
nonce = html.split('NONCE="', 1)[1].split('"', 1)[0]
check("화면을 준다, nonce가 들어 있다", st == 200 and len(nonce) > 10 and "__NONCE__" not in html)
check("다른 Host는 404", req("GET", "/", headers={"Host": "evil.example:80"})[0] == 404)
check("다른 Origin의 POST는 403", req("POST", "/api", {"action": "state", "nonce": nonce}, {"Origin": "http://evil.example"})[0] == 403)
check("nonce가 틀리면 403", req("POST", "/api", {"action": "state", "nonce": "x"})[0] == 403)
st, body = req("POST", "/api", {"action": "state", "nonce": nonce})
check("state 응답", st == 200 and json.loads(body)["signed_in"] is False)
check("없는 경로는 404", req("GET", "/x")[0] == 404)
urls2 = []
check("같은 폴더에서 또 열면 새 서버 없이 같은 화면만 다시 연다", app.serve(home2, 30, urls2.append) == 0 and urls2 == urls)
check("트레이로만 켜기(first_show=False): 이미 떠 있으면 창을 열지 않는다", app.serve(home2, 30, urls2.append, first_show=False) == 0 and urls2 == urls)
req("POST", "/api", {"action": "close", "nonce": nonce})
t.join(5)
check("끝나면 잠금 파일이 지워진다", not (home2 / "app.port").exists())
check("종료(close)를 보내면 서버가 끝난다", not t.is_alive())
# 프로젝트 삭제: 이 PC의 설정·데이터만 지운다
dh, sdir = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
(dh / "zed").mkdir()
(sdir / "files").mkdir(); (sdir / "files" / "a.txt").write_text("x"); (sdir / "files" / "ro.obj").write_text("git 객체"); os.chmod(sdir / "files" / "ro.obj", 0o444); (sdir / "room.db").write_text("db"); (sdir / "내 메모.txt").write_text("keep")
(dh / "zed" / "beot.config.json").write_text(json.dumps({"room": "zed", "owner": "kim", "server": "a.example.com", "storage_dir": str(sdir)}), encoding="utf-8")
(dh / "zed" / "server.log").write_text("log")
_rr, _ps = app.start.room_running, app.start.persist_secret
app.start.persist_secret = lambda n, v: True
dc = app.Controller(Path(tempfile.mkdtemp()), host_home=dh)
dc.domain, dc.token = "a.example.com", "ws_" + "a" * 32
app.start.room_running = lambda d: True
_dz = dc.do_room_delete({"name": "zed", "confirm": "zed"})
check("삭제: 켜져 있으면 거부(화면이 [끄기]를 옆에 보이도록 running)", "먼저 프로젝트를 끈다" in _dz["error"] and _dz.get("running") is True and (dh / "zed").exists())
app.start.room_running = lambda d: False
check("삭제: 프로젝트 이름을 다르게 쓰면 거부", "그대로" in dc.do_room_delete({"name": "zed", "confirm": "ZED"})["error"] and (dh / "zed").exists())
check("삭제: 없는 프로젝트·올바르지 않은 이름은 거부", "error" in dc.do_room_delete({"name": "../x", "confirm": "../x"}) and "error" in dc.do_room_delete({"name": "nope", "confirm": "nope"}))
dc._owner_pw_ok, dc._rs = {"zed", "other"}, {"zed": "rs_old", "other": "rs_o"}
check("삭제: 읽기 전용 파일(git 객체)이 있어도 프로젝트 폴더와 저장 폴더의 우리 파일만 지우고 사용자 파일은 둔다", dc.do_room_delete({"name": "zed", "confirm": "zed"}) == {"ok": True} and not (dh / "zed").exists()
      and not (sdir / "files").exists() and not (sdir / "room.db").exists() and (sdir / "내 메모.txt").read_text() == "keep")
# M2(2026-11-18): 같은 이름으로 다시 만든 프로젝트에서 리더 비밀번호를 정하지 않아 로그인이 pw_unset으로 막혔다
check("삭제: 그 프로젝트의 비밀번호 확인 기억과 리더 세션을 잊는다(다른 프로젝트는 둔다)",
      dc._owner_pw_ok == {"other"} and dc._rs == {"other": "rs_o"})
(dh / "yan").mkdir(); (dh / "yan" / "beot.config.json").write_text(json.dumps({"room": "yan", "owner": "kim", "server": "a.example.com", "room_code": "chalk-x"}), encoding="utf-8")
dc.do_room_close = lambda b: {"error": "서버 응답 없음"}
check("삭제: 서버에서 프로젝트를 닫지 못하면 지우지 않는다", "지우지 않았다" in dc.do_room_delete({"name": "yan", "confirm": "yan"})["error"] and (dh / "yan").exists())
dc.do_room_close = lambda b: {"ok": True}
check("삭제: 서버에 등록된 프로젝트는 먼저 닫은 뒤 지운다", dc.do_room_delete({"name": "yan", "confirm": "yan"}) == {"ok": True} and not (dh / "yan").exists())
# TB-04(52-b KB0b): 프로젝트 폴더 안의 읽기 전용 git 객체. 읽기 전용 지우기 실패는 Windows에서만 난다(다른 OS는 구현 전에도 통과할 수 있다)
(dh / "ro1" / "files" / "origin.git" / "objects" / "ab").mkdir(parents=True)
(dh / "ro1" / "beot.config.json").write_text(json.dumps({"room": "ro1", "owner": "kim", "server": "a.example.com"}), encoding="utf-8")
_obj = dh / "ro1" / "files" / "origin.git" / "objects" / "ab" / "cdef"; _obj.write_text("obj"); os.chmod(_obj, 0o444)
check("삭제(TB-04): 프로젝트 폴더 안의 읽기 전용 파일(git 객체)도 지운다", dc.do_room_delete({"name": "ro1", "confirm": "ro1"}) == {"ok": True} and not (dh / "ro1").exists())
(dh / "ro2" / "files").mkdir(parents=True); (dh / "ro2" / "beot.config.json").write_text(json.dumps({"room": "ro2", "owner": "kim", "server": "a.example.com"}), encoding="utf-8")
_rt = app._rmtree
def _rt_fail(p): raise PermissionError("파일을 쓰는 중")
app._rmtree = _rt_fail
_er = dc.do_room_delete({"name": "ro2", "confirm": "ro2"})
app._rmtree = _rt
check("삭제(TB-04): 폴더를 다 지우지 못하면 앱 오류 대신 이유를 돌려준다", "다 지우지 못했다: ro2" in _er.get("error", "") and (dh / "ro2").exists())
# 검토 R9: 잠긴 room.db로 실패해도 설정 파일(맨 마지막에 지운다)이 남아 "다시 누른다"가 통한다.
# Windows는 열어 둔 파일을 지우지 못한다. 다른 OS는 잠긴 파일을 만들 수 없어 unlink가 가짜 PermissionError를 낸다
(dh / "ro3").mkdir(); (dh / "ro3" / "beot.config.json").write_text(json.dumps({"room": "ro3", "owner": "kim", "server": "a.example.com"}), encoding="utf-8")
(dh / "ro3" / "room.db").write_bytes(b"db"); (dh / "ro3" / "server.log").write_text("log")
_held, _ul = open(dh / "ro3" / "room.db", "rb"), Path.unlink
if os.name != "nt":
    def _ul_locked(p, missing_ok=False):
        if p.name == "room.db" and not _held.closed:
            raise PermissionError("다른 프로세스가 쓰는 중")
        return _ul(p, missing_ok=missing_ok)
    Path.unlink = _ul_locked
_er = dc.do_room_delete({"name": "ro3", "confirm": "ro3"})
check("삭제(R9): 잠긴 파일로 실패해도 설정 파일이 남는다", "다 지우지 못했다: ro3" in _er.get("error", "") and (dh / "ro3" / "beot.config.json").exists())
_held.close()
check("삭제(R9): 잠금을 푼 뒤 다시 누르면 지운다", dc.do_room_delete({"name": "ro3", "confirm": "ro3"}) == {"ok": True} and not (dh / "ro3").exists())
Path.unlink = _ul
app.start.room_running, app.start.persist_secret = _rr, _ps
class _FakeCtl:
    def __init__(self, room): self.room, self.stopped = room, []
    def _running_rooms(self): return [(self.room, {})] if self.room else []
    def do_room_stop(self, b): self.stopped.append(b["name"])
ended = []
c1 = _FakeCtl("alpha")
check("종료: 켜진 프로젝트가 있고 '예'면 프로젝트를 끄고 앱을 끝낸다", app._quit_flow(c1, lambda n: "yes", lambda: ended.append(1)) and c1.stopped == ["alpha"] and ended == [1])
c2 = _FakeCtl("alpha")
check("종료: '아니요'면 프로젝트는 그대로 두고 앱만 끝낸다", app._quit_flow(c2, lambda n: "no", lambda: ended.append(2)) and c2.stopped == [] and ended == [1, 2])
c3 = _FakeCtl("alpha")
check("종료: '취소'면 아무것도 하지 않는다", not app._quit_flow(c3, lambda n: "cancel", lambda: ended.append(3)) and c3.stopped == [] and ended == [1, 2])
c4 = _FakeCtl(None)
check("종료: 켜진 프로젝트가 없으면 묻지 않고 끝낸다", app._quit_flow(c4, lambda n: 1 / 0, lambda: ended.append(4)) and ended == [1, 2, 4])
_procs = [(10, '"C:\\B\\app\\beot-cli.exe" app'), (11, "C:\\B\\app\\beot-cli.exe proxy"), (12, "C:\\B\\app\\beot-cli.exe agent --agent claude --room x"),
          (13, "C:\\B\\app\\beot-cli.exe start --room a --detached")]
killed, told, c5 = [], [], _FakeCtl("alpha")
check("완전 종료: 취소면 아무것도 하지 않는다", not app._full_quit(c5, lambda: False, lambda: ended.append(5), "C:\\B", 10, lambda r: 1 / 0, lambda p, t: killed.append(p), told.append, 0)
      and killed == [] and c5.stopped == [] and ended == [1, 2, 4])
_live = list(_procs)
def _fake_ours(r):
    assert r == "C:\\B"
    return list(_live)
def _fake_kill(p, t):
    killed.append((p, t))
    _live[:] = [x for x in _live if x[0] != p]
check("완전 종료: 프로젝트를 먼저 끄고, 나를 뺀 이 폴더의 프로세스를 끝낸다(도우미만 자식까지). 다 꺼지면 알리지 않는다",
      app._full_quit(c5, lambda: True, lambda: ended.append(6), "C:\\B", 10, _fake_ours, _fake_kill, told.append, 0)
      and c5.stopped == ["alpha"] and killed == [(11, False), (12, True), (13, False)] and ended == [1, 2, 4, 6] and told == [])
check("완전 종료: 끄지 못한 프로세스가 남으면 알리고 앱은 끝낸다",
      app._full_quit(None, lambda: True, lambda: ended.append(7), "C:\\B", 10, lambda r: _procs, lambda p, t: None, told.append, 0)
      and len(told) == 1 and "3개" in told[0] and ended[-1] == 7)
check("완전 종료: 목록 조회가 실패하면 알리고 앱은 끝낸다",
      app._full_quit(None, lambda: True, lambda: ended.append(8), "C:\\B", 10, lambda r: (_ for _ in ()).throw(OSError("WMI")), lambda p, t: None, told.append, 0)
      and len(told) == 2 and "WMI" in told[1] and ended[-1] == 8)
check("완전 종료: 목록 줄 해석(명령줄이 빈 줄 · 잡음 줄)", app._parse_ours("11\tC:\\B\\app\\beot-cli.exe proxy\r\n12\t\r\n\r\n경고\tx\n") == [(11, "C:\\B\\app\\beot-cli.exe proxy"), (12, "")])
# 고아 터널 정리 안내: 가짜 정리 함수만 쓴다(이 PC의 터널은 건드리지 않는다)
_cl = app.start.cleanup_orphan_tunnels
cleaned = []
app.start.cleanup_orphan_tunnels = lambda log: (cleaned.append(log), "남은 프로젝트 터널 1개를 정리했다")[1]
cn = app.Controller(Path(tempfile.mkdtemp()) / "app")
cn.cleanup_orphans()
check("고아 터널 정리 결과를 한 번만 화면에 전한다(앱 폴더의 cleanup.log에 기록)", cn.do_local_rooms({}).get("notice") == "남은 프로젝트 터널 1개를 정리했다" and "notice" not in cn.do_local_rooms({}) and cleaned[0].name == "cleanup.log")
app.start.cleanup_orphan_tunnels = lambda log: None
cn.cleanup_orphans()
check("정리할 것이 없으면 안내도 없다", "notice" not in cn.do_local_rooms({}))
app.start.cleanup_orphan_tunnels = lambda log: (_ for _ in ()).throw(OSError("목록 실패"))
cn.cleanup_orphans()
check("정리가 실패해도 앱은 멈추지 않는다", "notice" not in cn.do_local_rooms({}))
app.start.cleanup_orphan_tunnels = _cl
import re as _re
for _f in ("ui/app-shell.html", "ui/index.html"):
    _ids = _re.findall(r'id="([^"]+)"', open(_f, encoding="utf-8").read())
    if _f == "ui/index.html":  # 보기 뼈대는 주인 파일의 el() 인자(id: "x")로 옮겼다. 같은 검사를 거기에도 건다
        from _js import ui_source  # noqa: E402
        _ids += _re.findall(r'\bid: "([^"]+)"', ui_source())
    check(f"{_f}: 같은 id가 둘 이상이면 안 된다(설치 버튼이 헤더 버튼과 id가 같아 눌리지 않았다)", len(_ids) == len(set(_ids)))
# Windows 로그인 때 자동 실행(사용자가 고를 때만): 실행 목록에 트레이 전용 명령을 쓰고 지운다
_regs = {}
_orig = (app.reg_write, app.reg_delete, app.reg_read)
app.reg_write, app.reg_delete, app.reg_read = (lambda n, v: _regs.__setitem__(n, v)), (lambda n: _regs.pop(n, None)), _regs.get
_ca = app.Controller(Path(tempfile.mkdtemp()) / "app")
if os.name == "nt":
    check("자동 실행: 처음에는 꺼져 있다", _ca.do_autostart({}) == {"supported": True, "on": False})
    check("자동 실행: 켜면 트레이 전용 명령을 등록한다", _ca.do_autostart({"on": True})["on"] and _regs["BeotApp"].endswith("app --tray-only"))
    check("자동 실행: 끄면 지운다", not _ca.do_autostart({"on": False})["on"] and "BeotApp" not in _regs)
    def _deny(n, v): raise PermissionError("거부됨")
    app.reg_write = _deny
    _r = _ca.do_autostart({"on": True})
    check("자동 실행: 등록이 막히면 꺼진 상태와 오류 문구를 돌려준다", _r["on"] is False and "바꾸지 못했다" in _r.get("error", ""))
    check("자동 실행: 이름이 프로젝트 쪽(Beot_<프로젝트>)과 겹치지 않고 제거 프로그램이 같은 이름을 지운다",
          not app.Controller.AUTOSTART.startswith("Beot_") and f"'{app.Controller.AUTOSTART}'" in open("installer/beot.iss", encoding="utf-8-sig").read())
app.reg_write, app.reg_delete, app.reg_read = _orig
check("M1-2: 레지스트리 함수는 앱에 있고 start에는 없다", not any(hasattr(app.start, n) for n in ("reg_write", "reg_read", "reg_delete", "RUN_KEY")))

# K17-2 ⑤ ⑥: 새 프로젝트는 서버 준비를 기다린 뒤 plan_migrate를 1번 부른다
hm = Path(tempfile.mkdtemp())
cm = app.Controller(Path(tempfile.mkdtemp()), host_home=hm)
for nm, g in (("loc", "local"), ("gh", "github")):
    (hm / nm).mkdir()
    (hm / nm / app.start.CONFIG).write_text(json.dumps({"room": nm, "git": g}), encoding="utf-8")
calls, slept = [], []
answers = []
cm._room_call = lambda name, m, p, body=None, **k: (calls.append((p, body)) or answers.pop(0))
_rs = app.time.sleep
app.time.sleep = lambda s: slept.append(s)
try:
    answers[:] = [(0, {"error": "닿지 못했다"}), (0, {"error": "닿지 못했다"}), (200, {"data": []}), (200, {"migrated": True})]
    check("⑤ 로컬: 준비될 때까지 1초씩 기다린 뒤 plan_migrate 1번, 경고 없음", cm._first_migrate("loc", False) is None
          and [p for p, _ in calls].count("/api/call/plan_migrate") == 1 and slept == [1, 1] and calls[-1][1] == {"confirm_public": False})
    calls.clear(); slept.clear()
    answers[:] = [(0, {"error": "x"})] * cm.MIGRATE_WAIT
    check("⑤ 준비 시간(20초)을 넘으면 옮기지 않고 경고", cm._first_migrate("loc", False) == cm.MIGRATE_WARN and len(slept) == cm.MIGRATE_WAIT
          and "/api/call/plan_migrate" not in [p for p, _ in calls])
    calls.clear()
    answers[:] = [(0, {"error": "프로필에 로그인한다", "need_profile": True})]
    check("⑤ 로그인할 수 없으면 바로 경고", cm._first_migrate("loc", False) == cm.MIGRATE_WARN and len(calls) == 1)
    calls.clear()
    answers[:] = [(200, {"data": []})]
    w = cm._first_migrate("gh", False)
    check("⑥ GitHub에서 공개 확인 상자를 끄면 옮기지 않고(옛 프로젝트) 경고", "공개 확인" in w and "/api/call/plan_migrate" not in [p for p, _ in calls])
    answers[:] = [(200, {"data": []}), (200, {"migrated": True})]
    check("⑥ 상자를 켜면 confirm_public=true로 옮긴다", cm._first_migrate("gh", True) is None and calls[-1][1] == {"confirm_public": True})
    answers[:] = [(200, {"data": []}), (400, {"error": "x"})]
    check("plan_migrate가 실패하면 프로젝트 만들기는 그대로 두고 경고", cm._first_migrate("loc", False) == cm.MIGRATE_WARN)
finally:
    app.time.sleep = _rs
shell = open("ui/app-shell.html", encoding="utf-8").read()
check("프로젝트 만들기 창: 공개 확인 상자와 confirm_public 전달, 경고 표시", 'id="rpub"' in shell and 'confirm_public:$("rpub").checked' in shell and "r.warn" in shell)
# 1.1.7 검토: 업데이트 간격 줄의 // 주석이 같은 줄의 setInterval(wkCheck)를 삼켜 입구 코드 확인이 30분마다 돌지 않았다
check("서버장 입구 코드 확인(wkCheck)을 30분마다 다시 한다(주석 뒤에 숨지 않는다)", any(ln.lstrip().startswith("setInterval(wkCheck") for ln in shell.splitlines()))
# 1.2.6 B1: helpers.json의 usage(없으면 켜짐, false면 도우미 실행 인수에 --no-usage). 키 · 홈 · 프로세스 확인은 모두 가짜
from beot import agent, join, secret_store
_save = (app.subprocess.Popen, join.beot_home, secret_store.key_saved, app.start._proc_name, app.start.room_running)
try:
    uroot = Path(tempfile.mkdtemp()) / "Beot"
    (uroot / "app").mkdir(parents=True)
    UD = uroot / "proj-u"
    (UD / ".git" / "beot").mkdir(parents=True)
    join.beot_home = lambda: uroot
    secret_store.key_saved = lambda: False
    app.start.room_running = lambda d: False
    app.start._proc_name = lambda pid: "beot-cli.exe" if pid == 4242 else None
    _kill = app.start._kill_tree
    app.start._kill_tree = lambda pid: None  # 진짜 프로세스를 끝내지 않는다
    ucmds = []

    class _FakeP:
        def __init__(self, cmd, **kw):
            ucmds.append(cmd)
            agent._write(agent.run_file(UD), {"pid": 4242, "exe": "beot-cli.exe", "state": "waiting", "beat": time.strftime("%Y-%m-%d %H:%M:%S"), "agent": "claude"})

        def poll(self):
            return None
    app.subprocess.Popen = _FakeP
    uc = app.Controller(uroot / "app")
    uc.HELPER_WAIT = (2, 0)
    uc.do_join_list = lambda b: {"projects": [{"dest": str(UD), "name": "proj-u"}]}
    hf = uroot / "app" / "helpers.json"
    start_helper = lambda **kw: uc.call("helper_start", {"dest": str(UD), "agent": "claude", "max_runs": 5, "consent": True, **kw})  # noqa: E731
    stop_helper = lambda: uc.call("helper_stop", {"dest": str(UD)})  # noqa: E731
    check("B1 usage를 보내지 않고 기억도 없으면 켜짐: --no-usage 없음, helpers.json에 usage 칸 없음",
          start_helper().get("ok") and "--no-usage" not in ucmds[-1] and "usage" not in json.loads(hf.read_text(encoding="utf-8"))[str(UD)] and uc.do_helper_status({})["helpers"][0]["usage"] is True)
    stop_helper()
    check("B1 usage=false면 --no-usage를 붙이고 helpers.json에 usage=false를 적는다",
          start_helper(usage=False).get("ok") and "--no-usage" in ucmds[-1] and json.loads(hf.read_text(encoding="utf-8"))[str(UD)]["usage"] is False and uc.do_helper_status({})["helpers"][0]["usage"] is False)
    stop_helper()
    check("B1 기억한 usage=false는 다음 켜기(usage를 보내지 않는 길)에도 이어진다", start_helper().get("ok") and "--no-usage" in ucmds[-1])
    stop_helper()
    check("B1 usage=true를 보내면 다시 켜지고 usage 칸이 지워진다", start_helper(usage=True).get("ok") and "--no-usage" not in ucmds[-1] and "usage" not in json.loads(hf.read_text(encoding="utf-8"))[str(UD)])
    hf.write_text(json.dumps({str(UD): {"agent": "claude", "max_runs": 5}}), encoding="utf-8")
    check("B1 helpers.json에 usage 칸이 없으면 켜짐으로 읽는다", uc.do_helper_status({})["helpers"][0]["usage"] is True)
finally:
    app.subprocess.Popen, join.beot_home, secret_store.key_saved, app.start._proc_name, app.start.room_running = _save
    app.start._kill_tree = _kill
print("OK: 앱 화면 검사 통과")
