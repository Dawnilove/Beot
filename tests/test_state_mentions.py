"""화면 개선 A4: /api/state의 mention_seq(U-11, 계약 4). 실행: python test_state_mentions.py"""
import _path  # noqa: F401
import os
import re
import tempfile

os.environ["ROOM_DB"] = os.path.join(tempfile.mkdtemp(), "room.db")  # server.py가 읽기 전에 정한다
from starlette.testclient import TestClient

from beot import server
from _human import human

FAILED = []


def check(name, ok):  # 실패해도 끝까지 돌아 한 번에 전부 보인다
    if not ok:
        FAILED.append(name)
    print("PASS" if ok else "FAIL", name)


room = server.room
room.init("alice")
room.admin_add("bob", "member")
HA, tok_a = human(room, "alice", token=True)
HB, tok_b = human(room, "bob", token=True)
room.channel_create(HA, "배포")
c = TestClient(server.Bearer(server.mcp.streamable_http_app()), raise_server_exceptions=False)


def state(tok):
    r = c.get("/api/state", headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code == 200, r.text
    return r.json()


# ① 키 집합: 착수 커밋(2f8535a)의 21칸 + mention_seq 1칸. 값은 정수다
BASE_KEYS = {"agents", "chat", "connections", "devices", "entry", "git", "latest", "limits", "me", "members", "my_tasks", "plan_migrated",
             "review_settings", "reviews", "sections", "started", "tablet_url", "tasks", "tunnel", "usage", "version"}
st = state(tok_b)
check("① 키 집합 = 착수 커밋 + mention_seq 1개", set(st) == BASE_KEYS | {"mention_seq"})
check("① mention_seq는 정수(없으면 0)", type(st["mention_seq"]) is int and st["mention_seq"] == 0)

# 값: 나를 부른 글 중 가장 큰 seq. 다른 채널 · 메인 대화를 모두 넣고, 남을 부른 글은 넣지 않는다
room.chat_post(HA, "@bob 배포 확인", channel="배포")
room.chat_post(HA, "@alice 나를 부른 글이 아니다", channel="배포")
mine = [m["seq"] for m in room.mentions(HB, limit=200)]
check("값 = 나를 부른 글의 가장 큰 seq", len(mine) == 1 and state(tok_b)["mention_seq"] == mine[-1])
room.chat_post(HA, "@bob 메인 대화도 센다")
check("값: 메인 대화 @도 넣는다(서버는 거르지 않는다)", state(tok_b)["mention_seq"] == room.mentions(HB, limit=1)[0]["seq"] > mine[-1])

# 제3자 DM(alice와 carol의 1:1)에서 @bob을 써도 bob은 그 글을 보지 못한다: 값이 변하지 않는다(_not_others_dm)
room.admin_add("carol", "member")
HC, tok_c = human(room, "carol", token=True)
before = state(tok_b)["mention_seq"]
room.chat_post(HA, "@bob 남의 1:1 대화", channel="dm:alice:carol")
check("제3자 DM의 @bob은 bob의 mention_seq를 바꾸지 않는다", state(tok_b)["mention_seq"] == before)

# ② 질의를 새로 쓰지 않는다: _state()는 room.mentions(me, limit=1)을 다시 쓴다
src = open(server.__file__, encoding="utf-8").read()
body = src[src.index("def _state(me)"):]
body = body[:body.index("\n\n\n")]
check("② _state()가 room.mentions(me, limit=1)을 쓴다", "room.mentions(me, limit=1)" in body)
check("② _state()에 새 SQL 없음", not re.search(r"\bSELECT\b|\.execute\(", body))

if FAILED:
    raise SystemExit(f"{len(FAILED)}개 실패")
print("모두 통과")
