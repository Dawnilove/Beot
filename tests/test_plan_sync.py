"""M6 계획 왕복 검사(설계 M6 7절). 실행: python test_plan_sync.py
묶음 2: 순수 함수(엄격 해석 · plan_diff · plan_export)."""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)

from beot.plan import parse, plan_diff, plan_export


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


def errs(text):
    return [e["msg"] for e in parse(text, strict=True)["errors"]]


# --- 엄격 해석 ---
check("엄격: 항목 0개(제목 줄만)의 계획서는 오류가 없다(U-E 5.4의 1)", errs("# 계획서\n") == [])
check("엄격: 인원 줄이 없어도 된다", errs("# p\n- [a] 일 | 담당: bob\n") == [])
check("엄격: 키 없는 항목은 오류", any("[키]" in m for m in errs("# p\n- 일\n")))
check("엄격: 팀원N 칸은 오류", any("팀원N" in m for m in errs("# p\n- [a] 일 | 담당: 팀원1\n")))
check("엄격: 순환은 오류(위반 1)", any("순환" in m for m in errs("# p\n- [a] 일 | 선행: b\n- [b] 일2 | 선행: a\n")))
check("보통 해석은 그대로: 인원 줄이 필요하다", any("인원" in e["msg"] for e in parse("- 일\n")["errors"]))

# --- plan_diff ---
M = {"alice", "bob", "carol"}


def T(id, key, state="open", who=None, deps=None, **kw):
    return {"id": id, "plan_key": key, "kind": None, "state": state, "title": kw.get("title", key), "body": kw.get("body", ""),
            "plan_who": who, "blocked_by": deps, "due": kw.get("due"), "check_cmd": kw.get("check"), "plan_flag": kw.get("flag")}


def diff(text, tasks):
    p = parse(text, strict=True)
    assert not p["errors"], p["errors"]
    return plan_diff(p["items"], tasks, M)


tasks = [T(1, "a", who="bob"), T(2, "b", "claimed", "carol", [1]), T(3, None, title="밖의 일"), T(4, "c", "approved", "bob")]
same = "# p\n- [a] a | 담당: bob\n- [b] b | 담당: carol | 선행: a\n- [c] c | 담당: bob\n"
d = diff(same, tasks)
check("같은 내용이면 4수가 0이다", (d["new"], d["changed"], d["gone"], d["reassigned"], d["violations"]) == ([], [], [], [], []))
d = diff("# p\n- [a] a | 담당: bob\n- [b] b2 | 담당: alice | 선행: a\n- [c] c | 담당: bob\n- [n] 새 일\n", tasks)
check("새 일 · 바뀐 일 · 재배정 · 담당 빈 새 일", d["new"] == ["n"] and d["changed"] == ["b"] and d["reassigned"] == ["b"] and d["unassigned"] == ["n"])
d = diff("# p\n- [a] a | 담당: bob\n- [c] c | 담당: bob\n", tasks)
check("없어진 키 · 계획서 밖의 일은 대상이 아니다", d["gone"] == ["b"])
check("이미 없어진 표지가 있는 일은 다시 세지 않는다", diff("# p\n- [a] a | 담당: bob\n", [T(1, "a", who="bob"), T(5, "z", flag="gone")])["gone"] == [])
d = diff("# p\n- [a] a | 담당: dave\n- [b] b | 담당: carol | 선행: a\n- [c] c | 담당: bob\n", tasks)
check("위반: 없는 멤버", len(d["violations"]) == 1 and "dave" in d["violations"][0]["msg"])
d = diff("# p\n- [a] a | 담당: bob\n- [b] b | 담당: alice | 선행: a\n- [c] c | 담당: bob\n", [T(1, "a", who="bob"), T(2, "b", "submitted", "carol", [1]), T(4, "c", "approved", "bob")])
check("위반: 제출된 일의 계획 담당 변경", any("제출된 일" in v["msg"] for v in d["violations"]))
d = diff("# p\n- [a] a | 담당: bob\n- [b] b | 담당: carol | 선행: a\n- [c] c2 | 담당: bob\n", tasks)
check("승인된 일의 변경은 frozen(반영 안 함)", d["frozen"] == ["c"] and d["changed"] == [])
check("선행 비교: 계획서 밖의 선행 일 번호는 집합에서 뺀다", diff(same, [T(1, "a", who="bob"), T(2, "b", "claimed", "carol", [1, 3]), T(3, None), T(4, "c", "approved", "bob")])["changed"] == [])

# --- plan_export 왕복 ---
rich = [T(1, "a", who="bob", body="첫 줄\n둘째 줄", due="2026-12-01", check="python t.py"), T(2, "b", "claimed", "carol", [1, 3]),
        T(3, None), T(4, "c", "approved", "gone-member"), T(6, "d", "open", None, [2])]
text, warns = plan_export(rich, M)
p = parse(text, strict=True)
check("export → 엄격 해석의 오류 0", p["errors"] == [])
view = [dict(t, plan_who=t["plan_who"] if t["plan_who"] in M else None) for t in rich]  # 탈퇴한 멤버는 없음으로 쓴다
d = plan_diff(p["items"], view, M)
check("export → parse → diff가 0이다(왕복)", not any(d[k] for k in ("new", "changed", "gone", "reassigned", "violations")))

# --- S17b 3.3 · 4.5: 완료 · 범위 · 미리보기 경고 ---
it = parse("# p\n- [a] 일 | 완료: tests/test_x.py 통과 | 범위: beot/x.py, docs/\n", strict=True)["items"][0]
check("완료 · 범위 해석", it["done"] == "tests/test_x.py 통과" and it["scope"] == "beot/x.py, docs/")
check("완료 200자 넘으면 오류", any("완료는 200자" in m for m in errs("# p\n- [a] 일 | 완료: " + "가" * 201 + "\n")))
check("범위 10개 넘으면 오류", any("범위는 10개" in m for m in errs("# p\n- [a] 일 | 범위: " + ", ".join(f"f{i}" for i in range(11)) + "\n")))
check("두 번 쓰면 오류", any("완료가 두 번" in m for m in errs("# p\n- [a] 일 | 완료: x | 완료: y\n"))
      and any("범위가 두 번" in m for m in errs("# p\n- [a] 일 | 범위: x | 범위: y\n")))
