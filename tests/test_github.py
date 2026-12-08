"""github_client 검사: 가짜 GitHub 서버(이 PC 안)로 모든 메서드를 확인한다. 실행: python test_github.py
진짜 GitHub 시험은 G5(임시 저장소 + 두 번째 계정)에서 따로 한다."""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from beot.github_client import GitHub, GitError

S = {"calls": [], "refs": {"main": "m1", "member/bob/x": "s1"}, "pulls": {}, "files": [], "rulesets": [], "collab": set(),
     "invites": [], "comments": [], "contents": {}, "behind": 0, "objs": {}, "rate": False, "merge_fail": False, "private": False, "admin": True, "merge_ok": True,
     "merge_code": 405, "merge_body": None, "on_merge": None, "compare": {}, "trees": {}}
R = "/repos/o/r"


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, data=None, headers=None):
        raw = json.dumps(data).encode() if data is not None else b""
        self.send_response(code)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _handle(self, method):
        path, _, query = self.path.partition("?")
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"null")
        S["calls"].append((method, path, self.headers.get("Authorization"), self.headers.get("X-GitHub-Api-Version")))
        if S["rate"]:
            return self._send(403, {"message": "API rate limit exceeded"}, {"x-ratelimit-remaining": "0"})
        q = dict(p.split("=") for p in query.split("&") if p)
        if (method, path) == ("GET", R):
            return self._send(200, {"default_branch": "main", "private": S["private"], "allow_merge_commit": S["merge_ok"], "permissions": {"admin": S["admin"]}})
        m = re.fullmatch(R + r"/git/ref/heads/(.+)", path)
        if m and method == "GET":
            sha = S["refs"].get(m.group(1))
            return self._send(200, {"object": {"sha": sha}}) if sha else self._send(404, {"message": "Not Found"})
        if (method, path) == ("GET", R + "/branches/main"):
            return self._send(200, {"name": "main"})
        if (method, path) == ("POST", R + "/pulls"):
            n = len(S["pulls"]) + 1
            S["pulls"][n] = {"state": "open", "merged": False, "head": body["head"], "base": body["base"]}
            return self._send(201, {"number": n})
        m = re.fullmatch(R + r"/pulls/(\d+)(/files|/merge)?", path)
        if m:
            n, sub = int(m.group(1)), m.group(2)
            pr = S["pulls"].get(n)
            if not pr:
                return self._send(404, {"message": "Not Found"})
            if not sub and method == "GET":  # 진짜 API의 head는 {ref, sha}다. 병합된 PR의 sha는 병합한 때의 값이다
                return self._send(200, {**pr, "head": {"ref": pr["head"], "sha": pr.get("sha") or S["refs"].get(pr["head"])}})
            if sub == "/files":  # 서버가 쪽 크기를 30으로 줄여도 끝까지 읽는지 본다
                page = int(q.get("page", 1))
                return self._send(200, S["files"][(page - 1) * 30: page * 30])
            if sub == "/merge" and method == "PUT":
                S["merge_body"] = body
                if S["on_merge"]:
                    S["on_merge"](pr)
                if S["merge_fail"] or S["on_merge"] or body.get("sha") != S["refs"].get(pr["head"]):
                    return self._send(S["merge_code"], {"message": "Pull Request is not mergeable"})
                pr["state"], pr["merged"], pr["sha"] = "closed", True, body["sha"]
                return self._send(200, {"merged": True})
        m = re.fullmatch(R + r"/issues/(\d+)/comments", path)
        if m and method == "POST":
            S["comments"].append((int(m.group(1)), body["body"]))
            return self._send(201, {})
        m = re.fullmatch(r"/users/([^/]+)", path)
        if m and method == "GET":  # 없는 계정은 404(초대 전에 확인한다)
            return self._send(404, {"message": "Not Found"}) if m.group(1) == "no-such-user-1103" else self._send(200, {"login": m.group(1)})
        m = re.fullmatch(R + r"/collaborators/([^/]+)", path)
        if m:
            u = m.group(1)
            if method == "PUT":
                if u == "refused-422":  # 조직 저장소의 주인 등, GitHub가 초대를 거부하는 경우
                    return self._send(422, {"message": "Validation Failed"})
                S["collab"].add(u)
                S["invites"].append({"id": len(S["invites"]) + 100, "invitee": {"login": u}})
                return self._send(201, {})
            if method == "DELETE":
                hit = next((c for c in S["collab"] if c.lower() == u.lower()), None)  # 실제 GitHub는 사용자 이름의 대소문자를 구분하지 않는다
                if hit:
                    S["collab"].discard(hit)
                    return self._send(204)
                return self._send(404, {"message": "Not Found"})
        if (method, path) == ("GET", R + "/invitations"):
            return self._send(200, S["invites"])
        m = re.fullmatch(R + r"/invitations/(\d+)", path)
        if m and method == "DELETE":
            S["invites"] = [i for i in S["invites"] if i["id"] != int(m.group(1))]
            return self._send(204)
        m = re.fullmatch(R + r"/contents/(.+)", path)  # M6: 파일 읽기(ref별)
        if m and method == "GET":
            import base64, urllib.parse  # noqa: E401
            key = (urllib.parse.unquote(q.get("ref", "main")), urllib.parse.unquote(m.group(1)))
            if key not in S["contents"]:
                return self._send(404, {"message": "Not Found"})
            return self._send(200, {"type": "file", "encoding": "base64", "content": base64.b64encode(S["contents"][key]).decode()})
        if re.fullmatch(R + r"/compare/.+", path) and method == "GET":
            return self._send(200, S["compare"].get(path.rsplit("...", 1)[1]) or {"behind_by": S["behind"], "files": [], "merge_base_commit": {"sha": "m0"}})
        m = re.fullmatch(R + r"/git/(blobs|trees|commits|refs)(?:/(\w+))?", path)
        if m and method == "GET" and m.group(1) == "trees":
            return self._send(200, S["trees"][m.group(2)])
        if m and method == "GET" and m.group(1) == "commits":
            return self._send(200, {"sha": m.group(2), "tree": {"sha": "t-" + m.group(2)}})
        if m and method == "POST":
            sha = f"{m.group(1)}{len(S['objs']) + 1}"
            S["objs"][sha] = (m.group(1), body)
            if m.group(1) == "refs":
                S["refs"][body["ref"][len("refs/heads/"):]] = body["sha"]
            return self._send(201, {"sha": sha, "ref": body.get("ref")})
        m = re.fullmatch(R + r"/pulls/(\d+)", path)
        if m and method == "PATCH":
            S["pulls"][int(m.group(1))]["state"] = body["state"]
            return self._send(200, {})
        if (method, path) == ("GET", R + "/rulesets"):
            return self._send(200, S["rulesets"])
        if (method, path) == ("POST", R + "/rulesets"):
            S["rulesets"].append({"id": len(S["rulesets"]) + 1, **body})
            return self._send(201, {})
        m = re.fullmatch(R + r"/rulesets/(\d+)", path)
        if m and method == "PUT":
            i = int(m.group(1)) - 1
            S["rulesets"][i] = {"id": i + 1, **body}
            return self._send(200, {})
        self._send(404, {"message": f"fake: {method} {path}"})

    do_GET = lambda self: self._handle("GET")
    do_POST = lambda self: self._handle("POST")
    do_PUT = lambda self: self._handle("PUT")
    do_DELETE = lambda self: self._handle("DELETE")
    do_PATCH = lambda self: self._handle("PATCH")


srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
gh = GitHub("o/r", "TESTTOKEN", f"http://127.0.0.1:{srv.server_port}")


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


kind = []  # 마지막으로 난 GitError의 종류(MergeConflict를 가른다)


def raises(fn, *a):
    try:
        fn(*a)
    except GitError as e:
        kind[:] = [type(e).__name__]
        return str(e)
    raise SystemExit(f"GitError가 나야 하는데 통과했다: {fn.__name__} {a}")


# 이름 검사
raises(GitHub, "no-slash", "t"); raises(GitHub, "o/r; rm -rf", "t"); raises(GitHub, "../x/y", "t")
check("저장소 이름 형식을 검사한다", True)
# 가지·PR
check("가지가 있으면 sha, 없으면 None", gh.branch_sha("member/bob/x") == "s1" and gh.branch_sha("member/bob/none") is None)
n = gh.open_pr("member/bob/x", "[#1] t", "요약")
check("PR을 기본 가지(main) 기준으로 연다", n == 1 and S["pulls"][1]["base"] == "main" and S["pulls"][1]["head"] == "member/bob/x")
check("요청마다 토큰과 API 버전 헤더를 보낸다", all(c[2] == "Bearer TESTTOKEN" and c[3] == "2022-11-28" for c in S["calls"]))
S["files"] = [{"filename": f"f{i}.txt"} for i in range(1, 71)] + [{"filename": "zzz/.claude/settings.json", "previous_filename": "old/CLAUDE.md"}]
# pr_files는 PR 끝이 아니라 커밋 sha를 본다. PR의 파일 목록(S["files"])은 병합된 PR에서만 쓴다
H, B = "a" * 40, "b" * 40
S["compare"][H] = {"merge_base_commit": {"sha": B}, "files": [{"filename": "new.md", "previous_filename": "old.md"}, {"filename": "x.py"}]}
check("pr_files: compare(기본 가지...sha)의 파일과 옛 이름을 준다(PR 파일 목록이 아니다)", gh.pr_files(1, H) == ["new.md", "old.md", "x.py"])
blob = lambda path, sha: {"path": path, "mode": "100644", "type": "blob", "sha": sha}  # noqa: E731
S["compare"][H] = {"merge_base_commit": {"sha": B}, "files": [{"filename": f"f{i}"} for i in range(300)]}
S["trees"][B] = {"truncated": False, "tree": [blob("same", "1"), blob("gone", "2"), blob("edit", "3"), {"path": "d", "mode": "040000", "type": "tree", "sha": "4"}]}
S["trees"][H] = {"truncated": False, "tree": [blob("same", "1"), blob("edit", "5"), blob(".claude/x", "6")]}
check("pr_files: compare가 300개에서 잘리면 두 트리를 비교해 뒤의 보호 파일도 찾는다", gh.pr_files(1, H) == [".claude/x", "edit", "gone"])
S["trees"][H]["truncated"] = True
check("pr_files: 트리가 잘리면 GitError", "전부 확인하지 못했다" in raises(gh.pr_files, 1, H))
S["compare"][H] = {"merge_base_commit": {"sha": H}, "files": []}
check("pr_files: sha가 이미 main에 있고 PR이 병합 전이면 빈 목록", gh.pr_files(1, H) == [])
S["pulls"][1].update(merged=True, sha=H)
names = gh.pr_files(1, H)
check("병합된 PR: 파일 목록을 쪽이 여러 개여도 끝까지 읽고 옛 이름도 포함한다(72개, 쪽 크기 30)", len(names) == 72 and "zzz/.claude/settings.json" in names and "old/CLAUDE.md" in names)
S["pulls"][1]["sha"] = B
check("pr_files: 병합된 PR의 끝이 sha가 아니면 GitError", "가지가 바뀌었다" in raises(gh.pr_files, 1, H))
check("pr_files: 커밋 번호가 아닌 값은 거부", raises(gh.pr_files, 1, "member/bob/x") and raises(gh.pr_files, 1, None))
S["pulls"][1].update(merged=False, sha=None)
check("상태: 열림 → 병합", gh.pr_state(1) == "open" and not gh.pr_merged(1))
gh.merge_pr(1, "s1")
check("병합하면 merged, PUT 본문에 본 커밋 sha를 넣는다", gh.pr_state(1) == "merged" and gh.pr_merged(1) and S["merge_body"] == {"merge_method": "merge", "sha": "s1"})
check("merge_base: compare의 merge_base_commit", gh.merge_base("s1") == "m0")
# M6 묶음 1: 파일 읽기 · main 포함 · 닫기 · 커밋 만들기
S["contents"][("main", "벗/계획서.md")] = "# 계획\n".encode()
S["contents"][("member/bob/plan-x", "벗/계획서.md")] = b"branch"
check("read_file: 기본 가지 · ref · 없음은 None", gh.read_file("벗/계획서.md") == "# 계획\n".encode() and gh.read_file("벗/계획서.md", "member/bob/plan-x") == b"branch"
      and gh.read_file("없음.md") is None)
