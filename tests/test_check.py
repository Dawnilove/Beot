"""제출 시 검사 결과 첨부(계획서 `검사:`·task_submit checks·검토 목록). 실행: python tests\\test_check.py"""
import _path  # noqa: F401
from _human import human  # noqa: E402
import os
import tempfile

from beot import plan
from beot.room import Room, RoomError


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


def fails(f):
    try:
        f()
    except RoomError:
        return True
    return False


DOC = "# 계획서: 시험\n인원: 2\n- [a] 구현 | 담당: 팀원1 | 검사: python tools/run_tests.py\n- [b] 문서 | 담당: 팀원2\n"
r = plan.parse(DOC)
it = {x["key"]: x for x in r["items"]}
check("`| 검사:` 항목을 읽는다", not r["errors"] and it["a"]["check"] == "python tools/run_tests.py" and it["b"]["check"] is None)
check("검사 명령이 두 번이면 오류", "두 번" in plan.parse("인원: 1\n- [a] 일 | 검사: x | 검사: y\n")["errors"][0]["msg"])
check("검사 명령이 200자를 넘으면 오류", plan.parse("인원: 1\n- [a] 일 | 검사: " + "x" * 201 + "\n")["errors"])

room = Room(os.path.join(tempfile.mkdtemp(), "room.db"))
room.init("alice")
O = human(room, "alice")
tok = room.admin_add("bob", "member")
B = room.auth(tok["token"] if isinstance(tok, dict) and "token" in tok else tok)
room.plan_sync("# 시험\n- [a] 구현 | 담당: bob | 검사: python tools/run_tests.py\n- [b] 문서 | 담당: alice\n", "c1", "upload")  # 계획서 갱신(M6)
tasks = {t["title"]: t for t in room.task_list(O)}
a, b = tasks["구현"], tasks["문서"]
check("일 목록에 check_cmd가 보인다", a["check_cmd"] == "python tools/run_tests.py" and b["check_cmd"] is None)
check("내 일 목록에도 보인다", room.my_tasks(B)[0]["check_cmd"] == "python tools/run_tests.py")

room.task_claim(B, a["id"])
br = "member/bob/x"
check("checks 모양이 틀리면 거부", fails(lambda: room.task_submit(B, a["id"], br, "끝", [{"cmd": "x", "ok": "예"}])) and fails(lambda: room.task_submit(B, a["id"], br, "끝", "통과")))
check("너무 많으면 거부", fails(lambda: room.task_submit(B, a["id"], br, "끝", [{"cmd": "x", "ok": True}] * 11)))
room.task_submit(B, a["id"], br, "결과 없이 제출")
rv = {x["id"]: x for x in room.review_list(O)}
check("검사 명령이 있는데 결과가 없으면 'none'", rv[a["id"]]["check_state"] == "none" and rv[a["id"]]["checks"] == [])

room.review_decide(O, a["id"], False, "검사부터 돌려 줘")
room.task_claim(B, a["id"])
room.task_submit(B, a["id"], br, "다시", [{"cmd": "python tools/run_tests.py", "ok": False, "tail": "FAIL test_x"}])
rv = {x["id"]: x for x in room.review_list(O)}
check("실패 결과는 'fail'이고 출력이 보인다", rv[a["id"]]["check_state"] == "fail" and rv[a["id"]]["checks"][0]["tail"] == "FAIL test_x")

room.review_decide(O, a["id"], False, "고쳐")
room.task_claim(B, a["id"])
room.task_submit(B, a["id"], br, "고침", [{"cmd": "python tools/run_tests.py", "ok": True, "tail": "ok"}])
rv = {x["id"]: x for x in room.review_list(O)}
check("재제출하면 새 결과로 바뀌고 'pass'", rv[a["id"]]["check_state"] == "pass" and len(rv[a["id"]]["checks"]) == 1)
check("승인은 막히지 않는다", room.review_decide(O, a["id"], True)["state"] == "approved")

# 검사 명령이 없는 일: 결과를 보내면 pass/fail, 안 보내면 표시 없음
room.task_assign(O, b["id"], "alice") if b["state"] != "assigned" else None
room.task_claim(O, b["id"])
room.task_submit(O, b["id"], "member/alice/y", "문서 끝")
check("검사 명령도 결과도 없으면 표시하지 않는다", [x for x in room.review_list(O) if x["id"] == b["id"]][0]["check_state"] is None)
print("ALL PASS")
