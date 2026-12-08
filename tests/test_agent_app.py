"""앱의 리더 에이전트 연결(agent_status·agent_setup·agent_revoke) 검사. 프로젝트는 진짜 Room 객체, 프로젝트 서버 호출만 대신 연결한다. 실행: python tests\\test_agent_app.py"""
import _path  # noqa: F401
from _human import human
import json
import os
import tempfile
from pathlib import Path

from beot import app, join, proxy, secret_store, start
from beot.room import Room


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


root = Path(tempfile.mkdtemp()) / "Beot"
(root / "app").mkdir(parents=True)
(root / "host" / "amber").mkdir(parents=True)
(root / "host" / "amber" / start.CONFIG).write_text(json.dumps({"room": "amber", "owner": "alice", "git": "local", "project": "amber"}), encoding="utf-8")

room = Room(os.path.join(tempfile.mkdtemp(), "room.db"))
room.init("alice")
owner = human(room, "alice")  # 토큰 만들기·끊기는 사람 전용
state = {"running": True}
app.start.room_running = lambda d: state["running"]

c = app.Controller(root / "app")
c.token = "ws_" + "a" * 32  # 앱 로그인 상태
seen = []


def fake_room_call(name, method, path, body=None, raw=None, timeout=90):
    """/api/call/<함수>를 리더 세션으로 부른 것처럼 진짜 Room에 연결한다."""
    seen.append((method, path))
    fn = path.rsplit("/", 1)[1]
    return 200, getattr(room, fn)(owner)


c._room_call = fake_room_call

check("상태: 프로젝트가 있고 폴더·토큰은 아직 없다", c.do_agent_status({}) == {"rooms": [{"name": "amber", "running": True, "dest": str(root / "amber-owner"), "folder": False, "token": False}], "kept_rules": []})

r = c.do_agent_setup({"name": "amber"})
dest = root / "amber-owner"
mcp = json.loads((dest / ".mcp.json").read_text(encoding="utf-8"))
key = mcp["mcpServers"]["beot"]["headers"]["Authorization"].removeprefix("Bearer ")
tok1 = secret_store.get(dest)["token"]
check("연결: 작업 폴더에는 대리 주소와 대리 열쇠만, 에이전트 토큰은 저장소에(설계 S17b-T)", r["ok"] and key.startswith("bp_") and tok1.startswith("ra_")
      and mcp["mcpServers"]["beot"]["url"] == proxy.proxy_url(dest) and secret_store.get(dest)["room_url"] == f"http://127.0.0.1:{start.PORT}")
check("그 토큰은 리더로 인증된다", room.auth(tok1)["role"] == "owner")
check("리더용 규칙 문서가 쓰인다(팀원 규칙이 아니다)", "리더 `alice`의 에이전트" in (dest / "CLAUDE.md").read_text(encoding="utf-8") and "팀원" not in (dest / "AGENTS.md").read_text(encoding="utf-8").splitlines()[0])
check("프로젝트 정보에 역할(owner)이 있고 env 파일에는 대리 열쇠만", json.loads((dest / ".git" / "beot" / "room.json").read_text(encoding="utf-8")) == {"room_url": f"http://127.0.0.1:{start.PORT}", "name": "alice", "role": "owner"}
      and key in (dest / ".git" / "beot" / "env.sh").read_text(encoding="utf-8"))
check("작업 폴더 어디에도 에이전트 토큰 평문이 없다", not any(tok1 in p.read_text(encoding="utf-8", errors="replace") for p in dest.rglob("*") if p.is_file() and "objects" not in p.parts))
check("들어온 프로젝트 목록과 MCP 설정 목록에 나온다(팀원 프로젝트와 같은 화면에서 다룬다)", [p["name"] for p in c.do_join_list({})["projects"]] == ["amber-owner"]
      and {a["id"]: a["configured"] for a in c.do_mcp_status({})["projects"][0]["agents"]}["claude"] and {a["id"]: a["configured"] for a in c.do_mcp_status({})["projects"][0]["agents"]}["codex"])
