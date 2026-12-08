"""리더 에이전트 종류(2026-11-22 결재): 무인 도우미(helper)와 Orca 봇(orca) 중 하나만 켠다. 서버가 다른 쪽의 검토 호출을 거부한다.
Orca 봇 모드의 1차 통과 · 최종 검토는 모델 · 노력을 확인할 수 없는 약한 검토로 기록한다(사람의 일별 비밀번호 허가는 그대로 필요).
실행: python test_orca_mode.py"""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)
import json
import os
import tempfile
from datetime import datetime

from beot.room import FINAL_EFFORT, FINAL_MODEL, ORCA_FIRST, Room, RoomError

from _human import human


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


class FakeGit:
    def __init__(self):
        self.files, self.merged, self.n = {}, [], 0

    def branch_sha(self, b):
        return "sha-" + b

    def open_pr(self, b, title, body):
        self.n += 1
        return self.n

    def pr_state(self, n):
        return "open"

    def pr_files(self, n, sha):
        return ["a.txt"]

    def pr_diff(self, n, sha=None):
        return [{"name": "a.txt", "patch": "@@\n+x\n+x\n+x\n"}]

    def comment(self, n, text):
        pass

    def merge_pr(self, n, sha):
        self.merged.append(n)

    def ensure_member(self, *a):
        pass


g = FakeGit()
room = Room(os.path.join(tempfile.mkdtemp(), "room.db"), git=g, now=lambda: datetime(2026, 11, 22, 9, 0, 0))
room.init("alice")
O = human(room, "alice")
RA = room.auth(room.agent_token_create(O)["token"])  # 리더 에이전트 토큰(도우미 · Orca 봇이 같은 토큰을 쓴다)
b_tok = room.admin_add("bob", "member")
B = room.auth(b_tok)
OK = [{"cmd": "pytest", "ok": True}]
BAD = [{"cmd": "pytest", "ok": False}]
REPORT = dict(conclusion="완료 기준 모두 확인", files_read="a.txt", checks="a.txt:1", risks="없음", look="a.txt")
HELPER = dict(model="claude-sonnet-5-5", effort="medium")


def submitted(checks=OK):
    t = room.task_create(O, "일")["id"]
    room.task_assign(O, t, "bob")
    room.task_claim(B, t)
    room.task_submit(B, t, f"member/bob/t{t}", "다 했다", checks=checks)
    return t


def row(t):
    return next(r for r in room.review_list(O) if r["id"] == t)


def events(kind):
    with room._db() as db:
        return [json.loads(r[0]) for r in db.execute("SELECT data FROM events WHERE kind=?", (kind,))]


def first_pass(t, **kw):
    return room.review_first(RA, t, "pass", "충족", "a.txt", "통과", "없음", "a.txt", **kw)


# 1) 설정: 기본은 무인 도우미. 바꾸는 것은 사람 세션만
check("기본 리더 에이전트는 무인 도우미", room.review_settings_get(O)["agent"] == "helper")
check("설정: 에이전트(토큰)는 바꾸지 못한다", "사람" in fails(room.review_settings_set, RA, agent="orca"))
check("설정: 모르는 종류는 거부", "helper / orca" in fails(room.review_settings_set, O, agent="nobody"))
check("설정: 모델 · 노력만 바꿔도 에이전트 종류는 그대로", room.review_settings_set(O, effort="high")["agent"] == "helper" and room.review_settings_get(O)["agent"] == "helper")

# 2) 도우미 모드: Orca 방식(모델 · 노력 없음)의 통과 · 최종 검토는 받지 않는다
t1 = submitted()
check("도우미 모드: 모델 · 노력 없는 1차 통과(Orca 방식)는 거부", "도우미의 제한 실행만" in fails(first_pass, t1))
check("도우미 모드: Orca 방식의 최종 검토는 거부", "무인 도우미다" in fails(room.review_final, RA, t1, "approve", "좋다", "sha-member/bob/t%d" % t1, "", "", **REPORT))
check("도우미 모드: 도우미 값으로 통과는 그대로 된다", first_pass(t1, **{**HELPER, "effort": "high"})["first"] == "pass")
check("도우미 모드: Orca 약한 검토 값을 흉내 내도 거부(설정 값과 다름)", "설정" in fails(first_pass, submitted(), model=ORCA_FIRST[0], effort=ORCA_FIRST[1]))
check("검토 목록은 리더 에이전트 종류를 알린다(helper)", row(t1)["leader_agent"] == "helper")

