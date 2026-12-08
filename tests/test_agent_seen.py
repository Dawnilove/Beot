"""에이전트 연결 현황(설계 E 1단계) 검사. 서버 프로세스 없이 시험한다. 실행: python test_agent_seen.py"""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)
from _human import human
import json
import os
import tempfile
from datetime import datetime, timedelta

os.environ["ROOM_DB"] = os.path.join(tempfile.mkdtemp(), "room.db")

from starlette.testclient import TestClient

from beot import room as roommod
from beot import server


def check(name, ok):
    server.room._fail.clear()
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


# --- 1. MCP 요청 본문 읽기(순수 함수) ---
info = roommod.mcp_info
init = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"clientInfo": {"name": "fake-agent", "version": "9.9"}}}
call = {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "task_list", "arguments": {}}}
check("initialize에서 이름·버전을 읽는다", info(json.dumps(init).encode()) == ("fake-agent", "9.9", None))
check("tools/call에서 도구 이름을 읽는다", info(json.dumps(call).encode()) == (None, None, "task_list"))
check("배치 요청도 읽는다", info(json.dumps([init, call]).encode()) == ("fake-agent", "9.9", "task_list"))
check("깨진 본문·엉뚱한 모양은 빈 값", info(b"not json") == (None, None, None) and info(b"123") == (None, None, None)
      and info(json.dumps({"method": "initialize", "params": {"clientInfo": "x"}}).encode()) == (None, None, None))

# --- 2. 프로젝트 규칙 ---
room = server.room
tok_o = room.init("alice")
tok_b = room.admin_add("bob", "member")
tok_c = room.admin_add("carol", "member")
O, B, C = (room.auth(t) for t in (tok_o, tok_b, tok_c))
H = human(room, "alice")  # 사람 전용 동작(멤버 삭제)용 사람 세션
clock = [datetime(2026, 11, 13, 9, 0, 0)]
room.now = lambda: clock[0]

check("기록이 없으면 빈 목록", room.agent_list(O) == [])
room.agent_touch("bob", "claude-code/2.1.0 (cli)", client="claude-code", version="2.1.0", tool="task_list")
row = room.agent_list(O)[0]
check("이름·버전·도구·접속 중", (row["member"], row["client"], row["version"], row["last_tool"], row["online"]) == ("bob", "claude-code", "2.1.0", "task_list", True))
check("원본 User-Agent는 돌려주지 않는다", "ua" not in row and "claude-code/2.1.0 (cli)" not in json.dumps(row))

clock[0] += timedelta(minutes=4)
check("4분 뒤에도 접속 중", room.agent_list(O)[0]["online"] is True)
clock[0] += timedelta(minutes=2)
check("6분 뒤에는 쉬는 중", room.agent_list(O)[0]["online"] is False)

room.agent_touch("bob", "claude-code/2.1.0 (cli)", tool="my_tasks")  # initialize 없이 온 요청: 이름·버전은 그대로, 도구와 시각만 바뀐다
row = room.agent_list(O)[0]
check("이름이 없는 요청은 이름·버전을 지우지 않는다", row["client"] == "claude-code" and row["version"] == "2.1.0" and row["last_tool"] == "my_tasks" and row["online"])

room.agent_touch("bob", "codex_cli_rs/0.5 extra stuff")
names = {a["client"] for a in room.agent_list(O) if a["member"] == "bob"}
check("initialize를 못 본 에이전트는 User-Agent 첫 낱말로 부른다", names == {"claude-code", "codex_cli_rs"})
check("에이전트가 둘이면 두 줄", len([a for a in room.agent_list(O) if a["member"] == "bob"]) == 2)

room.agent_touch("carol", "ua", client="x\x00\x1b[31mevil\n" + "y" * 200, version="1" * 100)
row = [a for a in room.agent_list(O) if a["member"] == "carol"][0]
check("제어 문자를 지우고 길이를 자른다", "\x00" not in row["client"] and "\x1b" not in row["client"] and "\n" not in row["client"]
      and len(row["client"]) <= 40 and len(row["version"]) <= 20)

for i in range(roommod.AGENT_MAX + 3):
    clock[0] += timedelta(seconds=1)
    room.agent_touch("carol", f"agent{i}/1")
check("멤버당 기록 수 상한", len([a for a in room.agent_list(O) if a["member"] == "carol"]) == roommod.AGENT_MAX)
check("상한을 넘으면 가장 오래된 것을 지운다", all(a["client"] != "agent0" for a in room.agent_list(O) if a["member"] == "carol")
      and any(a["client"] == f"agent{roommod.AGENT_MAX + 2}" for a in room.agent_list(O)))

