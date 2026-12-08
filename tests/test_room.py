"""프로젝트 규칙 검사. 실행: python test_room.py"""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)
from _human import human
import json
import os
import tempfile

from beot.room import LIMITS, Room, RoomError

LIMITS["first_gate"] = 0  # S17a (g) 1차 관문은 test_review_first가 본다: 이 파일의 프로젝트는 1차 없이 승인한다


def fails(fn, *a, **kw):
    try:
        fn(*a, **kw)
    except RoomError as e:
        return str(e)
    raise SystemExit(f"실패해야 하는데 통과했다: {fn.__name__} {a}")


room = Room(os.path.join(tempfile.mkdtemp(), "room.db"))
tok_o = room.init("alice")
tok_a = room.admin_add("bob", "member")
tok_b = room.admin_add("carol", "member")
tok_v = room.admin_add("dave", "viewer")
O, A, B, V = (room.auth(t) for t in (tok_o, tok_a, tok_b, tok_v))

# 토큰 모양: 리더는 읽기 쉬운 형태, 나머지는 무작위 16진수 32자. 리더 토큰을 새로 받아도 인증된다
import re
assert re.fullmatch(r"([bdfghjklmnprstvz][aeiou]){2}(-([bdfghjklmnprstvz][aeiou]){2}){4}", tok_o), "리더 토큰 모양"
assert all(re.fullmatch(r"[0-9a-f]{32}", t) for t in (tok_a, tok_b, tok_v))
assert len({room.admin_add(f"u{i}", "viewer") for i in range(20)}) == 20, "토큰이 겹치면 안 된다"
new_o = room.rotate("alice")
assert re.fullmatch(r"[a-z-]{24}", new_o) and new_o != tok_o
fails(room.auth, tok_o)  # 옛 리더 토큰은 무효
tok_o = new_o
O, A, B = human(room, "alice"), human(room, "bob"), human(room, "carol")  # 사람 전용 동작은 사람 세션으로

# 인증·초기화
fails(room.auth, "wrong")
fails(room.init, "mallory")
assert room.members_list(O)[0]["last_seen"], "접속 시각이 기록돼야 한다"

# 기준 문서: 옛 프로젝트는 프로젝트 DB를 읽기만 한다(M6-13: doc_update를 지웠다)
assert not hasattr(room, "doc_update") and not hasattr(room, "plan_import") and not hasattr(room, "plan_preview") and not hasattr(room, "plan_list")
with room._db() as _db:
    _db.execute("INSERT INTO docs(name, rev, content) VALUES('지시서', 1, 'v1')")
assert room.doc_read(B, "지시서")["content"] == "v1" and room.doc_read(B, "지시서")["rev"] == 1, "옛 프로젝트의 rev는 정수다(M6-12의 두 형식)"

# 배정: 담당자만 선점한다. 다른 팀원은 못 한다
t1 = room.task_create(O, "센서 보드", "납땜")["id"]
fails(room.task_create, A, "권한없음")
room.task_assign(O, t1, "bob")
fails(room.task_claim, B, t1)
assert [t["id"] for t in room.my_tasks(A)] == [t1]
assert room.task_claim(A, t1)["state"] == "claimed"

# 열린 일은 먼저 가져간 사람이 갖는다. 관찰자는 못 한다
t2 = room.task_create(O, "문서 정리")["id"]
fails(room.task_claim, V, t2)
room.task_claim(B, t2)
fails(room.task_claim, A, t2)

# 제출: 담당자만. 검토: 리더만. 반려에는 사유가 필요하다
fails(room.task_submit, B, t1, "x", "남의 일")
room.task_submit(A, t1, "member/bob/t1", "납땜 완료")
fails(room.review_list, A)
assert room.review_list(O)[0]["branch"] == "member/bob/t1"
fails(room.review_decide, O, t1, False)
fails(room.review_decide, A, t1, True)
room.review_decide(O, t1, False, "핀 방향 오류")
assert room.my_tasks(A)[0]["state"] == "rejected" and room.my_tasks(A)[0]["reason"] == "핀 방향 오류"
fails(room.task_claim, B, t1)

# 재작업 후 승인
room.task_claim(A, t1)
room.task_submit(A, t1, "member/bob/t1", "핀 수정")
assert room.review_decide(O, t1, True)["state"] == "approved"
mine = {t["id"]: t for t in room.my_tasks(A)}  # 승인한 일도 내 일에 남는다
assert mine[t1]["state"] == "approved" and mine[t1]["branch"] == "member/bob/t1" and mine[t1]["summary"] == "핀 수정" and mine[t1]["submitted_at"]
fails(room.review_decide, O, t1, True)

# 기록: 순서대로 쌓이고 행위자가 남는다
ev = room.events_since(V, 0)
assert [e["seq"] for e in ev] == sorted(e["seq"] for e in ev)
assert {e["actor"] for e in ev} >= {"alice", "bob", "carol"}
assert room.events_since(V, ev[-1]["seq"]) == []

# 막힘 보고·정체 감지 (시계를 직접 움직인다)
from datetime import datetime, timedelta

clock = [datetime(2026, 11, 1, 9, 0)]
r2 = Room(os.path.join(tempfile.mkdtemp(), "r2.db"), stale_hours=2, now=lambda: clock[0])
r2.init("alice")
o2 = human(r2, "alice")
m2 = r2.auth(r2.admin_add("bob", "member"))
x2 = r2.auth(r2.admin_add("carol", "member"))
v2 = r2.auth(r2.admin_add("dave", "viewer"))
tid = r2.task_create(o2, "정체 시험")["id"]
r2.task_assign(o2, tid, "bob")
assert r2.task_list(o2)[0]["stale"] is False
clock[0] += timedelta(hours=3)
assert r2.task_list(o2)[0]["stale"] is True            # 3시간 무소식 -> 정체
fails(r2.task_note, x2, tid, "남의 일")                  # 담당자만 메모
fails(r2.task_note, v2, tid, "관찰자")
r2.task_note(m2, tid, "사람 확인 대기")
row = r2.task_list(o2)[0]
assert row["stale"] is False and row["note"] == "사람 확인 대기"   # 메모로 정체가 풀린다
clock[0] += timedelta(hours=3)
assert r2.task_list(o2)[0]["stale"] is True            # 다시 방치되면 재감지
r2.task_claim(m2, tid)
r2.task_submit(m2, tid, "member/bob/x", "끝")
assert r2.task_list(o2)[0]["stale"] is False           # 제출 후엔 정체가 아니다(검토 대기)

# git 연동 (대역 백엔드): 제출 검증, PR 생성, 해시 고정, 병합
from beot.git_error import GitError, MergeConflict


class FakeGit:
    def __init__(self):
        self.branches, self.prs, self.merged, self.comments, self.members = {}, [], [], [], []
        self.files = {}  # PR 번호 -> 변경 파일 이름들

    def pr_files(self, n, sha):
        return self.files.get(n, ["src/main.py"])

    def ensure_member(self, name, git_user=None):
        self.members.append(name)
        self.git_users = getattr(self, "git_users", {}) | {name: git_user}

    def remove_member(self, name, git_user=None):
        self.removed = getattr(self, "removed", []) + [name]
        self.removed_users = getattr(self, "removed_users", []) + [git_user]

    def pr_state(self, n):
        return getattr(self, "states", {}).get(n, "open")

    def branch_sha(self, b):
        return self.branches.get(b)

    def open_pr(self, b, title, body):
        self.prs.append((b, title))
        return len(self.prs)

    def merge_pr(self, n, sha):
        if n == 99:
            raise GitError("충돌")
        if n in getattr(self, "conflicts", {}):
            raise MergeConflict("충돌", self.conflicts[n])
        self.merged.append(n)

    def comment(self, n, text):
        self.comments.append((n, text))


g = FakeGit()
r3 = Room(os.path.join(tempfile.mkdtemp(), "r3.db"), git=g)
r3.init("alice")
o3 = human(r3, "alice")
tb = r3.admin_add("bob", "member")
r3.admin_add("dave", "viewer")
assert g.members == ["bob"]                                  # 관찰자는 git 계정을 받지 않는다
b3 = r3.auth(tb)
t = r3.task_create(o3, "git 시험")["id"]
r3.task_assign(o3, t, "bob")
r3.task_claim(b3, t)
fails(r3.task_submit, b3, t, "member/carol/x", "남의 가지")      # 이름 규칙
fails(r3.task_submit, b3, t, "member/bob/x", "가지 없음")        # 서버에 없는 가지
g.branches["member/bob/x"] = "aaa11111"
assert r3.task_submit(b3, t, "member/bob/x", "1차")["pr"] == 1
assert g.prs == [("member/bob/x", "[#1] git 시험")]
assert r3.my_tasks(b3)[0]["pr"] == 1 and r3.review_list(o3)[0]["pr"] == 1  # M3: join --link/--review가 PR 번호를 쓴다
g.branches["member/bob/x"] = "bbb22222"                        # 제출 뒤에 몰래 바꿈
fails(r3.review_decide, o3, t, True)                         # 승인 거부
assert g.merged == []
r3.review_decide(o3, t, False, "수정 필요")                     # 반려는 PR에 사유를 남긴다
assert g.comments == [(1, "반려: 수정 필요")]
r3.task_claim(b3, t)
assert r3.task_submit(b3, t, "member/bob/x", "2차")["pr"] == 1   # 같은 PR 재사용
assert len(g.prs) == 1 and "재제출" in g.comments[-1][1]
assert r3.review_decide(o3, t, True)["state"] == "approved" and g.merged == [1]

# 병합 실패(충돌)는 상태를 바꾸지 않는다
t2 = r3.task_create(o3, "충돌")["id"]
r3.task_assign(o3, t2, "bob")
r3.task_claim(b3, t2)
g.branches["member/bob/y"] = "ccc"
g.prs.extend([None] * 97)                                    # 다음 PR 번호를 99로 만든다
r3.task_submit(b3, t2, "member/bob/y", "충돌")
fails(r3.review_decide, o3, t2, True)
assert [x["state"] for x in r3.task_list(o3) if x["id"] == t2] == ["submitted"]

