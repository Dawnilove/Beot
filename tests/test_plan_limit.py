"""계획서 일 개수 상한 해제(P1). 실행: python tests\\test_plan_limit.py"""
import _path  # noqa: F401
import os
import tempfile

from beot import plan
from beot.room import Room, RoomError


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


def doc(n):
    return "".join(f"- [k{i}] 일 {i} | 담당: alice | 완료: 파일 a{i}.py가 있다\n" for i in range(n))


room = Room(os.path.join(tempfile.mkdtemp(), "room.db"))
room.init("alice")
for n in (101, 300):
    check(f"{n}개 계획서를 해석한다", not plan.parse("인원: 1\n" + doc(n))["errors"])
    check(f"{n}개 계획서가 plan_check를 통과한다", room.plan_check(doc(n))["new"] == n)

try:
    room.plan_check("# " + "x" * plan.MAX_BYTES + "\n")
    check("바이트 상한 초과를 거부한다", False)
except RoomError as e:
    check("바이트 상한 초과를 거부한다", "KB까지" in str(e))
few = plan.parse("인원: 1\n" + doc(3))["items"]
many = plan.parse("인원: 1\n" + doc(plan.OVERLAP_MAX + 1))["items"]
check("일이 OVERLAP_MAX 이하면 겹침 검사를 한다", not plan.plan_warns(few, set())["overlap_skipped"])
check("일이 OVERLAP_MAX를 넘으면 겹침 검사를 건너뛴다", plan.plan_warns(many, set())["overlap_skipped"])
print("ALL PASS")