check("뷰어도 현황을 읽을 수 있다(멤버 목록과 같은 공개 범위)", room.agent_list(room.auth(room.admin_add("dave", "viewer"))) != [])
room.revoke("carol")
check("내보낸 멤버의 기록은 보이지 않는다", all(a["member"] != "carol" for a in room.agent_list(O)))
E = room.auth(room.admin_add("erin", "member"))
room.agent_touch("erin", "agent-e/1", client="agent-e")
room.member_rename(E, "erina")
check("닉네임을 바꾸면 기록이 따라간다", [a["member"] for a in room.agent_list(O) if a["client"] == "agent-e"] == ["erina"])
room.revoke("erina")  # 삭제는 내보낸 멤버만 된다
room.member_delete(H, "erina")
with room._db() as db:
    left = db.execute("SELECT COUNT(*) FROM agent_seen WHERE member='erina'").fetchone()[0]
check("멤버를 지우면 기록도 지운다", left == 0)

# --- 3. 서버 연결: Bearer 미들웨어와 대기 요청 ---
room._fail.clear()
c = TestClient(server.Bearer(server.mcp.streamable_http_app()), raise_server_exceptions=False)  # MCP 처리 자체는 이 시험의 대상이 아니다
H = lambda t, ua: {"Authorization": f"Bearer {t}", "User-Agent": ua, "Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
before = len(room.agent_list(O))

c.post("/mcp", headers=H("wrong-token", "intruder/1"), content=json.dumps(init))
check("틀린 토큰은 기록하지 않는다", not any(a["client"] == "fake-agent" for a in room.agent_list(O)))

c.post("/mcp", headers=H(tok_b, "fake-agent-ua/1"), content=json.dumps(init))
row = [a for a in room.agent_list(O) if a["client"] == "fake-agent"]
check("initialize 요청에서 에이전트 이름을 기록한다", len(row) == 1 and row[0]["member"] == "bob" and row[0]["version"] == "9.9" and row[0]["online"])

c.post("/mcp", headers=H(tok_b, "fake-agent-ua/1"), content=json.dumps(call))
row = [a for a in room.agent_list(O) if a["client"] == "fake-agent"][0]
check("같은 User-Agent의 다음 요청은 도구 이름을 갱신한다", row["last_tool"] == "task_list")

c.post("/mcp/", headers=H(tok_b, "fake-agent-ua/1"), content=json.dumps(call))
c.post("/mcp", headers=H(tok_b, "fake-agent-ua/1"), content=b"x" * 200_000)
check("큰 본문·끝 슬래시도 요청을 막지 않고 기록 수가 불지 않는다", len([a for a in room.agent_list(O) if a["member"] == "bob"]) == 3)

c.get("/api/events/wait", headers=H(tok_o, "beot/1.0"), params={"seq": 0, "timeout": 0})
check("대기 요청은 beot-watch로 기록한다", any(a["member"] == "alice" and a["client"] == "beot-watch" for a in room.agent_list(O)))

n = len(room.agent_list(O))
c.get("/api/state", headers=H(tok_o, "Mozilla/5.0 Chrome"))
c.post("/api/call/task_list", headers=H(tok_o, "Mozilla/5.0 Chrome"), json={})
check("화면(브라우저) 요청은 에이전트로 세지 않는다", len(room.agent_list(O)) == n)

st = c.get("/api/state", headers=H(tok_o, "Mozilla/5.0 Chrome")).json()
check("상태 API에 agents가 있다", isinstance(st.get("agents"), list) and any(a["client"] == "fake-agent" for a in st["agents"]))
check("상태 API에 원본 User-Agent가 없다", "fake-agent-ua" not in json.dumps(st) and "intruder" not in json.dumps(st))

# A19: 멤버의 새 클라이언트는 리더의 접속 기록(member_ips)에 한 번 보인다. 판만 바뀐 UA는 새 클라이언트가 아니다. 팀원은 사건을 못 본다
seen = [x for x in room.member_ips(O, 100) if x.get("client") and x["member"] == "bob"]
check("bob의 첫 클라이언트(claude-code)는 first, 다음 클라이언트(codex_cli_rs)는 새 클라이언트", [(x["client"], x["first"]) for x in reversed(seen)][:2] == [("claude-code", True), ("codex_cli_rs", False)])
k = len(room.member_ips(O, 100))
room.agent_touch("bob", "claude-code/2.2.0 (cli)")
check("판만 바뀐 UA는 새 사건이 없다", len(room.member_ips(O, 100)) == k)
room.agent_touch("bob", "evil-client/1")
check("처음 보는 클라이언트는 새 클라이언트 사건", room.member_ips(O, 100)[0] == {**room.member_ips(O, 100)[0], "member": "bob", "client": "evil-client", "first": False})
check("팀원의 사건 목록에는 client_seen이 없다", not any(e["kind"] == "client_seen" for e in room.events_since(B, 0)))

print("모두 통과")