# 병합 충돌(MergeConflict): 일을 rejected(conflict)로 돌리고, 재제출은 2회까지, 보호 파일은 고치지 않게 한다(설계 E 단계 3)
g.conflicts = {1: ["src/a.py", "src/b.py"], 2: ["CLAUDE.md"]}
g.branches["member/bob/c"] = "d1"
tc = r3.task_create(o3, "충돌 재제출")["id"]
r3.task_assign(o3, tc, "bob")
r3.task_claim(b3, tc)
g.prs.clear()
assert r3.task_submit(b3, tc, "member/bob/c", "1차")["pr"] == 1
res = r3.review_decide(o3, tc, True)
st = [x for x in r3.my_tasks(b3) if x["id"] == tc][0]
assert res["state"] == "rejected" and res["conflict"] and st["state"] == "rejected" and st["reason"].startswith("충돌:") and "src/a.py, src/b.py" in st["reason"] and "1/2회째" in st["reason"]
assert g.comments[-1][0] == 1 and g.comments[-1][1].startswith("반려: 충돌")
ev = [json.loads(e["data"]) for e in r3.events_since(o3, 0) if e["kind"] == "review_decide"][-1]
assert ev["conflict"] == 1 and ev["files"] == ["src/a.py", "src/b.py"]
for n in (2, 3):                                             # 다시 제출해도 충돌이면 2회째, 그다음은 멈추라고 알린다
    r3.task_claim(b3, tc)
    r3.task_submit(b3, tc, "member/bob/c", f"{n}차")
    r3.review_decide(o3, tc, True)
rs = [x for x in r3.my_tasks(b3) if x["id"] == tc][0]["reason"]
assert "넘었다" in rs and "task_note" in rs
g.conflicts[1] = []                                          # 고쳐서 충돌이 없어지면 승인된다(최종 승인은 사람)
r3.task_claim(b3, tc)
r3.task_submit(b3, tc, "member/bob/c", "고침")
del g.conflicts[1]
assert r3.review_decide(o3, tc, True)["state"] == "approved"
g.branches["member/bob/p"] = "e1"                             # 보호 파일 충돌은 에이전트가 고치지 않는다
tp = r3.task_create(o3, "보호 충돌")["id"]
r3.task_assign(o3, tp, "bob")
r3.task_claim(b3, tp)
nxt = len(g.prs) + 1
g.files = getattr(g, "files", {}) | {nxt: ["CLAUDE.md"]}
assert r3.task_submit(b3, tp, "member/bob/p", "보호")["pr"] == nxt
g.conflicts = {nxt: ["CLAUDE.md"]}
res = r3.review_decide(o3, tp, True, confirm_protected=True)
assert res["conflict"] and "보호 파일" in res["reason"] and "고치지 말고" in res["reason"]

# 토큰 만료·폐기·교체, 실패 인증 기록
clock = [datetime(2026, 11, 1, 9, 0)]
g4 = FakeGit()
r4 = Room(os.path.join(tempfile.mkdtemp(), "r4.db"), now=lambda: clock[0], git=g4)
t_own = r4.init("alice")
t_zed = r4.admin_add("zed", "member", days=30)
assert r4.auth(t_zed)["name"] == "zed"
clock[0] += timedelta(days=31)
fails(r4.auth, t_zed)                                        # 만료
assert r4.auth(t_own)["role"] == "owner"                     # 리더 토큰은 만료 없음
t_new = r4.rotate("zed", days=30)
fails(r4.auth, t_zed)                                        # 옛 토큰 무효
assert r4.auth(t_new)["name"] == "zed"                       # 새 토큰 유효
r4.revoke("zed")
fails(r4.auth, t_new)                                        # 폐기
assert g4.removed == ["zed"]                                 # git 권한도 거둠
fails(r4.revoke, "nobody")
O4 = r4.auth(t_own)
z = r4.admin_add("yan", "member")
Y4 = r4.auth(z)
log = [e for e in r4.events_since(O4, 0) if e["kind"] == "auth_fail"]
assert [json.loads(e["data"])["why"] for e in log] == ["expired", "unknown", "revoked"]
assert all(t_zed not in e["data"] and t_new not in e["data"] for e in log)   # 토큰 값은 기록하지 않는다
assert not [e for e in r4.events_since(Y4, 0) if e["kind"] == "auth_fail"]  # 팀원에게는 숨긴다
for _ in range(80):
    try:
        r4.auth("bad", source="1.2.3.4")
    except RoomError:
        pass
assert len([e for e in r4.events_since(O4, 0, 1000) if e["kind"] == "auth_fail"]) <= 55   # 폭주 상한

# M3 묶음 2: 같은 공인 주소의 잠금. 맞는 토큰은 잠금에 막히지 않고, 비밀번호 실패는 따로 센다
rl = Room(os.path.join(tempfile.mkdtemp(), "rl.db"))
tl_o, tl_b = rl.init("alice"), rl.admin_add("bob", "member")
rl.admin_set_password("bob", "bob-pass-12")
for _ in range(5):
    fails(rl.auth, "old-token", "9.9.9.9", client="OldTool/1.0 (x)")
assert "너무 많다" in fails(rl.auth, "old-token", "9.9.9.9")                       # ③ 틀린 토큰은 잠긴다
assert rl.auth(tl_b, "9.9.9.9")["name"] == "bob"                                    # ① 맞는 토큰은 통과
assert rl.login("bob", "bob-pass-12", "9.9.9.9")["name"] == "bob"                   # ② 맞는 비밀번호도 통과(세션도 auth를 거친다)
OL = rl.auth(tl_o)
clients = [json.loads(e["data"]).get("client") for e in rl.events_since(OL, 0) if e["kind"] == "auth_fail"]
assert clients and set(clients) == {"oldtool"}, clients                              # ⑥ 클라이언트 이름(판 번호 없이)
for i in range(5):                                                                  # ④ 이름을 바꿔 가며 5번 틀리면 그 주소의 비밀번호 로그인이 잠긴다
    fails(rl.login, f"x{i}", "wrong-pass-1", "8.8.8.8")
assert "너무 많다" in fails(rl.login, "bob", "bob-pass-12", "8.8.8.8")
assert rl.auth(tl_b, "8.8.8.8")["name"] == "bob"                                    # 비밀번호 잠금은 토큰을 막지 않는다
assert rl.login("bob", "bob-pass-12", "7.7.7.7")["name"] == "bob"
for i in range(10):                                                                 # ⑤ 이름 한도 10은 그대로(주소를 바꿔 가며)
    fails(rl.login, "bob", "wrong-pass-1", f"6.6.6.{i}")
assert "너무 많다" in fails(rl.login, "bob", "bob-pass-12", "5.5.5.5")
print("PASS: M3 묶음 2 로그인 잠금")

# M3 A8: 결합은 없다. 옛 프로젝트의 결합 값(ip_bind · ts_login)은 검사하지 않고, bound_members가 찾고 clear_binds가 지운다
import sqlite3
r5 = Room(os.path.join(tempfile.mkdtemp(), "r5.db"))
t_o, t_b, t_c = r5.init("alice"), r5.admin_add("bob", "member"), r5.admin_add("carl", "member")
assert r5.bound_members() == [] and r5.clear_binds() == []
with sqlite3.connect(r5.path) as cx:
    cx.execute("UPDATE members SET ip_bind='10.0.0.1' WHERE name='bob'")
    cx.execute("UPDATE members SET ts_login='carl@example.com' WHERE name='carl'")
assert r5.auth(t_b, "1.2.3.4")["name"] == "bob" and r5.auth(t_c)["name"] == "carl"   # 값이 남아도 검사하지 않는다
assert r5.bound_members() == ["bob", "carl"]
r5.revoke("carl")
assert r5.bound_members() == ["bob"]                         # 내보낸 멤버의 값은 무시
assert r5.clear_binds() == ["bob", "carl"] and r5.bound_members() == []
assert any(e["kind"] == "member_binds_cleared" for e in r5.events_since(r5.auth(t_o), 0))
print("PASS: A8 결합 값 찾기 · 지우기")

# PR 댓글이 실패해도(예: 봇 토큰 권한 부족) 반려·재제출은 막히지 않고 기록만 남는다


class NoCommentGit(FakeGit):
    def comment(self, n, text):
        raise GitError("403: token does not have write:issue")


gn = NoCommentGit()
rn = Room(os.path.join(tempfile.mkdtemp(), "rn.db"), git=gn)
rn.init("alice"); on = human(rn, "alice"); bn = rn.auth(rn.admin_add("bob", "member"))
gn.branches["member/bob/x"] = "sha1"
tn = rn.task_create(on, "x")["id"]; rn.task_assign(on, tn, "bob"); rn.task_claim(bn, tn)
rn.task_submit(bn, tn, "member/bob/x", "s")
assert rn.review_decide(on, tn, False, "다시")["state"] == "rejected"
gn.branches["member/bob/x"] = "sha2"
rn.task_claim(bn, tn); rn.task_submit(bn, tn, "member/bob/x", "again")  # 재제출 댓글도 실패하지만 통과한다
assert [e["kind"] for e in rn.events_since(on, 0) if e["kind"] == "pr_comment_failed"] == ["pr_comment_failed"] * 2

# 작업 의존 관계: 선행 일이 승인돼야 선점할 수 있다. 순환·없는 일·자기 자신은 거부한다
r9 = Room(os.path.join(tempfile.mkdtemp(), "room.db"))
t9o, t9b = r9.init("alice"), r9.admin_add("bob", "member")
O9, B9 = human(r9, "alice"), human(r9, "bob")
a = r9.task_create(O9, "A")["id"]
b = r9.task_create(O9, "B", blocked_by=[a])["id"]
assert r9.task_create(O9, "C")["blocked_by"] == []
fails(r9.task_create, O9, "D", "", [99])
fails(r9.task_create, B9, "x")
assert [t["blocked_by"] for t in r9.task_list(O9)][:2] == [[], [a]]
fails(r9.task_claim, B9, b)  # A가 승인되기 전에는 선점 불가
r9.task_assign(O9, b, "bob")
assert r9.my_tasks(B9)[0]["blocked_by"] == [a]
fails(r9.task_claim, B9, b)
fails(r9.task_depend, O9, a, [b])  # 순환
fails(r9.task_depend, O9, a, [a])  # 자기 자신
r9.task_claim(B9, a); r9.task_submit(B9, a, "member/bob/a", "ok"); r9.review_decide(O9, a, True)
assert r9.task_claim(B9, b)["state"] == "claimed"  # A 승인 뒤 선점
assert r9.task_list(O9, "claimed")[0]["blocked_by"] == []
assert r9.task_list(O9, "claimed")[0]["deps"] == [a], "승인된 선행 일도 deps에는 남는다(트리용)"
assert r9.task_depend(O9, b, [])["blocked_by"] == []
fails(r9.task_depend, B9, b, [])  # 리더만

