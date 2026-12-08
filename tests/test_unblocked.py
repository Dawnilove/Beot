"""K15-2 배정 후보 제안(설계 U-E 5.2) · 리더 폴더 도우미(3.2): 승인으로 담당 없이 풀린 일 → 사건 task_unblocked → 리더 도우미만 깬다.
실행: python test_unblocked.py"""
import _path  # noqa: F401
import json
import os
import tempfile
from pathlib import Path

from beot import agent, join, watch
from beot.room import Room, RoomError

from _human import human


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


room = Room(os.path.join(tempfile.mkdtemp(), "room.db"))
room.init("alice")
O = human(room, "alice")
B = room.auth(room.admin_add("bob", "member"))
room.admin_add("carol", "member")
a = room.task_create(O, "선행")["id"]
free = room.task_create(O, "풀릴 일", blocked_by=[a])["id"]
taken = room.task_create(O, "담당 있는 일", blocked_by=[a])["id"]
room.task_assign(O, taken, "carol")
b2 = room.task_create(O, "다른 선행")["id"]
still = room.task_create(O, "아직 막힌 일", blocked_by=[a, b2])["id"]
room.task_assign(O, a, "bob"); room.task_claim(B, a); room.task_submit(B, a, "member/bob/a", "끝")
room.review_decide(O, a, True)
with room._db() as db:
    evs = [(r["actor"], r["via"], json.loads(r["data"])) for r in db.execute("SELECT actor, via, data FROM events WHERE kind='task_unblocked'")]
check("① 담당 없는 open 일이 풀리면 task_unblocked 1개(담당 있는 일 · 아직 막힌 일은 빠짐), 행위자 system", evs == [("system", "system", {"tasks": [free], "by": a})])
try:
    room.task_assign(B, free, "bob")
    ok = False
except RoomError:
    ok = True
check("④ 팀원의 task_assign은 거부(리더 에이전트의 조건부 배정은 test_s4_assign)", ok)

check("② 리더 도우미만 이 사건에 깬다", agent.unblocked_for_owner({"kind": "task_unblocked", "actor": "system"}, "owner")
      and not agent.unblocked_for_owner({"kind": "task_unblocked", "actor": "system"}, None) and not agent.unblocked_for_owner({"kind": "chat"}, "owner"))
cmd = agent.build_cmd("claude", "claude", inv={"room_url": "http://127.0.0.1:1", "name": "alice", "role": "owner"}, prompt=agent.OWNER_PROMPT)
check("③ 프롬프트의 @{me}가 리더 이름으로 채워진다", "`@alice`" in cmd[2] and "{me}" not in cmd[2] and "`task_assign`으로 배정" in cmd[2] and "재배정은 사람이 한다" in cmd[2])  # M3-9: 조건 안에서 배정한다
check("OWNER_PROMPT에는 일 처리(task_claim · task_submit)가 없다", "task_claim" not in agent.OWNER_PROMPT and "task_submit" not in agent.OWNER_PROMPT and agent.WAKE_MORE in agent.OWNER_PROMPT and agent.FIRST_BY_HELPER in agent.OWNER_PROMPT)

# ⑤ origin 없는 리더 폴더의 도우미는 my_tasks의 assigned 일을 실행하지 않고 OWNER_PROMPT를 쓴다. 사건 task_unblocked에 깬다
join.beot_home = lambda: Path(tempfile.mkdtemp())
d = Path(tempfile.mkdtemp())
os.system(f'git init -q "{d}"')
(d / ".git" / "beot").mkdir()
(d / ".git" / "beot" / "room.json").write_text(json.dumps({"room_url": "http://127.0.0.1:1", "name": "alice", "role": "owner"}), encoding="utf-8")
(d / ".git" / "beot" / "env.sh").write_text("export ROOM_TOKEN='" + "t" * 32 + "'\n", encoding="utf-8")
asked = []
agent.api_call = lambda info, token, name, args=None: asked.append(name) or ([{"id": 9, "state": "assigned"}] if name == "my_tasks" else [] if name == "review_list" else {})
waits = [{"events": [], "seq": 1}, {"events": [{"seq": 2, "actor": "system", "kind": "task_unblocked", "data": json.dumps({"tasks": [free]})}], "seq": 2}]
watch.fetch = lambda *a, **k: waits.pop(0) if waits else (_ for _ in ()).throw(PermissionError())
runs = []
agent.loop(d, "claude", "claude", run=lambda dest, c, **k: (runs.append((c, k.get("timeout"))) or (0, [])), sleep=lambda s: None, max_turns=1)
check("⑤ 리더 폴더: my_tasks를 묻지 않고 일을 실행하지 않는다", "my_tasks" not in asked)
check("②⑤ task_unblocked 사건에 깨어 짧은 실행 1번(OWNER_PROMPT)", len(runs) == 1 and runs[0][0][2] == agent.OWNER_PROMPT.replace("{me}", "alice") and runs[0][1] == agent.ASK_RUN)
print("ALL PASS")