# 3) Orca 봇 모드로 바꾼다
room.review_settings_set(O, agent="orca")
check("설정: orca로 바꿨다", room.review_settings_get(O)["agent"] == "orca" and any(e["key"] == "agent" and e["new"] == "orca" for e in events("review_settings")))
t2 = submitted()
check("Orca 모드: 검토 목록이 orca를 알린다", row(t2)["leader_agent"] == "orca")
check("Orca 모드: 도우미의 1차 통과(모델 · 노력 값)는 거부", "Orca 봇이다" in fails(first_pass, t2, **HELPER))
check("Orca 모드: 도우미의 1차 반려도 거부(둘 중 하나만)", "Orca 봇이다" in fails(room.review_first, RA, t2, "reject", "문제", **HELPER))
r = first_pass(t2)
check("Orca 모드: 모델 · 노력 없는 1차 통과를 받는다", r["first"] == "pass")
fp = row(t2)["first"]
check("기록: 약한 검토(Orca 봇 · 모델 확인 안 됨)로 남는다", (fp["model"], fp["effort"]) == ORCA_FIRST and fp["by"] == "alice")
t3 = submitted(BAD)
check("Orca 모드: 검사 실패 제출은 통과를 주지 않는다(나머지 조건은 그대로)", "검사 실패" in fails(first_pass, t3))
check("Orca 모드: 검사 실패여도 1차 반려는 할 수 있다", room.review_first(RA, t3, "reject", "검사가 실패했다")["first"] == "reject")
check("Orca 모드: 팀원 토큰은 1차 검토를 못 한다(리더 에이전트만)", "리더의 에이전트" in fails(room.review_first, B, t2, "pass", "x"))

# 4) Orca 모드의 최종 검토: 사람의 허가가 먼저 있어야 한다
s2 = row(t2)["sha"]
check("최종 검토: 허가 전에는 봇도 거부(사람의 1회용 허가)", "명령" in fails(room.review_final, RA, t2, "approve", "좋다", s2, "", "", **REPORT))
check("최종 검토: 1차가 약한 검토여도 허가를 낼 수 있다(다른 모델 조건에 걸리지 않는다)", row(t2)["final_block"] is None)
room.agent_final_grant(O, t2, s2)
grant = events("agent_final_grant")[-1]
check("허가 기록: Orca 모드는 약한 검토로 남는다", (grant["model"], grant["effort"]) == ORCA_FIRST)
check("최종 검토: 도우미의 값(Opus xhigh)으로는 거부(둘 중 하나만)", "Orca 봇이다" in fails(room.review_final, RA, t2, "approve", "좋다", s2, FINAL_MODEL, FINAL_EFFORT, **REPORT))
pr2 = row(t2)["pr"]
r = room.review_final(RA, t2, "approve", "기준 3개 근거 확인", s2, "", "", **REPORT)
fe = events("review_final")[-1]
check("최종 검토: 봇이 허가된 일을 승인(병합)한다", r["final"] == "approve" and g.merged == [pr2])
check("기록: 최종 검토도 약한 검토(Orca 봇 · 모델 확인 안 됨)", (fe["model"], fe["effort"]) == ORCA_FIRST)
check("최종 검토: 같은 허가로 두 번째는 거부", fails(room.review_final, RA, t2, "reject", "다시", s2, "", "", **REPORT) != "")

# 5) 승인 조건은 Orca 모드에서도 그대로다: 1차 통과 없음 · 검사 실패 제출은 허가가 막힌다
t4 = submitted()
check("Orca 모드: 1차 통과가 없으면 허가 거부", "1차 통과가 없다" in fails(room.agent_final_grant, O, t4, row(t4)["sha"]))

# 6) 도우미로 되돌리면 봇의 통과 · 최종 검토는 다시 거부된다
room.review_settings_set(O, agent="helper")
t5 = submitted()
check("되돌림: 모델 · 노력 없는 1차 통과 거부", "도우미의 제한 실행만" in fails(first_pass, t5))
check("되돌림: 설정이 helper", room.review_settings_get(O)["agent"] == "helper")

# 7) 허가는 낸 모드에서만 유효하다(보안 검토 2026-11-22): 전환 중 이전 허가가 다른 쪽 에이전트에 쓰이지 않는다
want = room.review_settings_get(O)
t6 = submitted()
first_pass(t6, model=want["model"], effort=want["effort"])
s6 = row(t6)["sha"]
room.agent_final_grant(O, t6, s6)  # 도우미 모드에서 낸 허가
check("허가(도우미 모드)가 보인다", row(t6)["final_grant"] is not None)
room.review_settings_set(O, agent="orca")
check("전환: orca로 바꾸면 도우미 모드의 허가는 무효(봇이 쓰지 못한다)", row(t6)["final_grant"] is None and "리더 에이전트를 바꿨다" in fails(room.review_final, RA, t6, "reject", "나쁘다", s6, "", "", **REPORT))
room.review_settings_set(O, agent="helper")
check("전환: 도우미로 되돌리면 같은 허가가 다시 유효(만료 전 · 쓰지 않음)", row(t6)["final_grant"] is not None)
room.review_final(RA, t6, "human", "확신하지 못한다", s6, FINAL_MODEL, FINAL_EFFORT, **REPORT)  # 허가를 쓴다
room.review_settings_set(O, agent="orca")
t7 = submitted()
first_pass(t7)
s7 = row(t7)["sha"]
room.agent_final_grant(O, t7, s7)  # orca 모드에서 낸 허가
room.review_settings_set(O, agent="helper")
check("전환: helper로 바꾸면 orca 모드의 허가는 무효(도우미가 쓰지 못한다)", row(t7)["final_grant"] is None and "리더 에이전트를 바꿨다" in fails(room.review_final, RA, t7, "reject", "나쁘다", s7, FINAL_MODEL, FINAL_EFFORT, **REPORT))
print("OK")
