"""팀원 승인 인원(ROADMAP 62, 설계_승인인원.md 6절 T1 ~ T18) 검사. 실행: python tests/test_approve_need.py"""
import _path  # noqa: F401
from _human import human  # noqa: E402
import json
import os
import tempfile

from beot.app_alerts import alerts_for, ctx_of
from beot.room import FINAL_EFFORT, FINAL_MODEL, Room, RoomError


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
    free_names = True

    def __init__(self):
        self.branches, self.prs, self.merged, self.files = {}, [], [], {}

    def pr_files(self, n, sha):
        return self.files.get(n, ["src/main.py"])

    def pr_diff(self, n, sha=None):
        return [{"name": f, "status": "modified", "patch": "@@ -1 +1 @@\n-a\n+b"} for f in self.pr_files(n, sha)]

    def pr_state(self, n):
        return "open"

    def branch_sha(self, b):
        return self.branches.get(b)

    def open_pr(self, b, title, body):
        self.prs.append(b)
        return len(self.prs)

    def merge_pr(self, n, sha):
        self.merged.append(n)

    def comment(self, n, text):
        pass

    def ensure_member(self, name, git_user=None):
        pass

    def remove_member(self, name, git_user=None):
        pass


def make_room(with_git=True, first_gate=0):
    g = FakeGit() if with_git else None
    path = os.path.join(tempfile.mkdtemp(), "room.db")
    r = Room(path, git=g)
    r.init("alice")
    O = human(r, "alice")
    if first_gate == 0:
        r.room_limits_set(O, first_gate=0)
    return r, g, path, O


def submit(r, g, O, who, name, files=("src/a.py",), check_cmd=None, checks=None):
    t = r.task_create(O, f"일-{name}")["id"]
    if check_cmd:
        with r._db() as db:
            db.execute("UPDATE tasks SET check_cmd=? WHERE id=?", (check_cmd, t))
    r.task_assign(O, t, who)
    r.task_claim(human(r, who), t)
    br = f"member/{who}/{name}"
    if g is not None:
        g.branches[br] = "sha-" + name
        g.files[len(g.prs) + 1] = list(files)
    r.task_submit(human(r, who), t, br, "요약", checks=checks)
    return t


def rv(r, actor, tid):
    return next(x for x in r.review_list(actor) if x["id"] == tid)


# --- T1: 설정 1(옛 프로젝트) ---
r, g, _, O = make_room()
r.admin_add("bob", "member")
r.admin_add("carol", "member")
r.admin_add("erin", "member")
r.member_set_review(O, "bob", True)
r.member_set_review(O, "carol", True)
r.room_limits_set(O, approve_need=1)
B, C = human(r, "bob"), human(r, "carol")
t = submit(r, g, O, "erin", "t1")
res = r.review_decide(B, t, True)
check("T1 설정 1이면 검토 팀원 1명 승인으로 바로 approved", res["state"] == "approved" and len(g.merged) == 1)

# --- T2: 설정 2, 검토 팀원 2명 ---
r.room_limits_set(O, approve_need=2)
t2 = submit(r, g, O, "erin", "t2")
m0 = len(g.merged)
res1 = r.review_decide(B, t2, True)
item1 = rv(r, O, t2)
check("T2 첫 승인 → submitted, votes=1, need=2, git 병합 0번",
      res1 == {"id": t2, "state": "submitted", "votes": 1, "need": 2}
      and len(g.merged) == m0
      and item1["votes"] == ["bob"] and item1["need"] == 2)
res2 = r.review_decide(C, t2, True)
ev_dec = [json.loads(e["data"]) for e in r.events_since(O) if e["kind"] == "review_decide" and json.loads(e["data"]).get("task") == t2]
ev_vote = [e for e in r.events_since(O) if e["kind"] == "review_vote" and json.loads(e["data"]).get("task") == t2]
check("T2 둘째 승인 → approved, 병합 1번, review_decide에 votes=[첫째], review_vote는 1개",
      res2["state"] == "approved" and len(g.merged) == m0 + 1
      and ev_dec[-1].get("votes") == ["bob"] and len(ev_vote) == 1)

# --- T3: 같은 사람 두 번 ---
t3 = submit(r, g, O, "erin", "t3")
r.review_decide(B, t3, True)
err = fails(r.review_decide, B, t3, True)
check("T3 같은 사람 두 번 거부('이미 승인'), 표 1개 그대로",
      "이미 승인했다(1/2)" in err and rv(r, O, t3)["votes"] == ["bob"])