# 맡은 뒤에 선행 일이 더해지면 선행 일이 승인될 때까지 제출·승인이 막힌다
cc = r9.task_create(O9, "C2")["id"]
r9.task_depend(O9, b, [cc])
fails(r9.task_submit, B9, b, "member/bob/b", "x")  # 제출 막힘
assert [t["deps"] for t in r9.task_list(O9) if t["id"] == b] == [[cc]]
r9.task_depend(O9, b, [])
r9.task_submit(B9, b, "member/bob/b", "x")
r9.task_depend(O9, b, [cc])
fails(r9.review_decide, O9, b, True)  # 승인 막힘
assert r9.review_decide(O9, b, False, "선행 일 기다림")["state"] == "rejected"  # 반려는 된다
r9.task_depend(O9, b, [])

# 화면용 조회: 일의 기록(스레드)과 접속 실패 목록(리더만)
th = r9.task_thread(B9, a)
kinds = [e["kind"] for e in th]
assert kinds[0] == "task_create" and kinds[-1] == "review_decide" and "task_claim" in kinds and "task_submit" in kinds, kinds
assert th[-1]["data"]["state"] == "approved"
fails(r9.task_thread, B9, 999)
try:
    r9.auth("bad", "10.1.1.1")
except RoomError:
    pass
assert r9.auth_fails(O9)[0]["why"] == "unknown" and r9.auth_fails(O9)[0]["source"] == "10.1.1.1"
fails(r9.auth_fails, B9)

# 긴급 공지: 리더만 표시할 수 있다
r9.chat_post(O9, "점검 시작", urgent=True)
r9.chat_post(B9, "확인")
fails(r9.chat_post, B9, "나도 긴급", urgent=True)
assert [(m["text"], m["urgent"]) for m in r9.chat_read(B9)] == [("점검 시작", True), ("확인", False)]

# D3·D4: 일 스레드 답글, 채널. 표시가 없는 글은 기본 채널(전체)에 남고, 옛 읽기 방식은 그대로 동작한다
tid = r9.task_list(O9)[0]["id"]
r9.chat_post(B9, "이 일 질문", task=tid)
fails(r9.chat_post, B9, "없는 일", task=9999)
fails(r9.chat_post, B9, "둘 다", task=tid, channel="x")
fails(r9.chat_post, B9, "없는 채널", channel="nochan")
fails(r9.channel_create, B9, "bob-only")  # 리더만 만든다
for bad in ("", "a b", "x" * 21, "전체", "a/b"):
    fails(r9.channel_create, O9, bad)
assert r9.channel_create(O9, "디자인")["name"] == "디자인"
fails(r9.channel_create, O9, "디자인")
r9.chat_post(B9, "시안 올림", channel="디자인")
r9.chat_post(O9, "공지 채널 밖", channel="전체")  # 전체 = 표시 없는 글
assert [m["text"] for m in r9.chat_read(B9)] == ["점검 시작", "확인", "공지 채널 밖"], "기본 읽기는 일·채널 글을 섞지 않는다"
assert [m["text"] for m in r9.chat_read(B9, channel="디자인")] == ["시안 올림"]
assert [(m["text"], m["task"]) for m in r9.chat_read(B9, task=tid)] == [("이 일 질문", tid)]
assert [m["text"] for m in r9.chat_read(B9, seq=r9.chat_read(B9, channel="디자인")[0]["seq"] - 1, channel="디자인")] == ["시안 올림"]
assert any(e["kind"] == "chat" and e["data"]["text"] == "이 일 질문" for e in r9.task_thread(B9, tid)), "일 기록에 답글이 들어간다"
ch = {c["name"]: c["last_seq"] for c in r9.channel_list(B9)}
assert list(ch) == ["전체", "디자인"] and ch["디자인"] > 0 and ch["전체"] > 0, ch
fails(r9.channel_delete, B9, "디자인"); fails(r9.channel_delete, O9, "없음")
assert r9.channel_delete(O9, "디자인") == {"deleted": "디자인"} and [c["name"] for c in r9.channel_list(B9)] == ["전체"]
fails(r9.chat_post, B9, "지운 채널", channel="디자인")
act = r9.activity(B9)
assert act and all(e["kind"] in ("task_create", "task_submit", "review_decide", "review_first", "review_final", "agent_final_grant", "channel_create") for e in act) and act == sorted(act, key=lambda e: e["seq"])
assert len(r9.activity(B9, limit=1)) == 1
# 마감일
for bad in ("2026-13-01", "2026-02-30", "11/05", "2026-1-5", "abc"):
    fails(r9.task_create, O9, "나쁜 마감", due=bad)
FUT = "2099-12-01"  # 고정 날짜는 시간이 지나면 "지연"이 되어 시험이 깨진다(2026-12-03에 실제로 깨짐). 먼 미래 날짜를 쓴다
td = r9.task_create(O9, "마감 있는 일", due="2099-11-30")["id"]
assert next(t for t in r9.task_list(O9) if t["id"] == td)["due"] == "2099-11-30" and next(t for t in r9.task_list(O9) if t["id"] == tid)["due"] is None
fails(r9.task_due, B9, td, FUT)
assert r9.task_due(O9, td, FUT)["due"] == FUT and r9.task_due(O9, td, "")["due"] is None
fails(r9.task_due, O9, td, "내일"); fails(r9.task_due, O9, 9999, FUT)
r9.task_due(O9, td, "2099-12-02"); r9.task_assign(O9, td, B9["name"])
assert next(t for t in r9.my_tasks(B9) if t["id"] == td)["due"] == "2099-12-02", "내 일에도 마감일이 보인다"
# 첨부(링크만, 설계_F): https만, 리더·담당자만 쓰기, 모두 읽기, 일을 지우면 같이 지운다
U = "https://drive.google.com/file/d/abc/view"
tn = r9.task_create(O9, "첨부 시험: 담당자 없는 일")["id"]
fails(r9.task_attach, B9, tn, "남의 일", U)                      # 담당자가 아니다
a1 = r9.task_attach(B9, td, "스크린샷", U)
assert a1["added_by"] == B9["name"] and [a["url"] for a in r9.task_attachments(O9, td)] == [U]
assert r9.task_attach(O9, td, "리더가 붙임", U + "2")["id"] != a1["id"]
for bad in ("http://x.com/a", "ftp://x.com", "javascript:alert(1)", "https://u:p@x.com/a", "https://x.com/a b", "https:///a", "x.com", "https://x.com/" + "a" * 500, 7, None):
    fails(r9.task_attach, O9, td, "나쁜 주소", bad)
for bad in ("", "  ", "n" * 61, None):
    fails(r9.task_attach, O9, td, bad, U)
fails(r9.task_attach, O9, 9999, "없는 일", U)
r9.task_attach(O9, tn, "리더 것", U); fails(r9.task_detach, B9, tn, 1)  # 남의 일에서 떼기
fails(r9.task_detach, O9, td, 9999); fails(r9.task_detach, O9, tn, a1["id"])  # 없는 첨부, 다른 일의 첨부
assert r9.task_detach(B9, td, a1["id"]) == {"id": a1["id"], "detached": True} and len(r9.task_attachments(B9, td)) == 1
assert [e["kind"] for e in r9.task_thread(O9, td) if e["kind"] in ("task_attach", "task_detach")] == ["task_attach", "task_attach", "task_detach"]
for i in range(19): r9.task_attach(O9, td, f"n{i}", U + str(i))
fails(r9.task_attach, O9, td, "21번째", U)
r9.task_delete(O9, tn)
with r9._db() as db: assert not db.execute("SELECT 1 FROM attachments WHERE task_id=?", (tn,)).fetchall(), "일을 지우면 첨부도 지운다"
print("PASS: F 첨부 링크 — https만, 리더·담당자만 쓰기, 개수 제한, 일 삭제 시 정리")
# 프로젝트 끄기·닫기 요청: 리더만, 기록을 남긴다
fails(r9.server_stop, B9); fails(r9.server_stop, B9, close=True)
assert r9.server_stop(O9) == {"stopping": True, "close": False} and r9.server_stop(O9, close=True)["close"] is True
assert [e["kind"] for e in r9.events_since(O9, 0, 500) if e["kind"] in ("server_stop", "room_close")] == ["server_stop", "room_close"]
# 멘션: 프로젝트 멤버 이름만 인정한다
r9.chat_post(O9, f"@{B9['name']} 확인 부탁, @nobody 와 @{B9['name']} 그리고 메일 a@b.com")
m = r9.chat_read(O9)[-1]
assert m["mentions"] == [B9["name"]], m
assert "mentions" not in r9.chat_read(O9)[0] and r9.chat_post(O9, "멘션 없음") == {"posted": True}
assert r9.chat_post(O9, f"@{B9['name']}!")["mentions"] == [B9["name"]]
wk = r9.weekly_report(B9)
assert wk["days"] == 7 and any(t["id"] == td for t in wk["overdue"]) is False  # td의 마감은 미래 날짜라 지연이 아니다
assert wk["done"] and wk["done"][0]["id"] == a, wk["done"]  # 위에서 승인된 일이 끝낸 일에 들어 있다
assert wk["markdown"].startswith("# 주간 요약") and "## 끝낸 일" in wk["markdown"] and wk["chats"] >= 3 and wk["created"] >= 2
assert r9.weekly_report(B9, days=0)["days"] == 1 and r9.weekly_report(B9, days=999)["days"] == 90
assert any(m["approved"] for m in wk["members"])
print("PASS: 주간 요약")
# 타임라인용 시각(마일스톤은 A3에서 지웠다)
lst = {t["id"]: t for t in r9.task_list(B9)}
assert lst[a]["state"] == "approved" and lst[a]["done_at"] and lst[td]["done_at"] is None and lst[td]["created_at"], "타임라인용 시각"
assert not any(hasattr(r9, n) for n in ("milestone_list", "milestone_create", "milestone_delete", "task_milestone"))
print("PASS: 타임라인용 시각")
print("PASS: 멘션")