S["behind"] = 0
_c1 = gh.contains_main("member/bob/x")
S["behind"] = 2
check("contains_main: behind_by 0이면 True, 아니면 False", _c1 is True and gh.contains_main("member/bob/x") is False)
_n2 = gh.open_pr("member/bob/x", "t2", "b")
gh.close_pr(_n2)
check("close_pr: PR이 닫힌다", gh.pr_state(_n2) == "closed")
_sha = gh.commit_files("member/alice/beot-migrate", {"벗/계획서.md": b"a", "벗/지시서.md": b"b"}, "옮기기")
_tree = next(b for k, b in S["objs"].values() if k == "trees")
check("commit_files: 새 가지가 그 커밋을 가리키고 트리에 파일 2개, 부모는 main", S["refs"]["member/alice/beot-migrate"] == _sha and len(_tree["tree"]) == 2
      and S["objs"][_sha][1]["parents"] == ["m1"] and _tree["base_tree"] == "t-m1")
before = len([c for c in S["calls"] if c[0] == "PUT" and c[1].endswith("/merge")])
gh.merge_pr(1, "s1")
check("이미 병합됐으면 다시 병합 요청을 보내지 않는다(멱등)", len([c for c in S["calls"] if c[0] == "PUT" and c[1].endswith("/merge")]) == before)
n2 = gh.open_pr("member/bob/x", "t2", "")
S["merge_fail"] = True
msg = raises(gh.merge_pr, n2, "s1")
check("405이고 PR 끝이 그대로면 MergeConflict이고 GitHub의 이유가 들어 있다", "not mergeable" in msg and kind == ["MergeConflict"] and gh.pr_state(n2) == "open")
S["merge_fail"] = False
S["refs"]["member/bob/x"], S["merge_code"] = "s2", 409  # 승인자가 본 s1 뒤에 새 커밋이 올라왔다
msg = raises(gh.merge_pr, n2, "s1")
check("409이고 PR 끝이 다르면 '가지가 바뀌었다' GitError(충돌 아님)", "가지가 바뀌었다" in msg and kind == ["GitError"] and gh.pr_state(n2) == "open")
n3 = gh.open_pr("member/bob/x", "t3", "")
S["on_merge"] = lambda pr: pr.update(state="closed", merged=True, sha="s2")  # 실패 직전 GitHub 화면에서 새 끝(s2)이 병합됐다
msg = raises(gh.merge_pr, n3, "s1")
check("실패 뒤 재확인: 병합됐어도 끝이 본 커밋이 아니면 GitError", "가지가 바뀌었다" in msg)
S["on_merge"] = None
before = len([c for c in S["calls"] if c[0] == "PUT" and c[1].endswith("/merge")])
msg = raises(gh.merge_pr, n3, "s1")
check("처음 확인: 이미 병합된 PR의 끝이 본 커밋이 아니면 GitError(PUT 없음)",
      "가지가 바뀌었다" in msg and len([c for c in S["calls"] if c[0] == "PUT" and c[1].endswith("/merge")]) == before)
