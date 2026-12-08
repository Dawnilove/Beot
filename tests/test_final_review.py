"""서버 에이전트의 최종 검토(2026-11-20 결재, 설계_에이전트_최종검토 4절): 1회용 허가 · 범위 · 승인 조건 · 기록.
실행: python test_final_review.py"""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)
import os
import tempfile
from datetime import datetime, timedelta

from beot.room import FINAL_EFFORT, FINAL_MODEL, HumanOnly, PW_CONFIRM_ACTS, Room, RoomError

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
        self.files, self.merged, self.comments, self.n, self.big, self.moved = {}, [], [], 0, set(), set()

    def branch_sha(self, b):
        return "sha-" + b + ("-new" if b in self.moved else "")

    def open_pr(self, b, title, body):
        self.n += 1
        return self.n

    def pr_state(self, n):
        return "open"

    def pr_files(self, n, sha):
        return self.files.get(n, ["a.txt"])

    def pr_diff(self, n, sha=None):
        patch = "@@\n" + "+x\n" * (100000 if n in self.big else 3)
        return [{"name": f, "patch": patch} for f in self.pr_files(n, sha)]

    def comment(self, n, text):
        self.comments.append((n, text))

    def merge_pr(self, n, sha):
        self.merged.append(n)

    def ensure_member(self, *a):
        pass


clock = [datetime(2026, 11, 20, 9, 0, 0)]
g = FakeGit()
room = Room(os.path.join(tempfile.mkdtemp(), "room.db"), git=g, now=lambda: clock[0])
room.init("alice")
O = human(room, "alice")
RA = room.auth(room.agent_token_create(O)["token"])  # 리더 에이전트 토큰(도우미)
b_tok = room.admin_add("bob", "member")
B = room.auth(b_tok)
room.member_set_review(O, "bob", True)
B = room.auth(b_tok)
BH = human(room, "bob")
FIN = dict(model=FINAL_MODEL, effort=FINAL_EFFORT)
REPORT = dict(conclusion="완료 기준 모두 확인", files_read="a.txt", checks="a.txt:1", risks="없음", look="a.txt")


OKCHECK = [{"cmd": "pytest", "ok": True}]


def submitted(files=None, first=("claude-sonnet-5-5", "medium"), checks=OKCHECK):
    t = room.task_create(O, "일")["id"]
    room.task_assign(O, t, "bob"); room.task_claim(B, t)
    if files:
        g.files[g.n + 1] = files  # 제출이 여는 다음 PR(제출 때 보호 경로를 센다)
    room.task_submit(B, t, f"member/bob/t{t}", "다 했다", checks=checks)
    if first:
        room.review_settings_set(O, model=first[0], effort=first[1])
        room.review_first(RA, t, "pass", "충족", "a.txt", "통과", "없음", "a.txt", model=first[0], effort=first[1])
    return t


def row(t):
    return next(r for r in room.review_list(O) if r["id"] == t)


def sha(t):
    return row(t)["sha"]


def state(t):
    return next(x for x in room.task_list(O) if x["id"] == t)["state"]


check("비밀번호 재확인 대상", "agent_final_grant" in PW_CONFIRM_ACTS)

# --- 허가 ---
t1 = submitted()
check("목록: 막는 사유 없음 · 허가 없음 · 최종 모델 값", row(t1)["final_block"] is None and row(t1)["final_grant"] is None and row(t1)["final_want"] == FIN)
try:
    room.agent_final_grant(RA, t1, sha(t1))
    check("허가: 에이전트 토큰은 거부(HumanOnly)", False)
except HumanOnly:
    check("허가: 에이전트 토큰은 거부(HumanOnly)", True)