# --- T4: 방장 즉시 통과 ---
t4a = submit(r, g, O, "erin", "t4a")
check("T4 표 0개에서 리더 승인 → 바로 approved", r.review_decide(O, t4a, True)["state"] == "approved")
t4b = submit(r, g, O, "erin", "t4b")
r.review_decide(B, t4b, True)
check("T4 표 1개에서 리더 승인 → 바로 approved", r.review_decide(O, t4b, True)["state"] == "approved")

# --- T5: 반려 즉시 ---
t5a = submit(r, g, O, "erin", "t5a")
r.review_decide(B, t5a, True)
check("T5 표 1개 뒤 다른 검토자 반려 → rejected", r.review_decide(C, t5a, False, "수정 필요")["state"] == "rejected")
t5b = submit(r, g, O, "erin", "t5b")
r.review_decide(B, t5b, True)
check("T5 표 1개 뒤 리더 반려 → rejected", r.review_decide(O, t5b, False, "리더 반려")["state"] == "rejected")

# --- T6: 재제출 초기화 ---
t6 = submit(r, g, O, "erin", "t6")
r.review_decide(B, t6, True)
r.review_decide(C, t6, False, "다시")
r.task_claim(human(r, "erin"), t6)
g.branches["member/erin/t6"] = "sha-t6-v2"
r.task_submit(human(r, "erin"), t6, "member/erin/t6", "재제출")
check("T6 재제출 뒤 review_list.votes == []", rv(r, O, t6)["votes"] == [])
check("T6 옛 표로 통과하지 않고 다시 1/2", r.review_decide(C, t6, True) == {"id": t6, "state": "submitted", "votes": 1, "need": 2})

# --- T7: 보호 파일 ---
r, g, _, O = make_room()
for n in ("bob", "carol", "dave", "erin"):
    r.admin_add(n, "member")
r.member_set_review(O, "bob", True, False)
r.member_set_review(O, "carol", True, True)
r.member_set_review(O, "dave", True, True)
r.room_limits_set(O, approve_need=2)
B, C, D = human(r, "bob"), human(r, "carol"), human(r, "dave")
t7 = submit(r, g, O, "erin", "t7", files=["CLAUDE.md"])
check("T7 보호 파일 권한 없는 팀원 표 거부", "보호 파일" in fails(r.review_decide, B, t7, True, confirm_protected=True))
check("T7 보호 파일 권한자 첫 표 → submitted",
      r.review_decide(C, t7, True, confirm_protected=True) == {"id": t7, "state": "submitted", "votes": 1, "need": 2})
check("T7 보호 파일 권한자 둘째 표 → approved", r.review_decide(D, t7, True, confirm_protected=True)["state"] == "approved")

# 일반 제출에 권한 없는 팀원이 표 1개 → 방장이 보호 경로를 더해 보호 파일 제출이 됨 → 그 표는 세지 않는다
t7b = submit(r, g, O, "erin", "t7b", files=["secret/k.py"])
r.review_decide(B, t7b, True)
check("T7 보호 경로 추가 전에는 bob 표가 보인다", rv(r, O, t7b)["votes"] == ["bob"])
r.review_settings_set(O, protect_paths=["secret"])
check("T7 보호 경로 추가 뒤에는 권한 없는 bob의 옛 표가 빠진다", rv(r, O, t7b)["votes"] == [])
check("T7 권한자 carol이 승인해도 1/2(bob 표 제외)",
      r.review_decide(C, t7b, True, confirm_protected=True) == {"id": t7b, "state": "submitted", "votes": 1, "need": 2})
check("T7 권한자 dave가 승인하면 병합", r.review_decide(D, t7b, True, confirm_protected=True)["state"] == "approved")

# --- T8: 실제 값 = min ---
r, g, _, O = make_room()
r.admin_add("bob", "member")
r.admin_add("erin", "member")
r.member_set_review(O, "bob", True)
lim = r.room_limits_get(O)
t8 = submit(r, g, O, "erin", "t8")
check("T8 설정 2, 검토 팀원 1명 → approve_max=1, 실제 need=1, 1명 승인으로 병합",
      lim["approve_need"] == 2 and lim["approve_max"] == 1
      and rv(r, O, t8)["need"] == 1
      and r.review_decide(human(r, "bob"), t8, True)["state"] == "approved")