check("알 수 없는 항목 문장", any("검사·완료·범위만" in m for m in errs("# p\n- [a] 일 | 무엇: x\n")))
T2 = lambda *a, done=None, scope=None, **k: {**T(*a, **k), "done_how": done, "scope": scope}  # noqa: E731
d = diff("# p\n- [a] a | 담당: bob | 완료: 새 기준\n", [T2(1, "a", who="bob")])
check("완료만 바뀐 계획서 → 바뀐 일", d["changed"] == ["a"])
rich2 = [T2(1, "a", who="bob", done="README 1줄", scope="docs/, a.py")]
p2 = parse(plan_export(rich2, M)[0], strict=True)
check("내보내기에 완료 · 범위 유지(왕복 0)", p2["errors"] == [] and not plan_diff(p2["items"], rich2, M)["changed"])
d = diff("# p\n- [a] a | 완료: 잘 되게\n- [b] b | 완료: 적절히 tests/x.py\n- [c] c | 검사: pytest\n- [d] d\n"
         "- [e] e | 검사: x | 범위: beot/\n- [f] f | 검사: x | 범위: beot/room.py\n- [g] g | 검사: x | 범위: ui/\n", [T2(9, "z", "approved")])
check("경고: 확인 방법 없음 · 흐린 말(경로가 있으면 없음) · 범위 겹침", d["no_done"] == ["d"] and d["vague"] == ["a"] and d["overlap"] == ["e", "f"])
check("한 글자 흐린 말은 낱말로만('등록' · '잘라'는 경고 없음)", diff("# p\n- [a] a | 완료: 회원 등록 화면 잘라 붙이기\n- [b] b | 완료: 화면 잘 되게\n", [])["vague"] == ["b"])
d = diff("# p\n- [e] e2 | 검사: x | 범위: beot/\n- [f] f | 검사: x | 범위: beot/room.py\n", [T2(1, "e", "approved", scope="beot/", check="x"), T2(2, "f")])
check("승인된 업무는 겹침 경고에서 뺀다", d["overlap"] == [] and d["frozen"] == ["e"])
d = diff("# p\n" + "".join(f"- [k{i}] 일\n" for i in range(12)), [])
from beot.room import Room  # noqa: E402
c = Room._plan_counts(d)
check("_plan_counts: 수 · warn_keys(10개 상한) · 옛 키 그대로", c["no_done"] == 12 and len(c["warn_keys"]["no_done"]) == 10 and c["new"] == 12 and "unassigned" in c)
check("계획서 밖의 선행 일은 경고로 남는다", len(warns) == 1 and "#2" in warns[0])
check("빈 프로젝트의 export는 제목 줄만이고 엄격 해석을 통과한다", parse(plan_export([], M)[0], strict=True)["errors"] == [] and parse(plan_export([], M)[0], strict=True)["items"] == [])
# --- 묶음 3: plan_sync (프로젝트 DB 갱신) ---
import json  # noqa: E402
import os  # noqa: E402
import tempfile  # noqa: E402

from beot.room import LIMITS, Room  # noqa: E402

LIMITS["first_gate"] = 0  # S17a (g) 1차 관문은 test_review_first가 본다: 이 파일의 프로젝트는 1차 없이 승인한다

r = Room(os.path.join(tempfile.mkdtemp(), "sync.db"))
r.init("alice")
for nm in ("bob", "carol"):
    r.admin_add(nm, "member")
OW = {"name": "alice", "role": "owner", "via": "admin"}
BOB = {"name": "bob", "role": "member", "via": "room"}


def tasks():
    return {t["plan_key"]: t for t in _rows()}


def _rows():
    with r._db() as db:
        return [dict(x) for x in db.execute("SELECT * FROM tasks WHERE plan_key IS NOT NULL")]


def events(kind):
    return [dict(e, data=json.loads(e["data"])) for e in r.events_since(OW, 0, 1000) if e["kind"] == kind]


A = "# p\n- [a] 첫 일 | 담당: bob\n- [b] 둘째 | 선행: a\n"
n = r.plan_sync(A, "c1", "upload")
t = tasks()
check("M6-2: 새 키의 일이 생긴다(담당 있으면 assigned, 없으면 open)", n["new"] == 2 and t["a"]["state"] == "assigned" and t["a"]["assignee"] == "bob"
      and t["a"]["plan_who"] == "bob" and t["b"]["state"] == "open" and json.loads(t["b"]["blocked_by"]) == [t["a"]["id"]])
check("같은 커밋은 다시 적용하지 않는다", r.plan_sync(A, "c1", "outside") == {"skip": True})
check("계획서가 같은 새 커밋은 commit만 고친다", r.plan_sync(A, "c2", "outside") == {"same": True} and len(events("plan_sync")) == 1)
r.task_claim(BOB, t["a"]["id"])
B = "# p\n- [a] 첫 일 | 담당: bob\n  설명이 생겼다\n- [b] 둘째 | 선행: a\n- [c] 셋째 | 선행: b\n"
n = r.plan_sync(B, "c3", "upload")
t = tasks()
note = [e for e in events("chat") if e["data"].get("task") == t["a"]["id"] and "계획 바뀜" in e["data"]["text"]]
check("M6-3: claimed 일의 본문 변경 → 본문 바뀜, plan_flag=changed, 담당에게 알림", n["changed"] == 1 and n["new"] == 1 and t["a"]["body"] == "설명이 생겼다"
      and t["a"]["plan_flag"] == "changed" and t["a"]["state"] == "claimed" and note and note[0]["data"]["mentions"] == ["bob"])
C = "# p\n- [a] 첫 일 | 담당: carol\n  설명이 생겼다\n- [b] 둘째 | 선행: a\n- [c] 셋째 | 선행: b\n"
n = r.plan_sync(C, "c4", "upload")
t = tasks()
check("claimed 일의 새 계획 담당 → assigned · 새 담당, 둘 다에게 알림", n["reassigned"] == 1 and t["a"]["state"] == "assigned" and t["a"]["assignee"] == "carol"
      and [e for e in events("chat") if "계획 바뀜" in e["data"]["text"]][-1]["data"]["mentions"] == ["bob", "carol"])
D = "# p\n- [a] 첫 일 | 담당: carol\n  설명이 생겼다\n- [c] 셋째\n"
n = r.plan_sync(D, "c5", "upload")
t = tasks()
check("M6-4: 키가 없어지면 gone 표지, 일은 남는다. 선행도 키로 다시 맞춘다", n["gone"] == 1 and t["b"]["plan_flag"] == "gone" and t["c"]["blocked_by"] is None)
n = r.plan_sync(C, "c6", "upload")
check("키가 다시 생기면 gone 표지가 지워진다", tasks()["b"]["plan_flag"] is None)
bad = "# p\n- [a] 첫 일 | 담당: dave\n"
before = _rows()
res = r.plan_sync(bad, "c7", "outside")
res2 = r.plan_sync(bad, "c8", "outside")
errs_ = [e for e in events("chat") if "계획서 오류" in e["data"]["text"]]
check("오류 계획서: 일을 바꾸지 않고 리더에게 1번만 알린다(같은 내용)", "error" in res and "error" in res2 and _rows() == before and len(errs_) == 1
      and errs_[0]["data"]["mentions"] == ["alice"])
