"""M0a-2 · 3 · 17 사람 전용 검사(설계 M0a 2.3 · 2.4). 실행: python test_human_only.py
리더의 토큰 4종(프로젝트 토큰, 리더 에이전트 토큰, 추가 폴더 토큰, 리더 열쇠)으로 사람 전용 동작을 보내 거부를 보고, 사람 세션은 통과시킨다.
팀원의 토큰은 역할 검사로도 거부되어 증명이 되지 않으므로 리더의 것을 쓴다."""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)
import os
import tempfile
from types import SimpleNamespace as NS

tmp = tempfile.mkdtemp()
os.environ.update(ROOM_DB=os.path.join(tmp, "data", "room.db"), ROOM_GIT="local", ROOM_PUBLIC_URL="http://127.0.0.1:9",
                  HOME=os.path.join(tmp, "home"), USERPROFILE=os.path.join(tmp, "home"))  # 진짜 ~/Beot를 건드리지 않는다
os.makedirs(os.environ["HOME"])
os.makedirs(os.path.join(tmp, "data"))

from starlette.testclient import TestClient

from _human import human
from beot import server
from beot.room import HUMAN_ONLY_MSG, HUMAN_VIA, Room, RoomError

server.git.ensure_base()
room = server.room
exits = []
server._exit_later = exits.append  # server_stop · room_close가 시험 프로세스를 끝내지 않게 한다
tok_o = room.init("alice")
O, sess_o = human(room, "alice", token=True)
tok_ra = room.agent_token_create(O)["token"]
tok_sc = room.section_token_create(O, "docs")["token"]
BH = "bh_" + "1" * 32
room.host_check = lambda t: True  # 리더 열쇠를 서버장 확인 없이 들인다(시험용)
tok_b = room.admin_add("bob", "member")
c = TestClient(server.Bearer(server.mcp.streamable_http_app()))
H = lambda t: {"Authorization": f"Bearer {t}"}
NOT_HUMAN = {"프로젝트 토큰": tok_o, "리더 에이전트 토큰": tok_ra, "리더 열쇠": BH}


def check(name, ok):
    room._fail.clear()
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


def human_only(r):
    return r.status_code == 403 and r.json() == {"error": HUMAN_ONLY_MSG, "need": "human"}


def call(tok, op, **args):
    return c.post(f"/api/call/{op}", headers=H(tok), json=args)


def ctx_of(tok):
    return NS(request_context=NS(request=NS(headers={"authorization": "Bearer " + tok}, client=NS(host="127.0.0.1"))))


def mcp_err(fn, *a, **kw):
    try:
        fn(*a, **kw)
    except ValueError as e:
        return str(e)
    return None


# 준비: 일 1개, 결정 요청 1개, 채널 1개
tid = call(sess_o, "task_create", title="t", body="").json()["id"]
call(tok_b, "chat_post", text="@alice 정해 주세요", kind="decide", peer="none")
decide_seq = max(e["seq"] for e in room.events_since(O, 0) if e["kind"] == "chat")
call(sess_o, "channel_create", name="ch")

# 2.4 표의 "첫 줄" 동작: 검사가 인자보다 먼저라서 인자가 엉터리여도 거부 문장이다
FIRST = {"review_decide": dict(task_id=tid, approve=True), "task_create": dict(title="x"),
         "task_delete": dict(task_id=tid), "task_edit": dict(task_id=tid, title="y"), "task_depend": dict(task_id=tid, blocked_by=[]),
         "task_due": dict(task_id=tid, due=""), "task_assign": dict(task_id=tid, member="bob"),
         "member_add": dict(name="erin"), "member_reinvite": dict(name="bob"), "member_revoke": dict(name="bob"), "member_delete": dict(name="bob"),
         "member_review": dict(member="bob", review=True), "agent_token_create": {}, "agent_token_revoke": {}, "my_token_new": {},
         "password_set": dict(new_password="new-test-pw-1"), "reset_code_create": dict(name="bob"), "server_stop": {}, "room_close": {},
         "channel_delete": dict(name="ch"), "room_limits_set": dict(chain_max=5), "room_pause_all": dict(paused=True),
         "plan_migrate": dict(confirm_public=True), "plan_flag_clear": dict(task_id=tid),
         "device_token_create": dict(device="pc2"), "device_token_revoke": dict(device="pc2"),
         "task_lend": dict(task_id=tid, member="bob"), "task_lend_return": dict(task_id=tid),
         "review_settings_set": dict(model="claude-opus-5-5")}  # 1.1.8 요청 A · C①: 1차 검토 모델 · 보호 경로도 사람 전용  # 병목 임시 담당도 사람 전용  # S17a (h): 기기 토큰도 사람 전용  # M6: 옮기기 · 표지 지우기도 사람 전용