check("다른 앱 설정 쓰기는 리더용 규칙과 같은 토큰으로 된다", join.mcp_write(dest, "gemini")[0] == [".gemini/settings.json", "GEMINI.md"]
      and "리더 `alice`" in (dest / "GEMINI.md").read_text(encoding="utf-8") and key in (dest / ".gemini" / "settings.json").read_text(encoding="utf-8"))
check("상태: 폴더와 토큰이 있다", c.do_agent_status({})["rooms"][0]["folder"] is True and c.do_agent_status({})["rooms"][0]["token"] is True)
check("프로젝트 정보에 토큰이 없다(공개 응답)", tok1 not in json.dumps(c.do_agent_status({})) and tok1 not in json.dumps(r))

r = c.do_agent_setup({"name": "amber"})
mcp = json.loads((dest / ".mcp.json").read_text(encoding="utf-8"))
tok2 = secret_store.get(dest)["token"]
gem = json.loads((dest / ".gemini" / "settings.json").read_text(encoding="utf-8"))["mcpServers"]["beot"]["headers"]["Authorization"]
try:
    room.auth(tok1)
    old_ok = True
except Exception:
    old_ok = False
check("다시 연결하면 저장소의 토큰이 새 토큰으로 바뀌고 이전 토큰은 끊긴다", tok2 != tok1 and room.auth(tok2)["role"] == "owner" and not old_ok)
check("이미 설정한 다른 앱 파일도 다시 쓴다(대리 열쇠는 그대로)", gem.removeprefix("Bearer ") == key and mcp["mcpServers"]["beot"]["headers"]["Authorization"] == "Bearer " + key and (dest / "CLAUDE.md").exists())

check("끊기", c.do_agent_revoke({"name": "amber"}) == {"revoked": True} and c.do_agent_status({})["rooms"][0]["token"] is False)

state["running"] = False
c._room_up = app.Controller._room_up.__get__(c)
check("프로젝트가 꺼져 있으면 만들지 않는다", "꺼져 있다" in c.do_agent_setup({"name": "amber"})["error"] and c.do_agent_status({})["rooms"][0]["token"] is None)
c.token = None
check("로그인하지 않았으면 만들지 않는다", c.do_agent_setup({"name": "amber"}).get("expired") is True)
# 토큰 등록: 다른 PC에서 받은 연결 링크를 이 PC에 등록한다
store, forgot = {}, []
app.start.persist_secret = lambda n, v: store.__setitem__(n, v) or True
app._forget_env = forgot.append
seen_inv = []
join.check_room = lambda inv: (seen_inv.append(inv), {"name": "bob", "role": "member"})[1]
join.room_info = lambda url: {"project": "amber"}
TOK = "a1b2c3d4" * 4
LINK = f"https://r-0123456789.a.example.com/ui#t={TOK}"
c.token = None  # 등록은 앱 로그인과 무관하다(팀원 PC)
check("연결 링크 모양이 아니면 거부", all("연결 링크" in c.do_token_register({"link": x})["error"] for x in ("", "hello", "https://x.example.com/ui", "https://r-1.a.example.com/ui#t=short", "ftp://a.example.com/ui#t=" + TOK)))
r = c.do_token_register({"link": LINK})
dest2 = root / "amber-agent"
mcp = json.loads((dest2 / ".mcp.json").read_text(encoding="utf-8"))
check("등록: 프로젝트 접속 확인 뒤 작업 폴더에 대리 연결 파일을 쓴다(역할 member 규칙)", r["ok"] and seen_inv[-1]["room_token"] == TOK and mcp["mcpServers"]["beot"]["url"] == proxy.proxy_url(dest2)
      and mcp["mcpServers"]["beot"]["headers"]["Authorization"].startswith("Bearer bp_") and "나는 팀원 `bob`" in (dest2 / "CLAUDE.md").read_text(encoding="utf-8")
      and secret_store.get(dest2)["room_url"] == "https://r-0123456789.a.example.com")
