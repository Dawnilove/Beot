"""화면 개선 B8: 서버 사람용 문구 영어 상태·역할 한국어화(U-98). 실행: python test_server_words.py"""
import _path  # noqa: F401
import os
import re
import tempfile
from datetime import timedelta

os.environ["ROOM_DB"] = os.path.join(tempfile.mkdtemp(), "room.db")  # server.py가 읽기 전에 정한다
from starlette.testclient import TestClient

from beot import server
from beot.room import ROLES, RoomError, role_ko, state_ko
from _human import human

FAILED = []
FORBIDDEN = re.compile(r"\b(claimed|assigned|submitted|approved|viewer|owner|member)\b", re.I)


def check(name, ok, detail=""):
    if not ok:
        FAILED.append(f"{name} ({detail})" if detail else name)
    print("PASS" if ok else "FAIL", name, f"— {detail}" if (not ok and detail) else "")


def err_of(fn, *a, **kw):
    try:
        fn(*a, **kw)
    except RoomError as e:
        return str(e)
    raise AssertionError(f"RoomError가 나지 않았다: {fn.__name__}")


def clean(text):
    m = FORBIDDEN.findall(text or "")
    return len(m) == 0, m


room = server.room
tok_o = room.init("alice")
tok_b = room.admin_add("bob", "member")
tok_v = room.admin_add("vivi", "viewer")
O = room.auth(tok_o)
B = room.auth(tok_b)
V = room.auth(tok_v)
HO, tok_ho = human(room, "alice", token=True)
HB, tok_hb = human(room, "bob", token=True)
HV, tok_hv = human(room, "vivi", token=True)

# 0. 매핑 표 자체 확인
for s in ("open", "assigned", "claimed", "submitted", "approved", "rejected"):
    ok, hit = clean(state_ko(s))
    check(f"state_ko({s}) 한국어", ok and state_ko(s) != s, f"{state_ko(s)} {hit}")
for r in ROLES:
    ok, hit = clean(role_ko(r))
    check(f"role_ko({r}) 한국어", ok and role_ko(r) != r, f"{role_ko(r)} {hit}")

# 1. room.py: _need (역할 권한 오류) · _add (잘못된 역할)
e_viewer = err_of(room.chat_post, HV, "보기전용시도")
ok, hit = clean(e_viewer)
check("room._need(viewer) 영어 없음 · 한국어 역할", ok and "보기 전용" in e_viewer and "리더" in e_viewer and "팀원" in e_viewer and "리더에게 부탁한다" in e_viewer, e_viewer)

e_member = err_of(room.task_assign, HB, 1, "bob")
ok, hit = clean(e_member)
check("room._need(member) 영어 없음 · 한국어 역할", ok and "팀원" in e_member and "리더" in e_member, e_member)

e_role = err_of(room.admin_add, "bad", "boss")
ok, hit = clean(e_role)
check("room._add(잘못된 역할) 영어 없음 · 한국어 역할", ok and "리더" in e_role and "팀원" in e_role and "보기 전용" in e_role, e_role)

# 테스트용 일 생성: open(t1), assigned(t2), claimed(t3), submitted(t4), approved(t5), rejected(t6)
t1 = room.task_create(HO, "열린 일")["id"]
t2 = room.task_create(HO, "배정된 일")["id"]
room.task_assign(HO, t2, "bob")
t3 = room.task_create(HO, "진행 중인 일")["id"]
room.task_claim(HB, t3)
t4 = room.task_create(HO, "검토 대기 일")["id"]
t5 = room.task_create(HO, "완료된 일")["id"]
t6 = room.task_create(HO, "반려된 일")["id"]
with room._db() as db:
    db.execute("UPDATE tasks SET state='submitted', assignee='bob', sha='abc1234', pr=1 WHERE id=?", (t4,))
    db.execute("UPDATE tasks SET state='approved', assignee='bob' WHERE id=?", (t5,))
    db.execute("UPDATE tasks SET state='rejected', assignee='bob', reason='다시 확인' WHERE id=?", (t6,))
    room._log(db, HO, "review_decide", task=t6, state="rejected", reason="다시 확인")
    room._log(db, HO, "review_decide", task=t5, state="approved")

# 2. room_task.py: 상태 오류 문구 10개 경로
e_assign = err_of(room.task_assign, HO, t4, "bob")
check("room_task.task_assign(submitted) 영어 없음", clean(e_assign)[0] and "검토 대기" in e_assign, e_assign)

e_assign_done = err_of(room.task_assign, HO, t5, "bob")
check("room_task.task_assign(approved) 영어 없음", clean(e_assign_done)[0] and "완료" in e_assign_done, e_assign_done)

e_lend = err_of(room.task_lend, HO, t4, "bob")
check("room_task.task_lend(submitted) 영어 없음", clean(e_lend)[0] and "검토 대기" in e_lend, e_lend)

e_lend_ret = err_of(room.task_lend_return, HO, t3)
check("room_task.task_lend_return(claimed) 영어 없음", clean(e_lend_ret)[0] and "진행 중" in e_lend_ret, e_lend_ret)

e_claim = err_of(room.task_claim, HO, t2)
check("room_task.task_claim(assigned) 영어 없음", clean(e_claim)[0] and "배정됨" in e_claim, e_claim)

e_claim_doing = err_of(room.task_claim, HB, t3)
check("room_task.task_claim(claimed) 영어 없음", clean(e_claim_doing)[0] and "진행 중" in e_claim_doing, e_claim_doing)

e_take = err_of(room.task_take, B, t2)
check("room_task.task_take(assigned) 영어 없음", clean(e_take)[0] and "배정됨" in e_take, e_take)