try:
    r.plan_check(bad)
    raise SystemExit("FAIL plan_check는 오류를 거부해야 한다")
except Exception as e:
    check("plan_check: 없는 멤버는 거부(M6-5 · M6-6)", "dave" in str(e))
cnt = len(_rows())
with r._db() as db:
    commit0 = r._plan_get(db, "commit")
check("오류 커밋은 commit을 고치지 않는다(프로젝트 상태가 바뀌면 다시 시도한다)", commit0 == "c6")
orig = r._plan_apply
r._plan_apply = lambda *a: (orig(*a), (_ for _ in ()).throw(RuntimeError("중간 실패")))[1]
try:
    r.plan_sync("# p\n- [z] 새것\n", "c9", "upload")
except RuntimeError:
    pass
r._plan_apply = orig
with r._db() as db:
    check("거래 1개: 중간에 실패하면 아무것도 남지 않는다(commit도)", len(_rows()) == cnt and r._plan_get(db, "commit") == commit0)
# --- 묶음 4: 옮기기(M6-0 · M6-1) ---
from _human import human  # noqa: E402

from beot.local_client import Local  # noqa: E402
from beot.plan import PLAN_FILES  # noqa: E402
from beot.room import RoomError  # noqa: E402


def fails(fn, *a, **kw):
    try:
        fn(*a, **kw)
    except RoomError as e:
        return str(e)
    raise SystemExit(f"FAIL RoomError가 나야 한다: {fn.__name__}")


class FakeGH:
    """GitHub 방식의 대역: 기본 가지 main의 파일과 가지를 메모리에 둔다(M6가 쓰는 메서드만)."""
    def __init__(self):
        self.refs, self.trees, self.prs, self.n = {"main": "g0"}, {"g0": {}}, {}, 0
        self.parents = {}

    def default_branch(self):
        return "main"

    def branch_sha(self, b):
        return self.refs.get(b)

    def read_file(self, path, ref=None):
        sha = self.refs.get(ref or "main", ref)
        return self.trees.get(sha, {}).get(path)

    def commit(self, branch, files, base="main"):
        self.n += 1
        sha = f"g{self.n}"
        self.parents[sha] = self.refs.get(base, base)
        self.trees[sha] = {**self.trees[self.parents[sha]], **files}
        self.refs[branch] = sha
        return sha

    def commit_files(self, branch, files, msg):
        return self.commit(branch, files)

    def open_pr(self, branch, title, body):
        self.n += 1
        self.prs[self.n] = {"branch": branch, "state": "open"}
        return self.n

    def merge_base(self, sha):
        chain = lambda c: [c, *chain(self.parents[c])] if c in self.parents else [c]
        main = set(chain(self.refs["main"]))
        return next(c for c in chain(sha) if c in main)

    def merge_pr(self, n, sha):
        assert sha == self.refs[self.prs[n]["branch"]], "넘긴 커밋이 PR 끝이다"
        self.commit("main", self.trees[self.refs[self.prs[n]["branch"]]])
        self.prs[n]["state"] = "merged"

    def pr_state(self, n):
        return self.prs[n]["state"]

    def close_pr(self, n):
        self.prs[n]["state"] = "closed"

    def pr_files(self, n, sha):
        a, b = self.trees[self.refs["main"]], self.trees[sha]
        return sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))

    def contains_main(self, branch):
        return all(self.trees[self.refs[branch]].get(k) == v for k, v in self.trees[self.refs["main"]].items())

    def comment(self, n, text):
        pass

    def ensure_member(self, name, git_user=None):
        pass


def old_room(git):
    """옛 프로젝트(M6 전에 가져오기로 만든 프로젝트): 키 없는 항목의 키(부모키/제목), 선행, 기준 문서. 옛 가져오기는 지워서 DB에 바로 넣는다."""
    rm = Room(os.path.join(tempfile.mkdtemp(), "old.db"), git=git)
    rm.init("alice")
    rm.admin_add("bob", "member")
    o = human(rm, "alice")
    with rm._db() as db:
        ins = "INSERT INTO tasks(title, body, state, assignee, blocked_by, plan_key, due, check_cmd) VALUES(?,?,?,?,?,?,?,?)"
        a = db.execute(ins, ("기획", "", "assigned", "alice", None, "기획", None, None)).lastrowid
        db.execute(ins, ("화면 시안", "메인 화면", "assigned", "bob", json.dumps([a]), "기획/화면-시안", None, None))
        db.execute(ins, ("시험", "", "open", None, json.dumps([a]), "test", "2026-12-01", "python t.py"))
        db.execute("INSERT INTO docs(name, rev, content) VALUES('지시서', 3, '지시서 내용')")
    rm.task_create(o, "화면에서 만든 일")
    return rm, o


tmp = tempfile.mkdtemp()
L = Local(os.path.join(tmp, "git"), os.path.join(tmp, "prs.json"))
L.ensure_base()
rl, ol = old_room(L)
check("옛 프로젝트 준비: 가져온 일 3개(키 없는 항목 포함)", len(rl.task_list(ol)) == 4)
check("M6-0 · 1: 옮기기는 사람 전용", fails(rl.plan_migrate, {"name": "alice", "role": "owner", "via": "room"}) == "이 동작은 사람이 로그인한 화면에서 한다")
before = {t["id"]: (t["title"], t["state"], t["assignee"]) for t in rl.task_list(ol)}
res = rl.plan_migrate(ol)
plan = L.read_file(PLAN_FILES["계획서"]).decode()
pp = parse(plan, strict=True)
with rl._db() as db:
    view = rl._plan_tasks(db)
    st = {k: rl._plan_get(db, k) for k in ("migrated", "commit", "plan_blob")}
d = plan_diff(pp["items"], view, {"alice", "bob"})
check("M6-1(로컬): main의 계획서를 엄격 해석하면 오류 0 · diff 0, 모든 항목에 키", pp["errors"] == [] and len(pp["items"]) == 3
      and not any(d[k] for k in ("new", "changed", "gone", "reassigned", "violations")))
