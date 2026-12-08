"""S17a 묶음 12 · 13 (h): 일마다 기기 1대 · 실행 자리 · 이어받기. 서버 프로세스 없이 시험한다. 실행: python test_device_task.py"""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)
import os
import tempfile
from datetime import datetime, timedelta

from beot.room import Room, RoomError
from _human import human

tmp = tempfile.mkdtemp()


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


def err(fn, *a, **k):
    try:
        fn(*a, **k)
    except RoomError as e:
        return str(e)
    return None


clock = [datetime(2026, 11, 18, 9, 0)]
room = Room(os.path.join(tmp, "room.db"), now=lambda: clock[0])
room.init("alice")
tok_b = room.admin_add("bob", "member")
HO, HB = human(room, "alice"), human(room, "bob")
A = room.auth(room.device_token_create(HB, "pcA")["token"])
B = room.auth(room.device_token_create(HB, "pcB")["token"])
OLD = room.auth(tok_b)  # 기본 기기


def new_task(title="t"):
    t = room.task_create(HO, title)["id"]
    room.task_assign(HO, t, "bob")
    return t


# --- 묶음 12: 일마다 기기 1대 ---
t1 = new_task()
room.task_claim(A, t1)
mine = {t["id"]: t for t in room.my_tasks(B)}
check("맡은 기기가 기록되고 my_tasks가 here를 준다", mine[t1]["device"] == "pcA" and mine[t1]["here"] is False
      and {t["id"]: t for t in room.my_tasks(A)}[t1]["here"] is True)
e = err(room.task_submit, B, t1, f"member/bob/{t1}", "요약")
check("기기 A가 맡은 일을 B가 제출하면 거부", e and "pcA" in e and f"beot take {t1}" in e)
check("rd_ 기기의 사건에는 device가 남는다('기본'은 없다)", [e for e in room.events_since(HO, 0) if e["kind"] == "task_claim"][-1]["data"].find('"device": "pcA"') >= 0)
check("B의 task_note도 거부, A는 된다", err(room.task_note, B, t1, "메모") and room.task_note(A, t1, "메모"))
check("사람 세션은 기기 검사를 받지 않는다", room.task_note(HB, t1, "사람 메모"))
room.task_submit(A, t1, f"member/bob/{t1}", "요약")
room.review_decide(HO, t1, False, reason="다시")
room.task_claim(B, t1)
check("반려 뒤 B가 맡으면 B", {t["id"]: t for t in room.my_tasks(B)}[t1]["device"] == "pcB")
check("briefing의 일에도 here가 있다", {t["id"]: t for t in room.briefing(A)["tasks"]}[t1]["here"] is False)

# 실행 자리: 같은 멤버의 첫 기기만 ok
r1, r2 = room.wake_claim(A, "ask:10"), room.wake_claim(B, "ask:10")
check("wake_claim 첫 기기만 ok", r1 == {"ok": True} and r2 == {"ok": False, "device": "pcA"} and room.wake_claim(A, "ask:10") == {"ok": True})
check("남의 실행 자리는 따로다(멤버마다)", room.wake_claim(HO | {"via": "room", "device": "기본"}, "ask:10") == {"ok": True})
check("열쇠 형식이 틀리면 거부", err(room.wake_claim, A, "x" * 300) and err(room.wake_claim, A, ""))
clock[0] += timedelta(days=8)
room.stale_check()
check("7일 넘은 실행 자리는 stale_check가 지운다", room.wake_claim(B, "ask:10") == {"ok": True})
print("묶음 12 통과")

# --- 묶음 13: 이어받기(task_take) · 가지 고정 · 다른 기기의 사건은 변경 ---
t2 = new_task("Fix Login")
got = room.task_claim(A, t2)
check("맡을 때 가지 이름을 고정한다", got["branch"] == f"member/bob/{t2}-fix-login")
room.task_edit(HO, t2, title="Totally New Title")
check("제목을 바꿔도 branch 그대로", {t["id"]: t for t in room.my_tasks(B)}[t2]["branch"] == f"member/bob/{t2}-fix-login")
seen = room.briefing(B)["seq"]
mv = room.task_take(B, t2)
check("task_take: 이 기기로 옮기고 옛 기기를 알려 준다", mv["device"] == "pcB" and mv["old"] == "pcA")
check("옮긴 뒤 옛 기기의 제출은 거부, 새 기기는 here", err(room.task_submit, A, t2, mv["branch"], "늦은 제출")
      and {t["id"]: t for t in room.my_tasks(B)}[t2]["here"] is True)
room.task_note(B, t2, "B가 이어서 한다")
room.task_take(A, t2)
check("같은 사람의 다른 기기가 남긴 사건(B 메모 · 옮김)은 A에게 변경이다(_stale_guard)",
      "바뀌었다" in (err(room.task_submit, A, t2, mv["branch"], "s", seen_seq=seen) or ""))
last = room.briefing(A)["seq"]
room.task_note(A, t2, "A 메모")
check("내 기기가 남긴 사건은 변경이 아니다", room.task_submit(A, t2, mv["branch"], "s", seen_seq=last)["state"] == "submitted")
t4 = room.task_create(HO, "담당 없음")["id"]
check("남의 일 · 담당 없는 일은 옮기지 못한다", err(room.task_take, B, t4))
t3 = new_task()
check("assigned 일은 옮기지 않는다(맡지 않은 일)", err(room.task_take, B, t3))
room.task_claim(A, t3)
room.task_submit(A, t3, f"member/bob/{t3}", "요약")
check("submitted 일은 옮기지 않는다", err(room.task_take, B, t3))
check("사람 세션(기기 없음)은 옮기지 못한다", err(room.task_take, HB, t2))
t5 = new_task()
room.task_claim(A, t5)
s5 = room.briefing(A)["seq"]
room.chat_post(A, "진행 중", task=t5)
check("기기 rd_가 남긴 자기 일 스레드 글은 변경이 아니다(검토 지적)", room.task_submit(A, t5, f"member/bob/{t5}", "s", seen_seq=s5)["state"] == "submitted")
from beot import join, plan  # noqa: E402
check("가지 이름 규칙은 서버(plan)와 join이 같다", all(plan.branch_name("bob", 5, x) == join.branch_name("bob", 5, x) for x in ("Add Login Page!!", "로그인 화면", "a" * 80, "", None)))
print("묶음 13 통과")
