"""리더 에이전트 토큰(ra_…) 검사. 실행: python tests\\test_agent_token.py"""
import _path  # noqa: F401
from _human import human
import json
import os
import tempfile
from datetime import datetime, timedelta

from beot.room import AGENT_DAYS, Room, RoomError


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


def fails(fn, *a, **kw):
    try:
        fn(*a, **kw)
    except RoomError as e:
        return str(e)
    return ""


clock = [datetime(2026, 11, 12, 9, 0, 0)]
room = Room(os.path.join(tempfile.mkdtemp(), "room.db"), now=lambda: clock[0])
owner_tok = room.init("alice")
O = room.auth(owner_tok)
room.admin_add("bob", "member")
B = human(room, "bob")
H = human(room, "alice")  # 사람 전용 동작(토큰 만들기·끊기)은 사람 세션으로

check("팀원은 만들 수 없다", "권한" in fails(room.agent_token_create, B) and "권한" in fails(room.agent_token_revoke, B) and "권한" in fails(room.agent_token_info, B))
check("처음에는 에이전트 토큰이 없다", room.agent_token_info(O) == {"exists": False, "expires": None})

r = room.agent_token_create(H)
tok = r["token"]
check("ra_ 토큰을 만든다(수명 표시)", tok.startswith("ra_") and len(tok) == 35 and r["days"] == AGENT_DAYS)
A = room.auth(tok)
check("그 토큰은 리더로 인증된다(검토 권한 포함)", A["name"] == "alice" and A["role"] == "owner" and A["can_review"])
check("리더 로그인 토큰은 그대로 쓸 수 있다", room.auth(owner_tok)["name"] == "alice")
check("정보에는 토큰 값이 없고 만료만 있다", room.agent_token_info(O)["exists"] and tok not in json.dumps(room.agent_token_info(O)))
check("에이전트 토큰으로는 사람 전용 동작(일 만들기)이 거부된다", "사람이 로그인한 화면" in fails(room.task_create, A, "에이전트가 만든 일", "")
      and "사람이 로그인한 화면" in fails(room.agent_token_create, A))
with room._db() as db:
    check("DB에는 해시만 있다", not db.execute("SELECT 1 FROM agent_tokens WHERE token_hash=?", (tok,)).fetchone()
          and tok not in json.dumps([dict(e) for e in room.events_since(O, 0)], ensure_ascii=False))
check("기록에 만든 사실이 남는다(토큰 값은 없다)", any(e["kind"] == "agent_token_create" for e in room.events_since(O, 0)))

r2 = room.agent_token_create(H)
check("새로 만들면 이전 토큰은 무효다", "인증 실패" in fails(room.auth, tok) and room.auth(r2["token"])["name"] == "alice")

clock[0] += timedelta(days=AGENT_DAYS, seconds=1)
check("수명이 지나면 인증되지 않고 정보도 없다", "인증 실패" in fails(room.auth, r2["token"]) and room.agent_token_info(O)["exists"] is False)
clock[0] -= timedelta(days=AGENT_DAYS, seconds=1)

r3 = room.agent_token_create(H)
check("끊으면 바로 무효다", room.agent_token_revoke(H) == {"revoked": True} and "인증 실패" in fails(room.auth, r3["token"]) and room.agent_token_revoke(H) == {"revoked": False})

r4 = room.agent_token_create(H)
room.rotate("alice")
check("리더 토큰을 재발급하면 에이전트 토큰도 끊긴다", "인증 실패" in fails(room.auth, r4["token"]))

O = room.auth(room.rotate("alice"))
r5 = room.agent_token_create(H)
room.revoke("alice")
check("리더가 폐기되면 에이전트 토큰도 인증되지 않는다", "인증 실패" in fails(room.auth, r5["token"]))
check("팀원 토큰으로 ra_ 모양을 흉내 내도 실패한다", "인증 실패" in fails(room.auth, "ra_" + "0" * 32))
print("ALL PASS")
