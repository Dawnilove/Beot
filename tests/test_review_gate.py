"""1.1.8 검토 관문(설계_검토관문_118 T2 ~ T7 · T9 서버 쪽): 1차 모델 고정 · 검사 실패 막기 · 리더 보호 경로 · 승인자 표시.
실행: python test_review_gate.py"""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)
import os
import tempfile

from beot.room import Room, RoomError, protected_files, clean_protect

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
    """제출 · 병합에 필요한 것만. nxt: 다음 제출이 여는 PR의 파일. on_files: pr_files를 부를 때 한 번 실행할 함수(M2 엇갈림)."""
    def __init__(self):
        self.files, self.n, self.nxt, self.on_files = {}, 0, ["a.txt"], None

    def branch_sha(self, b):
        return "sha-" + b

    def open_pr(self, b, title, body):
        self.n += 1
        self.files[self.n] = self.nxt
        return self.n

    def pr_state(self, n):
        return "open"

    def pr_files(self, n, sha):
        if self.on_files:
            f, self.on_files = self.on_files, None
            f()
        return self.files.get(n, ["a.txt"])

    def comment(self, n, text):
        pass

    def merge_pr(self, n, sha):
        pass

    def ensure_member(self, *a):
        pass


g = FakeGit()
room = Room(os.path.join(tempfile.mkdtemp(), "room.db"), git=g)
o_tok = room.init("alice")
O = human(room, "alice")
RA = room.auth(room.agent_token_create(O)["token"])
B = room.auth(room.admin_add("bob", "member"))
M = dict(model="claude-sonnet-5-5", effort="medium")


def sub(files=("a.txt",), check_cmd=None, checks=None):
    t = room.task_create(O, "일")["id"]
    if check_cmd:
        with room._db() as db:
            db.execute("UPDATE tasks SET check_cmd=? WHERE id=?", (check_cmd, t))
    room.task_assign(O, t, "bob"); room.task_claim(B, t)
    g.nxt = list(files)
    room.task_submit(B, t, f"member/bob/t{t}", "끝", checks=checks)
    return t


def rv(t):
    return next(r for r in room.review_list(O) if r["id"] == t)


# --- T3 설정: 사람 세션의 리더만, 선택지 밖 값 거부, 보호 경로 규칙 ---
check("T3 기본값: Sonnet 5.5 · medium · 보호 경로 없음 · 리더 에이전트 무인 도우미", room.review_settings_get(B) == {"model": "claude-sonnet-5-5", "effort": "medium", "protect_paths": [], "agent": "helper", "mode": "", "doc_paths": [],
      "models": ["claude-sonnet-5-5", "claude-opus-5-5"], "efforts": ["medium", "high", "xhigh"]})  # 화면 선택지는 서버 목록에서만 온다(1.1.8 묶음 검토)
for label, who in (("리더 에이전트 토큰", RA), ("팀원", B)):
    check(f"T3 거부: {label}", fails(room.review_settings_set, who, model="claude-opus-5-5") != "")
check("T3 거부: haiku", "모델은" in fails(room.review_settings_set, O, model="claude-haiku-5-5"))
check("T3 거부: low", "노력 수준은" in fails(room.review_settings_set, O, effort="low"))
for bad in (["/abs"], ["a/../b"], ["src/*.py"], ["C:/x"], [""], ["a//b"], "firmware/", ["x" * 201], ["a"] * 51):
    check(f"T3 거부: 보호 경로 {str(bad)[:30]}", "보호 경로" in fails(room.review_settings_set, O, protect_paths=bad))
check("K8 맞춤: 소문자 · \\ → / · 끝 / 지움 · 중복 제거", clean_protect(["Firmware/", "nova_base_hw\\drv", "firmware"]) == ["firmware", "nova_base_hw/drv"])
check("T9 M3: 끝 / 없는 항목도 폴더 아래 전부를 보호, 이름만 같은 앞부분은 아니다",
      protected_files(["firmware/m.c", "FIRMWARE.md", "firmware", "firmwarex/a"], ["firmware"]) == ["firmware", "firmware/m.c"])