check("옮기기가 일을 바꾸지 않는다(제목 · 상태 · 담당), 계획 담당이 채워진다", {t["id"]: (t["title"], t["state"], t["assignee"]) for t in rl.task_list(ol)} == before
      and {t["plan_who"] for t in view} == {"alice", "bob", None})
check("기준 문서 2개도 main에 들어가고 커밋 1개다", L.read_file(PLAN_FILES["지시서"]) == "지시서 내용".encode() and L.read_file(PLAN_FILES["작업문서"]) == b""
      and res["renamed"] == 1 and st["migrated"] == "1" and st["commit"] == L.branch_sha("main") and st["plan_blob"])
check("이미 옮긴 프로젝트는 거부", "이미 옮긴" in fails(rl.plan_migrate, ol))
check("옮긴 뒤 같은 계획서로 plan_sync는 바꿀 것이 없다", rl.plan_sync(plan, "x1", "outside") == {"same": True})

# 묶음 5: doc_read(M6-12)
d1 = rl.doc_read(ol, "지시서")
L.put_file(PLAN_FILES["지시서"], "새 지시서".encode())
d2 = rl.doc_read({"name": "bob", "role": "member", "via": "room"}, "지시서")
check("M6-12: 옮긴 프로젝트의 doc_read는 main의 머리를 읽는다(새 내용 · 새 rev, rev는 12자 문자열)", d1["content"] == "지시서 내용" and d2["content"] == "새 지시서"
      and d2["rev"] != d1["rev"] and isinstance(d2["rev"], str) and len(d2["rev"]) == 12 and d2["rev"] == L.branch_sha("main")[:12])
check("옮긴 프로젝트의 doc_read는 다른 이름을 거부", "2개" in fails(rl.doc_read, ol, "계획서"))

# 묶음 6: 화면 편집 거부(M6-13 ①) · 보통 제출의 계획 파일 거부(M6-8)
import subprocess  # noqa: E402
byk = {t["title"]: t for t in rl.task_list(ol)}
pk = byk["기획"]["id"]
check("M6-13 ①: 옮긴 프로젝트의 계획서 일은 task_edit · task_due · task_depend · task_delete 거부", all("계획서" in fails(f, ol, pk, *a) for f, a in (
    (rl.task_edit, ("새 제목",)), (rl.task_due, ("2026-12-31",)), (rl.task_depend, ([],)), (rl.task_delete, ()))))
check("계획 담당이 있는 일의 task_assign 거부, 계획서 밖의 일은 된다", "계획서" in fails(rl.task_assign, ol, pk, "bob")
      and rl.task_edit(ol, byk["화면에서 만든 일"]["id"], title="고친 제목")["title"] == "고친 제목")
ui = byk["화면에서 만든 일"]["id"]
rl.task_claim({"name": "bob", "role": "member", "via": "room"}, ui)
wd = os.path.join(tempfile.mkdtemp(), "w")
G = lambda *a: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=wd, check=True, capture_output=True)  # noqa: E731
subprocess.run(["git", "clone", "-q", L.origin, wd], check=True, capture_output=True)
G("checkout", "-q", "-b", "member/bob/w")
open(os.path.join(wd, "벗", "지시서.md"), "w", encoding="utf-8").write("몰래 고침")
G("commit", "-qam", "x")
G("push", "-q", "origin", "member/bob/w")
msg = fails(rl.task_submit, {"name": "bob", "role": "member", "via": "room"}, ui, "member/bob/w", "요약")
with rl._db() as db:
    row = db.execute("SELECT state, pr FROM tasks WHERE id=?", (ui,)).fetchone()
ev = [e for e in rl.events_since(ol, 0, 1000) if e["kind"] == "submit_rejected_plan"]
check("M6-8: 일 제출의 가지가 벗/지시서.md를 바꾸면 거부 · PR 닫힘 · 상태 claimed · pr 비움 · 기록", "plan_propose" in msg and row["state"] == "claimed" and row["pr"] is None
      and ev and L.pr_state(1) == "closed")  # 이 저장소의 첫 제출

# 묶음 7: 계획 변경 제안(M6 4.1) · 리더만 승인 · 4수
BOBR = {"name": "bob", "role": "member", "via": "room"}


def propose_branch(name, edit, base="main"):
    G("fetch", "-q", "origin")
    G("checkout", "-q", "-B", name, f"origin/{base}")
    for path, text in edit.items():
        os.makedirs(os.path.dirname(os.path.join(wd, path)) or wd, exist_ok=True)
        open(os.path.join(wd, path), "w", encoding="utf-8").write(text)
        G("add", path)
    G("commit", "-qm", "계획")
    G("push", "-qf", "origin", name)


cur = L.read_file(PLAN_FILES["계획서"]).decode()
propose_branch("member/bob/plan-1", {"벗/계획서.md": cur + "- [new1] 새로 넣은 일 | 담당: bob\n"})
res = rl.plan_propose(BOBR, "member/bob/plan-1", "새 일 1개")
rv = {x["id"]: x for x in rl.review_list(ol)}[res["id"]]
check("M6-10: 제안이 검토 목록에 4수와 함께 있다. 일 목록 · 내 일에는 없다", rv["plan_summary"]["new"] == 1 and rv["kind"] == "plan"
      and res["id"] not in {t["id"] for t in rl.task_list(ol)} and res["id"] not in {t["id"] for t in rl.my_tasks(BOBR)})
