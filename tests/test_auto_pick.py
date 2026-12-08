"""S17a 묶음 4 (b): task_next(서버 규칙 자동 분배) · auto_pick 검사. 서버 프로세스 없이 시험한다. 실행: python test_auto_pick.py"""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)
import json
import os
import tempfile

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
tok_o = room.init("alice")
B, C = (room.auth(room.admin_add(n, "member")) for n in ("bob", "carol"))
O = room.auth(tok_o)
HO = human(room, "alice")

check("기본값은 켬(사용자 결재 2026-11-18)", room.wait_state("bob")["limits"]["auto_pick"] == 1)
room.room_limits_set(HO, auto_pick=0)
check("꺼진 프로젝트는 거부", "꺼진 프로젝트" in fails(room.task_next, B))
check("auto_pick=True(bool)는 거부", "정수" in fails(room.room_limits_set, HO, auto_pick=True))
check("프로젝트 토큰은 auto_pick을 못 바꾼다", fails(room.room_limits_set, O, auto_pick=1) != "")
room.room_limits_set(HO, auto_pick=1)
check("켜면 wait_state에 auto_pick", room.wait_state("bob")["limits"]["auto_pick"] == 1)
check("리더는 거부", "팀원의 일" in fails(room.task_next, O))
check("맡을 일이 없으면 id null", room.task_next(B) == {"id": None})

t_late = room.task_create(HO, "늦은 마감", due="2026-12-30")["id"]
t_nodue = room.task_create(HO, "마감 없음")["id"]
t_early = room.task_create(HO, "이른 마감", due="2026-12-01")["id"]
t_blocked = room.task_create(HO, "선행 남음", blocked_by=[t_nodue], due="2026-11-20")["id"]
t_gone = room.task_create(HO, "빠진 일", due="2026-11-18")["id"]
with room._db() as db:
    db.execute("UPDATE tasks SET plan_flag='gone' WHERE id=?", (t_gone,))
    db.execute("UPDATE tasks SET kind=NULL WHERE id=?", (t_late,))  # 일반 일의 kind는 NULL이다: 후보에서 빠지지 않는다

r = room.task_next(B)
check("이른 마감 먼저(선행 남은 일 · 빠진 일 제외)", r == {"id": t_early, "state": "claimed", "assignee": "bob"})
ev = [json.loads(e["data"]) for e in room.events_since(O, 0) if e["kind"] == "task_claim"]
check("기록 task_claim(auto=true)", ev[-1] == {"task": t_early, "auto": True})
r = room.task_next(B)
check("바쁘면 내 claimed 일을 resume으로", r == {"id": t_early, "resume": True, "busy": [t_early]})
r = room.task_next(C)
check("다른 멤버는 다음 후보(늦은 마감, kind NULL)", r["id"] == t_late)
r = room.task_next(C)
check("carol도 바쁨", r.get("resume") and r["id"] == t_late)

# 선행 일이 끝난 배정 일이 있으면 맡지 않는다(resume 없음)
D = room.auth(room.admin_add("dan", "member"))
t_given = room.task_create(HO, "배정된 일")["id"]
room.task_assign(HO, t_given, "dan")
check("배정 일이 있으면 바쁨(claimed 없음 → resume 없음)", room.task_next(D) == {"id": None, "busy": [t_given]})

# 두 멤버가 같은 일을 맡지 않음: 다른 연결이 먼저 맡은 후보는 행 0 → 다음 후보로
E = room.auth(room.admin_add("eve", "member"))
_real = room._open_blockers
def _race(db, t, approved=None):  # 후보를 고른 뒤 UPDATE 전에 남이 맡은 것처럼 만든다
    if t["id"] == t_nodue and t["state"] == "open":
        db.execute("UPDATE tasks SET state='claimed', assignee='carol' WHERE id=?", (t_nodue,))
    return _real(db, t, approved)
room._open_blockers = _race
t_last = room.task_create(HO, "마지막")["id"]
r = room.task_next(E)
room._open_blockers = _real
check("앞 후보가 이미 맡겨졌으면 다음 후보", r["id"] == t_last)

# 옛 가지가 있는 open 일: _handover가 인계 글을 남긴다
t_old = room.task_create(HO, "옛 가지")["id"]
with room._db() as db:
    db.execute("UPDATE tasks SET branch='member/zed/9-x', assignee=NULL WHERE id=?", (t_old,))
F = room.auth(room.admin_add("fay", "member"))
check("인계: 남의 옛 가지는 버리고 새 담당의 가지로 고정한다(S17a (h))", room.task_next(F)["id"] == t_old and
      [t for t in room.task_list(O) if t["id"] == t_old][0]["branch"] == f"member/fay/{t_old}")

G = room.auth(room.admin_add("gil", "member"))
t_hand = room.task_create(HO, "사람이 맡음")["id"]
room.task_assign(HO, t_hand, "gil")
room.task_claim(G, t_hand)
check("검토 반영: 사람이 맡은 claimed 일은 resume하지 않는다(바쁨만)", room.task_next(G) == {"id": None, "busy": [t_hand]})
room.agent_pause(HO, "fay", True)
check("정지된 에이전트는 거부", "멈췄다" in fails(room.task_next, F))
check("MCP 도구 목록에 task_next(팀원)", "task_next" in server.MEMBER_TOOLS and "task_next" in server.API)
print("OK: 자동 분배 검사 통과")
