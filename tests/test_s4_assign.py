"""M3 묶음 4 (M3-9, S4): 리더 에이전트의 배정. 실행: python test_s4_assign.py
리더 에이전트 토큰은 계획서에서 만든 일이고 담당이 없는 open 일만 배정한다. 그 밖은 사람 전용 거부다."""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)
import json
import os
import sqlite3
import tempfile
from pathlib import Path

from _human import human
from beot import join
from beot.room import HUMAN_ONLY_MSG, HumanOnly, Room, RoomError


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


def refused(fn, *a):
    try:
        fn(*a)
    except HumanOnly as e:
        return str(e) == HUMAN_ONLY_MSG
    except RoomError:
        return True
    return False


room = Room(os.path.join(tempfile.mkdtemp(), "room.db"))
room.init("alice")
tok_b, tok_c = room.admin_add("bob", "member"), room.admin_add("carol", "member")
room.admin_add("dave", "member")
HO = human(room, "alice")
AG = room.auth(room.agent_token_create(HO)["token"])
B = room.auth(tok_b)
check("리더 에이전트 토큰의 via는 agent", AG["via"] == "agent" and AG["role"] == "owner")


def task(key="k", **cols):
    """계획서에서 만든 일처럼 열을 바꾼다(plan_key 등). 계획서 왕복 자체는 test_plan_sync가 본다."""
    tid = room.task_create(HO, f"일 {key}")["id"]
    cols = {"plan_key": key, **cols}
    with sqlite3.connect(room.path) as cx:
        cx.execute(f"UPDATE tasks SET {', '.join(f'{c}=?' for c in cols)} WHERE id=?", (*cols.values(), tid))
    return tid


t1 = task("a")
got = room.task_assign(AG, t1, "bob")
ev = [e for e in room.events_since(HO, 0, 1000) if e["kind"] == "task_assign" and json.loads(e["data"]).get("task") == t1]
check("① 계획서 일 · 담당 없음 · open → 통과, 사건 via=agent", got["assignee"] == "bob" and ev and ev[-1]["via"] == "agent")
check("② 계획서 밖 일 → 거부", refused(room.task_assign, AG, task(None), "bob"))
check("③ 담당 있음 → 거부(재배정은 사람)", refused(room.task_assign, AG, t1, "carol"))
check("④ plan_who 있음 → 거부", refused(room.task_assign, AG, task("b", plan_who="bob"), "bob"))
check("⑤ kind=plan → 거부", refused(room.task_assign, AG, task("c", kind="plan"), "bob"))
check("⑥ plan_flag=gone → 거부", refused(room.task_assign, AG, task("d", plan_flag="gone"), "bob"))
room.revoke("dave")
t7 = task("e")
check("⑦ 내보낸 멤버에게 → 거부", refused(room.task_assign, AG, t7, "dave"))
check("⑧ 팀원 에이전트(프로젝트 토큰) → 거부", refused(room.task_assign, B, task("f"), "bob"))
check("사람 세션: 내보낸 멤버에게 배정은 거부(같은 결함)", refused(room.task_assign, HO, t7, "dave"))
check("사람 세션: 담당 있는 일의 재배정은 그대로 통과", room.task_assign(HO, t1, "carol")["assignee"] == "carol")
check("사람 세션: 계획서 밖 일도 그대로 통과", room.task_assign(HO, task(None), "bob")["assignee"] == "bob")

# 리더 지시문 새 판(설계 3.0): 얼린 옛 판(V2)으로 쓴 폴더는 새 판으로 바뀌고, 사용자가 고친 파일은 남는다
check("새 리더 지시문은 배정 조건을 말한다", "`task_assign`으로 배정" in join.OWNER_RULES and "재배정은 리더(사람)" in join.OWNER_RULES)
check("옛 판 원문은 그대로다", "배정과 계획서 가져오기는 방장(사람)" in join.OWNER_RULES_V2 and join.OWNER_RULES_V2.startswith(join.OWNER_RULES_V1))
d = Path(tempfile.mkdtemp())
inv = {"name": "alice", "role": "owner"}
(d / "CLAUDE.md").write_text(join.OWNER_RULES_V2.format(name="alice"), encoding="utf-8")
(d / "AGENTS.md").write_text(join.OWNER_RULES_V2.format(name="alice") + "내가 더한 줄\n", encoding="utf-8")
kept = join.refresh_rules(d, inv)
check("얼린 판(V2) 폴더는 새 판이 된다", (d / "CLAUDE.md").read_text(encoding="utf-8") == join.OWNER_RULES.format(name="alice"))
check("사용자가 고친 파일은 그대로 둔다", kept == [str(d / "AGENTS.md")] and "내가 더한 줄" in (d / "AGENTS.md").read_text(encoding="utf-8"))
print("OK: S4 배정")