# 2026-11-19 결재 "올라오는 모든걸 다 1차 검토해": 계획 변경 제안도 1차 통과를 받는다. 1차 반려는 PR 닫기가 없어 거부한다. 최종 승인은 아래처럼 리더만
ra = rl.auth(rl.agent_token_create(ol)["token"])
check("계획 변경 제안의 1차 반려는 거부(의견 글로)", "1차 반려하지 않는다" in fails(rl.review_first, ra, res["id"], "reject", "x"))
check("계획 변경 제안도 1차 통과를 받는다", rl.review_first(ra, res["id"], "pass", "좋다", model="claude-sonnet-5-5", effort="medium")["first"] == "pass")
rl.member_set_review(ol, "bob", True, True)
bob_h = human(rl, "bob")
check("계획 변경 제안은 검토 권한자(보호 파일 권한 포함)도 승인하지 못한다", "리더만" in fails(rl.review_decide, bob_h, res["id"], True, confirm_protected=True))
check("보호 파일이라 confirm_protected 없이는 승인되지 않는다", "confirm_protected" in fails(rl.review_decide, ol, res["id"], True))
rl.review_decide(ol, res["id"], True, confirm_protected=True)
check("리더 승인 → 병합 → 갱신: 새 일이 생기고 담당은 bob", any(t["title"] == "새로 넣은 일" and t["assignee"] == "bob" for t in rl.task_list(ol)))
propose_branch("member/bob/plan-2", {"벗/계획서.md": cur + "- [x2] 일\n", "a.txt": "x"})
check("계획 파일 밖의 변경이 섞이면 거부 · PR 닫힘", "계획 파일만" in fails(rl.plan_propose, BOBR, "member/bob/plan-2", "섞임") and L.pr_state(max(int(k) for k in L._load()["prs"])) == "closed")
propose_branch("member/bob/plan-3", {"벗/계획서.md": L.read_file(PLAN_FILES["계획서"]).decode() + "- [x3] 일 | 담당: nobody\n"})
check("M6-5 · 6: 오류 계획서 제안은 거부되고 main이 그대로다", "nobody" in fails(rl.plan_propose, BOBR, "member/bob/plan-3", "오류") and b"x3" not in L.read_file(PLAN_FILES["계획서"]))
propose_branch("member/bob/plan-4", {"벗/계획서.md": L.read_file(PLAN_FILES["계획서"]).decode() + "- [x4] 일\n"})
L.put_file("other.txt", b"main moves")
check("가지가 main을 포함하지 않으면 거부(main을 받아 다시)", "main을 포함하지" in fails(rl.plan_propose, BOBR, "member/bob/plan-4", "뒤처짐"))

# 검토 반영: 승인 직전 다시 검사 · 반려는 PR을 닫는다
G("fetch", "-q", "origin")
propose_branch("member/bob/plan-5", {"벗/계획서.md": L.read_file(PLAN_FILES["계획서"]).decode() + "- [x5] 일\n"})
p5 = rl.plan_propose(BOBR, "member/bob/plan-5", "다섯째")
L.put_file(PLAN_FILES["작업문서"], b"main moves again")  # 1.3.5: 계획 밖 파일만 바뀐 main은 거부하지 않는다(test_plan_approve)
check("4.1 단계 8: 제안 뒤 main의 계획 파일이 바뀌면 승인을 거부(다시 검사)", "계획 파일이 바뀌었다" in fails(rl.review_decide, ol, p5["id"], True, confirm_protected=True))
rl.review_decide(ol, p5["id"], False, "다시 제안한다")
check("4.1 단계 9: 제안을 반려하면 PR을 닫고 제안자에게 알린다", L.pr_state(p5["pr"]) == "closed"
      and any("[제안 반려]" in json.loads(e["data"])["text"] for e in rl.events_since(ol, 0, 2000) if e["kind"] == "chat"))
propose_branch("member/bob/plan-6", {"벗/계획서.md": L.read_file(PLAN_FILES["계획서"]).decode() + "- [c1] 가 | 선행: c2\n- [c2] 나 | 선행: c1\n"})
check("M6-6: 순환 계획서 제안은 거부", "순환" in fails(rl.plan_propose, BOBR, "member/bob/plan-6", "순환"))

# GitHub 방식: 공개 확인 없이 거부, main에 커밋이 없다(M6-0)
g = FakeGH()
rg, og = old_room(g)
check("M6-0: GitHub 방식은 confirm_public 없이 거부, main 그대로", "공개 저장소" in fails(rg.plan_migrate, og) and g.refs["main"] == "g0" and not rg.migrated())
rg.plan_migrate(og, confirm_public=True)
check("GitHub 방식: 가지 → PR → 병합으로 main에 계획서가 들어가고 옮긴 프로젝트가 된다", g.read_file(PLAN_FILES["계획서"]) and rg.migrated()
      and any(p["branch"].startswith("member/alice/beot-migrate-") and p["state"] == "merged" for p in g.prs.values()))
# M6-7: 프로젝트 밖(GitHub 화면)의 병합에 오류 계획서 → 일 목록 그대로, 리더에게 알림 1개
gplan = g.read_file(PLAN_FILES["계획서"]).decode()
g.commit("main", {PLAN_FILES["계획서"]: (gplan + "- [bad] 일 | 담당: nobody\n").encode()})
before = rg.task_list(og)
rg.main_watch()
rg.main_watch()
g.commit("main", {"README.md": b"x"})  # 계획서는 그대로인 새 커밋
rg.main_watch()
notes = [e for e in rg.events_since(og, 0, 1000) if e["kind"] == "chat" and "계획서 오류" in e["data"]]
check("M6-7: 프로젝트 밖의 오류 계획서 → 일 목록 같음, 리더 알림 1개(다시 불러도 1개)", rg.task_list(og) == before and len(notes) == 1)


def wait_row(rm):
    with rm._db() as db:
        return db.execute(f"SELECT * FROM tasks WHERE {rm.PLAN_WAIT}").fetchone()


def watch_ok(rm, o):
    """프로젝트 밖 병합 → main_watch → 리더(사람)가 대기 행을 승인한다. 대기가 없으면 main_watch의 값을 돌려준다."""
    res = rm.main_watch()
    w = wait_row(rm)
    return rm.review_decide(o, w["id"], True) if w else res


def titles(rm, o):
    return {t["title"] for t in rm.task_list(o)}


def said(rm, o, tag):
    return sum(tag in e["data"] for e in rm.events_since(o, 0, 2000) if e["kind"] == "chat")


g.commit("main", {PLAN_FILES["계획서"]: (gplan + "- [ok] 밖에서 넣은 일 | 담당: bob\n").encode()})
res = rg.main_watch()
w = wait_row(rg)
check("결재 2026-11-16: 프로젝트 밖의 바른 계획서 병합 → 일 목록 그대로, 승인 대기 행 1개 · 리더 알림", "wait" in res and w and w["sha"] == g.refs["main"]
      and "밖에서 넣은 일" not in titles(rg, og) and json.loads(w["plan_summary"])["new"] == 1 and said(rg, og, "[승인 대기]") == 1)
rg.main_watch()
check("다시 감시해도 대기 행 · 알림이 늘지 않는다", wait_row(rg)["id"] == w["id"] and said(rg, og, "[승인 대기]") == 1)
check("프로젝트 밖 대기 행은 바뀐 줄 대신 커밋을 안내한다", "PR이 없다" in fails(rg.review_diff, og, w["id"]))
from beot.room import HumanOnly  # noqa: E402
try:
    rg.review_decide({"name": "alice", "role": "owner", "via": "room"}, w["id"], True)
    raise SystemExit("FAIL 리더의 도우미(room 토큰)는 대기 행을 승인하지 못해야 한다")