LATER = {"agent_pause(paused=false)": ("agent_pause", dict(member="bob", paused=False)),
         "chat_post(urgent)": ("chat_post", dict(text="공지", urgent=True)),
         "chat_post(decide 답)": ("chat_post", dict(text="예", kind="answer", reply_to=decide_seq))}
missing = [n for n in FIRST if n not in server.API]
check(f"표의 동작이 화면용 API에 있다 {missing}", not missing)
for label, tok in NOT_HUMAN.items():
    bad = [n for n, a in FIRST.items() if not human_only(call(tok, n, **a))]
    bad += [k for k, (n, a) in LATER.items() if not human_only(call(tok, n, **a))]
    check(f"{label}: 사람 전용 동작이 403 거부 문장이다 {bad}", not bad and exits == [])
    check(f"{label}: 백업(/api/backup)도 403 거부 문장이다", human_only(c.get("/api/backup", headers=H(tok))))
bad = [n for n, a in FIRST.items() if call(tok_sc, n, **a).status_code != 403]
check(f"추가 폴더 토큰은 /mcp 밖에서 모두 403이다 {bad}", not bad and c.get("/api/backup", headers=H(tok_sc)).status_code == 403)

# 에이전트용 입구: MCP 도구가 남는 동작(task_assign, chat_post, file_delete)
for label, tok in {**NOT_HUMAN, "추가 폴더 토큰": tok_sc}.items():
    errs = [mcp_err(server.task_assign, ctx_of(tok), tid, "bob"), mcp_err(server.chat_post, ctx_of(tok), "공지", urgent=True),
            mcp_err(server.chat_post, ctx_of(tok), "예", kind="answer", reply_to=decide_seq), mcp_err(server.file_delete, ctx_of(tok), "README.md")]
    ok = all(errs) if tok == tok_sc else all(e == HUMAN_ONLY_MSG for e in errs)
    check(f"{label}: MCP task_assign · chat_post(공지 · decide 답) · file_delete가 거부된다 {errs}", ok)
# 묶음 4(M0a-5 · 설계 E 후속 1번): 사람 전용 MCP 도구는 목록에 없다. 막는 쪽은 프로젝트 서버다
import asyncio
GONE = {"review_decide", "member_review", "doc_update", "task_create", "task_edit", "task_due", "task_depend", "task_delete", "plan_import", "channel_delete", "plan_migrate", "plan_flag_clear",
        "task_lend", "task_lend_return", "review_settings_set"}
check(f"사람 전용 MCP 도구 {len(GONE)}개가 list_tools에 없다", not GONE & {t.name for t in asyncio.run(server.mcp.list_tools())})

# ⑤ 파일: 사람 세션이 아닌 리더는 팀원과 같은 문서함 규칙을 받는다
up = lambda tok, p: c.post("/api/files", params={"path": p}, headers=H(tok), content=b"x")
check("리더 에이전트 토큰: 문서함 밖은 거부 문장, 남의 문서함 · 보호 파일은 권한 없음",
      human_only(up(tok_ra, "README.md")) and human_only(c.delete("/api/files", params={"path": "README.md"}, headers=H(tok_ra)))
      and up(tok_ra, "문서함/bob/a.txt").status_code == 403 and up(tok_ra, "문서함/alice/CLAUDE.md").status_code == 403
      and up(tok_ra, "문서함/alice/a.txt").status_code == 200)
check("사람 세션의 리더는 문서함 밖에도 올린다(M0a-3)", up(sess_o, "notes/a.txt").status_code == 200)
B = room.auth(tok_b)
check("팀원 프로젝트 토큰이 문서함 밖에 쓰면 지금의 권한 없음이다(비밀번호를 묻지 않는다)",
      (lambda r: r.status_code == 403 and "권한 없음" in r.json()["error"])(up(tok_b, "README.md")))

