"""내보낸 멤버 지우기(room.member_delete) 검사. 실행: python tests\\test_member_delete.py"""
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
tok_b = room.admin_add("bob", "member")
B = human(room, "bob")
room.admin_add("carol", "member")
C = room.auth(room.admin_add("dave", "member"))
names = lambda: sorted(m["name"] for m in room.members_list(O))  # noqa: E731

check("팀원은 지울 수 없다", "권한" in fails(room.member_delete, B, "carol"))
check("내보내지 않은 멤버는 지울 수 없다", "먼저 내보낸" in fails(room.member_delete, O, "carol"))
check("리더는 지울 수 없다", "리더" in fails(room.member_delete, O, "alice"))
check("없는 멤버는 오류", "없는 멤버" in fails(room.member_delete, O, "ghost"))

# bob: 배정된 일·승인된 일이 있다. carol: 진행 중 일이 있다
t1 = room.task_create(O, "배정만", "")
t2 = room.task_create(O, "이미 끝남", "")
t3 = room.task_create(O, "진행 중", "")
t1, t2, t3 = (t["id"] if isinstance(t, dict) else t for t in (t1, t2, t3))
room.task_assign(O, t1, "bob")
room.task_assign(O, t2, "bob")
room.task_assign(O, t3, "carol")
with room._db() as db:
    db.execute("UPDATE tasks SET state='approved' WHERE id=?", (t2,))
    db.execute("UPDATE tasks SET state='claimed' WHERE id=?", (t3,))
room.chat_post(B, "안녕하세요")
tok_sc = room.section_token_create(B, "docs")["token"]
code = room.invite_create("bob", {"x": 1}, 1)
left = room.revoke("bob")
check("A21: 내보내면 승인 안 된 담당 일 목록을 돌려준다(승인된 일은 뺀다)", [t["id"] for t in left] == [t1])
with room._db() as db:
    check("A21: 그 멤버의 추가 폴더 토큰 · 안 쓴 초대 코드도 끊는다", fails(room.auth, tok_sc) != "" and not db.execute("SELECT 1 FROM invites WHERE name='bob'").fetchone())
check("A21: 진행 중 일도 목록에 있다", [t["state"] for t in room.revoke("carol")] == ["claimed"])
r = room.member_delete(O, "bob")
check("내보낸 멤버를 지운다(배정만 된 일은 풀린다)", r == {"name": "bob", "deleted": True, "freed": 1} and "bob" not in names())
tasks = {t["id"]: t for t in room.task_list(O)}
check("배정만 된 일은 담당 없는 대기로, 승인된 일은 이름이 남는다", tasks[t1]["state"] == "open" and not tasks[t1]["assignee"] and tasks[t2]["assignee"] == "bob" and tasks[t2]["state"] == "approved")
check("기록(대화)은 남는다", any(m["actor"] == "bob" for m in room.chat_read(O)))
check("지운 멤버의 토큰은 더 쓸 수 없다", fails(room.auth, tok_b) != "")
check("진행 중 일이 있으면 거부한다", "진행 중" in fails(room.member_delete, O, "carol") and "carol" in names())
with room._db() as db:
    db.execute("UPDATE tasks SET state='open', assignee=NULL WHERE id=?", (t3,))
check("일을 정리하면 지울 수 있다", room.member_delete(O, "carol")["deleted"] and "carol" not in names())
check("기록에 member_delete가 남는다", [e["kind"] for e in room.events_since(O, 0)].count("member_delete") == 2)
check("같은 이름으로 다시 초대할 수 있다", room.admin_add("bob", "member") and "bob" in names())
print("ALL PASS")
