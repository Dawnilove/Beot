"""S17a 묶음 8: 계획서 초안(plan_draft) 서버(설계_S17 2.1). 실행: python test_plan_draft.py"""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)
import json
import os
import tempfile

from _human import human

from beot.local_client import Local
from beot.plan import PLAN_FILES, PLAN_SOURCE
from beot.room import HUMAN_ONLY_MSG, LIMITS, Room, RoomError, protected_files

LIMITS["first_gate"] = 0


class FakeGH:
    """GitHub 방식의 대역(test_plan_sync.FakeGH의 줄임): main과 가지의 파일을 메모리에 둔다."""
    def __init__(self):
        self.refs, self.trees, self.prs, self.n = {"main": "g0"}, {"g0": {}}, {}, 0

    def default_branch(self):
        return "main"

    def branch_sha(self, b):
        return self.refs.get(b)

    def read_file(self, path, ref=None):
        return self.trees.get(self.refs.get(ref or "main", ref), {}).get(path)

    def commit_files(self, branch, files, msg):
        self.n += 1
        self.trees[f"g{self.n}"] = {**self.trees[self.refs["main"]], **files}
        self.refs[branch] = f"g{self.n}"
        return self.refs[branch]

    def open_pr(self, branch, title, body):
        self.n += 1
        self.prs[self.n] = {"branch": branch}
        return self.n

    def merge_pr(self, n, sha):
        assert sha == self.refs[self.prs[n]["branch"]], "만든 커밋의 번호를 넘긴다"
        self.refs["main"] = sha

    def ensure_member(self, name, git_user=None):
        pass


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


def fails(fn, *a, **kw):
    try:
        fn(*a, **kw)
    except RoomError as e:
        return str(e)
    raise SystemExit(f"FAIL RoomError가 나야 한다: {fn.__name__}")


def new_room(git, migrate=True):
    rm = Room(os.path.join(tempfile.mkdtemp(), "d.db"), git=git)
    rm.init("alice")
    rm.admin_add("bob", "member")
    o = human(rm, "alice")
    if migrate:
        rm.plan_migrate(o, confirm_public=True)
    return rm, o


AG = {"name": "alice", "role": "owner", "via": "agent"}
BOB = {"name": "bob", "role": "member", "via": "room"}
GOOD = "# 계획서: p\n- [a] 첫 일 | 담당: bob\n- [b] 둘째\n"
GOOD2 = "# 계획서: p\n- [a] 첫 일 고침 | 담당: bob\n"


def drafts(rm):
    with rm._db() as db:
        return [dict(r) for r in db.execute(f"SELECT * FROM tasks WHERE {rm.PLAN_DRAFT}")]


def waits(rm):
    with rm._db() as db:
        return db.execute(f"SELECT COUNT(*) FROM tasks WHERE {rm.PLAN_WAIT}").fetchone()[0]


tmp = tempfile.mkdtemp()
L = Local(os.path.join(tmp, "git"), os.path.join(tmp, "prs.json"))
L.ensure_base()
rl, ol = new_room(L)

check("벗/PLAN.md는 보호 파일이다(대소문자 무시)", protected_files([PLAN_SOURCE]) == [PLAN_SOURCE] and protected_files(["벗/plan.md"]))
check("리더 에이전트만: 팀원 · 사람 세션 · 섹션 토큰 거부", all("리더의 에이전트" in fails(rl.plan_draft, a, GOOD) for a in
      (BOB, ol, {**AG, "section": "docs"}, {"name": "alice", "role": "owner", "via": "admin"})))
check("오류 계획서는 거부(줄 번호)", "오류가 있다" in fails(rl.plan_draft, AG, "# p\n- 키 없음\n"))
before = rl.task_list(ol)
r1 = rl.plan_draft(AG, GOOD, "첫 초안")
check("초안 행 1개: kind plan · submitted · sha draft: · 4수 · 담당은 리더", len(drafts(rl)) == 1 and r1["sha"].startswith("draft:")
      and r1["summary"]["new"] == 2 and not r1["replaced"] and drafts(rl)[0]["assignee"] == "alice")
check("승인 전 일 목록 불변(초안 행만 더해짐)", rl.task_list(ol) == before)
check("초안 행은 프로젝트 밖 병합 대기 행(PLAN_WAIT)에 잡히지 않는다", waits(rl) == 0)
r2 = rl.plan_draft(AG, GOOD2)
check("대기 중 새 초안은 같은 행을 바꾼다", r2["id"] == r1["id"] and r2["replaced"] and len(drafts(rl)) == 1 and drafts(rl)[0]["sha"] == r2["sha"])
check("에이전트 토큰의 초안 결정은 사람 전용으로 거부", fails(rl.review_decide, AG, r2["id"], True, draft_sha=r2["sha"]) == HUMAN_ONLY_MSG)
check("draft_sha가 다르면(본 초안이 아님) 승인 거부", "초안이 바뀌었다" in fails(rl.review_decide, ol, r2["id"], True, draft_sha=r1["sha"]))
check("팀원(검토 권한) 사람 세션은 초안을 결정하지 못한다", "리더만" in fails(rl._plan_draft_decide, {**BOB, "via": "session"}, r2["id"], True, "", r2["sha"]))
diff = rl.review_diff(ol, r2["id"])
check("review_diff: 초안은 main 계획서와의 바뀐 줄(파일 1개, PR 없음)", diff["draft"] and diff["pr"] is None and diff["files"][0]["name"] == PLAN_FILES["계획서"]
      and "+- [a] 첫 일 고침" in diff["files"][0]["patch"])
