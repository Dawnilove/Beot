"""K11-1 충돌 예상 표지(설계 U-E 4.1): 진짜 로컬 git의 merge_check, room.conflict_scan, 제출 · 승인 · 파일 탭 뒤 검사, GitHub mergeable.
실행: python test_conflict_hint.py"""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)
import json
import os
import subprocess
import tempfile

from beot.github_client import GitHub
from beot.local_client import GitError, Local
from beot.room import Room

from _human import human


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


tmp = tempfile.mkdtemp()
L = Local(os.path.join(tmp, "room"), os.path.join(tmp, "state", "prs.json"))
L.ensure_base()
IDENT = ["-c", "user.name=T", "-c", "user.email=t@t"]
w = os.path.join(tmp, "clone")
subprocess.run(["git", "clone", "-q", L.origin, w], check=True)
g = lambda *a: subprocess.run(["git", *IDENT, *a], cwd=w, check=True, capture_output=True)  # noqa: E731


def branch(name, base, files):
    """base에서 가지를 따서 파일을 쓰고 push한다."""
    g("fetch", "-q", "origin")
    g("checkout", "-q", "-B", name, f"origin/{base}")
    for n, c in files.items():
        with open(os.path.join(w, n), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(c)
        g("add", n)
    g("commit", "-q", "-m", "작업")
    g("push", "-q", "-f", "origin", f"{name}:{name}")


branch("main", "main", {"한글 파일.txt": "첫 줄\n", "b.txt": "b\n"})
branch("member/bob/a", "main", {"한글 파일.txt": "bob이 고친 줄\n"})
branch("member/carol/a", "main", {"한글 파일.txt": "carol이 고친 줄\n"})

room = Room(os.path.join(tmp, "room.db"), git=L)
room.init("alice")
O = human(room, "alice")
room.room_limits_set(O, first_gate=0)  # S17a (g) 1차 관문은 test_review_first가 본다: 여기서는 1차 없이 승인한다
B = room.auth(room.admin_add("bob", "member"))
C = room.auth(room.admin_add("carol", "member"))
ids = {}
for who, actor in (("bob", B), ("carol", C)):
    t = room.task_create(O, f"{who}의 일")["id"]
    room.task_assign(O, t, who)
    room.task_claim(actor, t)
    ids[who] = t
rb = room.task_submit(B, ids["bob"], "member/bob/a", "bob 끝")
rc = room.task_submit(C, ids["carol"], "member/carol/a", "carol 끝")
rows = lambda: {r["id"]: r for r in room.review_list(O)}  # noqa: E731
def hints():
    with room._db() as db:
        return [json.loads(r["data"]) for r in db.execute("SELECT data FROM events WHERE kind='conflict_hint' AND actor='system' AND via='system'")]
check("① 같은 줄을 고친 가지 2개를 제출 → 둘 다 충돌 없음 · submitted", "conflict" not in rb and "conflict" not in rc
      and all(rows()[i]["conflict"] == [] for i in ids.values()) and not hints())
room.review_decide(O, ids["bob"], True)
r = rows()
check("② 첫째 승인 뒤 둘째의 conflict에 그 파일(⑨ 한글 이름), 상태는 submitted", r[ids["carol"]]["conflict"] == ["한글 파일.txt"] and ids["carol"] in r)
check("② conflict_hint 사건 1개(행위자 system)", hints() == [{"task": ids["carol"], "files": ["한글 파일.txt"]}])
room.conflict_scan()
room.conflict_scan([ids["carol"]])
check("⑥ 같은 충돌로 다시 검사해도 사건은 1개", len(hints()) == 1)
room.review_decide(O, ids["carol"], False, "충돌을 푼다")
room.task_claim(C, ids["carol"])
check("③ 반려 뒤 재제출 직후 conflict가 다시 계산된다(아직 충돌)", room.task_submit(C, ids["carol"], "member/carol/a", "다시")["conflict"] == ["한글 파일.txt"])
g("fetch", "-q", "origin")
g("checkout", "-q", "-B", "member/carol/a", "origin/member/carol/a")
subprocess.run(["git", *IDENT, "merge", "-q", "origin/main"], cwd=w, capture_output=True)
with open(os.path.join(w, "한글 파일.txt"), "w", encoding="utf-8", newline="\n") as fh:
    fh.write("둘을 합친 줄\n")
g("add", "-A"); g("commit", "-q", "-m", "병합"); g("push", "-q", "origin", "member/carol/a:member/carol/a")
room.review_decide(O, ids["carol"], False, "다시 낸다")
room.task_claim(C, ids["carol"])
r = room.task_submit(C, ids["carol"], "member/carol/a", "합쳤다")
check("③ 충돌을 풀고 재제출하면 conflict가 NULL로 돌아온다", "conflict" not in r and rows()[ids["carol"]]["conflict"] == [])

# ④ merge-tree 실패(옛 git 흉내) → None → 열 그대로, 제출 성공
t3 = room.task_create(O, "셋째")["id"]
room.task_assign(O, t3, "bob"); room.task_claim(B, t3)
branch("member/bob/c", "main", {"b.txt": "bob c\n"})
real = L._git


def broken(*a, **k):
    if a and a[0] == "merge-tree":
        raise GitError("git merge-tree 실패: unknown option")
    return real(*a, **k)


L._git = broken
check("④ merge_check가 GitError를 None으로 바꾼다", L.merge_check(1) is None)
check("④ merge-tree 실패여도 제출은 성공한다", room.task_submit(B, t3, "member/bob/c", "c 끝")["state"] == "submitted" and rows()[t3]["conflict"] == [])
L._git = real

# ⑦ 파일 탭 올리기 · 지우기 뒤 검사가 돈다(server의 _main_changed)
from beot import server  # noqa: E402
calls = []
server.room = type("R", (), {"conflict_scan": lambda self, ids=None: calls.append(ids)})()
server.git = type("G", (), {"put_file": lambda self, rel, data, by="", msg="": None, "delete_file": lambda self, p: None, "list_files": lambda self: [], "_rel": staticmethod(lambda p: p)})()
server._file_log = lambda *a, **k: None
server._docbox_put({"name": "alice", "role": "owner", "via": "session"}, "a.txt", b"x")
check("⑦ 파일 탭 올리기 뒤 충돌 예상 검사", calls == [None])
server.room = type("R", (), {"conflict_scan": lambda self, ids=None: (_ for _ in ()).throw(RuntimeError("x"))})()
server._log = lambda m: calls.append(m)
server._main_changed()
check("⑦ 검사 실패는 기록만 한다", calls[-1].startswith("충돌 예상 검사 실패"))

# ⑤ GitHub mergeable: true/false/null → []/["?"]/None, _req 오류 → None
gh = GitHub("o/r", "t")
for val, want in ((True, []), (False, ["?"]), (None, None)):
    gh._req = lambda m, p, body=None, ok=(200,), timeout=20, v=val: (200, {"mergeable": v})
    check(f"⑤ GitHub mergeable={val} → {want}", gh.merge_check(5) == want)
gh._req = lambda *a, **k: (_ for _ in ()).throw(GitError("GitHub 연결 실패"))
check("⑤ GitHub 오류 → None", gh.merge_check(5) is None)

# ⑤ GitHub 대역으로 room 흐름: null이면 열 그대로, false면 ["?"]
class FakeGH:
    def __init__(self):
        self.m = None

    def branch_sha(self, b):
        return "s" * 40

    def open_pr(self, b, t, body):
        return 7

    def pr_files(self, n, sha):
        return ["a.txt"]

    def merge_check(self, n):
        return self.m

    def ensure_member(self, *a):
        pass


fg = FakeGH()
room2 = Room(os.path.join(tmp, "room2.db"), git=fg)
room2.init("alice")
O2 = human(room2, "alice")
room2.room_limits_set(O2, first_gate=0)
B2 = room2.auth(room2.admin_add("bob", "member"))
t = room2.task_create(O2, "일")["id"]
room2.task_assign(O2, t, "bob"); room2.task_claim(B2, t)
check("⑤ null이면 제출 성공 · 표지 없음", "conflict" not in room2.task_submit(B2, t, "member/bob/x", "끝") and room2.review_list(O2)[0]["conflict"] == [])
fg.m = ["?"]
check("⑤ false면 다음 검사에서 [\"?\"]", room2.conflict_scan() == {t: ["?"]} and room2.review_list(O2)[0]["conflict"] == ["?"])
fg.merge_check = lambda n: (_ for _ in ()).throw(TimeoutError("read timed out"))
check("검토 1: merge_check가 GitError 밖의 예외를 내도 검사는 '모름'으로 끝난다", room2.conflict_scan() == {})
fg.merge_check = lambda n: fg.m
fg.m = None
check("⑤ 다시 null이면 열 그대로", room2.conflict_scan() == {} and room2.review_list(O2)[0]["conflict"] == ["?"])
print("ALL PASS")
