"""검색(room.search) 검사: 일 제목·본문, 대화, DM 비공개, LIKE 특수문자, 한도. 실행: python tests\\test_search.py"""
import _path  # noqa: F401
from _human import human  # noqa: E402
import os
import tempfile

from beot.room import Room, RoomError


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


room = Room(os.path.join(tempfile.mkdtemp(), "room.db"))
room.init("alice")
O = human(room, "alice")
B, C, V = (room.auth(room.admin_add(n, r)) for n, r in (("bob", "member"), ("carol", "member"), ("dave", "viewer")))

room.task_create(O, "로그인 화면 만들기", "비밀번호 찾기 링크도 넣는다")
room.task_create(O, "API 문서", "검색 기능 설명. 100% 완성이 목표_끝")
room.task_create(O, "배포 점검", "")
room.chat_post(B, "로그인 버그를 봤어요")
room.chat_post(C, "점검은 내일 합니다")
room.chat_post(B, "비밀 계획은 둘만", channel="dm:bob:carol")

r = room.search(V, "로그인")
check("제목에서 찾는다(보기 전용도 볼 수 있다)", [t["title"] for t in r["tasks"]] == ["로그인 화면 만들기"] and r["tasks"][0]["snippet"] == "")
check("본문에서 찾고 둘레 글을 보여 준다", [t["id"] for t in room.search(O, "찾기 링크")["tasks"]] == [1] and "찾기 링크" in room.search(O, "찾기 링크")["tasks"][0]["snippet"])
check("대화에서 찾는다", [m["actor"] for m in room.search(O, "로그인")["chats"]] == ["bob"])
check("대화 결과는 최근 글이 먼저", [m["text"] for m in room.search(O, "점검")["chats"]] == ["점검은 내일 합니다"] and [t["title"] for t in room.search(O, "점검")["tasks"]] == ["배포 점검"])
check("DM은 두 사람만 찾는다", len(room.search(B, "비밀 계획")["chats"]) == 1 and len(room.search(C, "비밀 계획")["chats"]) == 1)
check("DM은 리더·다른 사람에게 나오지 않는다", not room.search(O, "비밀 계획")["chats"] and not room.search(V, "비밀 계획")["chats"])
check("DM이 아닌 '비밀번호' 일 본문은 모두 찾는다", len(room.search(V, "비밀번호")["tasks"]) == 1)
check("LIKE 특수문자(% _)는 글자로 찾는다", [t["id"] for t in room.search(O, "100%")["tasks"]] == [2] and [t["id"] for t in room.search(O, "목표_끝")["tasks"]] == [2] and not room.search(O, "%")["tasks"][1:])
check("_가 아무 글자와 맞지 않는다", not room.search(O, "목표_")["tasks"][1:] and not room.search(O, "목_표")["tasks"])
check("대소문자 무시(영문)", [t["id"] for t in room.search(O, "api")["tasks"]] == [2])
check("없으면 빈 목록", room.search(O, "없는낱말") == {"q": "없는낱말", "tasks": [], "chats": []})
check("빈 검색어·너무 긴 검색어는 거부", "검색어" in fails(room.search, O, "  ") and "검색어" in fails(room.search, O, "가" * 101))
HB = human(room, "bob")  # 사람 세션: 비세션 글 60개는 연쇄 한도(G5-2)에 걸린다
for i in range(60):
    room.chat_post(HB, f"반복 글 {i}")
check("결과는 limit까지(기본 50, 최대 100)", len(room.search(O, "반복 글")["chats"]) == 50 and len(room.search(O, "반복 글", limit=1000)["chats"]) == 60 and len(room.search(O, "반복 글", limit=3)["chats"]) == 3)
# 같이 고친 버그: 전체 채널 글(채널 값이 없음)이 events_since에서 빠지던 것. DM은 두 사람에게만 보인다
ev = lambda who: [(e["kind"], __import__("json").loads(e["data"]).get("text")) for e in room.events_since(who, 0) if e["kind"] == "chat"]  # noqa: E731
check("events_since: 전체 채널 글이 모두에게 보인다", ("chat", "로그인 버그를 봤어요") in ev(C) and ("chat", "로그인 버그를 봤어요") in ev(O) and ("chat", "로그인 버그를 봤어요") in ev(V))
check("events_since: DM은 두 사람에게만 보이고 리더에게도 안 보인다", ("chat", "비밀 계획은 둘만") in ev(C) and ("chat", "비밀 계획은 둘만") in ev(B) and ("chat", "비밀 계획은 둘만") not in ev(O) and ("chat", "비밀 계획은 둘만") not in ev(V))
print("ALL PASS")
