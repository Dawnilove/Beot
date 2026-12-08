"""대화 종류(kind)·reply_to·DM·요청 폭주 제한 검사(설계 R 3·4절). 실행: python test_chat_kind.py"""
import _path  # noqa: F401
from _human import human
import os
import tempfile

from beot import room as roommod
from beot.room import Room, RoomError


def fails(fn, *a, **kw):
    try:
        fn(*a, **kw)
    except RoomError as e:
        return str(e)
    raise SystemExit(f"실패해야 하는데 통과했다: {fn.__name__} {a} {kw}")


room = Room(os.path.join(tempfile.mkdtemp(), "room.db"))
O = room.auth(room.init("alice"))
B, C, V = (room.auth(room.admin_add(n, r)) for n, r in (("bob", "member"), ("carol", "member"), ("dave", "viewer")))

# 하위 호환: 인자 없이 쓰면 note
room.chat_post(B, "안녕")
m = room.chat_read(B)[-1]
assert m["kind"] == "note" and "reply_to" not in m
fails(room.chat_post, B, "x", kind="shout")

# ask / answer
room.chat_post(B, "스키마 어디 있어?", kind="ask")
ask = room.chat_read(B)[-1]["seq"]
fails(room.chat_post, C, "모름", kind="answer")  # reply_to 필수
fails(room.chat_post, C, "모름", kind="answer", reply_to=m["seq"])  # note에는 못 단다
fails(room.chat_post, C, "모름", kind="answer", reply_to=9999)
room.chat_post(C, "docs/db.md", kind="answer", reply_to=ask)
r = room.chat_read(B)[-1]
assert r["kind"] == "answer" and r["reply_to"] == ask

# decide (M0a-4 · 7): 받는 사람(to)의 사람 세션만 1번 답한다
import inspect
assert "agent" not in inspect.signature(Room.chat_post).parameters and not hasattr(Room, "task_ask")  # M3-2: task_ask는 지웠다
HO = human(room, "alice")
RA = room.auth(room.agent_token_create(HO)["token"])
SC = room.auth(room.section_token_create(HO, "docs")["token"])
room.chat_post(B, "@alice A안/B안 중 무엇?\n1) A안\n2) B안", kind="decide", peer="none")  # 규칙 2: @로 부른 사람. peer: S17a (f)는 test_peer_ask가 본다
dec = room.chat_read(B)[-1]
assert dec["to"] == ["alice"] and dec["options"] == ["A안", "B안"] and dec["answered"] is False
assert roommod.HUMAN_ONLY_MSG == fails(room.chat_post, O, "A", kind="answer", reply_to=dec["seq"])  # 프로젝트 토큰
assert roommod.HUMAN_ONLY_MSG == fails(room.chat_post, RA, "A", kind="answer", reply_to=dec["seq"])  # 리더 에이전트 토큰
HB = human(room, "bob")
assert "alice에게 왔다" in fails(room.chat_post, HB, "A", kind="answer", reply_to=dec["seq"])  # 완료 기준: 글쓴이 bob의 사람 세션도 못 답한다
room.chat_post(HO, "A안", kind="answer", reply_to=dec["seq"])
assert "이미 답한" in fails(room.chat_post, HO, "B안", kind="answer", reply_to=dec["seq"])
assert [m for m in room.chat_read(B) if m["seq"] == dec["seq"]][0]["answered"] is True
room.chat_post(B, "정해 줘", kind="decide", channel="dm:alice:bob", peer="none")  # 규칙 1: 1:1 대화의 상대
assert room.chat_read(B, channel="dm:alice:bob")[-1]["to"] == ["alice"]
room.chat_post(B, "내가 정할 것", kind="decide", peer="none")  # 규칙 3: 부른 사람이 없으면 글쓴이
assert room.chat_read(B)[-1]["to"] == ["bob"]
room.admin_add("eve", "member"); room.revoke("eve")
room.chat_post(C, "@eve 이것은?", kind="decide", peer="none")  # 내보낸 멤버만 부르면 규칙 3
assert room.chat_read(C)[-1]["to"] == ["carol"]
room.chat_post(SC, "섹션의 결정", kind="decide", peer="none")  # 규칙 4: 사람이 아닌 글쓴이는 리더
assert room.chat_read(B)[-1]["to"] == ["alice"]
t = room.task_create(HO, "일", "본문")["id"]
room.chat_post(B, "@carol 스레드 결정\n- 예\n- 아니오", kind="decide", task=t, peer="none")
th = [e for e in room.task_thread(B, t) if e["kind"] == "chat"][-1]["data"]
assert th["to"] == ["carol"] and th["options"] == ["예", "아니오"] and th["answered"] is False
room.chat_post(human(room, "carol"), "예", kind="answer", reply_to=[m for m in room.chat_read(B, task=t)][-1]["seq"], task=t)
assert [e for e in room.task_thread(B, t) if e["kind"] == "chat" and e["data"].get("msg_kind") == "decide"][-1]["data"]["answered"] is True

# DM: 두 사람만. 리더도 못 읽는다
dm = "dm:bob:carol"
fails(room.chat_post, V, "x", channel="dm:bob:dave")  # viewer는 쓰기 불가
room.chat_post(B, "비밀 얘기", channel=dm)
assert room.chat_read(C, channel=dm)[0]["text"] == "비밀 얘기"
fails(room.chat_read, O, channel=dm)
fails(room.chat_post, O, "엿듣기", channel=dm)
fails(room.chat_read, V, channel=dm)
fails(room.chat_post, B, "x", channel="dm:carol:bob")  # 이름 정렬 아님
fails(room.chat_post, B, "x", channel="dm:bob:bob")
fails(room.chat_post, B, "x", channel="dm:bob:ghost")  # 없는 멤버
names = lambda a: [c["name"] for c in room.channel_list(a)]
assert dm in names(B) and dm in names(C) and dm not in names(O) and dm not in names(V)
# 다른 통로로도 새지 않는다: events_since, 기본 채널, 남의 DM 글에 reply_to
assert not any("비밀" in e["data"] for e in room.events_since(O))
assert any("비밀" in e["data"] for e in room.events_since(B))
assert all("비밀" not in x["text"] for x in room.chat_read(O))
dmseq = room.chat_read(B, channel=dm)[0]["seq"]
fails(room.chat_post, O, "x", kind="answer", reply_to=dmseq)

# 폭주 제한
from datetime import datetime, timedelta
room.now = lambda: datetime.now() + timedelta(minutes=5)  # 위 decide 시험의 글을 1분 창 밖으로 민다
roommod.ASK_RATE_MAX = 3
for i in range(3):
    room.chat_post(O, f"q{i}", kind="ask")
assert "1분" in fails(room.chat_post, O, "q3", kind="decide")
room.chat_post(O, "note는 제한 없다")
for i in range(3):
    room.chat_post(B, f"bob {i + 1}번째", kind="ask")  # 멤버별로 센다(alice가 3개를 썼어도 bob은 쓴다)
fails(room.chat_post, B, "bob 4번째", kind="ask")
print("OK test_chat_kind")