except HumanOnly:
    check("리더의 도우미(room 토큰)는 대기 행을 승인하지 못한다(사람 전용)", "밖에서 넣은 일" not in titles(rg, og))
check("팀원은 대기 행을 결정하지 못한다", "권한" in fails(rg.review_decide, human(rg, "bob"), w["id"], True))
with rg._db() as db:  # 가짜 GitHub의 contains_main은 내용 비교라 계획서를 바꾼 제안 가지를 못 만든다: 제안 행을 바로 넣는다
    pw = db.execute("INSERT INTO tasks(title, body, state, assignee, branch, pr, kind) VALUES('[계획 변경] p', '', 'submitted', 'bob', 'member/bob/pw', 999, 'plan')").lastrowid
check("대기 행이 있으면 계획 변경 제안의 승인을 거부한다(제안 가지에 프로젝트 밖 변경이 들어 있다)", "승인 대기" in fails(rg.review_decide, og, pw, True))
with rg._db() as db:
    db.execute("DELETE FROM tasks WHERE id=?", (pw,))
g.commit("main", {"README.md": b"y"})  # 승인 직전에 main이 또 바뀌었다(계획서는 그대로)
check("대기 뒤 main이 또 바뀌면 승인을 거부하고 대기 행을 새 머리로 맞춘다", "또 바뀌었다" in fails(rg.review_decide, og, w["id"], True)
      and wait_row(rg)["sha"] == g.refs["main"] and "밖에서 넣은 일" not in titles(rg, og))
res = rg.review_decide(og, w["id"], True)
check("리더가 승인하면 반영한다(대기 행 approved, 새 일 1개)", res["state"] == "approved" and res["new"] == 1 and "밖에서 넣은 일" in titles(rg, og)
      and wait_row(rg) is None and rg.main_watch() == {"skip": True})
g.commit("main", {PLAN_FILES["계획서"]: (gplan + "- [ok] 밖에서 넣은 일 | 담당: bob\n- [no] 반려할 일\n").encode()})
rg.main_watch()
w = wait_row(rg)
check("반려는 사유가 필요하다", "사유" in fails(rg.review_decide, og, w["id"], False))
rg.review_decide(og, w["id"], False, "모르는 변경")
check("리더가 반려하면 반영하지 않고 알린다(되돌리는 커밋 없음)", "반려할 일" not in titles(rg, og) and wait_row(rg) is None
      and b"[no]" in g.read_file(PLAN_FILES["계획서"]) and said(rg, og, "[프로젝트 밖 병합 반려]") == 1)
g.commit("main", {"README.md": b"z"})
check("반려한 계획서 그대로의 새 커밋은 대기를 다시 만들지 않는다", rg.main_watch() == {"rejected": True} and wait_row(rg) is None)
g.commit("main", {PLAN_FILES["계획서"]: (gplan + "- [ok] 밖에서 넣은 일 | 담당: bob\n- [no2] 또 다른 일\n").encode()})
rg.main_watch()
check("(이어서) 다른 내용이면 다시 대기한다", wait_row(rg) is not None)
g.commit("main", {PLAN_FILES["계획서"]: (gplan + "- [ok] 밖에서 넣은 일 | 담당: bob\n- [no] 반려할 일\n").encode()})
check("검토 반영: 대기 중 main이 반려한 내용으로 돌아오면 대기 행을 닫는다(교착 없음)", rg.main_watch() == {"rejected": True} and wait_row(rg) is None)
g.commit("main", {PLAN_FILES["계획서"]: (gplan + "- [ok] 밖에서 넣은 일 | 담당: bob\n- [no2] 또 다른 일\n").encode()})
rg.main_watch()
g.commit("main", {PLAN_FILES["계획서"]: (gplan + "- [ok] 밖에서 넣은 일 | 담당: nobody\n").encode()})
check("검토 반영: 대기 중 main이 오류 계획서가 되면 대기 행을 닫는다", "error" in rg.main_watch() and wait_row(rg) is None)
g.commit("main", {PLAN_FILES["계획서"]: (gplan + "- [ok] 밖에서 넣은 일 | 담당: bob\n- [no2] 또 다른 일\n").encode()})
rg.main_watch()
g.commit("main", {PLAN_FILES["계획서"]: (gplan + "- [ok] 밖에서 넣은 일 | 담당: bob\n").encode()})
rg.main_watch()
check("main의 계획서가 반영된 내용으로 돌아오면 대기 행을 닫는다", wait_row(rg) is None and "또 다른 일" not in titles(rg, og))
up = gplan + "- [ok] 밖에서 넣은 일 | 담당: bob\n- [up] 올린 일\n"
rg.plan_upload(up, lambda: (g.commit("main", {PLAN_FILES["계획서"]: up.encode()}), g.commit("main", {PLAN_FILES["계획서"]: (up + "- [x] 끼어든 일\n").encode()})))
check("검토 반영: 올리기와 갱신 사이에 프로젝트 밖 병합이 끼면 반영하지 않고 승인 대기로 보낸다", wait_row(rg) is not None and "끼어든 일" not in titles(rg, og))
rg.review_decide(og, wait_row(rg)["id"], True)
check("(이어서) 리더가 승인하면 둘 다 반영한다", {"올린 일", "끼어든 일"} <= titles(rg, og))
g2 = FakeGH()
g2.commit("main", {PLAN_FILES["지시서"]: b"x"})
rg2, og2 = old_room(g2)
check("main에 계획 파일이 이미 있으면 거부(덮어쓰지 않는다)", "이미 있다" in fails(rg2.plan_migrate, og2, confirm_public=True))
check("git 없는 프로젝트는 옮기지 못한다", "git" in fails(Room(os.path.join(tempfile.mkdtemp(), "n.db")).plan_migrate, {"name": "a", "role": "owner", "via": "session"}))
# 1.3.5 설계 6절 · 시험 11: 확인과 병합 사이에 GitHub 화면의 병합이 끼면, 합친 계획서를 검사 없이 반영하지 않는다
gz = FakeGH()
rz, oz = old_room(gz)
rz.plan_migrate(oz, confirm_public=True)
gz.contains_main = lambda branch: True  # 가짜의 내용 비교로는 계획서를 바꾼 제안 가지를 못 만든다
zplan = gz.read_file(PLAN_FILES["계획서"]).decode()
gz.commit("member/bob/z", {PLAN_FILES["계획서"]: (zplan + "- [z1] 제안한 일\n").encode()})
zid = rz.plan_propose({"name": "bob", "role": "member", "via": "room"}, "member/bob/z", "제안")["id"]
zmerge = gz.merge_pr