check("등록: 토큰은 저장소에만(사용자 환경 변수에 두지 않고 옛 변수는 지운다), 응답·파일에는 없다", secret_store.get(dest2)["token"] == TOK and store == {} and forgot == ["BEOT_ROOM_TOKEN_AMBER"]
      and TOK not in json.dumps(r) and not any(TOK in p.read_text(encoding="utf-8", errors="replace") for p in dest2.rglob("*") if p.is_file() and "objects" not in p.parts))
check("등록한 폴더가 설정의 MCP 연결 목록에 나온다", "amber-agent" in [p["name"] for p in c.do_join_list({})["projects"]])
TOK2 = "f9e8d7c6" * 4
c.do_token_register({"link": LINK.replace(TOK, TOK2)})
check("다시 등록하면 저장소의 토큰이 바뀐다", secret_store.get(dest2)["token"] == TOK2 and TOK2 not in (dest2 / ".mcp.json").read_text(encoding="utf-8"))
join.check_room = lambda inv: (_ for _ in ()).throw(SystemExit("프로젝트가 거절했다: 인증 실패"))
store.clear()
check("프로젝트가 거절하면(틀린·끊긴 토큰) 저장하지 않는다", "접속하지 못했다" in c.do_token_register({"link": LINK})["error"] and not store)
join.check_room = lambda inv: {"name": "bob", "role": "member"}
join.room_info = lambda url: {"project": "other"}
(root / "other-agent").mkdir()
check("다른 용도로 있는 폴더는 건드리지 않는다", "이미 있다" in c.do_token_register({"link": LINK})["error"] and not store and not list((root / "other-agent").iterdir()))
# M0a-6: 리더 지시문을 새 지시문으로 바꾼다. 사용자가 고친 파일은 두고 kept_rules에 싣는다
old = join.OLD_OWNER_RULES.format(name="alice")
for rel, text in (("CLAUDE.md", old), ("AGENTS.md", old), ("GEMINI.md", old), (".cursor/rules/beot.mdc", join.CURSOR_HEAD + old)):
    (dest / rel).parent.mkdir(parents=True, exist_ok=True)
    (dest / rel).write_text(text, encoding="utf-8", newline="\n")
c.refresh_owner_rules()
new = join.OWNER_RULES.format(name="alice")
check("옛 지시문 파일 4개가 새 지시문으로 바뀐다", all((dest / r).read_text(encoding="utf-8").endswith(new) for r in ("CLAUDE.md", "AGENTS.md", "GEMINI.md", ".cursor/rules/beot.mdc")) and c._kept_rules == [])
(dest / "CLAUDE.md").write_text(old + "내가 더한 줄\n", encoding="utf-8")
c.refresh_owner_rules()
check("사용자가 고친 파일은 그대로이고 kept_rules에 있다", "내가 더한 줄" in (dest / "CLAUDE.md").read_text(encoding="utf-8")
      and c._kept_rules == [str(dest / "CLAUDE.md")] and c.do_agent_status({})["kept_rules"] == [str(dest / "CLAUDE.md")])
_md = Path(tempfile.mkdtemp())  # G5-3 Q-2: 팀원 폴더(room.json에 role 없음)의 옛 판도 새 판으로 바꾼다
(_md / "CLAUDE.md").write_text(join.RULES_V1.format(name="bob"), encoding="utf-8", newline="\n")
check("팀원 작업 폴더의 옛 지시문도 새 지시문으로 바꾼다", join.refresh_rules(_md, {"name": "bob"}) == [] and (_md / "CLAUDE.md").read_text(encoding="utf-8") == join.RULES.format(name="bob"))