e_first = err_of(room.review_first, O, t3, "pass", "검토 의견", model="claude-sonnet-4-6", effort="medium")
check("room_task.review_first(claimed) 영어 없음", clean(e_first)[0] and "진행 중" in e_first, e_first)

e_diff = err_of(room.review_diff, HO, t3)
check("room_task.review_diff(claimed) 영어 없음", clean(e_diff)[0] and "진행 중" in e_diff, e_diff)

e_grant = err_of(room.agent_final_grant, HO, t3, "abc1234")
check("room_task.agent_final_grant(claimed) 영어 없음", clean(e_grant)[0] and "진행 중" in e_grant, e_grant)

e_decide = err_of(room.review_decide, HO, t3, True)
check("room_task._review_check(claimed) 영어 없음", clean(e_decide)[0] and "진행 중" in e_decide, e_decide)

with room._db() as db:
    e_still = err_of(room._still_submitted, db, {"id": t5, "sha": "abc", "pr": 1})
check("room_task._still_submitted(approved) 영어 없음", clean(e_still)[0] and "완료" in e_still, e_still)

# room.py: _plan_wait_decide · _draft_decide
_old_git = room.git
room.git = type("G", (), {"branch_sha": lambda self, b: "deadbeef"})()
try:
    e_pwait = err_of(room._plan_wait_decide, HO, t5, True, "")
finally:
    room.git = _old_git
check("room._plan_wait_decide(approved) 영어 없음", clean(e_pwait)[0] and "완료" in e_pwait, e_pwait)

e_draft = err_of(room._plan_draft_decide, HO, t3, True, "", "abc")
check("room._plan_draft_decide(claimed) 영어 없음", clean(e_draft)[0] and "진행 중" in e_draft, e_draft)

# 3. room_chat.py: stale_check · due_check · weekly_report
old_ts = (room.now() - timedelta(hours=30)).isoformat(timespec="seconds")
tomorrow = (room.now() + timedelta(days=1)).date().isoformat()
with room._db() as db:
    db.execute("UPDATE events SET ts=?", (old_ts,))
    db.execute("UPDATE tasks SET due=? WHERE id=?", (tomorrow, t2))

stale_ids = room.stale_check()
check("stale_check 대상 감지", set(stale_ids) >= {t2, t3, t6}, str(stale_ids))
stale_msg = [m["text"] for m in room.chat_read(HO) if m["text"].startswith("[방치]")][-1]
ok, hit = clean(stale_msg)
check("room_chat.stale_check 영어 없음 · 한국어 상태", ok and "배정됨" in stale_msg and "진행 중" in stale_msg and "반려됨" in stale_msg, f"{hit} | {stale_msg}")

due_ids = room.due_check()
check("due_check 대상 감지", t2 in due_ids, str(due_ids))
due_msg = [m["text"] for m in room.chat_read(HO) if m["text"].startswith("[마감]")][-1]
check("room_chat.due_check 영어 없음", clean(due_msg)[0], due_msg)

wk = room.weekly_report(HO, days=7)
ok, hit = clean(wk["markdown"])
check("room_chat.weekly_report markdown 영어 없음", ok, f"{hit} | {wk['markdown']}")
check("room_chat.weekly_report 반려 제목 문구 유지", "## 반려된 일" in wk["markdown"], wk["markdown"])

# 4. API 키 집합 및 기계 필드 불변 검증
BASE_STATE_KEYS = {
    "agents", "chat", "connections", "devices", "entry", "git", "latest", "limits",
    "me", "members", "mention_seq", "my_tasks", "plan_migrated", "review_settings",
    "reviews", "sections", "started", "tablet_url", "tasks", "tunnel", "usage", "version",
}
c = TestClient(server.Bearer(server.mcp.streamable_http_app()), raise_server_exceptions=False)
res = c.get("/api/state", headers={"Authorization": f"Bearer {tok_ho}"})
check("/api/state 200", res.status_code == 200, str(res.status_code))
st = res.json()
check("API 키 집합: /api/state 불변", set(st) == BASE_STATE_KEYS, f"diff={set(st) ^ BASE_STATE_KEYS}")

# 기계 필드(state, role)는 영어 그대로 유지
states_seen = {t["state"] for t in st["tasks"]}
check("기계 필드 tasks[].state 영어 유지", {"open", "assigned", "claimed", "submitted", "approved", "rejected"} <= states_seen, str(states_seen))
roles_seen = {m["role"] for m in st["members"]}
check("기계 필드 members[].role 영어 유지", roles_seen == {"owner", "member", "viewer"}, str(roles_seen))
check("기계 필드 me.role 영어 유지", st["me"]["role"] == "owner", str(st["me"]))

WK_KEYS = {"days", "since", "until", "created", "chats", "done", "rejected", "waiting_review", "doing", "overdue", "stale", "blocked", "members", "markdown"}
check("API 키 집합: weekly_report 불변", set(wk) == WK_KEYS, f"diff={set(wk) ^ WK_KEYS}")

brief = room.room_brief(HO)
check("API 키 집합: room_brief 불변", set(brief) == {"now", "who", "doing", "decided", "stuck"}, str(set(brief)))
check("기계 필드 room_brief.who[].role 영어 유지", {w["role"] for w in brief["who"]} == {"owner", "member"}, str(brief["who"]))
check("기계 필드 room_brief.doing[].state 영어 유지", {d["state"] for d in brief["doing"]} == {"claimed", "submitted"}, str(brief["doing"]))

if FAILED:
    raise SystemExit(f"{len(FAILED)}개 실패: {FAILED}")
print("모두 통과")