L.put_files({PLAN_FILES["계획서"]: GOOD.encode()}, "프로젝트 밖에서 고침")
check("초안 뒤 main의 계획서가 바뀌면 승인 거부", "초안 뒤에 계획서가 바뀌었다" in fails(rl.review_decide, ol, r2["id"], True, draft_sha=r2["sha"]))
rl.main_watch()  # 프로젝트 밖 병합 → 대기 행. 초안 행과 따로 센다
check("프로젝트 밖 대기 행과 초안 행이 따로 있다", waits(rl) == 1 and len(drafts(rl)) == 1)
check("프로젝트 밖 대기가 있으면 초안 승인 거부", "승인 대기" in fails(rl.review_decide, ol, r2["id"], True, draft_sha=r2["sha"]))
w = [t for t in rl.review_list(ol) if t["kind"] == "plan" and not t["sha"].startswith("draft:")][0]
rl.review_decide(ol, w["id"], False, "반려")
r3 = rl.plan_draft(AG, GOOD2)  # 새 기준으로 다시 낸다
res = rl.review_decide(ol, r3["id"], True, draft_sha=r3["sha"])
titles = {t["title"] for t in rl.task_list(ol)}
check("승인(로컬): main에 커밋 · 일 생성 · 초안 행 approved · draft 지움", res["state"] == "approved" and L.read_file(PLAN_FILES["계획서"]).decode() == GOOD2
      and "첫 일 고침" in titles and not drafts(rl))
with rl._db() as db:
    check("승인 뒤 plan_state.draft · draft_base가 비었다", rl._plan_get(db, "draft") is None and rl._plan_get(db, "draft_base") is None)
r4 = rl.plan_draft(AG, GOOD)
check("반려에는 사유가 필요하다", "사유" in fails(rl.review_decide, ol, r4["id"], False, draft_sha=r4["sha"]))
rl.review_decide(ol, r4["id"], False, "다시 써라", draft_sha=r4["sha"])
ev = [json.loads(e["data"]) for e in rl.events_since(ol, 0, 1000) if e["kind"] == "chat"]
with rl._db() as db:
    row = dict(db.execute("SELECT state FROM tasks WHERE id=?", (r4["id"],)).fetchone())
check("반려: 행은 rejected로 남고 사유 · 리더에게 [초안 반려] 알림, main 그대로", row["state"] == "rejected" and any("[초안 반려]" in d["text"] and d["mentions"] == ["alice"] for d in ev)
      and L.read_file(PLAN_FILES["계획서"]).decode() == GOOD2)
r5 = rl.plan_draft(AG, GOOD)
check("반려 뒤 새 초안은 새 행이다", r5["id"] != r4["id"] and not r5["replaced"])

ru, ou = new_room(Local(os.path.join(tmp, "g2"), os.path.join(tmp, "p2.json")), migrate=False)
ru.git.ensure_base()
check("옮기지 않은 프로젝트는 거부", "옮긴 프로젝트" in fails(ru.plan_draft, AG, GOOD))

g = FakeGH()
rg, og = new_room(g)
d = rg.plan_draft(AG, GOOD)
res = rg.review_decide(og, d["id"], True, draft_sha=d["sha"])
check("승인(가짜 GitHub): member/alice/beot-plan-draft-… 가지 → PR → 병합 → 일 생성", res["state"] == "approved"
      and g.read_file(PLAN_FILES["계획서"]) == GOOD.encode() and any(p["branch"].startswith("member/alice/beot-plan-draft-") for p in g.prs.values())
      and {"첫 일", "둘째"} <= {t["title"] for t in rg.task_list(og)})
pp = rl.plan_prompt(ol, "plan")["text"].splitlines()
check("묶음 9: plan_prompt(source=plan) 첫 줄은 PLAN.md를 바꾸라는 말, 저장 대신 plan_draft", PLAN_SOURCE in pp[0] and "plan_draft" in pp[2] and "목표" not in pp[0])
check("묶음 9: plan_prompt 기본(goal)은 그대로 목표를 묻는다 · 다른 source는 거부", "목표" in rl.plan_prompt(ol)["text"].splitlines()[0] and "source" in fails(rl.plan_prompt, ol, "x"))
print("OK: 계획서 초안 검사 통과")
