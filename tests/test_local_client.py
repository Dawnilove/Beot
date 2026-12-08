"""local_client 검사: 임시 폴더의 진짜 git으로 모든 메서드를 확인한다. 실행: python test_local_client.py"""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)
import os
import subprocess
import tempfile

from beot.local_client import GitError, Local, risky_name


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


def raises(fn, *a):
    try:
        fn(*a)
    except GitError:
        return True
    return False


tmp = tempfile.mkdtemp()
L = Local(os.path.join(tmp, "room"), os.path.join(tmp, "state", "prs.json"))
IDENT = ["-c", "user.name=T", "-c", "user.email=t@t"]


def member_work(name="clone"):
    """팀원 PC 역할: 원본을 받은 사본."""
    d = os.path.join(tmp, name)
    subprocess.run(["git", "clone", "-q", L.origin, d], check=True)
    return d


def commit_push(d, branch, files, base="main", rm=(), mv=()):
    """base에서 가지를 따서 파일을 바꾸고 push한다. files: {이름: 내용}"""
    g = lambda *a: subprocess.run(["git", *IDENT, *a], cwd=d, check=True, capture_output=True)
    g("fetch", "-q", "origin")
    g("checkout", "-q", "-B", branch, f"origin/{base}")
    for src, dst in mv:
        g("mv", src, dst)
    for f in rm:
        g("rm", "-q", f)
    for n, c in files.items():
        with open(os.path.join(d, n), "w", encoding="utf-8") as fh:
            fh.write(c)
        g("add", n)
    g("commit", "-q", "-m", "작업")
    g("push", "-q", "origin", f"{branch}:{branch}")


# --- 저장소 만들기 ---
L.ensure_base()
sha0 = L.branch_sha("main")
check("ensure_base: main이 생긴다", bool(sha0))
L.ensure_base()
check("ensure_base: 두 번 불러도 main이 그대로다(멱등)", L.branch_sha("main") == sha0)

# --- 가지·diff ---
w = member_work()
commit_push(w, "member/bob/a", {"a.txt": "안녕", "한글.txt": "x"})
check("branch_sha: 올린 가지는 sha, 없는 가지는 None", len(L.branch_sha("member/bob/a")) == 40 and L.branch_sha("member/bob/none") is None)
n1 = L.open_pr("member/bob/a", "첫 제출", "본문")
check("open_pr: 번호는 1부터", n1 == 1)
check("pr_files: 바뀐 파일(한글 이름 포함)", sorted(L.pr_files(n1, L.branch_sha("member/bob/a"))) == ["a.txt", "한글.txt"])
check("pr_merged: 병합 전에는 False", L.pr_merged(n1) is False)

# --- 병합 ---
s1 = L.branch_sha("member/bob/a")
L.merge_pr(n1, s1)
check("merge_pr: 병합 뒤 pr_merged가 True", L.pr_merged(n1) is True)
main1 = L.branch_sha("main")
L.merge_pr(n1, s1)
check("merge_pr: 이미 병합이면 성공하고 main이 그대로다(멱등)", L.branch_sha("main") == main1)
L.comment(n1, "승인")
check("comment: 기록된다", "승인" in open(L.state_path, encoding="utf-8").read())

# --- 이름 바꾸기 ---
commit_push(w, "member/bob/b", {}, mv=[("a.txt", "c.txt")])
n2 = L.open_pr("member/bob/b", "이름 바꾸기", "")
check("pr_files: 이름이 바뀐 파일은 옛 이름도", sorted(L.pr_files(n2, L.branch_sha("member/bob/b"))) == ["a.txt", "c.txt"] and n2 == 2)

# --- 충돌: 같은 파일을 서로 다르게 고친 두 가지 ---
commit_push(w, "member/bob/x1", {"z.txt": "하나"})
commit_push(w, "member/bob/x2", {"z.txt": "둘"})
n3, n4 = L.open_pr("member/bob/x1", "x1", ""), L.open_pr("member/bob/x2", "x2", "")
L.merge_pr(n3, L.branch_sha("member/bob/x1"))
main2 = L.branch_sha("main")
s4 = L.branch_sha("member/bob/x2")
check("merge_pr: 충돌하면 GitError", raises(L.merge_pr, n4, s4))
try:
    L.merge_pr(n4, s4)
except Exception as e:
    check("merge_pr: 충돌은 MergeConflict이고 충돌한 파일 이름을 담는다", type(e).__name__ == "MergeConflict" and e.files == ["z.txt"])
check("merge_pr: 충돌 뒤 main이 그대로다", L.branch_sha("main") == main2 and not L.pr_merged(n4))
status = subprocess.run(["git", "status", "--porcelain"], cwd=L.work, capture_output=True, text=True).stdout
check("merge_pr: 충돌 뒤 작업 사본이 깨끗하다", status.strip() == "")
check("merge_pr: 충돌 뒤 다른 제출은 병합된다", (L.merge_pr(n2, L.branch_sha("member/bob/b")), L.pr_merged(n2))[1] is True)