# K8-1(U-E 3.1, G5-5 8): 앱이 도우미를 켜고 끄고 상태를 읽는다. Popen · 프로세스 이름은 가짜다
import time as _time
from beot import agent
join.beot_home = lambda: root  # 실행 상태 파일(~/Beot/.agent)을 임시 폴더에 둔다
HD = str(dest2)
popens, alive, killed = [], {}, []
app.start._proc_name = lambda pid: alive.get(pid)
app.start._kill_tree = lambda pid: killed.append(pid)


class FakeP:
    def __init__(self, cmd, **kw):
        popens.append((cmd, kw))
        if self.write:
            alive[4242] = "beot-cli.exe"
            agent._write(agent.run_file(dest2), {"pid": 4242, "exe": "beot-cli.exe", "state": "waiting", "beat": _time.strftime("%Y-%m-%d %H:%M:%S"), "agent": "codex"})
    write = True

    def poll(self):
        return None


app.subprocess.Popen = FakeP
c.HELPER_WAIT = (2, 0)
r = c.do_helper_start({"dest": HD, "agent": "codex", "max_runs": 5})
check("③⑬ 구독 로그인 + 동의 없음 → need=consent, Popen을 부르지 않는다", r.get("need") == "consent" and "약관" in r["notice"] and not popens)
check("④ max_runs 범위 · 모르는 agent 거부", all("하루 한도" in c.do_helper_start({"dest": HD, "agent": "codex", "max_runs": x, "consent": True})["error"] for x in (0, 201, "5", True))
      and "claude · codex · agy" in c.do_helper_start({"dest": HD, "agent": "gemini", "consent": True})["error"] and not popens)
check("들어온 프로젝트가 아니면 거부", "들어온 프로젝트가 아니다" in c.call("helper_start", {"dest": str(root / "nope"), "agent": "codex", "consent": True})["error"])
r = c.do_helper_start({"dest": HD, "agent": "codex", "max_runs": 5, "consent": True})
cmd, kw = popens[-1]
check("켜기: 성공하면 상태를 돌려준다", r == {"ok": True, "state": "waiting"})
check("⑧ Popen 인자: agent · 프로젝트 · 한도 · --accept-terms, 토큰 없음, 창 · 입출력 없음", cmd[-8:] == ["agent", "--agent", "codex", "--room", HD, "--max-runs", "5", "--accept-terms"] and TOK2 not in json.dumps(cmd) and kw["stdout"] == app.subprocess.DEVNULL and kw["creationflags"] == app.start.DETACH)
mem = json.loads((root / "app" / "helpers.json").read_text(encoding="utf-8"))
check("⑩ helpers.json에는 agent · max_runs만 있다(동의 · 토큰 없음)", mem == {HD: {"agent": "codex", "max_runs": 5}} and "accept" not in json.dumps(mem) and "tok" not in json.dumps(mem).lower())
check("⑤ 이미 도우미가 있으면 거부", "1개만" in c.do_helper_start({"dest": HD, "agent": "codex", "max_runs": 5, "consent": True})["error"] and len(popens) == 1)
row = lambda: next(h for h in c.do_helper_status({})["helpers"] if h["dest"] == HD)  # noqa: E731
check("상태: 대기 · 기억한 설정 · 카드 자료", row()["state"] == "waiting" and row()["text"] == "대기" and row()["remembered"] and row()["agent"] == "codex" and row()["max_runs"] == 5)


def beat_ago(sec, state):
    st = agent._read(agent.run_file(dest2))
    st.update(state=state, beat=_time.strftime("%Y-%m-%d %H:%M:%S", _time.localtime(_time.time() - sec)))
    agent._write(agent.run_file(dest2), st)