print("PASS: 마감일")
print("PASS: D3·D4 일 스레드 답글과 채널")


# 대화: 리더·멤버는 쓰고 viewer는 읽기만 한다. 빈 글·너무 긴 글은 거부, seq=0은 최근 글, seq>0은 그 이후
assert [(m["actor"], "재발급" in m["text"]) for m in room.chat_read(V)] == [("system", True)]  # 위에서 리더 토큰을 재발급했다
room.chat_post(A, "  안녕  ")
room.chat_post(O, "환영")
fails(room.chat_post, V, "읽기 전용")
fails(room.chat_post, A, "   ")
fails(room.chat_post, A, "x" * 2001)
msgs = room.chat_read(V)
assert [(m["actor"], m["text"]) for m in msgs][1:] == [("bob", "안녕"), ("alice", "환영")], msgs
msgs = msgs[1:]
assert room.chat_read(V, msgs[0]["seq"]) == msgs[1:]
assert len(room.chat_read(V, 0, 1)) == 1 and room.chat_read(V, 0, 1)[0]["text"] == "환영"

# 보호 대상 파일: 제출은 되지만 리더가 확인했다고 밝혀야 승인된다
from beot.room import protected_files
names = ["src/a.py", "CLAUDE.md", "docs/Agents.MD", ".claude/settings.json", "x/.vscode/tasks.json", ".github/workflows/ci.yml",
         "claudeX.md", "notes/claude.md.txt", "README.md", "a/.mcp.json", "old\\.codex\\cfg", ".claudex/y", "claude/notes.txt"]
assert protected_files(names) == sorted(["CLAUDE.md", "docs/Agents.MD", ".claude/settings.json", "x/.vscode/tasks.json",
                                         ".github/workflows/ci.yml", "a/.mcp.json", "old\\.codex\\cfg"])
assert protected_files(["madang.yaml", "sub/Madang.YAML", "orca.yml", "madang.yaml.bak", "docs/madang.yaml.md", "a/madang.txt"]) == sorted(
    ["madang.yaml", "sub/Madang.YAML", "orca.yml"]), "마당 설치 훅 파일을 보호한다"
assert protected_files(["벗/계획서.md", "벗/작업문서.md", "벗\지시서.md", "벗/기타.md", "x/벗/계획서.md"]) == sorted(
    ["벗/계획서.md", "벗/작업문서.md", "벗\지시서.md"]), "계획 파일 3개를 보호한다(M6 결정 2)"
import shutil, sqlite3  # noqa: E401
_old = os.path.join(tempfile.mkdtemp(), "old.db")
shutil.copy(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "room_pre_m1.db"), _old)
Room(_old)
_c = sqlite3.connect(_old)
assert {"kind", "plan_flag", "plan_summary", "plan_who"} <= {r[1] for r in _c.execute("PRAGMA table_info(tasks)")}, "옛 DB에 M6 열이 생긴다"
assert _c.execute("SELECT name FROM sqlite_master WHERE name='plan_state'").fetchone(), "옛 DB에 plan_state 표가 생긴다"
_c.close()
g10 = FakeGit()
r10 = Room(os.path.join(tempfile.mkdtemp(), "r10.db"), git=g10)
r10.init("alice")
o10 = human(r10, "alice")
b10 = r10.auth(r10.admin_add("bob", "member"))


def submit10(branch, files):
    t = r10.task_create(o10, "t")["id"]
    r10.task_assign(o10, t, "bob")
    r10.task_claim(b10, t)
    g10.branches[branch] = "sha-" + branch
    g10.files[len(g10.prs) + 1] = files  # 이 제출이 여는 PR의 번호
    r10.task_submit(b10, t, branch, "요약")
    return t


t_ok = submit10("member/bob/ok", ["src/a.py"])
t_bad = submit10("member/bob/bad", ["src/a.py", ".claude/settings.json", "docs/CLAUDE.md"])
rl = {x["id"]: x for x in r10.review_list(o10)}
assert rl[t_ok]["risky"] == [] and rl[t_bad]["risky"] == [".claude/settings.json", "docs/CLAUDE.md"], rl
assert "보호 대상" in fails(r10.review_decide, o10, t_bad, True)
assert "보호 대상" in fails(r10.review_decide, o10, t_bad, True, "", "yes"), "참인 불리언(True)만 확인으로 인정한다"
assert g10.merged == [], "거부된 승인이 병합했다"
assert r10.review_decide(o10, t_ok, True)["state"] == "approved"  # 보호 파일이 없으면 지금처럼 승인된다
r10.review_decide(o10, t_bad, False, "설정 파일은 바꾸지 않는다")  # 반려는 확인 없이 된다
g10.files[2] = ["src/a.py"]; g10.branches["member/bob/bad"] = "sha2"  # 재제출: 설정 파일을 뺀다
r10.task_claim(b10, t_bad); r10.task_submit(b10, t_bad, "member/bob/bad", "수정")
assert r10.review_list(o10)[0]["risky"] == [], "재제출 뒤에도 옛 경고가 남았다"
assert r10.review_decide(o10, t_bad, True)["state"] == "approved"
t_cfg = submit10("member/bob/cfg", ["AGENTS.md"])  # 리더가 의도한 설정 변경은 확인하면 승인된다
assert r10.review_decide(o10, t_cfg, True, "", True)["state"] == "approved"
ev = [e for e in r10.events_since(o10, 0) if e["kind"] == "review_decide" and "confirmed_protected" in e["data"]]
assert ev and "AGENTS.md" in ev[-1]["data"], "확인 승인이 기록에 남아야 한다"
# GitHub 쪽 읽기: 쪽 크기를 줄여도, 보호 파일이 뒤쪽에 있어도, 이름이 바뀐 파일의 옛 이름도 잡는다
from beot.github_client import GitHub


class PagedGitHub(GitHub):
    def __init__(self, pages):
        super().__init__("a/b", "t", "http://x")
        self.pages = pages

    def _req(self, method, path, body=None, **kw):
        if "page=" not in path:  # 이미 병합된 커밋: compare는 비어 있고 PR의 파일 목록 API(쪽 나눔)를 읽는다
            return 200, {"default_branch": "main", "merge_base_commit": {"sha": SHA}, "merged": True, "head": {"sha": SHA}}
        page = int(path.rsplit("page=", 1)[1])
        return 200, (self.pages[page - 1] if page <= len(self.pages) else [])


SHA = "a" * 40
pg = PagedGitHub([[{"filename": f"f{i}"} for i in range(50)], [{"filename": "ok.txt"}], [{"filename": "new.md", "previous_filename": ".claude/x"}]])
assert protected_files(pg.pr_files(1, SHA)) == [".claude/x"]


class Endless(PagedGitHub):
    def _req(self, method, path, body=None, **kw):
        return super()._req(method, path) if "page=" not in path else (200, [{"filename": "x"}])


try:
    Endless([]).pr_files(1, SHA)
    raise SystemExit("끝없는 목록이 통과했다")
except GitError:
    pass

# 보안 점검에서 넣은 규칙: 이름 형식, 글 길이 제한, 초대 기록은 리더만 본다
for bad_name in ('x"; touch /tmp/p; "', "a b", "$(id)", "../x", "", "-lead", "a" * 33, "한글"):
    fails(room.admin_add, bad_name, "member")
fails(room.task_submit, A, 1, "member/bob/z", "x" * 2001)
fails(room.task_note, O, 1, "x" * 2001)
fails(room.task_note, O, 1, 123)
fails(room.review_decide, O, 1, False, "x" * 2001)
def redeem(room, code, source=None, pw="first-pass-1"):
    """M0a-16: 초대 코드는 첫 비밀번호와 함께 낸다. 연결 정보만 비교하려고 session · note 를 뺀다."""
    return {k: v for k, v in room.invite_redeem(code, source, password=pw).items() if k not in ("session", "note")}


inv_room = Room(os.path.join(tempfile.mkdtemp(), "inv.db"))
inv_owner = inv_room.auth(inv_room.init("alice"))
inv_member = inv_room.auth(inv_room.admin_add("bob", "member"))
inv_room.invite_create("bob", {"a": "b"})
fails(redeem, inv_room, "no-such-code", "6.6.6.6")
assert {"invite_create", "invite_fail"} <= {e["kind"] for e in inv_room.events_since(inv_owner, 0)}
assert not [e for e in inv_room.events_since(inv_member, 0) if e["kind"].startswith("invite_")], "팀원에게 초대 기록이 보인다"

# 초대 단어 코드: 한 번만, 만료, 시도 제한, 대소문자·구분 기호 무시
from beot import words
assert len(words.WORDS) >= 1024
clock = [datetime(2026, 11, 1, 9, 0)]
r5 = Room(os.path.join(tempfile.mkdtemp(), "r5.db"), now=lambda: clock[0])
info = {"room_url": "http://x:1", "git_url": "http://x:2", "repo": "a/b", "name": "bob", "room_token": "R", "git_token": "G"}
code = r5.invite_create("bob", info, hours=24)
parts = code.split("-")
assert len(parts) == 6 and all(p in words.WORDS for p in parts), "단어 6개"
fails(redeem, r5, "wrong-words", "1.1.1.1")
assert redeem(r5, " " + code.upper().replace("-", " ") + " ", "1.1.1.1") == info, "대소문자·공백 무시"
fails(redeem, r5, code, "1.1.1.1")  # 한 번만 쓴다
# 만료: 24시간 뒤에는 쓸 수 없다
code2 = r5.invite_create("bob", info, hours=24)
clock[0] += timedelta(hours=24, seconds=1)
assert "만료" in fails(redeem, r5, code2, "2.2.2.2")
clock[0] = datetime(2026, 11, 1, 9, 0)
# 같은 사람에게 새 코드를 만들면 이전 코드는 폐기된다
c_old = r5.invite_create("bob", info); c_new = r5.invite_create("bob", info)
fails(redeem, r5, c_old, "3.3.3.3")
assert redeem(r5, c_new, "3.3.3.3") == info
# 시도 제한: 같은 주소에서 5번 틀리면 맞는 코드도 막는다. 다른 주소는 영향이 없다. 10분 뒤 풀린다
c = r5.invite_create("bob", info)
for _ in range(5):
    fails(redeem, r5, "no-such-code", "9.9.9.9")