# --- T2 모델 · 노력 ---
t = sub()
check("T2 review_list에 first_want", rv(t)["first_want"] == {"model": "claude-sonnet-5-5", "effort": "medium"})
check("T9 M1: 모델 · 노력 없는 pass(MCP 경로 · 옛 도우미)는 거부", "새 버전" in fails(room.review_first, RA, t, "pass", "x"))
check("T2 설정과 다른 모델은 거부", "다르다" in fails(room.review_first, RA, t, "pass", "x", model="claude-opus-5-5", effort="medium"))
check("T2 같으면 받고 review_list.first에 model · effort", room.review_first(RA, t, "pass", "x", **M)["first"] == "pass" and rv(t)["first"]["model"] == "claude-sonnet-5-5" and rv(t)["first"]["effort"] == "medium")
room.review_settings_set(O, model="claude-opus-5-5", effort="high")
check("T2 설정을 바꾸면 옛 값의 pass는 거부", "다르다" in fails(room.review_first, RA, t, "pass", "x", **M))
check("T2 새 값은 받는다", room.review_first(RA, t, "pass", "x", model="claude-opus-5-5", effort="high")["first"] == "pass")
t2 = sub()
check("T2 reject는 모델과 상관없이 받는다", room.review_first(RA, t2, "reject", "빠짐")["state"] == "rejected")
room.review_settings_set(O, model="claude-sonnet-5-5", effort="medium")

# --- T4 B: 검사 실패 · 미실행 ---
tf = sub(checks=[{"cmd": "pytest", "ok": False}])
check("T4 검사 실패 pass 거부", "검사 실패" in fails(room.review_first, RA, tf, "pass", "x", **M) and rv(tf)["first"] is None)
tn = sub(check_cmd="pytest")
check("T4 검사 미실행(명령은 있는데 결과 없음) pass 거부", "검사 미실행: 학습 PC 확인 필요" in fails(room.review_first, RA, tn, "pass", "x", **M))
t0 = sub()
check("T4 검사 명령도 결과도 없으면 pass를 받는다", room.review_first(RA, t0, "pass", "x", **M)["first"] == "pass")
check("T4 검사 실패 제출도 1차 반려는 된다", room.review_first(RA, tf, "reject", "검사 실패")["state"] == "rejected")

# --- T5 C①: 리더 보호 경로 ---
room.review_settings_set(O, protect_paths=["nova_base_hw"])
tp = sub(["nova_base_hw/motor.py", "README.md"])
check("T5 리더 경로를 바꾼 제출은 risky, 1차 대상이다", rv(tp)["risky"] == ["nova_base_hw/motor.py"] and rv(tp)["first_needed"] is True)
tq = sub(["firmware/m.c"])
check("T5 준비: 경로를 더하기 전 제출은 risky 없음", rv(tq)["risky"] == [])
room.review_settings_set(O, protect_paths=["nova_base_hw", "Firmware/"])
check("T5 K10: 경로를 더하면 제출 중인 일의 risky를 다시 센다", rv(tq)["risky"] == ["firmware/m.c"])
check("T5 다시 센 일은 confirm_protected 없이 승인 거부", "보호 대상" in fails(room.review_decide, O, tq, True, "확인", skip_first=True))
# T9 M2: 제출의 git 요청 동안 경로가 더해져도 risky가 적힌다
g.on_files = lambda: room.review_settings_set(O, protect_paths=["nova_base_hw", "firmware", "drivers"])
tr = sub(["drivers/can.c"])
check("T9 M2: 제출 중 더한 경로도 risky에 들어간다", rv(tr)["risky"] == ["drivers/can.c"])