beat_ago(301, "waiting")
check("⑪ 대기 중 하트비트가 301초 전이면 응답 없음", row()["state"] == "stale" and row()["text"].startswith("응답 없음(마지막 "))
beat_ago(2090, "working")
check("⑪ 일하는 중이면 2100초 전까지 일하는 중", row()["state"] == "working")
beat_ago(2101, "working")
check("⑪ 일하는 중이어도 2101초 전이면 응답 없음", row()["state"] == "stale")
alive[4242] = "notepad.exe"
check("⑦ 이름이 exe와 다르면(번호 재사용) 꺼짐", row()["state"] == "off")
alive.pop(4242)
check("⑦ 죽은 pid는 꺼짐", row()["state"] == "off" and row()["text"] == "꺼짐")
alive[4242] = "beot-cli.exe"
check("끄기: 벗의 프로세스면 끝내고 파일을 지운다. 기억은 남는다", c.do_helper_stop({"dest": HD}) == {"ok": True} and killed == [4242] and not agent.run_file(dest2).exists() and row()["remembered"])
agent._write(agent.run_file(dest2), {"pid": 777, "exe": "notepad.exe", "state": "waiting"})
alive[777] = "notepad.exe"
check("⑥ 프로세스 이름이 OURS가 아니면 끝내지 않는다", "끝내지 않는다" in c.do_helper_stop({"dest": HD})["error"] and killed == [4242])
agent._write(agent.run_file(dest2), {"state": "error", "msg": "codex 실행 파일을 찾지 못했다"})
check("⑨ state=error 파일은 pid 없이도 오류", row()["state"] == "error" and "찾지 못했다" in row()["text"])
FakeP.write = False


def fake_err(cmd, **kw):
    agent._write(agent.run_file(dest2), {"pid": 1, "exe": "beot-cli.exe", "state": "error", "msg": "인증 실패"})
    return FakeP(cmd, **kw)


app.subprocess.Popen = fake_err
check("켜기: 도우미가 오류를 쓰면 그 msg를 돌려준다(지난 오류 파일은 먼저 지운다)", c.do_helper_start({"dest": HD, "agent": "codex", "consent": True}) == {"error": "인증 실패"})
mem[str(root / "gone")] = {"agent": "claude", "max_runs": 3}
(root / "app" / "helpers.json").write_text(json.dumps(mem), encoding="utf-8")
check("⑫ 들어온 프로젝트 목록에 없는 dest는 버린다", set(c._helpers()) == {HD})
c._helper_lock.acquire()
check("검토 6: 켜는 중이면 두 번째 켜기는 거부(도우미 2개를 켜지 않는다)", "켜는 중" in c.do_helper_start({"dest": HD, "agent": "codex", "consent": True})["error"])
c._helper_lock.release()
agent._write(agent.run_file(dest2), {"pid": 4243, "exe": "beot-cli.exe", "state": "waiting", "started": "2026-01-01 00:00:00", "beat": _time.strftime("%Y-%m-%d %H:%M:%S")})
alive[4243] = "beot-cli.exe"
_ps = app.start._proc_started
app.start._proc_started = lambda pid: _time.time()
check("검토 3: 파일보다 늦게 켜진 같은 이름 프로세스(번호 재사용)는 꺼짐", row()["state"] == "off")
check("검토 3: 그 프로세스는 끄지 않는다", c.do_helper_stop({"dest": HD}) == {"ok": True} and 4243 not in killed)
app.start._proc_started = _ps
check("⑭ do_helper_forget이 그 줄만 지운다", c.do_helper_forget({"dest": HD}) == {"ok": True} and c._helpers() == {} and not row()["remembered"])

# K8-2(U-E 3.2): 켜는 때 카드 자료. 카드는 켜지 않는다(Popen 없음)
n_pop = len(popens)
c._room = lambda b: (b["name"], {"owner": "alice"})
c._cli = lambda *a, **k: {"ok": True, "log": "켰다"}
seen.clear()
r = c.do_room_start({"name": "amber"})
check("① 프로젝트 켜기 응답의 helper: 리더 폴더가 있다 · agent=claude", r["helper"] == {"dest": str(dest), "folder": True, "agent": "claude", "max_runs": None, "remembered": False})
check("⑤ 리더 폴더가 있으면 토큰을 새로 만들지 않는다(프로젝트 호출 없음)", not any("agent_token_create" in p for _m, p in seen))
r = c.do_room_start({"name": "newroom"})
check("① 리더 폴더가 없으면 folder=False(카드: 준비하고 켜기)", r["helper"]["folder"] is False and r["helper"]["dest"] == str(root / "newroom-owner"))
c._cli = lambda *a, **k: {"error": "실패"}
check("프로젝트 켜기가 실패하면 helper 없음", "helper" not in c.do_room_start({"name": "amber"}))
check("⑥ 리더 폴더에 codex는 거부", "claude만" in c.do_helper_start({"dest": str(dest), "agent": "codex", "consent": True})["error"] and len(popens) == n_pop)
alive.clear()
for f in agent.run_file(dest).parent.glob("*.run.json"):
    f.unlink()
