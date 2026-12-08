"""검토 권한 부여 검사(프로젝트 규칙 + 화면용 API). 실행: python test_reviewer.py"""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)
from _human import human  # noqa: E402
import os
import sqlite3
import tempfile

os.environ["ROOM_DB"] = os.path.join(tempfile.mkdtemp(), "api.db")  # server.py가 읽기 전에 정한다

from starlette.testclient import TestClient

from beot import server
from beot.room import LIMITS, Room, RoomError

LIMITS["first_gate"] = 0  # S17a (g) 1차 관문은 test_review_first가 본다: 이 파일의 프로젝트는 1차 없이 승인한다


def fails(fn, *a, **kw):
    try:
        fn(*a, **kw)
    except RoomError as e:
        return str(e)
    raise SystemExit(f"실패해야 하는데 통과했다: {fn.__name__} {a}")


class FakeGit:
    def __init__(self):
        self.branches, self.prs, self.merged, self.files = {}, [], [], {}

    def pr_files(self, n, sha):
        return self.files.get(n, ["src/main.py"])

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


g = FakeGit()
path = os.path.join(tempfile.mkdtemp(), "room.db")
r = Room(path, git=g)
tok = {"alice": r.init("alice")} | {n: r.admin_add(n, role) for n, role in (("bob", "member"), ("carol", "member"), ("erin", "member"), ("dave", "viewer"))}
auth = lambda n: human(r, n)  # 사람 전용 동작(검토·부여)을 부르므로 사람 세션
O, B, C, E, V = (auth(n) for n in ("alice", "bob", "carol", "erin", "dave"))
assert O["can_review"] and O["can_review_protected"], "리더는 항상 둘 다 참"
assert not B["can_review"] and not B["can_review_protected"]


def submit(who, name, files):
    t = r.task_create(O, "t")["id"]
    r.task_assign(O, t, who)
    r.task_claim(auth(who), t)
    br = f"member/{who}/{name}"
    g.branches[br] = "sha-" + name
    g.files[len(g.prs) + 1] = files
    r.task_submit(auth(who), t, br, "요약")
    return t


# 부여·회수: 리더만, 대상은 내보내지 않은 팀원만
assert "권한 없음" in fails(r.member_set_review, B, "carol", True), "팀원은 부여할 수 없다"
assert "권한 없음" in fails(r.member_set_review, V, "carol", True)
r.member_set_review(O, "bob", True)
B = auth("bob")
assert B["can_review"] and not B["can_review_protected"]
assert "권한 없음" in fails(r.member_set_review, B, "carol", True), "검토 권한자도 다시 위임할 수 없다"
for who in ("alice", "dave", "nobody"):
    fails(r.member_set_review, O, who, True)  # 리더·보기 전용·없는 사람은 거부
fails(r.member_set_review, O, "carol", False, True)  # 검토를 끄고 보호 파일만 켤 수 없다
fails(r.member_set_review, O, "carol", "yes")
assert next(m for m in r.members_list(O) if m["name"] == "bob")["can_review"] is True
ev = [e for e in r.events_since(O) if e["kind"] == "review_grant"]
assert ev and '"member": "bob"' in ev[-1]["data"] and ev[-1]["actor"] == "alice", ev
r.member_set_review(O, "bob", True, True)
assert auth("bob")["can_review_protected"]
r.member_set_review(O, "bob", False)  # 끄면 보호 파일 권한도 같이 꺼진다
m = next(m for m in r.members_list(O) if m["name"] == "bob")
assert not m["can_review"] and not m["can_review_protected"]
fails(r.review_list, auth("bob"))

# 검토 권한자의 승인·반려, 자기 제출 거부
r.member_set_review(O, "bob", True)
r.member_set_review(O, "carol", True)
r.room_limits_set(O, approve_need=1)  # init 기본값 2(ROADMAP 62): 이 시험은 팀원 1명 승인의 권한 · 보호 파일 동작을 본다
B, C = auth("bob"), auth("carol")
t1 = submit("erin", "a", ["src/a.py"])
assert [x["id"] for x in r.review_list(B)] == [t1]
assert r.review_decide(B, t1, True)["state"] == "approved" and g.merged == [1]
assert [e["actor"] for e in r.events_since(O) if e["kind"] == "review_decide"][-1] == "bob", "승인자 이름이 기록에 남는다"
t2 = submit("erin", "b", ["src/b.py"])
assert r.review_decide(C, t2, False, "고친다")["state"] == "rejected"
t3 = submit("bob", "c", ["src/c.py"])
assert "자기가 제출한" in fails(r.review_decide, B, t3, True)
assert "자기가 제출한" in fails(r.review_decide, B, t3, False, "x")
assert r.review_decide(C, t3, True)["state"] == "approved", "다른 검토자는 승인한다"
fails(r.review_list, auth("erin"))  # 권한 없는 팀원

