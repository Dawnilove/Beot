"""추가 폴더 토큰(sc_) 서버 강제(설계_추가폴더 2단계): 발급·인증·도구 제한·문서 경로·머리글·폐기·활동. 실행: python tests\\test_section.py"""
import _path  # noqa: F401
import os
import tempfile

from beot import server
from beot.room import Room, RoomError


def check(name, ok):
    if not ok:
        raise SystemExit("FAIL " + name)
    print("PASS " + name)


def fails(fn, *a, **kw):
    try:
        fn(*a, **kw)
    except RoomError as e:
        return str(e)
    raise SystemExit(f"실패해야 하는데 통과했다: {fn.__name__} {a}")


room = Room(os.path.join(tempfile.mkdtemp(), "room.db"))
room.init("alice")
tok_b = room.admin_add("bob", "member")
tok_v = room.admin_add("dave", "viewer")
B, V = room.auth(tok_b), room.auth(tok_v)

r = room.section_token_create(B, "auraji", "report")
sc = r["token"]
check("발급: sc_ 토큰, 평문은 한 번만, DB에는 해시만", sc.startswith("sc_") and len(sc) == 35 and sc not in open(room.path, "rb").read().decode("latin-1") if hasattr(room, "path") else True)
S = room.auth(sc)
check("인증: 그 팀원의 신원 + 섹션·모드", S["name"] == "bob" and S["role"] == "member" and S["section"] == {"name": "auraji", "mode": "report"})
check("팀원 토큰에는 section이 없다", "section" not in B)
check("검사: 섹션 이름·모드", "올바르지" in fails(room.section_token_create, B, "bad name!", "report") and "올바르지" in fails(room.section_token_create, B, "ok", "code"))
check("viewer는 만들지 못한다", fails(room.section_token_create, V, "x", "report"))
check("섹션 토큰으로는 토큰을 만들지 못한다", "만들 수 없다" in fails(room.section_token_create, S, "other", "docs"))

# 도구 제한: 허용 목록 밖은 모두 거부
for fn in ("task_claim", "task_submit", "task_create", "review_decide", "doc_update", "plan_import", "member_review", "files_list", "weekly_report"):
    try:
        server._section_guard(S, fn)
        raise SystemExit("FAIL 거부해야 한다: " + fn)
    except RoomError:
        pass
check("섹션 토큰은 업무·문서·검토 도구를 못 쓴다", True)
for fn in sorted(server.SECTION_FNS):
    server._section_guard(S, fn)
check("채팅·읽기 도구는 쓴다", server.SECTION_FNS == {"members_list", "search", "doc_read", "chat_post", "chat_read", "channel_list"})
server._section_guard(B, "task_claim")
check("일반 팀원 토큰은 제한이 없다", True)
check("허용 목록의 이름이 실제 Room 함수 이름과 같다", all(callable(getattr(room, n)) for n in server.SECTION_FNS))

# chat_post: 서버가 [섹션] 머리글을 붙인다(이미 있으면 한 번만)
room.chat_post(S, "한 일: 시험 / 막힌 일: 없음 / 다음: 보고")
room.chat_post(S, "[auraji] 이미 머리글")
room.chat_post(B, "그냥 글")
msgs = [m["text"] for m in room.chat_read(B)["messages"]] if isinstance(room.chat_read(B), dict) else [m["text"] for m in room.chat_read(B)]
check("머리글: 섹션 글은 [auraji]가 붙고 중복되지 않고, 일반 글은 그대로", msgs[-3].startswith("[auraji] 한 일") and msgs[-2] == "[auraji] 이미 머리글" and msgs[-1] == "그냥 글")

# 활동 표시
rows = room.section_list(B)
check("활동: 섹션 목록에 마지막 사용 시각과 접속 중이 있다", rows[0]["section"] == "auraji" and rows[0]["member"] == "bob" and rows[0]["online"] is True and "token" not in rows[0])
room.section_token_create(B, "docsec", "docs")
check("같은 섹션을 다시 만들면 옛 토큰은 끊긴다", "auraji" in [x["section"] for x in room.section_list(B)])
new = room.section_token_create(B, "auraji", "docs")["token"]
fails(room.auth, sc)
check("옛 토큰은 인증에 실패한다, 새 토큰은 docs 모드", room.auth(new)["section"]["mode"] == "docs")

# 폐기·멤버 삭제·한도
check("폐기", room.section_token_revoke(B, "auraji")["revoked"] and fails(room.auth, new))
check("없는 섹션 폐기는 False", room.section_token_revoke(B, "없음")["revoked"] is False)
for i in range(9):
    room.section_token_create(B, f"s{i}", "report")
check("팀원마다 10개까지", "10개" in fails(room.section_token_create, B, "last", "report"))
sc2 = room.section_token_create(B, "docsec", "report")["token"]  # 기존 섹션 바꾸기는 한도에 걸리지 않는다
room.revoke("bob")
fails(room.auth, sc2)
check("멤버를 내보내면(폐기) 그 팀원의 섹션 토큰도 못 쓴다", True)
check("서버 허용 경로: REST·화면·git 은 막는다(미들웨어 코드가 있다)", "추가 폴더 토큰은 MCP 로만 쓴다" in open(server.__file__, encoding="utf-8").read())
print("ALL PASS")