assert "너무 많다" in fails(redeem, r5, c, "9.9.9.9")
assert redeem(r5, c, "8.8.8.8") == info, "다른 주소는 막지 않는다"
c = r5.invite_create("bob", info)
clock[0] += timedelta(minutes=11)
assert redeem(r5, c, "9.9.9.9") == info, "10분이 지나면 풀린다"
# 프로젝트 단위 잠금: 주소가 달라도 프로젝트 전체의 틀린 시도가 20번이면 맞는 코드도 막는다(여러 주소의 대입 공격). 10분 뒤 풀린다
clock[0] = datetime(2026, 12, 1, 9, 0)  # 앞선 시험의 시계 점프가 섞이지 않게 새 프로젝트와 새 시각으로 한다
r5 = Room(os.path.join(tempfile.mkdtemp(), "r5b.db"), now=lambda: clock[0])
r5.init("alice")
r5.admin_add("bob", "member")
c = r5.invite_create("bob", info)
for i in range(20):
    fails(redeem, r5, "no-such-code", f"7.7.7.{i}")
assert "잠시 닫혔다" in fails(redeem, r5, c, "7.7.8.1"), "새 주소의 맞는 코드도 막힌다"
clock[0] += timedelta(minutes=11)
assert redeem(r5, c, "7.7.8.1") == info, "10분 뒤 프로젝트 잠금이 풀린다"
c = r5.invite_create("bob", info)
for i in range(19):
    fails(redeem, r5, "no-such-code", f"6.6.6.{i}")
assert redeem(r5, c, "6.6.7.1") == info, "19번까지는 막지 않는다"

# 입구의 리더 토큰(bh_): 서버장이 이 프로젝트의 리더라고 확인하면 리더로 들인다. 확인이 안 되면 실패로 센다
rh = Room(os.path.join(tempfile.mkdtemp(), "rh.db"))
rh.init("alice"); rh.admin_add("bob", "member")
asked = []
BH = "bh_" + "a" * 32
rh.host_check = lambda t: asked.append(t) or t == BH
assert rh.auth(BH, "1.2.3.4") == {"name": "alice", "role": "owner", "via": "host", "can_review": True, "can_review_protected": True}, "확인된 리더 토큰은 리더로 들어온다"
fails(rh.auth, "bh_" + "b" * 32, "1.2.3.4")
fails(rh.auth, "bh_not-hex", "1.2.3.4")
fails(rh.auth, "plain-words", "1.2.3.4")
assert asked == [BH, "bh_" + "b" * 32], "형식이 맞는 bh_ 토큰만 서버장에 묻는다"
WS = "ws_" + "c" * 32  # 입구 계정 세션(A4)도 같은 방식으로 서버장에 묻는다
rh.host_check = lambda t: asked.append(t) or t == WS
assert rh.auth(WS, "1.2.3.4")["role"] == "owner" and asked[-1] == WS, "입구 세션(ws_)도 리더로 들어온다"
fails(rh.auth, "ws_not-hex", "1.2.3.4")
rh.host_check = lambda t: asked.append(t) or t == BH
rh.host_check = None
fails(rh.auth, BH, "5.6.7.8")  # 입구가 없는 프로젝트(host_check 없음)는 bh_ 토큰을 모른다

# 리더의 일 삭제: 리더만, 다른 일의 선행 목록에서도 빠지고(목록이 깨지지 않는다), 기록이 남는다
rd = Room(os.path.join(tempfile.mkdtemp(), "rd.db"))
rd.init("alice"); rd.admin_add("bob", "member")
O_d, B_d = {"name": "alice", "role": "owner", "via": "session"}, {"name": "bob", "role": "member", "via": "session"}
a_id = rd.task_create(O_d, "A")["id"]; b_id = rd.task_create(O_d, "B", "", [a_id])["id"]; c_id = rd.task_create(O_d, "C", "", [a_id, b_id])["id"]
fails(rd.task_delete, B_d, a_id)
assert rd.task_delete(O_d, a_id)["deleted"]
rows = {t["id"]: t for t in rd.task_list(O_d)}
assert a_id not in rows and rows[b_id]["blocked_by"] == [] and rows[c_id]["blocked_by"] == [b_id], rows
assert any(e["kind"] == "task_delete" and json.loads(json.dumps(e)).get("task", e.get("data", {})) is not None for e in rd.events_since(O_d, 0))
fails(rd.task_delete, O_d, a_id)  # 이미 지운 일
rd.task_claim(B_d, b_id); assert rd.task_delete(O_d, b_id)["deleted"], "진행 중인 일도 지운다"
assert [t["id"] for t in rd.my_tasks(B_d)] == [] and rd.task_list(O_d)[0]["blocked_by"] == []

# 제출한 일은 내 일에 남고, 일 목록·검토 목록에 제출 시각이 있다. 진행 중인 일은 리더가 담당을 바꾼다
r11 = Room(os.path.join(tempfile.mkdtemp(), "room.db"))
r11.init("alice"); r11.admin_add("bob", "member"); r11.admin_add("carol", "member"); r11.admin_add("dave", "viewer")
o11, b11, c11, v11 = (human(r11, n) for n in ("alice", "bob", "carol", "dave"))
t = r11.task_create(o11, "x")["id"]; r11.task_assign(o11, t, "bob"); r11.task_claim(b11, t)
assert r11.my_tasks(b11)[0]["submitted_at"] is None
fails(r11.task_assign, b11, t, "carol")  # 팀원은 담당을 바꿀 수 없다
fails(r11.task_assign, v11, t, "carol")
fails(r11.task_assign, o11, t, "dave")  # viewer에게는 배정할 수 없다
assert r11.task_assign(o11, t, "carol")["state"] == "assigned"  # 진행 중 -> 배정됨, 새 담당이 다시 맡는다
assert r11.my_tasks(b11) == [] and [x["id"] for x in r11.my_tasks(c11)] == [t]
fails(r11.task_submit, b11, t, "member/bob/x", "s")  # 이전 담당은 제출할 수 없다
r11.task_claim(c11, t); r11.task_submit(c11, t, "member/carol/x", "끝")
assert r11.review_list(o11)[0]["submitted_at"] and r11.task_list(v11)[0]["submitted_at"]
assert r11.task_list(v11)[0]["branch"] == "member/carol/x"
fails(r11.task_assign, o11, t, "bob")  # 제출 후에는 바꿀 수 없다
# 리더도 일을 맡고 제출한다
t2 = r11.task_create(o11, "y")["id"]; r11.task_assign(o11, t2, "alice"); r11.task_claim(o11, t2)
r11.task_submit(o11, t2, "member/alice/y", "리더 작업")
assert r11.my_tasks(o11)[0]["state"] == "submitted"

# 권한 표(리더/팀원/보기 전용)를 한 줄씩 확인한다
r12 = Room(os.path.join(tempfile.mkdtemp(), "room.db"))
r12.init("alice"); r12.admin_add("bob", "member"); r12.admin_add("dave", "viewer")
O12, M12, V12 = (human(r12, n) for n in ("alice", "bob", "dave"))
for who in (O12, M12, V12):  # 보기: 모두 가능
    r12.task_list(who); r12.members_list(who); r12.chat_read(who)
r12.chat_post(O12, "o"); r12.chat_post(M12, "m"); fails(r12.chat_post, V12, "v")  # 메시지 보내기
r12.chat_post(O12, "공지", urgent=True); fails(r12.chat_post, M12, "공지", urgent=True); fails(r12.chat_post, V12, "공지", urgent=True)
fails(r12.task_create, M12, "x"); fails(r12.task_create, V12, "x"); k = r12.task_create(O12, "k")["id"]  # 새 일
fails(r12.task_assign, M12, k, "bob"); fails(r12.task_assign, V12, k, "bob"); r12.task_assign(O12, k, "bob")  # 배정
fails(r12.task_claim, V12, k); r12.task_claim(M12, k)  # 맡기: 보기 전용 불가
fails(r12.task_submit, V12, k, "member/dave/k", "s"); fails(r12.task_submit, O12, k, "member/alice/k", "s")  # 담당자만 제출
r12.task_submit(M12, k, "member/bob/k", "s")
fails(r12.review_decide, M12, k, True); fails(r12.review_decide, V12, k, True)  # 승인·반려는 리더만
fails(r12.review_list, M12); fails(r12.review_list, V12)
fails(r12.auth_fails, M12); fails(r12.auth_fails, V12); r12.auth_fails(O12)  # 접속 실패 기록은 리더만
assert r12.review_decide(O12, k, True)["state"] == "approved"

# S단계: 틀린 토큰 횟수 제한(접속 주소별), 새 IP 기록, 리더 토큰 재발급 알림
from datetime import datetime, timedelta
clk = [datetime(2026, 11, 1, 12, 0, 0)]
r13 = Room(os.path.join(tempfile.mkdtemp(), "room.db"), now=lambda: clk[0])
t13o = r13.init("alice"); t13b = r13.admin_add("bob", "member")
for _ in range(5):
    fails(r13.auth, "wrong", "9.9.9.9")