# --- T9: 팀원 줄어듦 ---
r, g, _, O = make_room()
for n in ("bob", "carol", "erin"):
    r.admin_add(n, "member")
r.member_set_review(O, "bob", True)
r.member_set_review(O, "carol", True)
t9 = submit(r, g, O, "erin", "t9")
r.review_decide(human(r, "bob"), t9, True)
check("T9 권한 회수 전 표=['bob'], need=2", rv(r, O, t9)["votes"] == ["bob"] and rv(r, O, t9)["need"] == 2)
r.member_set_review(O, "bob", False)
check("T9 bob 권한 회수 뒤 표=[], need=1", rv(r, O, t9)["votes"] == [] and rv(r, O, t9)["need"] == 1)
check("T9 남은 검토자 carol 1명 승인으로 병합", r.review_decide(human(r, "carol"), t9, True)["state"] == "approved")

# --- T10: 제출자 제외 ---
r, g, _, O = make_room()
r.admin_add("bob", "member")
r.admin_add("carol", "member")
r.member_set_review(O, "bob", True)
r.member_set_review(O, "carol", True)
t10 = submit(r, g, O, "bob", "t10")
check("T10 검토 팀원 2명 중 bob 제출 → carol 승인만으로는 submitted",
      r.review_decide(human(r, "carol"), t10, True) == {"id": t10, "state": "submitted", "votes": 1, "need": 2})
check("T10 리더 승인으로 병합", r.review_decide(O, t10, True)["state"] == "approved")

# --- T11: 인원 낮춤 ---
r, g, _, O = make_room()
for n in ("bob", "carol", "erin"):
    r.admin_add(n, "member")
r.member_set_review(O, "bob", True)
r.member_set_review(O, "carol", True)
B = human(r, "bob")
t11 = submit(r, g, O, "erin", "t11")
r.review_decide(B, t11, True)
r.room_limits_set(O, approve_need=1)
check("T11 설정 2 → 1로 낮춘 뒤 같은 팀원 재승인 → 병합", r.review_decide(B, t11, True)["state"] == "approved")

# --- T12: 설정 범위 ---
r, g, _, O = make_room()
check("T12 팀원 0명일 때 1 거부", "검토 권한이 있는 팀원이 없다" in fails(r.room_limits_set, O, approve_need=1))
check("T12 팀원 0명일 때 2 거부(행 2 그대로)",
      "검토 권한이 있는 팀원이 없다" in fails(r.room_limits_set, O, approve_need=2)
      and r.room_limits_get(O)["approve_need"] == 2)
r.admin_add("bob", "member")
r.admin_add("carol", "member")
r.member_set_review(O, "bob", True)
r.member_set_review(O, "carol", True)
check("T12 0 거부", fails(r.room_limits_set, O, approve_need=0) != "")
check("T12 팀원 수 + 1 거부", "1~2명이다" in fails(r.room_limits_set, O, approve_need=3))
RA = r.auth(r.agent_token_create(O)["token"])
check("T12 리더 에이전트 토큰 거부(사람 세션만)", fails(r.room_limits_set, RA, approve_need=1) != "")
check("T12 팀원 거부(리더만)", fails(r.room_limits_set, human(r, "bob"), approve_need=1) != "")
check("T12 범위 안 값 1 · 2 허용", r.room_limits_set(O, approve_need=1)["approve_need"] == 1 and r.room_limits_set(O, approve_need=2)["approve_need"] == 2)

# --- T13: 처음 값 ---
r_new, _, p_new, O_new = make_room()
with r_new._db() as db:
    row_new = db.execute("SELECT value FROM room_settings WHERE key='approve_need'").fetchone()
r_new2 = Room(p_new)
check("T13 init 새 방 → room_settings에 approve_need=2, 다시 열어도 2",
      row_new is not None and row_new["value"] == 2 and r_new2.room_limits_get(O_new)["approve_need"] == 2)
r_new2.admin_add("bob", "member")
r_new2.member_set_review(O_new, "bob", True)
r_new2.room_limits_set(O_new, approve_need=1)
r_new3 = Room(p_new)
check("T13 방장이 바꾼 값은 다시 열어도 그대로", r_new3.room_limits_get(O_new)["approve_need"] == 1)