# git 요청(거래 밖) 동안 다른 쪽이 일을 바꾸면 승인 결과를 적지 않는다
t9 = submit("erin", "race", ["src/race.py"])
merge = g.merge_pr


def racing(n, sha):
    with r._db() as db:
        db.execute("UPDATE tasks SET state='open' WHERE id=?", (t9,))


g.merge_pr = racing
assert "바뀌었다" in fails(r.review_decide, O, t9, True)
g.merge_pr = merge
with r._db() as db:
    assert db.execute("SELECT state FROM tasks WHERE id=?", (t9,)).fetchone()[0] == "open", "덮어쓰지 않는다"

# 제출의 git 단계 동안 일이 바뀌어 거부되면, 이번에 연 PR을 닫는다(열린 채 두면 다시 제출할 때 같은 가지의 PR을 또 못 연다)
t10 = r.task_create(O, "t")["id"]
r.task_assign(O, t10, "erin")
r.task_claim(auth("erin"), t10)
g.branches["member/erin/race2"] = "sha-race2"
closed, opener = [], g.open_pr


def open_then_reassign(b, title, body):
    with r._db() as db:
        db.execute("UPDATE tasks SET assignee='carol' WHERE id=?", (t10,))
    return opener(b, title, body)


g.open_pr, g.close_pr = open_then_reassign, closed.append
assert "제출할 수 없다" in fails(r.task_submit, auth("erin"), t10, "member/erin/race2", "요약")
g.open_pr = opener
del g.close_pr
assert closed == [len(g.prs)], closed
fails(r.review_decide, auth("erin"), t1, True)
fails(r.review_list, V)
# 리더가 리더 자신의 제출을 승인하는 것은 막지 않는다(리더는 일을 맡을 수 있다)
t4 = submit("alice", "d", ["src/d.py"])
assert r.review_decide(O, t4, True)["state"] == "approved"

# 보호 파일: 보호 권한이 없으면 승인 거부, 반려는 된다
t5 = submit("erin", "cfg", [".claude/settings.json"])
msg = "보호 파일 변경은 리더 또는 [보호 파일도 승인] 권한이 있는 검토자만 승인한다"
assert fails(r.review_decide, B, t5, True, "", True) == msg
assert fails(r.review_decide, B, t5, True) == msg, "확인 표시가 없어도 권한 오류가 먼저다"
assert len(g.merged) == 3, "거부된 승인이 병합했다"
assert r.review_list(B)[0]["risky"] == [".claude/settings.json"]
assert r.review_decide(B, t5, False, "설정 파일은 뺀다")["state"] == "rejected"
r.task_claim(auth("erin"), t5); r.task_submit(auth("erin"), t5, "member/erin/cfg", "재제출")
r.member_set_review(O, "bob", True, True)
B = auth("bob")
assert "보호 대상" in fails(r.review_decide, B, t5, True), "보호 권한이 있어도 확인 표시(confirm_protected)는 필요하다"
assert r.review_decide(B, t5, True, "", True)["state"] == "approved"
assert [e["actor"] for e in r.events_since(O) if e["kind"] == "review_decide"][-1] == "bob"

# 회수 뒤에는 거부된다
t6 = submit("erin", "e", ["src/e.py"])
r.member_set_review(O, "carol", False)
fails(r.review_decide, auth("carol"), t6, True)
fails(r.review_list, auth("carol"))
# 내보내면 권한이 지워진다(다시 초대해도 자동으로 살아나지 않는다)
r.revoke("bob")
assert not next(m for m in r.members_list(O) if m["name"] == "bob")["can_review"]
fails(r.member_set_review, O, "bob", True)

# 기존 db(검토 권한 칸이 없는 옛 members 표)가 그대로 열린다
old = os.path.join(tempfile.mkdtemp(), "old.db")
con = sqlite3.connect(old)
con.execute("CREATE TABLE members(name TEXT PRIMARY KEY, role TEXT NOT NULL, token_hash TEXT UNIQUE NOT NULL, last_seen TEXT)")
con.execute("INSERT INTO members(name, role, token_hash) VALUES('zoe','member','h')")
con.commit(); con.close()
r_old = Room(old)
assert [(m["name"], m["can_review"], m["can_review_protected"]) for m in r_old.members_list(None)] == [("zoe", False, False)]