assert "너무 많다" in fails(r13.auth, "wrong", "9.9.9.9"), "5번 틀리면 그 주소의 틀린 토큰은 잠긴다"
assert r13.auth(t13b, "8.8.8.8")["name"] == "bob", "다른 주소는 막히지 않는다"
assert r13.auth(t13b, "9.9.9.9")["name"] == "bob", "맞는 토큰은 잠금에 막히지 않는다(M3 묶음 2)"
assert r13.auth(t13b)["name"] == "bob", "주소를 모르는 경우(MCP 시험 등)는 잠그지 않는다"
clk[0] += timedelta(minutes=11)
assert "올바르지 않다" in fails(r13.auth, "wrong", "9.9.9.9"), "10분 뒤에는 풀린다"
o13, b13 = r13.auth(t13o, "1.1.1.1"), r13.auth(t13b, "9.9.9.9")
fl = r13.auth_fails(o13)
assert len(fl) == 6 and all(f["source"] == "9.9.9.9" for f in fl), "실패 기록은 잠금 전까지 5건 + 풀린 뒤 1건"
assert any(e["kind"] == "auth_lock" for e in r13.events_since(o13, 0)) and not any(e["kind"] in ("auth_lock", "ip_seen") for e in r13.events_since(b13, 0))
# 새 IP 기록: 멤버의 첫 IP(first=True) 다음부터 낯선 IP는 first=False. 같은 IP는 한 번만. 리더만 본다
r13.auth(t13b, "7.7.7.7"); r13.auth(t13b, "7.7.7.7")
ips = [(x["member"], x["ip"], x["first"]) for x in r13.member_ips(o13)]
assert ("bob", "8.8.8.8", True) in ips and ("bob", "9.9.9.9", False) in ips and ("bob", "7.7.7.7", False) in ips and ips.count(("bob", "7.7.7.7", False)) == 1, ips
fails(r13.member_ips, b13)
# 리더 토큰 재발급은 대화에 남고, 팀원 토큰 재발급은 남지 않는다
n0 = len(r13.chat_read(o13)); r13.rotate("bob"); assert len(r13.chat_read(o13)) == n0
r13.rotate("alice"); assert "alice" in r13.chat_read(o13)[-1]["text"] and r13.chat_read(o13)[-1]["actor"] == "system"

# 초대 정보 암호화: DB에는 암호문만 있다. 코드 없이는 토큰을 읽을 수 없고, 손상된 행은 거부한다
import sqlite3
r14 = Room(os.path.join(tempfile.mkdtemp(), "room.db"))
secret = {"room_token": "SECRET-ROOM-TOKEN-0123456789", "git_token": "SECRET-GIT-TOKEN-0123456789", "name": "zed"}
code14 = r14.invite_create("zed", secret)
raw_db = open(r14.path, "rb").read()
assert b"SECRET-ROOM-TOKEN" not in raw_db and b"SECRET-GIT-TOKEN" not in raw_db, "DB에 토큰이 평문으로 있다"
assert redeem(r14, code14.upper().replace("-", " ")) == secret, "코드는 대소문자·구분 기호와 무관하게 풀린다"
code14b = r14.invite_create("zed", secret)
with sqlite3.connect(r14.path) as cx:
    cx.execute("UPDATE invites SET payload='enc1:AAAA'")
fails(redeem, r14, code14b)  # 손상된 행
fails(redeem, r14, code14b)  # 한 번 시도하면 소모된다
code14c = r14.invite_create("zed", secret)
with sqlite3.connect(r14.path) as cx:
    cx.execute("UPDATE invites SET name='eve'")  # 이름을 바꿔치기하면(인증 데이터 불일치) 풀리지 않는다
fails(redeem, r14, code14c)
assert [m["revoked"] for m in r14.members_list(r14.auth(r14.init("alice")))] == [False]

# G2: git 사용자 이름(GitHub), PR 상태 확인, 기존 DB 보강
g15 = FakeGit(); r15 = Room(os.path.join(tempfile.mkdtemp(), "room.db"), git=g15)
r15.init("alice")
o15 = human(r15, "alice")
t15b = r15.admin_add("bob", "member", git_user="BobHub")
assert g15.git_users["bob"] == "BobHub", "git 사용자 이름이 git 쪽에 전달된다"
r15.admin_add("carol", "member"); assert g15.git_users["carol"] is None, "없으면 None(GitHub 이름이 없으면 None)"
for bad in ("-x", "a b", "a/b", "x" * 40, ""):
    try:
        r15.admin_add("zed", "member", git_user=bad) if bad else r15.check_git_user(bad)
    except RoomError:
        continue
    raise SystemExit(f"잘못된 git 사용자 이름이 통과했다: {bad!r}")
assert [m["git_user"] for m in r15.members_list(o15)] == [None, "BobHub", None], "members_list에 git_user"
r15.revoke("bob"); assert g15.removed == ["bob"] and g15.removed_users == ["BobHub"], "내보낼 때 git 사용자 이름도 넘긴다"
n_ens = len(g15.members); r15.rotate("bob"); assert g15.members[n_ens:] == ["bob"] and g15.git_users["bob"] == "BobHub", "다시 초대하면 같은 git 이름으로 되살린다"
n_ens = len(g15.members); r15.git_ensure("bob"); assert g15.members[n_ens:] == ["bob"], "git_ensure는 초대를 다시 보낸다"
r15.revoke("bob"); n_ens = len(g15.members); r15.git_ensure("bob"); assert len(g15.members) == n_ens, "내보낸 멤버에게는 다시 보내지 않는다"
fails(r15.git_ensure, "nobody")
r15.admin_add("vera", "viewer"); n_ens = len(g15.members); r15.git_ensure("vera"); assert len(g15.members) == n_ens, "보기 전용은 git 권한이 없다"
# PR 상태: 프로젝트 밖에서 병합 없이 닫힌 PR
b15 = r15.auth(r15.rotate("bob"))
k = r15.task_create(o15, "x")["id"]; r15.task_assign(o15, k, "bob"); r15.task_claim(b15, k)
g15.branches["member/bob/a"] = "sha1"; r15.task_submit(b15, k, "member/bob/a", "1차")
first_pr = len(g15.prs)
g15.states = {1: "closed"}
assert "닫혀" in fails(r15.review_decide, o15, k, True) and 1 not in g15.merged, "닫힌 PR은 승인할 수 없다"
r15.review_decide(o15, k, False, "고쳐 주세요"); r15.task_claim(b15, k)
g15.branches["member/bob/a"] = "sha2"; r15.task_submit(b15, k, "member/bob/a", "2차")
assert len(g15.prs) == first_pr + 1, "닫힌 PR 대신 새 PR을 연다"
g15.states = {1: "closed", 2: "merged"}
r15.review_decide(o15, k, True)
assert [x["state"] for x in r15.task_list(o15)] == ["approved"], "이미 병합된 PR도 승인된다(병합 요청은 멱등)"
# 기존 DB(git_user 열이 없음)는 열만 보강하고 데이터를 그대로 둔다
import sqlite3
old_path = os.path.join(tempfile.mkdtemp(), "old.db")
with sqlite3.connect(old_path) as cx:
    cx.execute("CREATE TABLE members(name TEXT PRIMARY KEY, role TEXT NOT NULL, token_hash TEXT UNIQUE NOT NULL, last_seen TEXT, expires TEXT, revoked INTEGER DEFAULT 0, ts_login TEXT, ip_bind TEXT)")
    cx.execute("INSERT INTO members(name, role, token_hash) VALUES('old', 'member', 'h')")
r_old = Room(old_path)
with sqlite3.connect(old_path) as cx:
    assert "git_user" in {r[1] for r in cx.execute("PRAGMA table_info(members)")} and cx.execute("SELECT name, git_user FROM members").fetchall() == [("old", None)]
    cols_old = {r[1] for r in cx.execute("PRAGMA table_info(members)")}
    assert {"pw_hash", "reset_hash", "reset_expires"} <= cols_old, "옛 DB에 계정 열이 더해진다"
    assert cx.execute("SELECT name FROM sqlite_master WHERE name='sessions'").fetchone(), "세션 표가 생긴다"
assert r_old.members_list({"name": "x", "role": "owner"}) == [{"name": "old", "role": "member", "last_seen": None, "revoked": False, "git_user": None, "has_password": False, "can_review": False, "can_review_protected": False, "agent_paused": False}]

# A1: 닉네임·비밀번호 로그인(세션 rs_…), 재설정 코드, 잠금
import sqlite3
from datetime import datetime, timedelta
clock = [datetime(2026, 11, 4, 12, 0, 0)]
rp = Room(os.path.join(tempfile.mkdtemp(), "room.db"), now=lambda: clock[0])
tp_o, tp_b = rp.init("alice"), rp.admin_add("bob", "member")
Op, Bp = ({**rp.auth(t), "via": "session"} for t in (tp_o, tp_b))  # 손으로 만든 사람 세션 행위자(비밀번호가 없는 채로 둔다)
fails(rp.password_set, Bp, "short")  # 8자 미만
fails(rp.password_set, Bp, "bob")  # 짧다
rn = Room(os.path.join(tempfile.mkdtemp(), "room.db")); rn.admin_add("longname1", "member")
fails(rn.password_set, {"name": "longname1", "role": "member", "via": "session"}, "LongName1")  # 닉네임과 같다(대소문자 무시)
s1 = rp.password_set(Bp, "pass-word-1")
assert s1["token"].startswith("rs_") and s1["name"] == "bob" and s1["role"] == "member"
with sqlite3.connect(rp.path) as cx:
    stored = cx.execute("SELECT pw_hash FROM members WHERE name='bob'").fetchone()[0]
    assert stored.startswith("scrypt$") and "pass-word-1" not in stored, "평문이 저장되면 안 된다"
    assert "pass-word-1" not in json.dumps(cx.execute("SELECT data FROM events").fetchall()), "비밀번호가 기록에 남으면 안 된다"
    assert cx.execute("SELECT token_hash FROM sessions").fetchone()[0] != s1["token"], "세션은 해시로만 저장한다"