p_old = os.path.join(tempfile.mkdtemp(), "old.db")
r_old = Room(p_old)
with r_old._db() as db:
    r_old._add(db, "alice", "owner")
O_old = human(r_old, "alice")
check("T13 init 없는 옛 방(행 없음) → 1, 다시 열어도 1",
      r_old.room_limits_get(O_old)["approve_need"] == 1 and Room(p_old).room_limits_get(O_old)["approve_need"] == 1)

# --- T14: 에이전트 최종 검토 ---
r, g, _, O = make_room(first_gate=1)
r.admin_add("bob", "member")
r.admin_add("carol", "member")
r.admin_add("erin", "member")
r.member_set_review(O, "bob", True)
r.member_set_review(O, "carol", True)
RA = r.auth(r.agent_token_create(O)["token"])
t14 = submit(r, g, O, "erin", "t14", check_cmd="pytest", checks=[{"cmd": "pytest", "ok": True}])
r.review_first(RA, t14, "pass", "통과", model="claude-sonnet-5-5", effort="medium")
sha14 = rv(r, O, t14)["sha"]
r.agent_final_grant(O, t14, sha14)
res14 = r.review_final(RA, t14, "approve", "확인 완료", sha14, FINAL_MODEL, FINAL_EFFORT, conclusion="이상 없음")
check("T14 리더 허가 + review_final approve → 표 없이 바로 병합(D7)", res14["state"] == "approved" and len(g.merged) == 1)

# --- T15: 가지 이동 ---
r, g, _, O = make_room()
for n in ("bob", "carol", "erin"):
    r.admin_add(n, "member")
r.member_set_review(O, "bob", True)
r.member_set_review(O, "carol", True)
t15 = submit(r, g, O, "erin", "t15")
r.review_decide(human(r, "bob"), t15, True)
g.branches["member/erin/t15"] = "sha-moved"
r._invalidate_review_cache()
check("T15 가지 이동 뒤 review_list.moved == True", rv(r, O, t15)["moved"] is True)
err15 = fails(r.review_decide, human(r, "carol"), t15, True)
check("T15 마지막 표가 '다시 제출' 오류로 거부, 병합 0번", "다시 제출" in err15 and len(g.merged) == 0)

# --- T16: 닉네임 변경 ---
r, g, _, O = make_room()
for n in ("bob", "carol", "erin"):
    r.admin_add(n, "member")
r.member_set_review(O, "bob", True)
r.member_set_review(O, "carol", True)
B, C = human(r, "bob"), human(r, "carol")
t16 = submit(r, g, O, "erin", "t16")
r.review_decide(B, t16, True)
check("T16 표를 낸 팀원의 member_rename 거부",
      "승인을 모으는 중인 일이 있어 닉네임을 바꿀 수 없다" in fails(r.member_rename, B, "bobby"))
r.review_decide(C, t16, True)
check("T16 일이 병합된 뒤에는 닉네임 변경 허용", r.member_rename(B, "bobby")["name"] == "bobby")

t16b = submit(r, g, O, "erin", "t16b")
r.review_decide(C, t16b, True)
check("T16 반려 전 거부", "승인을 모으는 중인" in fails(r.member_rename, C, "caroly"))
r.review_decide(O, t16b, False, "반려")
check("T16 일이 반려된 뒤에는 닉네임 변경 허용", r.member_rename(C, "caroly")["name"] == "caroly")

# --- T17: 입력 통계 ---
r, g, _, O = make_room()
for n in ("bob", "carol", "erin"):
    r.admin_add(n, "member")
r.member_set_review(O, "bob", True)
r.member_set_review(O, "carol", True)
t17 = submit(r, g, O, "erin", "t17")
r.review_decide(human(r, "bob"), t17, True)
r.review_decide(human(r, "carol"), t17, True)
st = r.input_stats(O, days=1)
evs = r.events_since(O)
n_dec = sum(1 for e in evs if e["kind"] == "review_decide" and json.loads(e["data"]).get("task") == t17)
n_vote = sum(1 for e in evs if e["kind"] == "review_vote" and json.loads(e["data"]).get("task") == t17)
check("T17 설정 2 · 2명 승인 → input_stats 사람 판정 1번, review_decide 1개, review_vote 1개",
      sum(d["review"] for d in st["days"]) == 1 and n_dec == 1 and n_vote == 1)

