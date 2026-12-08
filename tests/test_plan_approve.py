"""1.3.5: 계획 변경 승인(축소안) + 승인 병합을 본 커밋에 고정. 설계: docs/설계/설계_계획변경_자동합치기.md 9절.
진짜 로컬 git 저장소를 쓴다. 실패해도 남은 경우를 마저 돌리고 마지막에 실패를 모아 알린다. 실행: python test_plan_approve.py"""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)
import os
import subprocess
import tempfile
import threading

from _human import human

tmp = tempfile.mkdtemp()
os.environ.update(ROOM_DB=os.path.join(tmp, "data", "room.db"), ROOM_GIT="local")  # 문서함 올리기 경우는 server 모듈의 프로젝트가 필요하다
os.makedirs(os.path.join(tmp, "data"))

from beot import server  # noqa: E402
from beot.git_error import MergeConflict  # noqa: E402
from beot.plan import PLAN_FILES  # noqa: E402
from beot.room import LIMITS, RoomError  # noqa: E402

LIMITS["first_gate"] = 0  # 1차 관문은 test_review_first가 본다
PLAN, DOC = PLAN_FILES["계획서"], PLAN_FILES["작업문서"]
BOB = {"name": "bob", "role": "member", "via": "room"}
r, L = server.room, server.git
L.ensure_base()
r.init("alice")
r.admin_add("bob", "member")
OW = human(r, "alice")
r.plan_migrate(OW)
wd = os.path.join(tmp, "member")
subprocess.run(["git", "clone", "-q", L.origin, wd], check=True, capture_output=True)
failed = []


def check(name, ok):
    print("PASS" if ok else "FAIL", name)
    if not ok:
        failed.append(name)


def G(*a):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=wd, check=True, capture_output=True)