assert rp.auth(s1["token"]) == {"name": "bob", "role": "member", "via": "session", "can_review": False, "can_review_protected": False}, "세션이 토큰처럼 인증된다"
assert rp.auth(tp_b) == {"name": "bob", "role": "member", "via": "room", "can_review": False, "can_review_protected": False, "device": "기본"},"토큰 로그인은 그대로 된다(에이전트·비상용)"
assert [m["has_password"] for m in rp.members_list(Op) if m["name"] in ("alice", "bob")] == [False, True]
# 로그인: 맞으면 세션, 틀리면 같은 문장(이름이 있는지 알려 주지 않는다)
s2 = rp.login("bob", "pass-word-1", "1.1.1.1")
assert s2["token"] != s1["token"] and rp.auth(s2["token"])["name"] == "bob"
m1, m2, m3 = (fails(rp.login, n, p, "9.9.9.9") for n, p in (("bob", "wrong-pass"), ("nobody", "pass-word-1"), ("alice", "pass-word-1")))  # 틀림 / 없는 이름 / 비밀번호 없는 리더
assert m1 == m2 == m3 == "닉네임 또는 비밀번호가 올바르지 않다", (m1, m2, m3)
with sqlite3.connect(rp.path) as cx:
    why = {json.loads(r[0]).get("why") for r in cx.execute("SELECT data FROM events WHERE kind='auth_fail'")}
assert {"pw_wrong", "unknown", "pw_unset"} <= why, why
# 잠금: 같은 주소 5번(맞는 비밀번호도 막힌다), 같은 이름 10번(주소가 달라도)
for _ in range(2):
    fails(rp.login, "bob", "wrong-pass", "9.9.9.9")
assert "너무 많다" in fails(rp.login, "bob", "pass-word-1", "9.9.9.9"), "주소 잠금"
assert rp.login("bob", "pass-word-1", "2.2.2.2")["name"] == "bob", "다른 주소는 아직 된다"
for i in range(10):
    try:
        rp.login("bob", "wrong-pass", f"8.8.8.{i}")
    except RoomError:
        pass
assert "너무 많다" in fails(rp.login, "bob", "pass-word-1", "7.7.7.7"), "이름 잠금(주소가 달라도)"
assert rp.auth(tp_b)["name"] == "bob", "이름 잠금은 토큰 로그인을 막지 않는다"
clock[0] += timedelta(minutes=11)
assert rp.login("bob", "pass-word-1", "7.7.7.7")["name"] == "bob", "10분 뒤 풀린다"
# 세션 만료·로그아웃·폐기
st = rp.login("bob", "pass-word-1", "3.3.3.3")["token"]
rp.logout(st); fails(rp.auth, st)
st = rp.login("bob", "pass-word-1", "3.3.3.3")["token"]
clock[0] += timedelta(days=31); fails(rp.auth, st)  # 30일
assert rp.auth(tp_b)["name"] == "bob"
# 비밀번호 변경: 현재 비밀번호 필요, 바꾸면 다른 세션이 끝난다
st = rp.login("bob", "pass-word-1", "3.3.3.3")["token"]; Bp2 = rp.auth(st)
fails(rp.password_set, Bp2, "new-pass-22", "wrong-current")
fails(rp.password_set, Bp2, "new-pass-22")  # 현재 비밀번호 없음
s3 = rp.password_set(Bp2, "new-pass-22", "pass-word-1")
fails(rp.auth, st); assert rp.auth(s3["token"])["name"] == "bob"
fails(rp.login, "bob", "pass-word-1", "4.4.4.4"); assert rp.login("bob", "new-pass-22", "4.4.4.4")["name"] == "bob"
# 재설정 코드: 리더만, 리더 본인 대상 불가, 한 번만, 24시간, 틀리면 센다
fails(rp.reset_code_create, Bp, "bob"); fails(rp.reset_code_create, Op, "alice"); fails(rp.reset_code_create, Op, "nobody")
rp.admin_add("vera", "viewer"); fails(rp.reset_code_create, Op, "vera")  # 보기 전용은 비밀번호가 없다
rp.admin_add("wes", "member"); rcw = rp.reset_code_create(Op, "wes")
with rp._db() as db: db.execute("UPDATE members SET role='viewer' WHERE name='wes'")  # 이전 판이 남긴 재설정 코드를 가진 보기 전용
fails(rp.password_reset, "wes", rcw["code"], "wes-pass-123")
rc = rp.reset_code_create(Op, "bob")
assert rc["hours"] == 24 and len(rc["code"].split("-")) == 6
with sqlite3.connect(rp.path) as cx:
    assert rc["code"] not in str(cx.execute("SELECT reset_hash FROM members WHERE name='bob'").fetchone()), "코드는 해시로만 저장한다"
fails(rp.password_reset, "bob", "no-such-code", "reset-pass-3", "5.5.5.5")
fails(rp.password_reset, "bob", rc["code"], "short", "5.5.5.5")  # 새 비밀번호 정책
sr = rp.password_reset("bob", rc["code"].upper().replace("-", " "), "reset-pass-3", "5.5.5.5")  # 대소문자·구분 기호 무시
assert sr["token"].startswith("rs_") and rp.login("bob", "reset-pass-3", "5.5.5.5")["name"] == "bob"
fails(rp.password_reset, "bob", rc["code"], "reset-pass-4", "5.5.5.5")  # 한 번만
rc = rp.reset_code_create(Op, "bob"); clock[0] += timedelta(hours=25)
fails(rp.password_reset, "bob", rc["code"], "reset-pass-4", "6.6.6.6")  # 만료
# 폐기하면 세션도 끝난다. 리더 비밀번호는 프로젝트 서버 PC에서
sv = rp.login("bob", "reset-pass-3", "5.5.5.5")["token"]
rp.revoke("bob"); fails(rp.auth, sv); fails(rp.login, "bob", "reset-pass-3", "5.5.5.5")
rp.admin_set_password("alice", "owner-pass-1")
assert rp.login("alice", "owner-pass-1", "5.5.5.5")["role"] == "owner"
fails(rp.admin_set_password, "ghost", "owner-pass-1")
# M0a-10 · 11: if_unset 은 비밀번호가 없는 멤버에게만 정한다(앱이 리더의 프로젝트 비밀번호를 처음 정할 때)
rp.admin_add("gina", "member")
assert rp.admin_set_password("gina", "first-pass-1", if_unset=True) is True and rp.login("gina", "first-pass-1", "5.5.5.5")
assert rp.admin_set_password("gina", "other-pass-1", if_unset=True) is False and rp.login("gina", "first-pass-1", "5.5.5.5")
fails(rp.login, "gina", "other-pass-1", "5.5.5.6")
fails(rp.admin_set_password, "ghost", "owner-pass-1", if_unset=True)
sa = rp.login("alice", "owner-pass-1", "5.5.5.5")["token"]; rp.admin_set_password("alice", "owner-pass-2"); fails(rp.auth, sa)
# 세션 수 상한
sess = [rp.login("alice", "owner-pass-2", "5.5.5.5")["token"] for _ in range(12)]
def alive(t):
    try:
        return bool(rp.auth(t))
    except RoomError:
        return False
assert [alive(t) for t in sess] == [False, False] + [True] * 10, "세션은 10개까지, 오래된 것부터 끝난다"
print("PASS: A1 비밀번호 로그인·세션·잠금·재설정")

# A3: 처음 입장 때 닉네임 한 번 바꾸기(git 없음/GitHub 방식만, 일 시작 전, 중복 없음)
rn = Room(os.path.join(tempfile.mkdtemp(), "room.db"))
tn_o, tn_a = rn.init("alice"), rn.admin_add("bob", "member")
On, An = rn.auth(tn_o), rn.auth(tn_a)
On_h = {**On, "via": "session"}  # 사람 전용 동작용(비밀번호·이름 변경 없이)
t1 = rn.task_create(On_h, "일")["id"]; rn.task_assign(On_h, t1, "bob")
assert rn.member_rename(On, "boss") == {"name": "boss"}  # 리더도 한 번 바꾼다
assert rn.auth(tn_o)["name"] == "boss" and rn.auth(tn_o)["role"] == "owner", "리더 토큰은 그대로"
fails(rn.member_rename, rn.auth(tn_o), "boss2")  # 한 번만
Op2 = rn.auth(tn_o)
fails(rn.member_rename, An, "a b")  # 이름 규칙
fails(rn.member_rename, An, "BOSS")  # 중복(리더가 바꾼 이름, 대소문자 무시)
fails(rn.member_rename, An, "elevenchars")  # 닉네임 11자는 거부
assert rn.member_rename(An, "bob") == {"name": "bob"}  # 같은 이름은 그대로
assert rn.member_rename(An, "bobby") == {"name": "bobby"}
assert rn.auth(tn_a) == {"name": "bobby", "role": "member", "via": "room", "can_review": False, "can_review_protected": False, "device": "기본"}, "토큰은 그대로, 이름만 바뀐다"
assert [t["assignee"] for t in rn.task_list(On)] == ["bobby"], "배정된 일의 담당도 따라온다"
fails(rn.member_rename, rn.auth(tn_a), "bobby2")  # 한 번만
rn.task_claim(rn.auth(tn_a), t1)
rm = Room(os.path.join(tempfile.mkdtemp(), "room.db")); tm_o, tm_a = rm.init("alice"), rm.admin_add("carol", "member")
Om, Am = rm.auth(tm_o), rm.auth(tm_a); Omh = {**Om, "via": "session"}; t2 = rm.task_create(Omh, "x")["id"]; rm.task_assign(Omh, t2, "carol"); rm.task_claim(Am, t2)
fails(rm.member_rename, Am, "carolx")  # 일을 시작한 뒤에는 안 된다
class FakeGitPlain:  # free_names가 없는 git 대역: 계정 이름이 멤버 이름이다
    def ensure_member(self, *a): pass
class FakeGitGitHub(FakeGitPlain):
    free_names = True
rg = Room(os.path.join(tempfile.mkdtemp(), "room.db"), git=FakeGitPlain()); tg_o, tg_a = rg.init("alice"), rg.admin_add("dan", "member")
assert "git 계정 이름" in fails(rg.member_rename, rg.auth(tg_a), "danny")
rh = Room(os.path.join(tempfile.mkdtemp(), "room.db"), git=FakeGitGitHub()); th_o, th_a = rh.init("alice"), rh.admin_add("eve", "member")
rh.member_rename(rh.auth(th_a), "evelyn")
assert [m["git_user"] for m in rh.members_list(rh.auth(th_o)) if m["name"] == "evelyn"] == ["eve"], "GitHub 이름은 옛 이름으로 남는다"
print("PASS: A3 닉네임 처음 한 번 바꾸기")