# M0a-17: 프로젝트 토큰의 첫 비밀번호 경로를 거부한다(비밀번호가 없는 팀원도)
check("팀원 프로젝트 토큰의 password_set은 거부 문장이다", human_only(call(tok_b, "password_set", new_password="new-test-pw-1")))

# M0a-3: 사람 세션은 역할 검사대로 통과한다(프로젝트 규칙 층, git 대역)
class FakeGit:
    branches, prs = {}, []
    pr_files = lambda self, n, sha: ["src/main.py"]
    pr_state = lambda self, n: "open"
    branch_sha = lambda self, b: self.branches.get(b)
    open_pr = lambda self, b, title, body: (self.prs.append(b), len(self.prs))[1]
    merge_pr = comment = ensure_member = remove_member = lambda self, *a, **k: None


g = FakeGit()
r = Room(os.path.join(tmp, "rules.db"), git=g)
r_tok = r.init("alice")
r.admin_add("bob", "member")
r.admin_add("carol", "member")
HO, HB, HC = (human(r, n) for n in ("alice", "bob", "carol"))
r.room_limits_set(HO, first_gate=0)  # 1차 관문은 test_review_first가 본다: 아래 규칙 시험은 1차 없이 승인한다


def submitted(who, actor):
    t = r.task_create(HO, "t")["id"]
    r.task_assign(HO, t, who)
    r.task_claim(actor, t)
    g.branches[f"member/{who}/{t}"] = f"sha{t}"
    r.task_submit(actor, t, f"member/{who}/{t}", "요약")
    return t


def fails(fn, *a, **kw):
    try:
        fn(*a, **kw)
    except RoomError as e:
        return str(e)
    raise SystemExit(f"실패해야 하는데 통과했다: {fn.__name__}")


t1 = submitted("bob", HB)
check("S17a (g): 프로젝트 토큰의 1차 없이 승인(skip_first)은 사람 전용 문장으로 거부된다",
      fails(r.review_decide, r.auth(r_tok), 1, True, "사유", skip_first=True) == HUMAN_ONLY_MSG)
check("검토 권한이 없는 팀원의 사람 세션은 역할 검사로 거부된다", "권한" in fails(r.review_decide, HB, t1, True))
r.member_set_review(HO, "bob", True)
HB = human(r, "bob")
check("검토 권한자가 자기 제출을 최종 승인하면 거부된다", fails(r.review_decide, HB, t1, True) != HUMAN_ONLY_MSG)
check("리더의 사람 세션은 최종 승인한다", r.review_decide(HO, submitted("carol", HC), True)["state"] == "approved")
check("via 없는 내부 행위자의 task_edit은 거부된다", fails(r.task_edit, {"name": "internal", "role": "owner"}, t1, title="내부") == HUMAN_ONLY_MSG and HUMAN_VIA == ("session",))

# S17a 묶음 11: 사람 세션의 기기 토큰 만들기는 입장 정보(local은 그 기기의 git 토큰)를 준다. 토큰 값은 이 응답에만 있다
d = call(sess_o, "device_token_create", device="pc2").json()
check("기기 토큰 응답에 입장 정보가 있고 git 토큰이 그 기기 것이다",
      d["room_token"].startswith("rd_") and d["git_provider"] == "local" and server.git.verify_token("alice", d["git_token"])
      and room.auth(d["room_token"])["device"] == "pc2")
check("state에 기기 목록(토큰 값 없음)", [x["device"] for x in c.get("/api/state", headers=H(sess_o)).json()["devices"]] == ["pc2"]
      and "rd_" not in str(c.get("/api/state", headers=H(sess_o)).json()["devices"]))
call(sess_o, "device_token_revoke", device="pc2")
check("끊으면 기기 git 토큰도 끊긴다", not server.git.verify_token("alice", d["git_token"]))
d = call(sess_o, "device_token_create", device="pc3").json()
call(sess_o, "my_token_new")  # 토큰 재발급: 사람 세션도 끊긴다(마지막에 둔다)
check("토큰 재발급은 local git의 기기 토큰도 끊는다(검토 지적)", not server.git.verify_token("alice", d["git_token"]) and d["git_token"])

print("OK: 사람 전용 검사 통과")