# --- T18: 알림 ---
def ev(seq, kind, actor="alice", **data):
    return {"seq": seq, "kind": kind, "actor": actor, "data": json.dumps(data, ensure_ascii=False)}

CTX_A = {"room": "demo", "owner": False, "can_review": True, "my_tasks": set(), "first_gate": True, "git": True}
CTX_B = {"room": "demo", "owner": False, "can_review": True, "my_tasks": set(), "first_gate": True, "git": True}
pend = {}
out_sub = alerts_for([ev(1, "task_submit", actor="erin", task=10, pr=1)], "bob", CTX_A, pending=pend, now=100)
out_vote = alerts_for([ev(2, "review_vote", actor="bob", task=10, sha="s1", skipped_first=True)], "bob", CTX_A, pending=pend, now=110)
check("T18 review_vote는 pending을 지우지 않는다", out_sub == [] and out_vote == [] and pend == {10: 100})

# 같은 묶음에서 bob이 skip_first로 표 → 1차 통과 사건: bob에게는 알리지 않고, 다른 검토자 carol에게는 알린다
batch = [
    ev(1, "task_submit", actor="erin", task=11, pr=2),
    ev(2, "review_vote", actor="bob", task=11, sha="s2", skipped_first=True),
    ev(3, "review_first", actor="alice", task=11, verdict="pass"),
]
check("T18 표를 낸 bob에게는 '1차 통과' 알림을 보내지 않는다", alerts_for(batch, "bob", CTX_A) == [])
check("T18 표를 안 낸 carol에게는 '1차 통과' 알림을 보낸다",
      [x[0] for x in alerts_for(batch, "carol", CTX_B)] == ["review"])
# state 기반 ctx_of(voted)로도 다음 폴링에서 건너뛴다
ctx_voted = ctx_of("demo", {"me": {"name": "bob", "role": "member", "can_review": True},
                            "limits": {"first_gate": 1}, "git": {"provider": "github"},
                            "reviews": [{"id": 12, "votes": ["bob"]}]})
check("T18 ctx_of(voted)에서도 1차 통과 중복 알림을 건너뛴다",
      alerts_for([ev(4, "review_first", actor="alice", task=12, verdict="pass")], "bob", ctx_voted) == [])

# --- T19: member_delete 표 보호 ---
r, g, _, O = make_room()
for n in ("bob", "carol", "dave", "erin"):
    r.admin_add(n, "member")
r.member_set_review(O, "bob", True)
r.member_set_review(O, "carol", True)
r.member_set_review(O, "dave", True)
t19a = submit(r, g, O, "erin", "t19a")
r.review_decide(human(r, "bob"), t19a, True)
r.revoke("bob")
check("T19 표를 낸 멤버를 내보낸 뒤 member_delete 거부",
      "승인을 모으는 중인 일이 있어 멤버를 지울 수 없다" in fails(r.member_delete, O, "bob"))
r.review_decide(O, t19a, True)
check("T19 일이 병합된 뒤에는 member_delete 허용", r.member_delete(O, "bob")["deleted"] is True)

t19b = submit(r, g, O, "erin", "t19b")
r.review_decide(human(r, "carol"), t19b, True)
r.revoke("carol")
check("T19 반려 전 member_delete 거부",
      "승인을 모으는 중인 일이 있어 멤버를 지울 수 없다" in fails(r.member_delete, O, "carol"))
r.review_decide(O, t19b, False, "반려")
check("T19 일이 반려된 뒤에는 member_delete 허용", r.member_delete(O, "carol")["deleted"] is True)

# --- T20: activity · task_thread에 review_vote 포함 ---
r, g, _, O = make_room()
for n in ("bob", "carol", "erin"):
    r.admin_add(n, "member")
r.member_set_review(O, "bob", True)
r.member_set_review(O, "carol", True)
t20 = submit(r, g, O, "erin", "t20")
r.review_decide(human(r, "bob"), t20, True)
act20 = r.activity(O)
thr20 = r.task_thread(O, t20)
check("T20 activity()에 kind == 'review_vote' 포함",
      any(e["kind"] == "review_vote" and e["actor"] == "bob" and e["data"].get("task") == t20 for e in act20))
check("T20 task_thread()에 kind == 'review_vote' 포함",
      any(e["kind"] == "review_vote" and e["actor"] == "bob" and e["data"].get("task") == t20 for e in thr20))

print("ALL PASS (T1~T20)")