def push(branch, files, base="main"):
    """팀원 PC: origin/<base>에서 가지를 따서 파일을 바꾸고 강제 push한다."""
    G("fetch", "-q", "origin")
    G("checkout", "-q", "-B", branch, f"origin/{base}")
    for path, text in files.items():
        os.makedirs(os.path.dirname(os.path.join(wd, path)), exist_ok=True)
        with open(os.path.join(wd, path), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        G("add", path)
    G("commit", "-qm", "작업")
    G("push", "-qf", "origin", branch)


def plan_now():
    return L.read_file(PLAN).decode()


def propose(name, extra):
    """계획서에 extra를 붙인 계획 변경 제안. -> (제안 행 번호, PR 번호, 제안 계획서 글)"""
    text = plan_now() + extra
    push(f"member/bob/{name}", {PLAN: text})
    res = r.plan_propose(BOB, f"member/bob/{name}", name)
    return res["id"], res["pr"], text


def submit(name):
    tid = r.task_create(OW, name)["id"]
    r.task_claim(BOB, tid)
    push(f"member/bob/{name}", {f"src/{name}.py": "1\n"})
    r.task_submit(BOB, tid, f"member/bob/{name}", "끝")
    return tid


def approve(tid):
    return r.review_decide(OW, tid, True, confirm_protected=True)


def refused(tid):
    """승인이 거부된 이유. 승인됐으면 빈 글."""
    try:
        approve(tid)
    except RoomError as e:
        return str(e)
    return ""


def reject(tid):
    if state(tid) == "submitted":
        r.review_decide(OW, tid, False, "시험 정리")


def state(tid):
    with r._db() as db:
        return db.execute("SELECT state FROM tasks WHERE id=?", (tid,)).fetchone()[0]


def before_merge(action):
    """다음 merge_pr 1번 직전에 action을 끼운다: 가지 확인과 병합 사이의 순서를 고정한다."""
    real = L.merge_pr

    def hooked(*a):
        L.merge_pr = real
        action()
        return real(*a)

    L.merge_pr = hooked


def moved_main_outside_plan():
    """시험 1 · 완료 기준 ①: 제안 뒤 코드 승인 · 문서함 올리기로 main이 움직여도 계획 제안은 승인된다."""
    tid, _, text = propose("p1", "- [n1] 새로 넣은 일 | 담당: bob\n")
    approve(submit("c1"))
    L.put_file("docs/note.txt", b"n")
    why = refused(tid)
    check(f"계획 밖 파일만 바뀐 main: 승인 성공 {why}", not why and state(tid) == "approved")
    check("main의 계획서 = 제안 글, main 쪽 파일도 남는다", plan_now() == text and L.read_file("src/c1.py") == b"1\n" and L.read_file("docs/note.txt") == b"n")
    check("일 목록이 갱신된다", any(t["title"] == "새로 넣은 일" for t in r.task_list(OW)))


def moved_plan_file(name, change, path):
    """시험 2 · 3 · 완료 기준 ②: 제안 뒤 main의 계획 파일이 바뀌면 거부한다(제안은 계획서만 바꾼다)."""
    tid, _, _ = propose(name, f"- [{name}] 일 {name}\n")
    change()
    main = L.branch_sha("main")
    why = refused(tid)
    check(f"{path}가 바뀌면 거부(파일 이름을 알린다) · 행은 submitted · main 그대로", "계획 파일이 바뀌었다" in why and path in why
          and state(tid) == "submitted" and L.branch_sha("main") == main)
    reject(tid)


def pushed_after_review():
    """시험 4 · 완료 기준 ③: 승인 직전에 가지에 올린 커밋은 병합되지 않는다."""
    tid = submit("c4")
    push("member/bob/c4", {"early.py": "1\n"}, base="member/bob/c4")
    check("승인 누르기 전에 올린 새 커밋: 거부", "가지가 바뀌었다" in refused(tid) and L.read_file("early.py") is None)
    tid = submit("c4b")
    before_merge(lambda: push("member/bob/c4b", {"late.py": "1\n"}, base="member/bob/c4b"))
    why = refused(tid)
    check(f"가지 확인 뒤 병합 전에 올린 커밋: 본 커밋만 들어간다 {why}", not why and state(tid) == "approved"
          and L.read_file("src/c4b.py") == b"1\n" and L.read_file("late.py") is None and L.read_file("late.py", "member/bob/c4b") == b"1\n")


def forced_push():
    """시험 5: 강제 push로 본 커밋이 사라지면 병합하지 않는다."""
    tid = submit("c5")
    main = L.branch_sha("main")
    before_merge(lambda: push("member/bob/c5", {"swap.py": "1\n"}))
    check("강제 push: RoomError · main 그대로 · 행 submitted", "가지가 바뀌었다" in refused(tid) and L.branch_sha("main") == main and state(tid) == "submitted")
    reject(tid)


def idempotent_by_sha():
    """시험 6: 멱등 검사는 가지 끝이 아니라 본 커밋 기준이다."""
    push("member/bob/i1", {"i1.txt": "1\n"})
    n, sha = L.open_pr("member/bob/i1", "i1", ""), L.branch_sha("member/bob/i1")
    L.merge_pr(n, sha)
    main = L.branch_sha("main")
    L.merge_pr(n, sha)
    check("본 커밋이 이미 main에 있으면 성공하고 main 그대로", L.branch_sha("main") == main and L.pr_state(n) == "merged")
    push("member/bob/i2", {"i2.txt": "2\n"})
    n2, sha2 = L.open_pr("member/bob/i2", "i2", ""), L.branch_sha("member/bob/i2")
    L.put_file("docs/fetch.txt", b"f")  # 작업 사본이 본 커밋을 받아 둔다
    G("fetch", "-q", "origin")
    G("push", "-qf", "origin", "origin/main:refs/heads/member/bob/i2")  # 가지 끝만 main의 조상이 된다
    L.merge_pr(n2, sha2)
    check("가지 끝만 main 조상이면 병합 없이 '병합됨'으로 두지 않고 본 커밋을 병합한다", L.read_file("i2.txt") == b"2\n")


def plan_conflict():
    """시험 8: 계획 제안의 병합 충돌은 반려가 아니라 다시 승인하게 한다."""
    tid, _, _ = propose("p8", "- [p8] 일 8\n")
    real = L.merge_pr

    def conflict(*a):
        raise MergeConflict("충돌", [PLAN])

    L.merge_pr = conflict
    try:
        why = refused(tid)
    finally:
        L.merge_pr = real
    check("계획 가지의 MergeConflict: RoomError(다시 승인) · 행 submitted", "다시 승인" in why and state(tid) == "submitted")
    reject(tid)


def watch_waits_for_approval():
    """시험 9: 계획 승인의 병합부터 일 목록 갱신까지 main_watch가 끼지 않는다."""
    tid, _, _ = propose("p9", "- [p9] 일 9\n")
    real, got, blocked = L.merge_pr, [], []
    th = threading.Thread(target=lambda: got.append(r.main_watch()), daemon=True)

    def watched(*a):
        L.merge_pr = real
        real(*a)
        th.start()
        th.join(2)
        blocked.append(th.is_alive())

    L.merge_pr = watched
    approve(tid)
    th.join(30)
    with r._db() as db:
        waits = db.execute(f"SELECT COUNT(*) FROM tasks WHERE {r.PLAN_WAIT}").fetchone()[0]
        events = db.execute("SELECT COUNT(*) FROM events WHERE kind='plan_wait'").fetchone()[0]
    check("main_watch는 승인이 끝날 때까지 기다리고, 승인 대기 행 · plan_wait 사건이 없다", blocked == [True] and got == [{"skip": True}] and not waits and not events)


def docbox_waits():
    """시험 10: 문서함의 작업문서 · 지시서 올리기는 계획 잠금을 기다린다."""
    data = "잠금 시험".encode()
    th = threading.Thread(target=server._plan_put, args=(DOC, data), daemon=True)
    with r._plan_lock:
        th.start()
        th.join(2)
        held = th.is_alive() and L.read_file(DOC) != data
    th.join(30)
    check("작업문서 올리기가 _plan_lock을 기다린 뒤 들어간다", held and L.read_file(DOC) == data)


def no_common_ancestor():
    """시험 12: 공통 조상이 없으면 거부한다."""
    tid, _, _ = propose("p12", "- [p12] 일 12\n")
    G("checkout", "-q", "--orphan", "member/bob/orphan")
    G("commit", "-qm", "뿌리 없는 커밋")
    G("push", "-qf", "origin", "member/bob/orphan")
    with r._db() as db:
        db.execute("UPDATE tasks SET branch='member/bob/orphan', sha=? WHERE id=?", (L.branch_sha("member/bob/orphan"), tid))
    main = L.branch_sha("main")
    check("공통 조상 없음: RoomError · main 그대로", "merge-base" in refused(tid) and L.branch_sha("main") == main and state(tid) == "submitted")
    reject(tid)


def during_file_check(branch, other):
    """다음 pr_files 1번 동안만 가지 끝을 other 커밋으로 옮겼다가 되돌린다: 파일 검사와 push의 순서를 고정한다."""
    real, keep = L.pr_files, L.branch_sha(branch)

    def hooked(*a):
        L.pr_files = real
        G("push", "-qf", "origin", f"{other}:refs/heads/{branch}")
        try:
            return real(*a)
        finally:
            G("push", "-qf", "origin", f"{keep}:refs/heads/{branch}")

    L.pr_files = hooked


def two_commits(branch, hidden, shown):
    """shown만 담은 커밋을 만든 뒤, 가지 끝은 hidden까지 담은 커밋으로 둔다. -> shown만 담은 커밋 번호"""
    push(branch, shown)
    other = L.branch_sha(branch)
    push(branch, {**shown, **hidden})
    return other


def risky_of(tid):
    with r._db() as db:
        return db.execute("SELECT risky FROM tasks WHERE id=?", (tid,)).fetchone()[0] or ""


def refused_call(fn, *a):
    try:
        fn(*a)
    except RoomError as e:
        return str(e)
    return ""


def submit_hidden(name, hidden):
    """hidden 파일을 담은 커밋을 제출하되, 파일 검사 동안만 가지 끝에서 hidden을 뺀다. -> (일 번호, 거부 이유)"""
    branch = f"member/bob/{name}"
    tid = r.task_create(OW, name)["id"]
    r.task_claim(BOB, tid)
    during_file_check(branch, two_commits(branch, {hidden: "{}\n"}, {f"src/{name}.py": "1\n"}))
    return tid, refused_call(r.task_submit, BOB, tid, branch, "끝")


def submit_files_by_sha():
    """제출의 파일 검사와 보호 목록 다시 세기는 가지 끝이 아니라 저장하는 커밋을 본다."""
    hidden = ".claude/settings.json"
    tid, why = submit_hidden("f1", hidden)
    check(f"검사 중 가지가 움직여도 저장 커밋의 보호 파일이 목록에 남는다 {why}", not why and hidden in risky_of(tid))
    G("push", "-qf", "origin", "origin/main:refs/heads/member/bob/f1")
    r._risky_refresh()
    check("보호 파일 목록을 다시 셀 때도 저장 커밋을 본다", hidden in risky_of(tid))
    reject(tid)
    tid, why = submit_hidden("f2", PLAN)
    check("검사 중 가지가 움직여도 계획 파일을 바꾼 커밋은 제출을 거부한다", "계획 파일" in why and state(tid) == "claimed")


def propose_files_by_sha():
    """제안의 '계획 파일만' 검사는 저장하는 커밋을 본다."""
    text = plan_now() + "- [f3] 일 f3\n"
    during_file_check("member/bob/f3", two_commits("member/bob/f3", {"src/f3.py": "1\n"}, {PLAN: text}))
    check("검사 중 가지가 움직여도 계획 밖 파일을 담은 커밋은 제안을 거부한다", "계획 파일만" in refused_call(r.plan_propose, BOB, "member/bob/f3", "f3"))


def approve_files_by_sha():
    """승인의 '계획 파일만' 검사는 병합할 커밋을 본다."""
    tid, _, text = propose("f4", "- [f4] 일 f4\n")
    shown = L.branch_sha("member/bob/f4")
    push("member/bob/f4", {PLAN: text, "src/f4.py": "1\n"})
    with r._db() as db:  # 제안 때 검사를 빠져나간 행
        db.execute("UPDATE tasks SET sha=? WHERE id=?", (L.branch_sha("member/bob/f4"), tid))
    during_file_check("member/bob/f4", shown)
    main = L.branch_sha("main")
    check("검사 중 가지가 움직여도 계획 밖 파일을 담은 커밋은 승인하지 않는다", "계획 파일만" in refused(tid) and L.branch_sha("main") == main)
    reject(tid)


for case in (moved_main_outside_plan,
             lambda: moved_plan_file("p2", lambda: L.put_file(DOC, "main에서 고침".encode()), DOC),
             lambda: moved_plan_file("p3", lambda: r.plan_upload(plan_now() + "- [up] 올린 일\n",
                                                                 lambda: L.put_file(PLAN, (plan_now() + "- [up] 올린 일\n").encode())), PLAN),
             pushed_after_review, forced_push, idempotent_by_sha, plan_conflict, watch_waits_for_approval, docbox_waits, no_common_ancestor,
             submit_files_by_sha, propose_files_by_sha, approve_files_by_sha):
    try:
        case()
    except Exception as e:  # 한 경우의 예외가 남은 경우를 가리지 않게 모은다
        check(f"{getattr(case, '__name__', '계획 파일 변경')}: 예외 {type(e).__name__}: {e}", False)
if failed:
    raise SystemExit(f"FAIL {len(failed)}개")
print("OK: 계획 변경 승인 검사 통과")
