"""S17a 묶음 7 (f): 에이전트의 decide는 담당 에이전트에게 먼저 물어야 한다(peer). 서버 프로세스 없이 시험한다. 실행: python test_peer_ask.py"""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)
import json
import os
import tempfile
from datetime import datetime, timedelta

os.environ["ROOM_DB"] = os.path.join(tempfile.mkdtemp(), "room.db")

from beot import server
from beot.room import RoomError
from _human import human


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


def fails(fn, *a, **k):
    try:
        fn(*a, **k)
    except RoomError as e:
        return str(e)
    return ""


room = server.room
room.init("alice")
B, C = (room.auth(room.admin_add(n, "member")) for n in ("bob", "carol"))
HO, HB = human(room, "alice"), human(room, "bob")
t = room.task_create(HO, "일")["id"]


def last_seq():
    return room.briefing(B)["seq"]


def decide(actor, **k):
    return room.chat_post(actor, "@alice 1) 가 2) 나", task=t, kind="decide", **k)


check("에이전트 decide에 peer 없음 → 거부", "먼저 묻는다" in fails(decide, B))
check("사람 세션 decide는 peer 없이 받는다", decide(HB)["posted"])
room.chat_post(B, "@carol 어느 쪽?", task=t, kind="ask")
ask1 = last_seq()
check("답 없는 ask, 30분 전 → 거부", "답을 기다린다" in fails(decide, B, peer=ask1))
room.chat_post(C, "모르겠다", task=t, kind="answer", reply_to=ask1)
check("답 있는 ask → 받음", decide(B, peer=ask1)["posted"])
ev = json.loads(room.events_since(HO, 0)[-1]["data"])
check("사건에 peer(ask 번호)", ev["peer"] == ask1)
room.chat_post(B, "@carol 또?", task=t, kind="ask")
ask2 = last_seq()
room.now = lambda: datetime.now() + timedelta(minutes=31)
check("답 없는 ask, 30분 뒤 → 받음", decide(B, peer=ask2)["posted"])
room.now = datetime.now
room.chat_post(C, "@bob 너는?", task=t, kind="ask")
check("내 ask가 아님 → 거부", "내가 올린 ask" in fails(decide, B, peer=last_seq()))
room.chat_post(B, "혼잣말", task=t, kind="ask")
check("아무도 부르지 않은 ask → 거부", "부르지 않았다" in fails(decide, B, peer=last_seq()))
check("peer가 이상한 값 → 거부", "정수" in fails(decide, B, peer="12"))
check("peer=\"none\" → 받음", decide(B, peer="none")["posted"])
check("사건에 none이 남음", json.loads(room.events_since(HO, 0)[-1]["data"])["peer"] == "none")
ds = room.decides_for(HO)
d1 = next(d for d in ds if d.get("peer") == ask1)
check("결정 칸에 앞 질문과 답", d1["peer_ask"] == "@carol 어느 쪽?" and d1["peer_answer"] == [{"actor": "carol", "text": "모르겠다"}])
check("결정 칸에 none 표시값", any(d.get("peer") == "none" for d in ds))
room.chat_post(B, "비밀 질문", channel="dm:bob:carol", kind="ask")
ask_dm = last_seq()
room.chat_post(C, "비밀 답", channel="dm:bob:carol", kind="answer", reply_to=ask_dm)
decide(B, peer=ask_dm)
d_dm = next(d for d in room.decides_for(HO) if d.get("peer") == ask_dm)
check("검토 반영: DM으로 물은 peer는 결정 칸에 내용을 보이지 않는다", d_dm.get("peer_dm") is True and "peer_ask" not in d_dm and "peer_answer" not in d_dm)
# K3: 연쇄 한도에 닿은 스레드는 ask를 못 올리므로 peer 없이 받고 brake로 남긴다
room.room_limits_set(HO, chain_max=2)
t2 = room.task_create(HO, "연쇄")["id"]
room.chat_post(B, "메모 1", task=t2)
room.chat_post(C, "메모 2", task=t2)
check("연쇄 한도면 ask는 거부", fails(room.chat_post, B, "@carol ?", task=t2, kind="ask") != "")
room.chat_post(B, "@alice 1) 가 2) 나", task=t2, kind="decide")
check("연쇄 한도면 peer 없이 받고 brake", json.loads(room.events_since(HO, 0)[-1]["data"]).get("peer") == "brake")
from beot import join  # noqa: E402
check("지시문에 peer 줄(팀원 · 리더)", "`peer`" in join.RULES and "`peer`" in join.OWNER_RULES)
print("OK: 에이전트끼리 묻기 검사 통과")