# --- 입력 검사 ---
for bad in ["main", "--upload-pack=x", "member/bob", "member//a", "member/bob/../a", "member/-x/a", "other/bob/a", "member/bob/a b", "member/bob/a.lock", ""]:
    if not raises(L.open_pr, bad, "t", ""):
        raise SystemExit(f"FAIL 잘못된 가지 이름 거부: {bad!r}")
print("PASS 잘못된 가지 이름 거부")
check("open_pr: 없는 가지는 거부", raises(L.open_pr, "member/bob/nope", "t", ""))
check("없는 제출 번호는 GitError", raises(L.pr_files, 99, s1) and raises(L.merge_pr, 99, s1))
check("pr_files: 커밋 번호가 아닌 값은 거부(가지 이름이면 끝을 보게 된다)", raises(L.pr_files, n4, "member/bob/x2") and raises(L.pr_files, n4, None))
check("merge_pr · merge_base: 커밋 번호가 아닌 값은 거부(가지 이름이면 끝을 병합하게 된다)", raises(L.merge_pr, n4, "member/bob/x2") and raises(L.merge_base, "member/bob/x2"))
check("merge_base: main과 갈라진 지점(x2는 첫 병합 뒤의 main에서 땄다)", L.merge_base(s4) == main1)

# --- 파일 검사 ---
check("risky_name: .env·키 파일", all(map(risky_name, [".env", "a/.env.local", "k.pem", "d/id_rsa", "x.KEY"])) and not any(map(risky_name, ["a.txt", "envx", "keys.md"])))
big = "x" * 1000
commit_push(w, "member/bob/big", {"big.bin": big, "small.txt": "s"})
n5 = L.open_pr("member/bob/big", "큰 파일", "")
check("oversize_files: 한도 초과만 잡는다", L.oversize_files(n5, limit=500) == [("big.bin", 1000)] and L.oversize_files(n5) == [])

# --- 토큰 ---
tok = L.ensure_member("bob")
check("토큰: 발급 뒤 확인된다", L.verify_token("bob", tok) and not L.verify_token("bob", "틀림") and not L.verify_token("kim", tok))
check("토큰: 파일에는 해시만 있다", tok not in open(L.state_path, encoding="utf-8").read())
tok2 = L.ensure_member("bob")
check("토큰: 다시 발급하면 옛 토큰은 못 쓴다", tok2 != tok and not L.verify_token("bob", tok) and L.verify_token("bob", tok2))
L.remove_member("bob")
check("토큰: 폐기 뒤 못 쓴다", not L.verify_token("bob", tok2))
check("토큰: 잘못된 이름 거부", raises(L.ensure_member, "../x"))

# --- M6 묶음 1: read_file(ref) · put_files · contains_main · pr_state · close_pr ---
L.put_files({"벗/계획서.md": "# 계획\n".encode(), "벗/지시서.md": b"x"}, "옮기기")
check("put_files: 파일 2개가 커밋 1개로 들어간다", L.read_file("벗/계획서.md") == "# 계획\n".encode() and L.read_file("벗/지시서.md") == b"x"
      and subprocess.run(["git", "log", "-1", "--name-only", "--format=", "main"], cwd=L.origin, capture_output=True, text=True, encoding="utf-8").stdout.count("\n") == 2)
check("read_file: 없는 파일은 None", L.read_file("벗/없음.md") is None)
w6 = member_work("clone6")
commit_push(w6, "member/bob/plan-a", {"p.txt": "가지"})
check("read_file: ref로 가지 · 커밋 번호를 읽는다", L.read_file("p.txt", "member/bob/plan-a") == "가지".encode()
      and L.read_file("p.txt", L.branch_sha("member/bob/plan-a")) == "가지".encode() and L.read_file("p.txt") is None)
check("read_file: 이상한 ref는 GitError", raises(L.read_file, "p.txt", "--output=x"))
check("contains_main: main에서 딴 가지는 True", L.contains_main("member/bob/plan-a"))
L.put_file("main-new.txt", b"n")
check("contains_main: main이 앞서 나가면 False", not L.contains_main("member/bob/plan-a"))
n6 = L.open_pr("member/bob/plan-a", "t", "b")
check("pr_state: 열린 제출은 open", L.pr_state(n6) == "open")
L.close_pr(n6)
check("close_pr: 닫으면 closed", L.pr_state(n6) == "closed")
check("경로의 *는 글자 그대로: 벗/* 지우기는 실패하고 계획 파일이 남는다", raises(L.delete_file, "벗/*") and L.read_file("벗/계획서.md") is not None)

# --- git 없음 ---
old = os.environ["PATH"]
os.environ["PATH"] = tmp
try:
    check("git이 없으면 알기 쉬운 GitError", raises(Local(os.path.join(tmp, "r2"), os.path.join(tmp, "s2.json")).ensure_base))
finally:
    os.environ["PATH"] = old
print("OK: local_client 검사 통과")
