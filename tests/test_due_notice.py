"""마감 임박 알림(room.due_check) 검사. 실행: python tests\\test_due_notice.py"""
import _path  # noqa: F401
from _human import human  # noqa: E402
import os
import tempfile
from datetime import datetime, timedelta

from beot.room import Room


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


clock = [datetime(2026, 11, 20, 9, 0)]
room = Room(os.path.join(tempfile.mkdtemp(), "room.db"), now=lambda: clock[0])
room.init("alice")
O = human(room, "alice")
B = room.auth(room.admin_add("bob", "member"))
day = lambda n: (clock[0].date() + timedelta(days=n)).isoformat()  # noqa: E731

ids = {}
for key, n, who in [("tomorrow", 1, "bob"), ("today", 0, None), ("late2", -2, "bob"), ("late5", -5, "bob"), ("far", 3, "bob"), ("nodue", None, "bob"), ("done", 0, "bob")]:
    t = room.task_create(O, key, "", due=day(n) if n is not None else None)
    ids[key] = t["id"] if isinstance(t, dict) else t
    if who:
        room.task_assign(O, ids[key], who)
with room._db() as db:  # 승인된 일은 알리지 않는다
    db.execute("UPDATE tasks SET state='approved' WHERE id=?", (ids["done"],))

got = room.due_check()
check("내일·오늘·3일 안 지연만 알리고 먼 일·옛 지연·마감 없음·승인된 일은 뺀다", sorted(got) == sorted([ids["tomorrow"], ids["today"], ids["late2"]]))
chat = [m for m in room.chat_read(O) if m["actor"] == "system"]
check("프로젝트 대화에 system 글 한 건, 줄마다 번호·제목·때", len(chat) == 1 and "[마감] 3건" in chat[0]["text"] and f"#{ids['tomorrow']} tomorrow · 내일 마감" in chat[0]["text"]
      and f"#{ids['today']} today · 오늘 마감" in chat[0]["text"] and f"#{ids['late2']} late2 · 2일 지연" in chat[0]["text"] and "late5" not in chat[0]["text"])
check("담당자는 @로 부른다(담당 없는 일은 부르지 않는다)", chat[0]["mentions"] == ["bob"] and "· @bob" in chat[0]["text"])
check("같은 날 다시 불러도 또 알리지 않는다", room.due_check() == [] and len([m for m in room.chat_read(O) if m["actor"] == "system"]) == 1)

clock[0] += timedelta(hours=5)
check("같은 날 늦게 불러도 마찬가지", room.due_check() == [])
clock[0] += timedelta(days=1)  # 다음 날: 어제 내일이던 일은 오늘 마감, 오늘이던 일은 1일 지연, 2일 지연이던 일은 3일 지연(한도 안), 3일 뒤 일은 아직 멀다
got2 = room.due_check()
check("다음 날은 아직 끝나지 않은 일을 다시 알린다", sorted(got2) == sorted([ids["tomorrow"], ids["today"], ids["late2"]]))
clock[0] += timedelta(days=8)  # 모두 3일보다 오래 지났다
check("3일이 넘게 지난 일은 더 알리지 않는다", room.due_check() == [])

# 줄 수 한도
room2 = Room(os.path.join(tempfile.mkdtemp(), "room.db"), now=lambda: clock[0])
room2.init("alice")
O2 = human(room2, "alice")
for i in range(14):
    room2.task_create(O2, f"일{i}", "", due=day(0))
room2.due_check()
text = [m for m in room2.chat_read(O2) if m["actor"] == "system"][0]["text"]
check("줄은 10개까지 보이고 나머지는 '외 N건'", text.count("· 오늘 마감") == 10 and text.endswith("외 4건"))
print("ALL PASS")