# --- T6: risky 제출도 1차 통과 · 반려를 받는다(2026-11-19 결재 "올라오는 모든걸 다 1차 검토해"가 C② "의견만"을 바꿨다) ---
check("T6 보호 경로 제출도 1차 통과를 받는다", room.review_first(RA, tp, "pass", "x", **M)["first"] == "pass")
check("T6 보호 파일(CLAUDE.md) 제출의 1차 반려는 된다", room.review_first(RA, sub(["CLAUDE.md"]), "reject", "x")["state"] == "rejected")
check("T6 1차 통과가 있어도 confirm_protected 없이 승인 거부", "보호 대상" in fails(room.review_decide, O, tp, True))
check("T6 사람은 확인하고 승인한다", room.review_decide(O, tp, True, confirm_protected=True)["state"] == "approved")

# --- T7 D: 승인 사유 · 승인자 기록 ---
room.room_limits_set(O, first_gate=0)
td = sub(checks=[{"cmd": "pytest", "ok": False}])
check("T7 검사 실패 승인에 사유가 없으면 거부", "사유가 필요" in fails(room.review_decide, O, td, True))
check("T7 사유가 있으면 승인", room.review_decide(O, td, True, "학습 PC에서 직접 돌려 봤다")["state"] == "approved")
tn2 = sub(check_cmd="pytest")
check("T7 검사 미실행 승인도 사유가 필요", "사유가 필요" in fails(room.review_decide, O, tn2, True))
room.room_limits_set(O, first_gate=1)
check("T7 1차 통과 제출은 사유 없이 승인", room.review_decide(O, t0, True)["state"] == "approved")
rows = {r["id"]: r for r in room.task_list(O)}
d0, dd = rows[t0]["decided"], rows[td]["decided"]
check("T7 task_list.decided: 승인자 · via · 시각 · 1차 · 모델 · 검사",
      d0["by"] == "alice" and d0["via"] == "session" and d0["ts"] and d0["state"] == "approved" and d0["first"] == "pass" and d0["first_model"] == "claude-sonnet-5-5 · medium" and d0["check"] is None)
check("T7 검사 실패 승인: 사유 · check=fail · 1차 없음", dd["reason"] == "학습 PC에서 직접 돌려 봤다" and dd["check"] == "fail" and dd["first"] == "none")
check("T7 반려도 decided에 남는다", room.review_decide(O, tn2, False, "다시")["state"] == "rejected" and {r["id"]: r for r in room.task_list(O)}[tn2]["decided"]["state"] == "rejected")
check("T7 판정 없는 일은 decided None", rows[tq]["decided"] is None)
bd = [x for x in room.room_brief(B)["decided"] if x.get("task") == td][0]
check("T7 room_brief.decided에 via · ts · reason · first · check", bd["via"] == "session" and bd["ts"] and bd["reason"] == "학습 PC에서 직접 돌려 봤다" and bd["first"] == "none" and bd["check"] == "fail")
# 옛 사건(값 없음)도 깨지지 않는다
with room._db() as db:
    room._log(db, O, "review_decide", task=tq, state="rejected", reason="옛 판")
check("T7 옛 사건: 없는 값은 None", {r["id"]: r for r in room.task_list(O)}[tq]["decided"]["first"] is None)

# --- Codex 리더 도우미의 약한 1차 검토(사용자 2026-11-19 "약한 검토라도 하자") ---
tc = sub()
check("Codex: 모델 · 노력 없이 통과를 받고 review_list.first에 'Codex · 모델 고정 안 됨'",
      room.review_first(RA, tc, "pass", "x", model="codex")["first"] == "pass" and (rv(tc)["first"]["model"], rv(tc)["first"]["effort"]) == ("Codex", "모델 고정 안 됨"))
room.review_decide(O, tc, True)
dc = {r["id"]: r for r in room.task_list(O)}[tc]["decided"]
check("Codex: 승인 줄에 'Codex · 모델 고정 안 됨'", dc["first_model"] == "Codex · 모델 고정 안 됨")
check("Codex: 보호 경로 제출도 통과를 받는다", room.review_first(RA, sub(["drivers/x.c"]), "pass", "x", model="codex")["first"] == "pass")
print("모두 통과")
