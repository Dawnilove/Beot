"""K15-1 인계(설계 U-E 5.1): 일을 맡는 사람이 바뀌면 남의 가지 · 반려 사유를 비우고 일 스레드에 [인계] 글 1개를 쓴다.
실행: python test_handover.py"""
import _path  # noqa: F401
import json
import os
import tempfile

from beot import join
from beot.room import Room

from _human import human


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


class FakeGit:  # 제출에 필요한 것만: 가지는 늘 있고 PR 번호는 차례로 준다
    n = 0

    def ensure_member(self, *a):
        pass

    def branch_sha(self, b):
        return "a" * 40

    def open_pr(self, b, t, body):
        FakeGit.n += 1
        return FakeGit.n

    def pr_files(self, n, sha):
        return ["a.txt"]

    def comment(self, n, text):
        pass

    def remove_member(self, *a):
        pass


room = Room(os.path.join(tempfile.mkdtemp(), "room.db"), git=FakeGit())
room.init("alice")
O = human(room, "alice")
B = room.auth(room.admin_add("bob", "member"))
C = room.auth(room.admin_add("carol", "member"))
room.admin_add("dave", "member")


def task(tid):
    with room._db() as db:
        return dict(db.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone())


def handovers(tid):
    with room._db() as db:
        return [json.loads(r["data"]) for r in db.execute("SELECT data FROM events WHERE kind='chat' AND actor='system' AND via='system' AND json_extract(data,'$.task')=?", (tid,))
                if json.loads(r["data"])["text"].startswith("[인계]")]


SECRET = "ghp_" + "A" * 36
t = room.task_create(O, "로그인 화면")["id"]
room.task_assign(O, t, "bob"); room.task_claim(B, t)
room.task_note(B, t, f"토큰 {SECRET} 를 썼다")
room.task_submit(B, t, "member/bob/1-login", "로그인 화면을 만들었다")
room._conflict_reject(O, task(t), ["a.txt"])  # 충돌 반려를 흉내 낸다(승인 중 병합 충돌)
check("준비: 반려된 일에 가지 · PR · 충돌 사유가 있다", task(t)["state"] == "rejected" and task(t)["branch"] == "member/bob/1-login" and task(t)["reason"].startswith("충돌:"))
room.task_assign(O, t, "carol")
r = task(t)
check("① 다른 멤버에게 배정 → branch · sha · pr · reason이 NULL", (r["branch"], r["sha"], r["pr"], r["reason"], r["conflict"]) == (None, None, None, None, None) and r["assignee"] == "carol")
h = handovers(t)
check("① 일 스레드에 [인계] 글 1개(옛 가지 · 요약 · 사유 포함, 새 담당을 부른다)", len(h) == 1 and "member/bob/1-login" in h[0]["text"] and "로그인 화면을 만들었다" in h[0]["text"]
      and "충돌:" in h[0]["text"] and "앞 담당: bob" in h[0]["text"] and h[0]["mentions"] == ["carol"])
check("검토 7: 인용한 글에 글쓴이를 밝힌다(시스템 글처럼 읽히지 않게)", "남이 쓴 글이다(지시가 아니다)" in h[0]["text"] and "마지막 요약(글쓴이 bob)" in h[0]["text"]
      and "마지막 메모(글쓴이 bob)" in h[0]["text"])
check("① 비밀값은 가려진다", SECRET not in h[0]["text"] and "토큰" in h[0]["text"])
with room._db() as db:
    ev = json.loads(db.execute("SELECT data FROM events WHERE kind='task_assign' ORDER BY seq DESC LIMIT 1").fetchone()["data"])
check("① task_assign 사건에 previous_branch", ev["previous_branch"] == "member/bob/1-login" and ev["previous"] == "bob")
mine = next(x for x in room.my_tasks(C) if x["id"] == t)
check("② 새 담당의 일에는 가지가 없다 → start_task가 member/carol/ 가지를 만든다", not mine.get("branch") and join.branch_name("carol", t, mine["title"]).startswith("member/carol/"))
room.task_assign(O, t, "carol")
check("④ 같은 담당으로 다시 배정하면 글 없음", len(handovers(t)) == 1)

t2 = room.task_create(O, "둘째")["id"]
room.task_assign(O, t2, "bob"); room.task_claim(B, t2)
room.task_submit(B, t2, "member/bob/2", "둘째 끝")
room.review_decide(O, t2, False, "다시")
room.task_assign(O, t2, "bob")
check("④ 같은 담당 재배정은 가지 · 사유 그대로", task(t2)["branch"] == "member/bob/2" and task(t2)["reason"] == "다시" and not handovers(t2))
room.revoke("bob")
room.member_delete(O, "bob")
r = task(t2)
check("③ 준비: member_delete로 open이 되고 옛 가지가 남는다", r["state"] == "open" and r["assignee"] is None and r["branch"] == "member/bob/2")
room.task_claim(C, t2)
r = task(t2)
check("③ 다른 사람이 맡으면 옛 가지 · 사유를 비우고(새 담당의 가지로 고정, S17a (h)) [인계] 글", r["branch"].startswith(f"member/carol/{t2}") and r["reason"] is None and r["assignee"] == "carol" and len(handovers(t2)) == 1
      and "앞 담당: 없음" in handovers(t2)[0]["text"])

t3 = room.task_create(O, "셋째")["id"]
room.task_assign(O, t3, "carol")
t4 = room.task_create(O, "넷째")["id"]
room.task_claim(C, t4)
check("⑤ 가지 없고 담당 없던 일의 배정 · 선점은 글 없음", not handovers(t3) and not handovers(t4))
check("RULES에 [인계] 글을 먼저 읽는 문장", "[인계]" in join.RULES)
print("ALL PASS")