# 화면용 API: state의 me와 reviews, 부여 경로
c = TestClient(server.Bearer(server.mcp.streamable_http_app()))
H = lambda t: {"Authorization": f"Bearer {t}"}
server.room.init("alice")
server.room.admin_add("bob", "member")
server.room.admin_add("erin", "member")
to, tb, te = (human(server.room, n, token=True)[1] for n in ("alice", "bob", "erin"))  # 사람 전용 동작을 부르므로 사람 세션 토큰


def post(name, t, **kw):
    return c.post(f"/api/call/{name}", headers=H(t), json=kw)


tid = post("task_create", to, title="일").json()["id"]
post("task_assign", to, task_id=tid, member="erin"); post("task_claim", te, task_id=tid)
assert post("task_submit", te, task_id=tid, branch="member/erin/x", summary="s").status_code == 200
st = lambda t: c.get("/api/state", headers=H(t)).json()
assert st(tb)["reviews"] == [] and st(tb)["me"]["can_review"] is False
assert post("member_review", tb, member="erin", review=True).status_code == 400, "팀원은 부여할 수 없다"
assert post("member_review", to, member="bob", review=True).status_code == 200
s = st(tb)
assert s["me"]["can_review"] is True and s["me"]["can_review_protected"] is False and [x["id"] for x in s["reviews"]] == [tid]
assert next(m for m in s["members"] if m["name"] == "bob")["can_review"] is True
assert st(to)["me"]["can_review"] is True
assert post("review_decide", te, task_id=tid, approve=True, password="human-test-pw").status_code == 400
# 결정마다 비밀번호(2026-11-19 사용자 결정): 로그인된 사람 세션이라도 비밀번호가 없거나 틀리면 결정하지 않는다
r_no, r_bad = post("review_decide", tb, task_id=tid, approve=True), post("review_decide", tb, task_id=tid, approve=True, password="wrong-pw-123")
assert r_no.status_code == 400 and "비밀번호" in r_no.json()["error"] and r_bad.status_code == 400 and "올바르지" in r_bad.json()["error"]
assert {t["id"]: t for t in server.room.task_list(server.room.auth(to))}[tid]["state"] == "submitted", "거부된 결정은 상태를 바꾸지 않는다"
with server.room._db() as db:
    assert db.execute("SELECT 1 FROM events WHERE kind='auth_fail' AND actor='bob' AND json_extract(data,'$.why')='pw_confirm'").fetchone(), "틀린 확인은 로그인 실패로 센다"
assert post("review_decide", tb, task_id=tid, approve=True, password="human-test-pw").status_code == 200
# 서버 에이전트의 최종 검토 명령(2026-11-20 결재 1): 입구가 비밀번호를 먼저 본다. 맞으면 Room 규칙이 거부 사유를 낸다(여기는 제출 중이 아님)
r_no, r_ok = post("agent_final_grant", to, task_id=tid, sha="x"), post("agent_final_grant", to, task_id=tid, sha="x", password="human-test-pw")
assert r_no.status_code == 400 and "비밀번호" in r_no.json()["error"] and r_ok.status_code == 400 and "제출 중인 일" in r_ok.json()["error"], (r_no.json(), r_ok.json())
from _js import served_source  # noqa: E402
js = served_source(c)
assert 'call("agent_final_grant"' in js and "password: v.pw" in js, "최종 검토 명령도 비밀번호를 보낸다"
assert all(x in js for x in ("isReviewer", "member_review", "보호 파일도 승인")), "화면에 검토 권한 토글"
assert js.count('call("review_decide"') == 1 and "password: pw" in js and js.count("PW_FIELD]") + js.count("PW_FIELD],") >= 3, "화면의 승인 · 반려는 모두 decideCall(비밀번호)로 보낸다"
assert 'call("review_decide"' not in c.get("/ui/talk.js").text, "대화 화면도 decideCall을 쓴다"
_skip = js[js.index("async function reviewSkipFirst"):js.index("async function kbDrop")]
assert "skip_first: true" in _skip and "confirm_protected: true" in _skip, "[1차 없이 승인]도 보호 경로 일에는 confirm_protected를 보낸다(보호 경로가 1차 관문 대상, 2026-11-19)"
print("PASS 검토 권한")