# P: 계획서 가져오기(해석·미리보기·가져오기)
from beot import plan as planmod
PLAN = """# 계획서: 쇼핑몰
인원: 3
머리말 글은 무시한다

- [기획] 기획서 쓰기 | 담당: 팀원1
  - [시안] 화면 시안 | 담당: 팀원2
    시안 설명 줄
  - [api] 서버 API | 담당: 팀원3
- [시험] 통합 시험 | 선행: 시안, api | 담당: 팀원1
- 배포 문서 | 담당: carol
"""
pr = planmod.parse(PLAN)
assert pr["errors"] == [] and pr["title"] == "쇼핑몰" and pr["headcount"] == 3 and len(pr["items"]) == 5, pr["errors"]
bk = {i["key"]: i for i in pr["items"]}
assert bk["시안"]["parent"] == "기획" and bk["api"]["parent"] == "기획" and bk["시험"]["parent"] is None
assert bk["시험"]["deps"] == ["시안", "api"] and bk["시안"]["body"] == "시안 설명 줄" and bk["기획"]["slot"] == 1 and bk["배포-문서"]["who"] == "carol", bk.keys()
assert pr["order"].index("기획") < pr["order"].index("시안") < pr["order"].index("시험")
def perr(text, word):
    e = planmod.parse(text)["errors"]
    assert any(word in x["msg"] for x in e), (word, e)
perr("- a\n", "인원")
perr("인원: 0\n- a\n", "인원은")
perr("인원: 2\n", "일 목록")
perr("인원: 2\n- [a] x\n- [a] y\n", "겹친다")
perr("인원: 2\n- [a] x | 선행: nope\n", "문서에 없다")
perr("인원: 2\n- [a] x | 선행: a\n", "자기 자신")
perr("인원: 2\n- [a] x | 선행: b\n- [b] y | 선행: a\n", "순환")
perr("인원: 2\n- [a] x | 담당: 팀원3\n", "인원(2명) 밖")
perr("인원: 2\n- [a] x\n    - [b] y\n", "한 단계 넘게")
perr("인원: 2\n- [a] x\n - [b] y\n", "2칸 단위")
perr("인원: 2\n- [a] x | 이상한: 1\n", "알 수 없는 항목")
perr("인원: 2\n- [a!] x\n", "키 'a!'")
perr("인원: 2\n- [a]\n", "제목이 비어")
deep = "인원: 2\n" + "".join("  " * i + f"- [d{i}] t\n" for i in range(7))
perr(deep, "깊이는")

print("PASS: P 계획서 해석(가져오기는 M6-13에서 지웠다)")

# M0a-14: 로그인 링크(티켓)는 지웠다. M0a-15: 옛 DB(형식 0)를 열면 사람 세션을 모두 끊고 tickets 표를 지운다. 새 세션은 다시 열어도 남는다
import sqlite3
from datetime import datetime, timedelta
assert not [n for n in dir(Room) if n.startswith("ticket_")], "Room에 ticket_ 속성이 없다"
rt_path = os.path.join(tempfile.mkdtemp(), "room.db")
rt = Room(rt_path)
rt.init("alice"); rt.admin_set_password("alice", "owner-pass-1")
old_sess = rt.login("alice", "owner-pass-1")["token"]
with sqlite3.connect(rt_path) as cx:
    assert cx.execute("PRAGMA user_version").fetchone()[0] == 1, "새 DB도 형식 1이다"
    cx.execute("CREATE TABLE tickets(hash TEXT PRIMARY KEY, name TEXT NOT NULL, expires TEXT NOT NULL)")
    cx.execute("PRAGMA user_version=0")
rt = Room(rt_path)
with sqlite3.connect(rt_path) as cx:
    assert cx.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 0 and not cx.execute("SELECT 1 FROM sqlite_master WHERE name='tickets'").fetchone()
    assert cx.execute("PRAGMA user_version").fetchone()[0] == 1
fails(rt.auth, old_sess)
new_sess = rt.login("alice", "owner-pass-1")["token"]
assert Room(rt_path).auth(new_sess)["name"] == "alice", "이전은 1번만: 다시 열어도 새 세션은 남는다"
print("PASS: M0a-14 · 15 — 티켓 없음, 옛 DB의 사람 세션 끊기·tickets 지우기, 이전은 1번만")

# 인덱스: 옛 DB(인덱스 없음)도 그대로 열리고 열 때 인덱스가 생긴다. 일 목록 결과는 같다
import sqlite3
legacy = os.path.join(tempfile.mkdtemp(), "room.db")
rl = Room(legacy)
rl.init("alice")
with sqlite3.connect(legacy) as con:
    for ix in ("events_task", "events_kind_task"):
        con.execute(f"DROP INDEX {ix}")
w0 = rl.writes
tid = rl.task_create({"name": "alice", "role": "owner", "via": "session"}, "t", "b")["id"]
assert rl.writes > w0, "쓰기 뒤 writes가 늘지 않았다"
rl2 = Room(legacy)
with sqlite3.connect(legacy) as con:
    names = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='index'")}
assert {"events_task", "events_kind_task"} <= names, names
assert [t["id"] for t in rl2.task_list({"name": "alice", "role": "owner", "via": "room"})] == [tid]
print("PASS: 인덱스 — 옛 DB도 열리고 인덱스가 생기며, 쓰기 횟수가 오른다")

# M0a-16 · 21: 첫 비밀번호를 초대 코드에 묶는다
r16 = Room(os.path.join(tempfile.mkdtemp(), "room.db"))
r16.init("alice"); r16.admin_add("bob", "member")
c16 = r16.invite_create("bob", {"room_token": "t"})
assert "옛 버전" in fails(r16.invite_redeem, c16, "1.1.1.1"), "비밀번호가 없는 요청(1.0.x)은 옛 판 문장"
assert "8자" in fails(r16.invite_redeem, c16, "1.1.1.1", password="short"), "짧은 비밀번호는 거부"
with sqlite3.connect(r16.path) as cx:
    assert cx.execute("SELECT COUNT(*) FROM invites").fetchone()[0] == 1 and not cx.execute("SELECT 1 FROM events WHERE kind='invite_fail'").fetchone(), "코드가 남고 틀린 시도로 세지 않는다"
got16 = r16.invite_redeem(c16, "1.1.1.1", password="bob-first-1")
assert got16["room_token"] == "t" and got16["session"].startswith("rs_") and r16.auth(got16["session"])["via"] == "session"
assert r16.login("bob", "bob-first-1")["name"] == "bob", "정한 비밀번호로 로그인한다"
with sqlite3.connect(r16.path) as cx:
    assert json.loads(cx.execute("SELECT data FROM events WHERE kind='password_set'").fetchone()[0]).get("source") == "invite"
# 다시 초대 코드도 같은 경로: 새 비밀번호로 바뀌고 이전 세션은 끝난다(7절 결정 4)
c16b = r16.invite_create("bob", {"room_token": "t2"})
r16.invite_redeem(c16b, "1.1.1.1", password="bob-second-1")
fails(r16.auth, got16["session"]); fails(r16.login, "bob", "bob-first-1"); assert r16.login("bob", "bob-second-1")
# 사람 세션을 만들지 못하면(내보냄) 연결 정보만 주고 session 은 null, note 가 있다
c16c = r16.invite_create("bob", {"room_token": "t3"})
with sqlite3.connect(r16.path) as cx:
    cx.execute("UPDATE members SET revoked=1 WHERE name='bob'")  # revoke()는 초대를 지우므로 열만 바꾼다
got16c = r16.invite_redeem(c16c, "1.1.1.1", password="bob-third-1")
assert got16c["room_token"] == "t3" and got16c["session"] is None and "프로젝트 화면에서 로그인" in got16c["note"]
print("PASS: M0a-16 · 21 — 비밀번호 없는 요청은 옛 판 문장, 짧은 비밀번호는 코드를 남김, 맞으면 사람 세션, 불일치면 session null")

# 묶음 S · V4: GitHub 호출은 커밋 뒤 거래 밖. 실패해도 프로젝트의 변경(토큰 끊기 · 멤버 만들기)은 남고, 기록과 오류 글로 알린다
from beot.git_error import GitError  # noqa: E402


class _DownGit:
    def __init__(self, db):
        self.db, self.calls = db, []

    def _fail(self, step, name):
        import sqlite3
        with sqlite3.connect(self.db, timeout=0.1) as cx:  # 거래 밖이면 다른 연결이 바로 쓸 수 있다
            cx.execute("UPDATE room_settings SET value=value WHERE 0")
        self.calls.append((step, name))
        raise GitError("GitHub 503")

    def ensure_member(self, name, git_user=None):
        self._fail("ensure", name)

    def remove_member(self, name, git_user=None):
        self._fail("remove", name)


p4 = os.path.join(tempfile.mkdtemp(), "room.db")
r4v = Room(p4)
r4v.init("alice")
r4v.git = _DownGit(p4)
assert "만들었다" in fails(r4v.admin_add, "bob", "member") and r4v.members_list({"name": "alice", "role": "owner"})[1]["name"] == "bob"
tb = r4v.rotate("bob")
assert "토큰은 끊었다" in fails(r4v.revoke, "bob")
fails(r4v.auth, tb)
assert r4v.rotate("bob") and r4v.git.calls[-1] == ("ensure", "bob"), "내보낸 뒤 다시 발급하면 git 권한을 다시 시도한다(실패는 기록만)"
kinds = [e["kind"] for e in r4v.events_since({"name": "alice", "role": "owner"})]
assert kinds.count("git_member_failed") == 3, kinds
print("PASS: V4 — git 실패에도 멤버 추가 · 토큰 끊기는 남고, 거래 밖에서 부르며, 실패를 기록한다")
print("OK: 프로젝트 규칙 검사 통과")