def zrace(n, sha):
    zmerge(n, sha)
    gz.commit("main", {PLAN_FILES["계획서"]: (zplan + "- [z1] 제안한 일\n- [z2] 밖에서 끼어든 일\n").encode()})


gz.merge_pr = zrace
rz.review_decide(oz, zid, True, confirm_protected=True)
check("GitHub 틈: 병합 중 밖의 계획서 변경은 승인 대기 행으로 보낸다(일 목록 그대로)", wait_row(rz) is not None and "밖에서 끼어든 일" not in titles(rz, oz))
# --- 묶음 16(K15-3): 계획 바뀜 깨우기 · 담당 빈 일 경고 · 인계 ---
r16 = Room(os.path.join(tempfile.mkdtemp(), "k153.db"))
r16.init("alice")
r16.admin_add("bob", "member")
r16.admin_add("carol", "member")
O16 = {"name": "alice", "role": "owner", "via": "admin"}
B16, C16 = {"name": "bob", "role": "member", "via": "room"}, {"name": "carol", "role": "member", "via": "room"}
r16.plan_sync("# p\n- [a] 일 | 담당: bob\n- [b] 둘째 | 담당: carol\n", "k1", "upload")
ida, idb = (t["id"] for t in r16.task_list(O16))
r16.task_claim(B16, ida)
seen = r16.briefing(B16)["seq"]
with r16._db() as db:  # 반려된 일(충돌 사유 · 가지 있음): 담당이 바뀌면 사유 · 가지를 비워야 한다(K15-1)
    db.execute("UPDATE tasks SET state='rejected', reason='충돌: a.py', branch='member/carol/b' WHERE id=?", (idb,))
r16.plan_sync("# p\n- [a] 일 | 담당: bob\n  본문이 바뀌었다\n- [b] 둘째 | 담당: bob\n", "k2", "upload")
mt = {t["id"]: t for t in r16.my_tasks(B16)}
pc = [json.loads(e["data"]) for e in r16.events_since(O16, 0, 1000) if e["kind"] == "plan_changed"]
check("K15-3 ①: claimed 일의 본문이 바뀌면 plan_changed 1개, my_tasks의 plan_flag=changed, plan_seq > 0", len(pc) == 1 and pc[0]["task"] == ida
      and mt[ida]["plan_flag"] == "changed" and mt[ida]["plan_seq"] > 0 and r16.briefing(B16)["tasks"][0]["plan_flag"] == "changed")
check("K15-3 ④: 옛 seen_seq의 task_submit은 1번 거부(K5)", "바뀌었다" in fails(r16.task_submit, B16, ida, "member/bob/a", "끝", seen_seq=seen))
with r16._db() as db:
    tb = dict(db.execute("SELECT * FROM tasks WHERE id=?", (idb,)).fetchone())
handover = [json.loads(e["data"]) for e in r16.events_since(O16, 0, 1000) if e["kind"] == "chat" and "[인계]" in json.loads(e["data"])["text"]]
check("K15-3 ⑦: 계획 담당 변경으로 담당이 바뀌면 [인계] 글 · 가지 · 사유 비움(충돌 반려된 일)", tb["assignee"] == "bob" and tb["state"] == "assigned"
      and tb["reason"] is None and tb["branch"] is None and handover and handover[0]["task"] == idb)
r16.plan_sync("# p\n- [a] 일 | 담당: bob\n  본문이 바뀌었다\n- [b] 둘째 | 담당: bob\n", "k2", "upload")
check("K15-3 ③: 같은 커밋을 다시 적용하면 사건 없음", len([e for e in r16.events_since(O16, 0, 1000) if e["kind"] == "plan_changed"]) == 1)
r16.plan_sync("# p\n- [b] 둘째 | 담당: bob\n", "k3", "upload")
check("K15-3: 키가 없어지면 plan_changed(gone)", r16.my_tasks(B16)[0]["plan_flag"] == "gone"
      and json.loads([e for e in r16.events_since(O16, 0, 1000) if e["kind"] == "plan_changed"][-1]["data"])["flag"] == "gone")
check("K15-3 ⑥: plan_check(올리기 · 제안의 4수)에 담당 빈 일 수", r16.plan_check("# p\n- [b] 둘째 | 담당: bob\n- [n1] 새 일\n- [n2] 새 일2 | 담당: 없음\n")["unassigned"] == 2)
# --- 묶음 18(K17-2): 계획서 프롬프트 · 새 프로젝트의 첫 계획 ---
def new_room(git):
    rm = Room(os.path.join(tempfile.mkdtemp(), "new.db"), git=git)
    rm.init("alice")
    rm.admin_add("bob", "member")
    rm.admin_add("carol", "member")
    return rm, human(rm, "alice")


gn = FakeGH()
rn, on = new_room(gn)
tx = rn.plan_prompt(on)["text"]
ex = tx[tx.index("# 계획서: 쇼핑몰"):]
pex = parse(ex, strict=True)
check("① 프롬프트: 팀원 이름이 모두 있고 팀원1 · 인원: 이 없다. GitHub 프로젝트는 PR", all(n in tx for n in ("bob", "carol")) and "팀원1" not in tx and "인원:" not in tx and "PR" in tx)
check("⑩ 담당 후보 · 예시에 리더 이름이 없다", "alice" not in next(ln for ln in tx.splitlines() if ln.startswith("팀원(담당 후보)")) and "alice" not in ex
      and "member/alice/plan-first" in tx)  # GitHub은 규칙 세트 안의 가지 이름을 안내한다