check("④ 카드 자료(helper_status)는 Popen을 부르지 않는다. 리더 폴더는 프로젝트 이름 · 켜짐을 준다",
      [(h["owner_room"], h["room_on"]) for h in c.do_helper_status({})["helpers"] if h["dest"] == str(dest)] == [("amber", False)] and len(popens) == n_pop)

# 리더 에이전트가 Orca 봇이면 꺼진 도우미 카드를 숨기려고 helper_status가 leader_orca를 준다(꺼진 리더 폴더 + 켜진 프로젝트만 묻는다)
lo = lambda: next(h for h in c.do_helper_status({})["helpers"] if h["dest"] == str(dest))["leader_orca"]  # noqa: E731
real_la, asked = c.do_leader_agent, []
state["running"] = True
c.do_leader_agent = lambda b: (asked.append(b), {"agent": "orca"})[1]
check("⑮ leader_orca: 리더 에이전트가 orca이면 참", lo() is True and asked == [{"name": "amber"}])
c.do_leader_agent = lambda b: {"agent": "helper"}
check("⑮ leader_orca: helper이면 거짓", lo() is False)
c.do_leader_agent = lambda b: {"error": "프로젝트가 꺼져 있다"}
check("⑮ leader_orca: 조회 오류이면 거짓", lo() is False)
state["running"] = False
asked.clear()
c.do_leader_agent = lambda b: (asked.append(b), {"agent": "orca"})[1]
check("⑮ leader_orca: 프로젝트가 꺼져 있으면 서버를 부르지 않고 거짓", lo() is False and not asked)
c.do_leader_agent = real_la

c.profile_pw = "pw-test-1234"
c._profile = lambda: {"nick": "bob"}
made = []


def fake_join(args, env=None):
    for nm in made:
        (root / nm / ".git" / "beot").mkdir(parents=True, exist_ok=True)
        (root / nm / ".git" / "beot" / "room.json").write_text("{}", encoding="utf-8")
    return {"ok": True, "log": "들어왔다"}


c._join = fake_join
J = {"server": "beot.example.com", "code": "amber-river-moss-123", "invite": "invite-code-x", "confirm_server": "beot.example.com"}
_which = join.which
join.which = lambda x: x == "codex" and "C:/codex.exe"
made[:] = ["joined1"]
r = c.do_join_room(J)
check("② 입장 응답의 dest = 입장 전후 목록의 차이 · ③ 기본 agent는 찾은 첫째(codex)", r.get("dest") == str(root / "joined1") and r.get("agent") == "codex")
join.which = lambda x: "C:/" + x
made[:] = ["joined2", "joined3"]
r = c.do_join_room(J)
check("② 새 폴더가 2개면 dest 없음", "dest" not in r and r["ok"])
made[:] = []
check("② 새 폴더가 0개면 dest 없음", "dest" not in c.do_join_room(J))
made[:] = ["joined4"]
check("③ claude가 있으면 claude가 먼저", c.do_join_room(J).get("agent") == "claude")
join.which = lambda x: None
made[:] = ["joined5"]
check("③ claude · codex가 둘 다 없으면 카드 없음", "dest" not in c.do_join_room(J))
join.which = _which
print("ALL PASS")