check("허가: 검토 권한 팀원(사람 세션)도 거부", "리더만" in fails(room.agent_final_grant, BH, t1, sha(t1)))
check("허가: 본 sha가 다르면 거부", "다시 제출" in fails(room.agent_final_grant, O, t1, "sha-old"))
t_nock = submitted(checks=None)
check("허가: 검사 없는 제출은 거부(pass가 곧 병합)", "검사 결과" in fails(room.agent_final_grant, O, t_nock, sha(t_nock)))
t_nofirst = submitted(first=None)
check("허가: 1차 통과 없음 → 거부(사유)", "1차 통과가 없다" in fails(room.agent_final_grant, O, t_nofirst, sha(t_nofirst)) and row(t_nofirst)["final_block"] == "1차 통과가 없다")
t_opus = submitted(first=("claude-opus-5-5", "high"))
check("허가: 1차가 이미 Opus면 거부(다른 모델 아님)", "다른 모델" in fails(room.agent_final_grant, O, t_opus, sha(t_opus)))
t_x = submitted(first=("claude-sonnet-5-5", "xhigh"))
check("허가: 1차 노력이 이미 xhigh면 거부", "다른 모델" in fails(room.agent_final_grant, O, t_x, sha(t_x)))
t_risky = submitted(files=["CLAUDE.md"])
check("허가: 보호 경로 제출은 거부(사람이 최종 승인)", "보호 경로" in fails(room.agent_final_grant, O, t_risky, sha(t_risky)))
g.moved.add(f"member/bob/t{t1}")
check("허가: 1차 통과 뒤 가지가 움직였으면 1차 없음으로 거부", "1차 통과가 없다" in fails(room.agent_final_grant, O, t1, sha(t1)))
g.moved.clear()
r = room.agent_final_grant(O, t1, sha(t1))
check("허가: 정상 → 만료 시각 30분 뒤", r["expires"] == "2026-11-20T09:30:00")
check("목록: 허가가 보인다(명령한 사람)", (row(t1)["final_grant"] or {}).get("by") == "alice")
check("허가: 유효한 허가가 있으면 다시 거부", "이미 명령했다" in fails(room.agent_final_grant, O, t1, sha(t1)))

# --- 최종 판정 ---
check("판정: 사람 세션은 거부", "리더 에이전트" in fails(room.review_final, O, t1, "approve", "좋다", sha(t1), **FIN, **REPORT))
check("판정: 모델 · 노력이 다르면 거부", "최종 검토는" in fails(room.review_final, RA, t1, "approve", "좋다", sha(t1), "claude-sonnet-5-5", "medium", **REPORT))
check("판정: 허가 없는 일은 거부", "명령" in fails(room.review_final, RA, t_opus, "reject", "나쁘다", sha(t_opus), **FIN, **REPORT))
check("판정: 문구 없으면 거부", "문구" in fails(room.review_final, RA, t1, "approve", " ", sha(t1), **FIN, **REPORT))
check("판정: 잘못된 verdict 거부", "verdict" in fails(room.review_final, RA, t1, "pass", "좋다", sha(t1), **FIN, **REPORT))
check("모델 · 문구 거부는 허가를 쓰지 않는다", row(t1)["final_grant"] is not None)
s1 = sha(t1)
r = room.review_final(RA, t1, "approve", "기준 3개 근거 확인", s1, **FIN, **REPORT)
check("판정: 승인 → approved · 병합", r["state"] == "approved" and state(t1) == "approved" and g.merged)
with room._db() as db:
    import json
    ev = [json.loads(x[0]) for x in db.execute("SELECT data FROM events WHERE kind='review_decide' AND json_extract(data,'$.task')=?", (t1,))][-1]
    fe = [json.loads(x[0]) for x in db.execute("SELECT data FROM events WHERE kind='review_final' AND json_extract(data,'$.task')=?", (t1,))]
check("기록: 최종 판정 사건에 에이전트 · 모델 · 노력 · 명령한 사람", ev.get("final_agent") == {"model": FINAL_MODEL, "effort": FINAL_EFFORT, "by": "alice"}
      and ev["reason"].startswith("에이전트 최종 승인: ") and ev.get("first") == "pass")
check("기록: review_final 사건 1개(보고 · by)", len(fe) == 1 and fe[0]["by"] == "alice" and fe[0]["conclusion"] == REPORT["conclusion"])
check("판정: 같은 허가로 두 번째는 거부", fails(room.review_final, RA, t1, "reject", "다시", s1, **FIN, **REPORT) != "")

# human: 상태 그대로, 허가는 없어진다
t2 = submitted()
room.agent_final_grant(O, t2, sha(t2))
r = room.review_final(RA, t2, "human", "근거를 찾지 못한 기준이 있다", sha(t2), **FIN, **REPORT)
check("판정: human → submitted 그대로 · 허가 없어짐", r["state"] == "submitted" and state(t2) == "submitted" and row(t2)["final_grant"] is None)
check("판정: human 뒤 다시 명령할 수 있다", room.agent_final_grant(O, t2, sha(t2))["id"] == t2)

# 반려
r = room.review_final(RA, t2, "reject", "완료 기준 2의 근거가 없다", sha(t2), **FIN, **REPORT)
check("판정: 반려 → rejected · PR 글", r["state"] == "rejected" and any("에이전트 최종 반려" in c[1] for c in g.comments))

