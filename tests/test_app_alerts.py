"""앱 알림 판정(beot/app_alerts.py)과 Notifier 시험(M5a 묶음 B). 실행: python tests\\test_app_alerts.py"""
import _path  # noqa: F401
import json

from beot import app
from beot.app_alerts import BODY_MAX, CLICK_HINT, FIRST_LATE, alerts_due, alerts_for
from beot.untrusted import as_data


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


def ev(seq, kind, actor="bob", **d):
    return {"seq": seq, "kind": kind, "actor": actor, "ts": "2026-11-19T10:00:00", "data": json.dumps(d)}


OWN = {"room": "p1", "owner": True, "can_review": True, "my_tasks": set(), "first_gate": True, "git": True}
MEM = {"room": "p1", "owner": False, "can_review": False, "my_tasks": {7}, "first_gate": True, "git": True}
kinds = lambda out: [a[0] for a in out]  # noqa: E731

# decide
check("나에게 온 결정 요청(to)은 알린다", kinds(alerts_for([ev(1, "chat", msg_kind="decide", text="가? 나?", to=["alice"])], "alice", OWN)) == ["decide"])
check("DM 결정 요청(to 없는 옛 사건)은 알린다", kinds(alerts_for([ev(1, "chat", msg_kind="decide", text="?", channel="dm:alice:bob")], "alice", OWN)) == ["decide"])
check("남에게 온 결정 요청은 알리지 않는다", alerts_for([ev(1, "chat", msg_kind="decide", text="?", to=["carol"])], "alice", OWN) == [])
check("같은 묶음에 답이 있으면 알리지 않는다", alerts_for([ev(1, "chat", msg_kind="decide", text="?", to=["alice"]),
                                                 ev(2, "chat", actor="alice", msg_kind="answer", reply_to=1)], "alice", OWN) == [])

# review: first_gate 끔 / 켬
off = {**OWN, "first_gate": False}
check("관문 꺼짐: 제출에서 알린다", kinds(alerts_for([ev(3, "task_submit", task=5, pr=9)], "alice", off)) == ["review"])
pend = {}
check("관문 켬: 제출에서는 알리지 않고 기다린다", alerts_for([ev(3, "task_submit", task=5, pr=9)], "alice", OWN, pending=pend, now=100) == [] and pend == {5: 100})
out = alerts_for([ev(4, "review_first", actor="alice", task=5, verdict="pass")], "alice", OWN, pending=pend)
check("관문 켬: 1차 통과에서 알리고 기다림을 지운다", kinds(out) == ["review"] and "1차 통과" in out[0][1] and pend == {})
check("관문 켬: PR 없는 제출(관문에서 빠짐)은 제출에서 알린다", kinds(alerts_for([ev(3, "task_submit", task=5)], "alice", OWN)) == ["review"])
check("관문 켬: git 없는 프로젝트는 제출에서 알린다", kinds(alerts_for([ev(3, "task_submit", task=5, pr=9)], "alice", {**OWN, "git": False})) == ["review"])
pend = {5: 0}
check("1차 반려는 알리지 않고 기다림을 지운다", alerts_for([ev(4, "review_first", actor="alice", task=5, verdict="reject")], "alice", OWN, pending=pend) == [] and pend == {})
check("검토 권한 없는 팀원은 검토 알림이 없다", alerts_for([ev(3, "task_submit", actor="carol", task=8)], "bob", {**MEM, "first_gate": False}) == []
      and alerts_for([ev(4, "review_first", task=8, verdict="pass")], "bob", MEM) == [])
check("검토 권한 있는 팀원도 받는다", kinds(alerts_for([ev(4, "review_first", task=8, verdict="pass")], "bob", {**MEM, "can_review": True})) == ["review"])
check("내 제출은 알리지 않는다", alerts_for([ev(4, "review_first", task=7, verdict="pass")], "bob", {**MEM, "can_review": True}) == []
      and alerts_for([ev(3, "task_submit", task=7)], "bob", {**MEM, "can_review": True, "first_gate": False}) == [])

# 1차 결과 없음 1시간
pend = {5: 0, 6: 3000}
late = alerts_due(pend, FIRST_LATE + 1, "p1")
check("1시간 넘게 1차 통과가 없으면 1건, 그 일만 지운다", kinds(late) == ["stuck"] and "#5" in late[0][1] and pend == {6: 3000})
check("다시 불러도 같은 일은 보내지 않는다", alerts_due(pend, FIRST_LATE + 1, "p1") == [])

# due
due = ev(5, "due_notice", actor="system", tasks=[7, 9], text="[마감] 2건")
check("리더는 마감 알림을 모두 받는다", kinds(alerts_for([due], "alice", OWN)) == ["due"])
check("팀원은 내 일이 있을 때만 받는다", kinds(alerts_for([due], "bob", MEM)) == ["due"]
      and alerts_for([ev(5, "due_notice", actor="system", tasks=[9], text="x")], "bob", MEM) == [])

# outside
check("plan_wait는 리더만", kinds(alerts_for([ev(6, "plan_wait", actor="plan", task=3)], "alice", OWN)) == ["outside"]
      and alerts_for([ev(6, "plan_wait", actor="plan", task=3)], "bob", MEM) == [])
check("밖 병합(review_decide outside)은 리더만", kinds(alerts_for([ev(7, "review_decide", actor="system", task=4, state="approved", outside=True)], "alice", OWN)) == ["outside"])

# 본문 · 열쇠 · 감싼 글
long = alerts_for([ev(8, "chat", msg_kind="decide", text="가\n" + "나" * 300, to=["alice"])], "alice", OWN)[0]
check("본문은 120자로 자르고 줄바꿈을 공백으로 바꾸고 클릭 안내를 붙인다",
      long[2].startswith("가 나") and len(long[2].split("\n")[0]) == BODY_MAX + 1 and long[2].endswith(CLICK_HINT) and long[3] == ("p1", 8))
seen = set()
e = [ev(9, "chat", msg_kind="decide", text="?", to=["alice"])]
check("같은 열쇠는 두 번 알리지 않는다", len(alerts_for(e, "alice", OWN, seen=seen)) == 1 and alerts_for(e, "alice", OWN, seen=seen) == [])
w = ev(10, "chat", msg_kind="decide", text=as_data("고른다", "carol"), to=["bob"])
check("팀원 토큰의 감싼 글(wrapped)은 풀어서 본문에 쓴다", alerts_for([w], "bob", MEM, wrapped=True)[0][2].startswith("고른다"))

# Notifier
class Icon:
    def __init__(self):
        self.got = []

    def notify(self, text, title):
        self.got.append((title, text))


clock = [0.0]
ic = Icon()
n = app.Notifier(ic, clock=lambda: clock[0])
for i in range(13):
    n.send(f"t{i}", "b")
check("1분에 10건까지 보낸다", len(ic.got) == 10 and n.held == 3)
clock[0] = 61
n.flush()
check("자리가 나면 묶어 둔 것을 1건으로 보낸다", len(ic.got) == 11 and ic.got[-1][1].startswith("새 알림 3건") and n.held == 0)
app.Notifier(None).send("t", "b")
check("아이콘이 없어도 오류 없이 버린다", True)
