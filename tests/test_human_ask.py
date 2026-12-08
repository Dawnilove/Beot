"""M2 발견 21: 사람이 화면에서 @로 부르거나 DM을 보내면 ask로 기록되어 상대 도우미가 깬다. 실행: python test_human_ask.py"""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)
import json
import os
import tempfile

from _human import human

from beot import agent
from beot.room import Room


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


r = Room(os.path.join(tempfile.mkdtemp(), "ask.db"))
r.init("alice")
r.admin_add("bob", "member")
r.admin_add("carol", "member")
A = human(r, "alice")
BOB_AGENT = {"name": "bob", "role": "member", "via": "room"}


def last():
    e = [x for x in r.events_since(A, 0, 1000) if x["kind"] == "chat"][-1]
    return e, json.loads(e["data"])


r.chat_post(A, "@bob 이것 좀 봐 줘")
e, d = last()
check("사람의 @ 글은 ask로 기록되고 bob의 도우미가 깬다", d.get("msg_kind") == "ask" and agent.asks_me(e, "bob") and not agent.asks_me(e, "carol"))
r.chat_post(A, "DM으로 물어본다", channel="dm:alice:bob")
e, d = last()
check("사람의 DM은 ask로 기록되고 상대 도우미가 깬다", d.get("msg_kind") == "ask" and agent.asks_me(e, "bob"))
r.chat_post(A, "모두 수고했다")
e, d = last()
check("@가 없는 사람 글은 note로 남는다(깨우지 않는다)", "msg_kind" not in d and not agent.asks_me(e, "bob"))
r.chat_post(A, "@alice 내 메모")
e, d = last()
check("자기 이름만 부른 글은 note로 남는다", "msg_kind" not in d)
r.chat_post(BOB_AGENT, "@carol 에이전트 메모")
e, d = last()
check("에이전트(프로젝트 토큰)의 note는 @가 있어도 note다(R-2 · K6 규칙 그대로)", "msg_kind" not in d and not agent.asks_me(e, "carol"))
print("OK: 사람 글 깨우기 검사 통과")