# 만료
t3 = submitted()
room.agent_final_grant(O, t3, sha(t3))
clock[0] += timedelta(minutes=31)
check("만료: 30분 뒤 허가 없음", row(t3)["final_grant"] is None and "명령" in fails(room.review_final, RA, t3, "approve", "좋다", sha(t3), **FIN, **REPORT))
check("만료 뒤 다시 명령할 수 있다", room.agent_final_grant(O, t3, sha(t3))["id"] == t3)
clock[0] += timedelta(minutes=31)
check("같은 제출에 허가는 2번까지", "2번까지" in fails(room.agent_final_grant, O, t3, sha(t3)))
with room._db() as db:  # 상한 시험 뒤 남은 시험을 위해 만료된 허가 1개를 지운다
    db.execute("DELETE FROM events WHERE seq=(SELECT MIN(seq) FROM events WHERE kind='agent_final_grant' AND json_extract(data,'$.task')=?)", (t3,))
room.agent_final_grant(O, t3, sha(t3))

# 잘린 diff · 가지 이동은 승인 거부(허가는 남는다), human은 된다
g.big.add(row(t3)["pr"])
check("승인: 잘린 diff면 거부", "잘렸" in fails(room.review_final, RA, t3, "approve", "좋다", sha(t3), **FIN, **REPORT))
check("잘린 diff 거부는 허가를 쓰지 않는다", row(t3)["final_grant"] is not None)
g.big.clear()
g.moved.add(f"member/bob/t{t3}")
check("승인: 가지가 움직이면 거부", "가지" in fails(room.review_final, RA, t3, "approve", "좋다", sha(t3), **FIN, **REPORT))
g.moved.clear()
_merge = g.merge_pr
g.merge_pr = lambda n, sha: (_ for _ in ()).throw(RoomError("병합 실패(시험)"))
check("승인: 병합 실패는 오류 · 허가는 남는다", "병합 실패" in fails(room.review_final, RA, t3, "approve", "좋다", sha(t3), **FIN, **REPORT)
      and row(t3)["final_grant"] is not None and state(t3) == "submitted")
g.merge_pr = _merge

check("목록: 남은 초(서버 시계)", 0 < row(t3)["final_grant"]["left"] <= 30 * 60)
check("여러 기기: final:<일>:<허가 seq> 키를 받는다", room.wake_claim(RA, f"final:{t3}:{row(t3)['final_grant']['seq']}")["ok"] is True)
room.agent_pause(O, "alice", True)
check("정지: 에이전트를 멈추면 최종 판정 거부(human도)", "멈췄다" in fails(room.review_final, RA, t3, "human", "돌린다", sha(t3), **FIN, **REPORT))
room.agent_pause(O, "alice", False)
from beot.git_error import MergeConflict
g.merge_pr = lambda n, sha: (_ for _ in ()).throw(MergeConflict("충돌", ["a.txt"]))
room.review_final(RA, t3, "approve", "좋다", sha(t3), **FIN, **REPORT)
g.merge_pr = _merge
with room._db() as db:
    fe3 = db.execute("SELECT COUNT(*) FROM events WHERE kind='review_final' AND json_extract(data,'$.task')=?", (t3,)).fetchone()[0]
check("병합 충돌: 반려로 돌리고 review_final 기록을 남긴다", state(t3) == "rejected" and fe3 == 1)

# 다시 제출하면 허가가 사라진다
t4 = submitted()
room.agent_final_grant(O, t4, sha(t4))
room.review_decide(O, t4, False, "다시")  # 사람 반려(사람 경로는 그대로, 결재 4)
room.task_claim(B, t4) if state(t4) != "assigned" else None
room.task_submit(B, t4, f"member/bob/t{t4}", "다시 냈다")
check("재제출: 이전 허가 없음", row(t4)["final_grant"] is None)

# 계획 변경은 막는다(목록 사유)
with room._db() as db:
    db.execute("UPDATE tasks SET kind='plan' WHERE id=?", (t4,))
check("계획 변경: 최종 검토 대상 아님", row(t4)["final_block"] == "계획 변경은 사람이 최종 승인한다")
check("계획 변경: 에이전트 판정 거부", "계획 변경" in fails(room.review_final, RA, t4, "approve", "좋다", sha(t4), **FIN, **REPORT))
print("ALL PASS")
