"""화면 개선 A8: activity에 검토 사건 3종(U-23) · decide_options의 "@이름" 떼기(U-121). 실행: python test_activity_review.py"""
import _path  # noqa: F401
import os
import tempfile

os.environ["ROOM_DB"] = os.path.join(tempfile.mkdtemp(), "room.db")  # server.py가 읽기 전에 정한다
from starlette.testclient import TestClient

from beot import server
from beot.room import decide_options
from _human import human

FAILED = []


def check(name, ok):  # 실패해도 끝까지 돌아 한 번에 전부 보인다
    if not ok:
        FAILED.append(name)
    print("PASS" if ok else "FAIL", name)


room = server.room
tok_o = room.init("alice")
O = room.auth(tok_o)
HO, tok_h = human(room, "alice", token=True)
room.task_create(HO, "일1")

# ---- U-23: 검토 사건 3종이 activity에 나온다. 사건은 _log로 바로 남긴다(검토 흐름 자체는 다른 시험이 본다) ----
with room._db() as db:
    # 칸은 room_task.py가 남기는 모양과 같다(빠지면 /api/state가 500이 된다)
    room._log(db, "alice", "review_first", via="agent", task=1, verdict="pass", model="m", effort="e")
    room._log(db, "alice", "agent_final_grant", via="session", task=1, sha="abc", model="m", effort="e", expires="2099-01-01T00:00:00")
    room._log(db, "system", "review_final", via="system", task=1, verdict="pass", reason="", model="m", effort="e")
    room._log(db, "alice", "login", via="session")  # 접속 기록은 계속 빠진다
kinds = [e["kind"] for e in room.activity(O)]
for kind in ("review_first", "review_final", "agent_final_grant"):
    check(f"U-23 activity에 {kind}", kind in kinds)
check("U-23 activity에 login 없음", "login" not in kinds)
check("U-23 기존 task_create 그대로", "task_create" in kinds)

# ---- U-121: 선택지 끝의 "@이름"을 뗀다 ----
check("U-121 끝 @demo 뗌", decide_options("결정해 줘\n1) 그대로 둔다 @demo\n2) 지운다 @demo") == ["그대로 둔다", "지운다"])
check("U-121 @ 여러 개도 뗌", decide_options("- 가 @a @b") == ["가"])
check("U-121 @가 없으면 그대로", decide_options("1) 가 나\n2) 다") == ["가 나", "다"])
check("U-121 가운데 @는 그대로", decide_options("1) @demo 에게 맡긴다") == ["@demo 에게 맡긴다"])
check("U-121 메일 주소 꼴은 그대로", decide_options("1) a@b.c 로 보낸다") == ["a@b.c 로 보낸다"])
check("U-121 @만 남는 줄은 원문 유지", decide_options("1) @demo") == ["@demo"])

# ---- /api/state 키 집합이 착수 커밋(2f8535a)과 같다 ----
BASE_KEYS = {"agents", "chat", "connections", "devices", "entry", "git", "latest", "limits", "me", "members", "my_tasks", "plan_migrated",
             "review_settings", "reviews", "sections", "started", "tablet_url", "tasks", "tunnel", "usage", "version"}  # 2f8535a에서 이 시험으로 뽑은 값
c = TestClient(server.Bearer(server.mcp.streamable_http_app()), raise_server_exceptions=False)
res = c.get("/api/state", headers={"Authorization": f"Bearer {tok_h}"})
check("/api/state 200", res.status_code == 200)
st = res.json()
print("state keys:", sorted(st))
check("/api/state 키 집합이 2f8535a와 같다(A4가 mention_seq 1칸을 더했다)", set(st) - {"mention_seq"} == BASE_KEYS)

if FAILED:
    raise SystemExit(f"{len(FAILED)}개 실패")
print("모두 통과")
