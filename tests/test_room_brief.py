"""S17a 묶음 2 (d): room_brief(프로젝트 전체 상태) 검사. 서버 프로세스 없이 시험한다. 실행: python test_room_brief.py"""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)
import os
import tempfile
from datetime import datetime, timedelta

os.environ["ROOM_DB"] = os.path.join(tempfile.mkdtemp(), "room.db")

from starlette.testclient import TestClient

from beot import server
from beot.room import RoomError
from beot.untrusted import unwrap
from _human import human


def check(name, ok):
    server.room._fail.clear()
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


room = server.room
tok_o = room.init("alice")
tok_b = room.admin_add("bob", "member")
tok_c = room.admin_add("carol", "member")
tok_v = room.admin_add("dave", "viewer")
O, B, C, V = (room.auth(t) for t in (tok_o, tok_b, tok_c, tok_v))
HO, HB = human(room, "alice"), human(room, "bob")

try:
    room.room_brief(V)
    check("관람자는 거부", False)
except RoomError:
    check("관람자는 거부", True)

t1 = room.task_create(HO, "일 하나")["id"]
t2 = room.task_create(HO, "일 둘")["id"]
room.task_assign(HO, t1, "bob")
room.task_claim(B, t1)
room.task_assign(HO, t2, "carol")
room.task_claim(C, t2)
room.agent_touch("bob", "python-urllib/3", client="beot-watch")  # bob의 도우미만 붙어 있다
r = room.room_brief(B)
who = {w["name"]: w for w in r["who"]}
check("who: 멤버 3명(관람자 제외)", set(who) == {"alice", "bob", "carol"})
check("who: 붙은 도우미의 맡은 일", who["bob"]["agent"] == f"일 #{t1}" and who["carol"]["agent"] == "꺼짐" and who["alice"]["agent"] == "꺼짐")
check("doing: claimed 일 2개, 1차 통과 없음", {d["id"] for d in r["doing"]} == {t1, t2} and not any(d["first"] for d in r["doing"]))
check("stuck: 도우미가 꺼진 멤버의 claimed 일 · 넘기기 문구(S17b 4.2)", [s for s in r["stuck"] if s["kind"] == "agent_off"] == [
    {"kind": "agent_off", "task": t2, "assignee": "carol", "text": f"담당 에이전트가 꺼짐이다. 다른 기기에서 `beot take {t2}`로 넘길 수 있다"}])

room.agent_touch("carol", "python-urllib/3", client="beot-watch")
room.now = lambda: datetime.now() + timedelta(minutes=10)
check("5분 넘으면 꺼짐", {w["name"]: w["agent"] for w in room.room_brief(B)["who"]}["bob"] == "꺼짐")
room.now = datetime.now

# 결정: bob의 에이전트가 사람(alice)에게 decide → 답 없으면 stuck, 답하면 decided
room.chat_post(B, "@alice 둘 중 무엇? 1) 가 2) 나", task=t1, kind="decide", peer="none")
d1 = room.briefing(B)["seq"]  # chat_post는 글 번호를 주지 않는다: 마지막 사건 번호
r = room.room_brief(C)
check("stuck: 답 없는 decide", any(s["kind"] == "decide" and s["seq"] == d1 for s in r["stuck"]))
room.chat_post(HO, "1로 간다", task=t1, kind="answer", reply_to=d1)
r = room.room_brief(C)
check("답하면 stuck에서 빠지고 decided에 답 글", not any(s["kind"] == "decide" for s in r["stuck"])
      and any(x.get("text") == "1로 간다" and x["by"] == "alice" for x in r["decided"]))

# 상한: 일 15개를 맡겨도 doing은 10개
for i in range(15):
    t = room.task_create(HO, f"많은 일 {i}")["id"]
    room.task_assign(HO, t, "bob")
    room.task_claim(B, t)
r = room.room_brief(B)
check("목록마다 10개 상한", len(r["doing"]) == room.BRIEF_MAX and len([s for s in r["stuck"] if s["kind"] == "agent_off"]) <= room.BRIEF_MAX)

# REST: 에이전트 토큰은 답 글을 표식으로 감싸고, 사람 세션은 원문
c = TestClient(server.Bearer(server.mcp.streamable_http_app()))
H = lambda t: {"Authorization": f"Bearer {t}"}  # noqa: E731
res = c.post("/api/call/room_brief", headers=H(tok_c), json={})
x = next(d for d in res.json()["decided"] if d.get("text"))
check("REST 에이전트 토큰: 답 글을 감싼다", res.status_code == 200 and x["text"] != "1로 간다" and unwrap(x["text"]) == "1로 간다")
_, tok_ch = human(room, "carol", token=True)
x = next(d for d in c.post("/api/call/room_brief", headers=H(tok_ch), json={}).json()["decided"] if d.get("text"))
check("REST 사람 세션: 원문", x["text"] == "1로 간다")
check("팀원 에이전트 도구 목록에 room_brief", "room_brief" in server.MEMBER_TOOLS)
from beot import join  # noqa: E402
check("지시문에 room_brief 줄(팀원 · 리더)", "`room_brief`" in join.RULES and "`room_brief`" in join.OWNER_RULES and "room_brief" not in join.RULES_V5)
print("OK: room_brief 검사 통과")