S["refs"]["member/bob/x"], S["merge_code"] = "s1", 405
S["pulls"][n2]["state"] = "closed"
check("GitHub 화면에서 닫힌 PR은 closed로 보인다", gh.pr_state(n2) == "closed")
gh.comment(1, "반려: 사유")
check("댓글", S["comments"] == [(1, "반려: 사유")])
# 협업자
gh.ensure_member("bob", "BobHub")
try:
    gh.ensure_member("x", "no-such-user-1103")
    raise SystemExit("없는 GitHub 사용자는 거부해야 한다")
except GitError as e:
    assert "no-such-user-1103" in str(e) and "사용자가 없다" in str(e), e
assert "no-such-user-1103" not in S["collab"], "없는 사용자에게는 초대를 보내지 않는다"
check("초대는 GitHub 사용자 이름으로 보낸다", "BobHub" in S["collab"])
n_calls = len(S["calls"])
msg = raises(gh.ensure_member, "bob", "O")
check("발견 22: 저장소 주인과 같은 이름(대소문자 무시)은 요청 없이 한국어로 거부한다", "리더 본인" in msg and len(S["calls"]) == n_calls)
msg = raises(gh.ensure_member, "bob", "refused-422")
check("발견 22: 초대 PUT의 422는 한국어 안내", "거부했다(422)" in msg and "refused-422" not in S["collab"])
gh.ensure_member("carol")
check("GitHub 이름이 없으면 프로젝트 이름을 쓴다", "carol" in S["collab"])
raises(gh.ensure_member, "bob", "bad name"); raises(gh.ensure_member, "bob", "a/b"); raises(gh.ensure_member, "bob", "-x"); raises(gh.ensure_member, "bob", "x" * 40)
check("잘못된 GitHub 사용자 이름은 거부한다", True)
gh.remove_member("bob", "bobhub")
check("내보내면 협업자와 대기 중인 초대(대소문자 무시)를 모두 지운다", "BobHub" not in S["collab"] and not any(i["invitee"]["login"] == "BobHub" for i in S["invites"]))
gh.remove_member("nobody", "nobody")
check("협업자가 아닌 사람을 내보내도 오류가 아니다(404 허용)", True)
# 규칙 세트
gh.ensure_base()
names = sorted(r["name"] for r in S["rulesets"])
check("규칙 세트 2개를 만든다", names == ["beot-main-pr-only", "beot-only-member-branches"])
rs = {r["name"]: r for r in S["rulesets"]}
check("① 기본 가지: PR 필수·강제 push 금지·삭제 금지, 우회는 관리자의 PR 병합만",
      rs["beot-main-pr-only"]["conditions"]["ref_name"]["include"] == ["~DEFAULT_BRANCH"]
      and {x["type"] for x in rs["beot-main-pr-only"]["rules"]} == {"pull_request", "non_fast_forward", "deletion"}
      and rs["beot-main-pr-only"]["bypass_actors"] == [{"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "pull_request"}])
check("② member/**/* 밖의 모든 가지는 만들기·바꾸기·삭제 금지(패턴 member/**/*)",
      rs["beot-only-member-branches"]["conditions"]["ref_name"] == {"include": ["~ALL"], "exclude": ["refs/heads/member/**/*"]}
      and {x["type"] for x in rs["beot-only-member-branches"]["rules"]} == {"creation", "update", "deletion"})
gh.ensure_base()
check("다시 실행하면 새로 만들지 않고 갱신한다(멱등)", len(S["rulesets"]) == 2)
# 리더 준비 점검
check("점검: 정상이면 문제 없음", gh.check_setup() == [])
S["private"] = True; S["admin"] = False
p = gh.check_setup()
check("점검: 비공개 저장소·관리자 권한 없음을 알려 준다", any("비공개" in x for x in p) and any("관리자" in x for x in p))
S["private"] = False; S["admin"] = True
S["merge_ok"] = False
check("점검: 병합 커밋 허용이 꺼져 있으면 알려 준다", any("merge commits" in x for x in gh.check_setup()))
S["merge_ok"] = True
# 속도 제한
S["rate"] = True
check("속도 제한은 사람이 읽는 문장으로 바뀐다", "속도 제한" in raises(gh.branch_sha, "main"))
S["rate"] = False
# 연결 실패
dead = GitHub("o/r", "t", "http://127.0.0.1:1")
check("연결 실패는 GitError", "연결 실패" in raises(dead.branch_sha, "main"))
# setup-git(GitHub 방식) 명령을 진짜로 실행한다: 점검 통과 시 규칙 세트를 만들고, 점검 실패 시 아무것도 만들지 않는다
import os
import subprocess
import sys
import tempfile
def setup_git():
    env = {k: v for k, v in os.environ.items() if not k.startswith("ROOM_")}
    env.update(PYTHONUTF8="1", ROOM_DB=os.path.join(tempfile.mkdtemp(), "x.db"), ROOM_GIT="github", ROOM_GITHUB_REPO="o/r",
               ROOM_GITHUB_TOKEN="TESTTOKEN", ROOM_GITHUB_API=f"http://127.0.0.1:{srv.server_port}")
    return subprocess.run([sys.executable, "-m", "beot", "server", "setup-git"], capture_output=True, text=True, encoding="utf-8", env=env)
S["rulesets"] = []
r = setup_git()
check("setup-git: 점검을 통과하면 규칙 세트 2개를 만들고 알린다", r.returncode == 0 and len(S["rulesets"]) == 2 and "규칙 세트 2개" in r.stdout)
S["rulesets"] = []; S["private"] = True; S["merge_ok"] = False
r = setup_git()
check("setup-git: 비공개 저장소와 병합 커밋 꺼짐이면 규칙 세트를 만들지 않고 이유를 알린다",
      r.returncode != 0 and S["rulesets"] == [] and "비공개" in r.stderr and "merge commits" in r.stderr)
S["private"] = False; S["merge_ok"] = True
r = setup_git(); r2 = setup_git()
check("setup-git: 두 번 실행해도 규칙 세트는 2개다(멱등)", r.returncode == 0 and r2.returncode == 0 and len(S["rulesets"]) == 2)
print("OK: github_client 검사 통과")