check("③ 예시 계획서가 엄격 해석을 통과하고 담당이 멤버 이름이다", pex["errors"] == [] and {it["who"] for it in pex["items"]} <= {"bob", "carol", None})
check("② 팀원은 거부(리더만)", "권한" in fails(rn.plan_prompt, {"name": "bob", "role": "member", "via": "room"}))
check("로컬 프로젝트의 프롬프트는 파일 탭으로 올리라고 한다", "파일 탭" in rl.plan_prompt(ol)["text"])
rn.plan_migrate(on, confirm_public=True)
check("새 프로젝트(일 0개)도 옮겨진다: 빈 계획서", parse(gn.read_file(PLAN_FILES["계획서"]).decode(), strict=True)["items"] == [] and rn.migrated())
gn.commit("main", {PLAN_FILES["계획서"]: ex.encode()})
watch_ok(rn, on)
made = {t["title"]: t for t in rn.task_list(on)}
check("⑨ 첫 계획 왕복(GitHub): main에 예시 계획서 → main_watch → 일이 생기고 담당이 멤버 이름", len(made) == len(pex["items"]) and made["화면 시안"]["assignee"] in ("bob", "carol"))
# --- 검토 반영: 갱신 표의 나머지 줄 · 없어진 일의 끝 · 오류 재시도 · 옮기기 이어 하기 ---
from beot.git_error import GitError  # noqa: E402
gx = FakeGH()
rx, ox = new_room(gx)
rx.plan_migrate(ox, confirm_public=True)
BX, CX = {"name": "bob", "role": "member", "via": "room"}, {"name": "carol", "role": "member", "via": "room"}
base = "# p\n- [s] 제출할 일 | 담당: bob\n- [c] 맡은 일 | 담당: carol\n- [ap] 승인될 일 | 담당: bob\n- [g] 빠질 일\n- [m] 남는 일 | 담당: dave\n"
gx.commit("main", {PLAN_FILES["계획서"]: base.encode()})
check("없는 멤버(dave) 계획서는 반영하지 않는다", "error" in rx.main_watch() and not rx.task_list(ox))
rx.admin_add("dave", "member")
watch_ok(rx, ox)
ids = {t["title"]: t["id"] for t in rx.task_list(ox)}
check("검토 반영: 오류 뒤 프로젝트 상태가 맞으면(멤버 추가) 같은 커밋을 다시 시도해 반영한다", len(ids) == 5)
for who, k in ((BX, "제출할 일"), (CX, "맡은 일"), (BX, "승인될 일")):
    rx.task_claim(who, ids[k])
gx.refs["member/bob/s"] = gx.refs["main"]
rx.task_submit(BX, ids["제출할 일"], "member/bob/s", "끝")
gx.refs["member/bob/ap"] = gx.refs["main"]
rx.task_submit(BX, ids["승인될 일"], "member/bob/ap", "끝")
rx.review_decide(ox, ids["승인될 일"], True)
gx.commit("main", {PLAN_FILES["계획서"]: "# p\n- [s] 제출할 일 | 담당: bob\n  바뀜\n- [c] 맡은 일 | 담당: 없음\n- [ap] 승인될 일 | 담당: bob\n  바뀜\n- [m] 남는 일 | 담당: dave\n- [n] 새 일 | 담당: carol\n".encode()})
res = watch_ok(rx, ox)
with rx._db() as db:
    T = {r["title"]: dict(r) for r in db.execute("SELECT * FROM tasks")}
check("결정 6 표: submitted 본문 변경 → 표지 changed · 상태 그대로", T["제출할 일"]["state"] == "submitted" and T["제출할 일"]["plan_flag"] == "changed" and T["제출할 일"]["body"] == "바뀜")
check("결정 6 표: claimed의 계획 담당이 없음 → 선점한 사람이 계속(담당 그대로), plan_who 비움, 표지", T["맡은 일"]["assignee"] == "carol" and T["맡은 일"]["plan_who"] is None
      and T["맡은 일"]["plan_flag"] == "changed" and T["맡은 일"]["state"] == "claimed")
check("결정 6 표: approved 일은 반영하지 않고 frozen으로 센다", T["승인될 일"]["body"] == "" and res["frozen"] == 1)
check("없어진 일: gone 표지 · 선점 거부 · 옮긴 프로젝트에서도 지울 수 있다", T["빠질 일"]["plan_flag"] == "gone" and "빠진 일" in fails(rx.task_claim, CX, ids["빠질 일"])
      and (rx.task_delete(ox, ids["빠질 일"]) or True) and "빠질 일" not in {t["title"] for t in rx.task_list(ox)})
gx.refs["member/carol/c"] = gx.refs["main"]
rx.task_submit(CX, ids["맡은 일"], "member/carol/c", "끝")
with rx._db() as db:
    check("제출은 changed 표지만 지운다", db.execute("SELECT plan_flag FROM tasks WHERE id=?", (ids["맡은 일"],)).fetchone()[0] is None)
gx.commit("main", {PLAN_FILES["계획서"]: "# p\n- [s] 제출할 일 | 담당: bob\n  바뀜\n- [c] 맡은 일 | 담당: 없음\n- [ap] 승인될 일 | 담당: bob\n  바뀜\n- [n] 새 일 | 담당: carol\n".encode()})
watch_ok(rx, ox)
mid = ids["남는 일"]
rx.plan_flag_clear(ox, mid)
with rx._db() as db:
    row = db.execute("SELECT plan_key, plan_flag FROM tasks WHERE id=?", (mid,)).fetchone()
check("없어진 일의 표지를 지우면 계획서 밖의 일이 된다(다음 갱신이 되살리지 않는다)", tuple(row) == (None, None))
gx.commit("main", {PLAN_FILES["계획서"]: "# p\n- [s] 제출할 일 | 담당: bob\n  바뀜\n- [c] 맡은 일 | 담당: 없음\n- [ap] 승인될 일 | 담당: bob\n  바뀜\n- [n] 새 일 | 담당: carol\n- [z] 하나 더\n".encode()})
watch_ok(rx, ox)
with rx._db() as db:
    check("(이어서) 다음 갱신 뒤에도 그 일에 gone 표지가 없다", db.execute("SELECT plan_flag FROM tasks WHERE id=?", (mid,)).fetchone()[0] is None)
gk = FakeGH()
rk, okk = old_room(gk)
real_bs, calls_bs = gk.branch_sha, []
gk.branch_sha = lambda b: (calls_bs.append(b), (_ for _ in ()).throw(GitError("시간 초과")) if len(calls_bs) == 1 else real_bs(b))[1]
check("옮기기: main에 커밋한 뒤 끊기면 실패한다", "시간 초과" in fails(rk.plan_migrate, okk, confirm_public=True) and gk.read_file(PLAN_FILES["계획서"]) and not rk.migrated())
n_prs = len(gk.prs)
rk.plan_migrate(okk, confirm_public=True)
check("검토 반영: 다시 옮기면 main의 같은 계획서를 받아 이어서 마친다(새 PR 없음)", rk.migrated() and len(gk.prs) == n_prs)
from _js import ui_source  # noqa: E402
_js = ui_source()
check("⑦ 프로젝트 화면에 옛 프롬프트 상수(PLAN_PROMPT)가 없고 plan_prompt를 부른다. 옮기기 창(planMigrate)이 있다", "PLAN_PROMPT" not in _js and "plan_prompt" in _js
      and "function planMigrate" in _js and "plan_migrate" in _js)
print("OK: 계획 왕복 검사 통과")
