"""GitHub REST 호출. 표준 라이브러리만 쓴다. local_client.Local과 같은 메서드를 가져서 프로젝트 규칙(room.py)은 둘을 구별하지 않는다.
프로젝트 서버는 리더의 세밀한 개인 액세스 토큰(저장소 하나, Contents·Pull requests·Administration)으로 호출한다."""
import base64
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from .diff_view import Partial
from .git_error import BRANCH_CHANGED, GitError, MergeConflict

REPO_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*")
USER_RE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})")  # GitHub 사용자 이름 규칙
ADMIN_ROLE_ID = 5  # 저장소 역할 admin. 규칙 세트에서 리더 우회에 쓴다
RULESET_MAIN = "beot-main-pr-only"
RULESET_BRANCHES = "beot-only-member-branches"


def _q(s, safe=""):
    return urllib.parse.quote(s, safe=safe)


class GitHub:
    free_names = True  # 멤버 이름이 GitHub 이름과 달라도 된다(git_user가 따로 있다). 프로젝트 서버가 이름 바꾸기를 허용하는 표시
    def __init__(self, repo, token, api="https://api.github.com"):
        if not REPO_RE.fullmatch(repo or ""):
            raise GitError("저장소 이름은 소유자/이름 형식이어야 한다")
        self.repo, self.token, self.api = repo, token, api.rstrip("/")
        self._default = None

    def _req(self, method, path, body=None, ok=(200, 201, 204), timeout=20):
        req = urllib.request.Request(
            f"{self.api}{path}", method=method, data=None if body is None else json.dumps(body).encode(),
            headers={"Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github+json",
                     "X-GitHub-Api-Version": "2022-11-28", "Content-Type": "application/json", "User-Agent": "beot"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                status, raw, hdr = r.status, r.read(), r.headers
        except urllib.error.HTTPError as e:
            status, raw, hdr = e.code, e.read(), e.headers
        except urllib.error.URLError as e:
            raise GitError(f"GitHub 연결 실패: {e.reason}")
        try:
            data = json.loads(raw) if raw else None
        except ValueError:
            data = None
        if status not in ok:
            msg = (data or {}).get("message", "") if isinstance(data, dict) else ""
            if status in (403, 429) and (hdr.get("x-ratelimit-remaining") == "0" or "rate limit" in msg.lower()):
                raise GitError("GitHub 속도 제한에 걸렸다. 잠시 뒤에 다시 시도한다")
            raise GitError(f"GitHub {method} {path} -> {status}: {msg}")
        return status, data

    def default_branch(self):
        if not self._default:
            _, data = self._req("GET", f"/repos/{self.repo}")
            self._default = data["default_branch"]
        return self._default

    def branch_sha(self, branch):
        status, data = self._req("GET", f"/repos/{self.repo}/git/ref/heads/{_q(branch, '/')}", ok=(200, 404))
        return data["object"]["sha"] if status == 200 else None

    def open_pr(self, branch, title, body):
        _, data = self._req("POST", f"/repos/{self.repo}/pulls",
                            {"head": branch, "base": self.default_branch(), "title": title, "body": body})
        return data["number"]

    def pr_files(self, number, sha):
        """커밋 sha가 바꾼 파일 이름(이름이 바뀐 파일은 옛 이름도). PR 끝이 아니다: 검사와 push가 엇갈려도 저장 · 병합하는 커밋의 목록이다."""
        if not re.fullmatch(r"[0-9a-f]{40}", sha or ""):
            raise GitError("커밋 번호가 아니다")
        data, base = self._compare(sha)
        if base == sha:  # 이미 main에 있는 커밋은 비교가 비어 있다. 병합된 PR이면 병합 때 고정된 목록을 쓴다(밖 병합 · 병합 뒤 재승인)
            return self._listed_files(number) if self._merge_state(number, sha)[0] else []
        files = data.get("files")
        if files is None or len(files) >= 300:  # compare는 파일을 300개까지만 준다: 뒤에 둔 보호 파일이 빠지지 않게 트리 2개를 직접 비교한다
            old, new = self._tree(base), self._tree(sha)
            return sorted(p for p in old.keys() | new.keys() if old.get(p) != new.get(p))
        return [n for f in files for n in (f.get("filename"), f.get("previous_filename")) if n]

    def _tree(self, commit):
        """커밋의 {파일 경로: (모드, 객체 번호)}. 잘린 응답은 거부한다."""
        _, data = self._req("GET", f"/repos/{self.repo}/git/trees/{commit}?recursive=1")
        if data.get("truncated", True):
            raise GitError("저장소의 파일이 너무 많아 바뀐 파일을 전부 확인하지 못했다")
        return {e["path"]: (e["mode"], e["sha"]) for e in data["tree"] if e["type"] != "tree"}

    def _listed_files(self, number):
        """PR의 파일 목록 API. 빈 쪽이 나올 때까지 끝까지 읽는다:
        쪽 크기를 서버가 줄여도, 무해한 파일을 앞에 많이 둬서 뒤의 보호 파일을 가려도 놓치지 않는다."""
        names = []
        for page in range(1, 201):
            _, data = self._req("GET", f"/repos/{self.repo}/pulls/{number}/files?per_page=100&page={page}")
            if not data:
                return [n for n in names if n]
            for f in data:
                names += [f.get("filename") or "", f.get("previous_filename") or ""]
        raise GitError("PR의 변경 파일이 너무 많아 전부 확인하지 못했다")

    def pr_diff(self, number, sha=None):
        """바뀐 줄을 파일마다 [{name, old?, patch, nopatch}]로 준다(Local과 같은 모양). nopatch = GitHub가 patch를 주지 않았다(이진이거나 너무 크다).
        sha: 제출한 커밋. 주면 PR의 지금 끝이 아니라 compare(기본 가지...sha)로 만든다(보안 검토 2).
        shortcut: compare는 파일 300개까지만 준다. 그 이상이면 Partial로 알리고 사람이 PR 화면에서 본다. 큰 제출이 잦아지면 파일별로 더 읽는다."""
        row = lambda f: {"name": f.get("filename") or "", **({"old": f["previous_filename"]} if f.get("previous_filename") else {}),  # noqa: E731
                         "patch": f.get("patch") or "", "nopatch": "patch" not in f, "added": int(f.get("additions") or 0), "removed": int(f.get("deletions") or 0)}
        if sha and re.fullmatch(r"[0-9a-f]{40}", sha):
            _, data = self._req("GET", f"/repos/{self.repo}/compare/{_q(self.default_branch())}...{sha}")
            files = (data or {}).get("files")
            rows = [row(f) for f in files or []]
            return Partial(rows) if files is None or len(files) >= 300 else rows  # pr_files와 같은 기준: 목록이 없어도 '다 봤다'가 아니다
        out = []
        for page in range(1, 31):  # 쪽당 100개 · 최대 3,000개(GitHub의 한도와 같다)
            _, data = self._req("GET", f"/repos/{self.repo}/pulls/{number}/files?per_page=100&page={page}")
            out += [{"name": f.get("filename") or "", **({"old": f["previous_filename"]} if f.get("previous_filename") else {}),
                     "patch": f.get("patch") or "", "nopatch": "patch" not in f, "added": int(f.get("additions") or 0), "removed": int(f.get("deletions") or 0)} for f in data]
            if len(data) < 100:
                break
        return out

    def pr_state(self, number):
        """'open', 'merged', 'closed' 중 하나. 프로젝트 밖(GitHub 화면)에서 닫거나 병합했는지 승인 직전에 확인한다."""
        _, data = self._req("GET", f"/repos/{self.repo}/pulls/{number}")
        return "merged" if data.get("merged") else data.get("state", "closed")

    def pr_merged(self, number):
        return self.pr_state(number) == "merged"

    def merge_check(self, number):
        """PR의 mergeable로 충돌을 미리 본다(K11). [] = 합쳐진다, ["?"] = 충돌(파일 이름은 주지 않는다), None = 모름(GitHub이 아직 계산 중 · 오류). 예외를 내지 않는다."""
        try:
            _, data = self._req("GET", f"/repos/{self.repo}/pulls/{number}")
        except GitError:
            return None
        m = (data or {}).get("mergeable")
        return [] if m is True else ["?"] if m is False else None

    def _merge_state(self, number, sha):
        """(병합됐는가, PR 끝 커밋). 병합됐는데 끝이 sha가 아니면 승인자가 보지 않은 커밋이 들어간 것이라 성공으로 치지 않는다."""
        _, data = self._req("GET", f"/repos/{self.repo}/pulls/{number}")
        merged, head = bool(data.get("merged")), (data.get("head") or {}).get("sha")
        if merged and head != sha:
            raise GitError(BRANCH_CHANGED)
        return merged, head

    def merge_pr(self, number, sha):
        """승인자가 본 커밋 sha가 PR 끝일 때만 병합한다. 멱등: 이미 병합됐으면 성공이다. 응답이 늦어 시간 초과가 나도 병합은 끝났을 수 있어 다시 확인한다."""
        if self._merge_state(number, sha)[0]:
            return
        try:
            self._req("PUT", f"/repos/{self.repo}/pulls/{number}/merge", {"merge_method": "merge", "sha": sha}, timeout=120)
        except GitError as e:
            time.sleep(2)
            merged, head = self._merge_state(number, sha)
            if merged:
                return
            if re.search(r"-> (405|409):", str(e)):  # 병합할 수 없는 PR. 파일 이름은 이 API가 주지 않는다
                if head != sha:
                    raise GitError(BRANCH_CHANGED) from None
                raise MergeConflict(f"main과 충돌해서 병합하지 못했다: {e}") from None
            raise

    def close_pr(self, number):
        self._req("PATCH", f"/repos/{self.repo}/pulls/{number}", {"state": "closed"})

    def contains_main(self, branch):
        """가지가 기본 가지의 머리를 포함하면 True(compare의 behind_by가 0)."""
        _, data = self._req("GET", f"/repos/{self.repo}/compare/{_q(self.default_branch())}...{_q(branch, '/')}")
        return (data or {}).get("behind_by") == 0

    def _compare(self, sha):
        """(compare(기본 가지...sha) 응답, 갈라진 지점). 공통 조상이 없으면 GitError."""
        _, data = self._req("GET", f"/repos/{self.repo}/compare/{_q(self.default_branch())}...{_q(sha)}")
        base = ((data or {}).get("merge_base_commit") or {}).get("sha")
        if not base:  # 빈 값을 넘기면 read_file이 기본 가지를 읽어 '안 바뀜'이 된다
            raise GitError("GitHub가 갈라진 지점(merge-base)을 주지 않았다")
        return data, base

    def merge_base(self, sha):
        """기본 가지와 커밋 sha가 갈라진 지점."""
        return self._compare(sha)[1]

    def read_file(self, path, ref=None):
        """ref(기본 = 기본 가지)의 파일 내용(바이트). 없으면 None.
        shortcut: contents API는 1MB까지 내용을 준다. 넘으면 GitError(계획 파일 한도는 200KB라서 영향이 작다)."""
        status, data = self._req("GET", f"/repos/{self.repo}/contents/{_q(path, '/')}?ref={_q(ref or self.default_branch(), '/')}", ok=(200, 404))
        if status == 404:
            return None
        if not isinstance(data, dict) or data.get("type") != "file":
            return None
        if data.get("encoding") != "base64":
            raise GitError("파일이 1MB가 넘어 읽지 못했다")
        return base64.b64decode(data.get("content") or "")

    def commit_files(self, branch, files, msg):
        """기본 가지 머리 위에 파일들({경로: 바이트})을 커밋 1개로 만들어 branch(새 가지)에 둔다(git data API). 커밋 번호를 돌려준다."""
        base = self.branch_sha(self.default_branch())
        _, c = self._req("GET", f"/repos/{self.repo}/git/commits/{base}")
        tree = []
        for path, data in files.items():
            _, b = self._req("POST", f"/repos/{self.repo}/git/blobs", {"content": base64.b64encode(data).decode(), "encoding": "base64"})
            tree.append({"path": path, "mode": "100644", "type": "blob", "sha": b["sha"]})
        _, t = self._req("POST", f"/repos/{self.repo}/git/trees", {"base_tree": c["tree"]["sha"], "tree": tree})
        _, new = self._req("POST", f"/repos/{self.repo}/git/commits", {"message": msg, "tree": t["sha"], "parents": [base]})
        self._req("POST", f"/repos/{self.repo}/git/refs", {"ref": f"refs/heads/{branch}", "sha": new["sha"]})
        return new["sha"]

    def comment(self, number, text):
        self._req("POST", f"/repos/{self.repo}/issues/{number}/comments", {"body": text})

    # --- 협업자 ---
    @staticmethod
    def _user(name, git_user):
        user = git_user or name
        if not USER_RE.fullmatch(user or ""):
            raise GitError("GitHub 사용자 이름은 영문자·숫자·하이픈이고 39자 이하여야 한다")
        return user

    def ensure_member(self, name, git_user=None):
        """쓰기 권한 초대를 보낸다. 상대가 GitHub에서 수락해야 효력이 생긴다(이미 협업자면 바로 된다)."""
        user = self._user(name, git_user)
        if user.lower() == self.repo.split("/")[0].lower():  # M2 발견 22: GitHub는 주인 본인 초대에 영어 422만 준다
            raise GitError("리더 본인의 GitHub 이름은 팀원 GitHub 이름으로 쓸 수 없다. 팀원은 자기 GitHub 계정이 필요하다")
        status, _ = self._req("GET", f"/users/{user}", ok=(200, 404))
        if status == 404:  # 초대 API는 없는 계정에 영어 404만 준다. 철자 실수가 실제 시험에서 있었다
            raise GitError(f"GitHub에 '{user}' 사용자가 없다. 팀원에게 GitHub 사용자 이름(프로필 주소 github.com/이름)을 다시 확인한다")
        status, _ = self._req("PUT", f"/repos/{self.repo}/collaborators/{user}", {"permission": "push"}, ok=(200, 201, 204, 422))
        if status == 422:  # 조직 저장소면 위 비교가 맞지 않는다. 이 PUT의 422만 한국어로 바꾼다(공용 _req는 그대로)
            raise GitError("GitHub가 팀원 초대를 거부했다(422). 저장소 주인 본인이거나 받을 수 없는 이름인지 확인한다")

    def remove_member(self, name, git_user=None):
        """협업자 권한을 거두고 아직 수락하지 않은 초대도 지운다. 이미 받은 사본은 그대로다."""
        user = self._user(name, git_user)
        self._req("DELETE", f"/repos/{self.repo}/collaborators/{user}", ok=(204, 404))
        _, invites = self._req("GET", f"/repos/{self.repo}/invitations?per_page=100")
        for inv in invites or []:
            if ((inv.get("invitee") or {}).get("login") or "").lower() == user.lower():
                self._req("DELETE", f"/repos/{self.repo}/invitations/{inv['id']}", ok=(204, 404))

    # --- 규칙 세트 ---
    def _ruleset(self, name, include, exclude, rules):
        body = {"name": name, "target": "branch", "enforcement": "active",
                "bypass_actors": [{"actor_id": ADMIN_ROLE_ID, "actor_type": "RepositoryRole", "bypass_mode": "pull_request"}],
                "conditions": {"ref_name": {"include": include, "exclude": exclude}}, "rules": rules}
        _, existing = self._req("GET", f"/repos/{self.repo}/rulesets?per_page=100")
        found = next((r for r in existing or [] if r.get("name") == name), None)
        if found:
            self._req("PUT", f"/repos/{self.repo}/rulesets/{found['id']}", body)
        else:
            self._req("POST", f"/repos/{self.repo}/rulesets", body)

    def ensure_base(self):
        """① 기본 가지는 PR로만 바뀐다(강제 push·삭제 금지). ② member/** 밖의 가지는 만들기·바꾸기·삭제 금지.
        우회는 저장소 관리자(리더)의 PR 병합뿐이다. 패턴은 member/** 가 아니라 member/**/* 여야 두 단계 깊이를 잡는다."""
        self._ruleset(RULESET_MAIN, ["~DEFAULT_BRANCH"], [], [
            {"type": "pull_request", "parameters": {
                "required_approving_review_count": 0, "dismiss_stale_reviews_on_push": False, "require_code_owner_review": False,
                "require_last_push_approval": False, "required_review_thread_resolution": False}},
            {"type": "non_fast_forward"}, {"type": "deletion"}])
        self._ruleset(RULESET_BRANCHES, ["~ALL"], ["refs/heads/member/**/*"],
                      [{"type": "creation"}, {"type": "update"}, {"type": "deletion"}])

    def check_setup(self):
        """리더 준비 점검: 공개 저장소인지, 기본 가지가 있는지, 토큰이 협업자·규칙 세트를 볼 수 있는지.
        문제가 있으면 사람이 읽는 문장 목록으로 돌려준다(비어 있으면 통과)."""
        problems = []
        _, info = self._req("GET", f"/repos/{self.repo}")
        if info.get("private"):
            problems.append("저장소가 비공개다. 무료 계정의 비공개 저장소는 규칙 세트가 적용되지 않는다. 공개로 바꾼다")
        if info.get("allow_merge_commit") is False:  # merge_pr이 병합 커밋 방식을 쓴다
            problems.append("저장소 설정에서 'Allow merge commits'가 꺼져 있다. 켠다")
        if not (info.get("permissions") or {}).get("admin"):
            problems.append("토큰에 이 저장소의 관리자 권한이 없다(Administration 읽기·쓰기가 필요하다)")
        status, _ = self._req("GET", f"/repos/{self.repo}/branches/{_q(info['default_branch'])}", ok=(200, 404))
        if status == 404:
            problems.append(f"기본 가지({info['default_branch']})가 없다. README를 넣어 저장소를 만든다")
        status, _ = self._req("GET", f"/repos/{self.repo}/rulesets", ok=(200, 403, 404))
        if status != 200:
            problems.append("토큰으로 규칙 세트를 읽지 못한다(Administration 권한을 확인한다)")
        return problems
