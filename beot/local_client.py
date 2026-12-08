"""리더 PC의 bare git 저장소(origin.git)를 원본으로 쓰는 클라이언트. 표준 라이브러리와 설치된 git 명령만 쓴다.
github_client.GitHub와 같은 메서드를 가져서 프로젝트 규칙(room.py)은 둘을 구별하지 않는다.
PR 서비스가 없으므로 제출 기록은 작은 JSON 파일(state_path)에 둔다. 설계: docs/설계/설계_Q_파일탭.md 3절."""
import codecs
import hashlib
import hmac
import json
import os
import re
import secrets
import subprocess
import threading

from .git_error import BRANCH_CHANGED, GitError, MergeConflict

MAX_FILE_BYTES = 50 * 1024 * 1024
# 가지 이름이 git 인자로 들어가므로 정규식으로 좁힌다(앞이 '-'면 옵션 주입이 된다). 팀원은 member/<이름>/… 가지로만 올린다
NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,38}")
BRANCH_RE = re.compile(r"member/[A-Za-z0-9][A-Za-z0-9._-]{0,38}/[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*")
SECRET_NAME_RE = re.compile(r"(?i)(^|/)(\.env(\..*)?|.*\.(pem|key|p12|pfx)|id_(rsa|ed25519|ecdsa|dsa))$")
GIT_IDENT = ["-c", "user.name=Beot", "-c", "user.email=beot@localhost"]
BY_KEY = "Beot-By:"  # 파일 올리기 커밋의 마지막 줄: 바꾼 사람과 토큰 종류(C2 판 기록)


# 프로젝트 서버의 git http-backend가 push 때마다 돈다. BEOT_PUSH_USER는 서버가 인증한 뒤 정하는 값이고(클라이언트 헤더로는 못 정한다),
# 비어 있으면 서버 안쪽 push(병합·리더 올리기)라서 통과시킨다.
PRE_RECEIVE = r"""#!/bin/sh
# 팀원은 member/<이름>/* 가지만 올릴 수 있다(main 금지). 파일 하나가 50MB를 넘으면 거부한다.
[ -z "$BEOT_PUSH_USER" ] && exit 0
ZERO=0000000000000000000000000000000000000000
st=0
while read old new ref; do
  case "$ref" in
    refs/heads/member/"$BEOT_PUSH_USER"/*) ;;
    *) echo "벗: ${ref}에는 올릴 수 없다. member/${BEOT_PUSH_USER}/로 시작하는 가지만 올린다." >&2; st=1; continue;;
  esac
  [ "$new" = "$ZERO" ] && continue
  git rev-list --objects "$new" --not --all | git cat-file --batch-check='%(objecttype) %(objectsize) %(rest)' |
  while read type size rest; do
    [ "$type" = blob ] && [ "$size" -gt LIMIT_BYTES ] && echo "벗: 50MB가 넘는 파일: $rest" >&2 && echo big
  done | grep -q big && st=1
done
exit $st
""".replace("LIMIT_BYTES", str(MAX_FILE_BYTES))


def risky_name(path):
    """.env·키 파일 이름이면 True. open_pr 전에 부르는 검사 함수(이름만 본다)."""
    return bool(SECRET_NAME_RE.search(path))


def _branch(branch):
    if not BRANCH_RE.fullmatch(branch or "") or ".." in branch or branch.endswith((".lock", "/", ".")):
        raise GitError("가지 이름은 member/<이름>/… 형식이어야 한다")
    return branch


def _commit_id(sha):
    """커밋 번호만 받는다: 가지 이름이 들어오면 그 끝을 병합하게 되고, 앞이 '-'면 옵션 주입이 된다."""
    if not re.fullmatch(r"[0-9a-f]{40}", sha or ""):
        raise GitError("커밋 번호가 아니다")
    return sha


def _patch_name(s):
    """git이 따옴표로 감싼 이름(제어 문자 · 따옴표 · 역슬래시가 있을 때, 바이트는 8진수 이스케이프)을 푼다."""
    s = s.strip()
    return codecs.escape_decode(s[1:-1].encode("utf-8"))[0].decode("utf-8", "replace") if len(s) > 1 and s[0] == s[-1] == '"' else s


def _patch_file(chunk):
    """`diff --git` 덩어리 1개 → {name, old?, patch, nopatch}. 이름은 새 이름(지운 파일은 옛 이름), old는 이름을 바꾼 파일의 옛 이름이다."""
    name = old = None
    for line in chunk.splitlines():
        if line.startswith("rename from "):
            old = _patch_name(line[12:])
        elif line.startswith("rename to "):
            name = _patch_name(line[10:])
        elif line.startswith("+++ ") and line[4:].strip() != "/dev/null":
            name = name or _patch_name(line[4:])[2:]
        elif line.startswith("--- ") and line[4:].strip() != "/dev/null" and name is None:
            name = _patch_name(line[4:])[2:]
        elif line.startswith("@@"):
            break
    if name is None:  # 내용 줄이 없는 덩어리(이진 · 모드만 바뀜): 머리줄의 b/ 쪽
        head = chunk.splitlines()[0][len("diff --git "):]
        i = head.rfind(' "b/') if head.endswith('"') else head.rfind(" b/")
        name = _patch_name(head[i + 1:] if i >= 0 else head)[2:]
    binary = "\nBinary files " in chunk or "\nGIT binary patch" in chunk
    return {"name": name, **({"old": old} if old else {}), "patch": "" if binary else chunk, "nopatch": binary}


class Local:
    free_names = True  # 토큰은 이름으로만 구별하므로 이름 바꾸기를 허용한다(GitHub와 같은 표시)

    def __init__(self, root, state_path):
        """root 아래에 origin.git(원본)과 work/(병합용 작업 사본)을 둔다. state_path는 제출 기록 JSON 파일."""
        self.root, self.state_path = os.path.abspath(root), os.path.abspath(state_path)
        self.origin = os.path.join(self.root, "origin.git")
        self.work = os.path.join(self.root, "work")
        self._lock = threading.RLock()

    # --- git 실행 (인자 리스트만 쓴다. 쉘 문자열 금지) ---
    def _git(self, *args, cwd=None, ok=(0,)):
        try:
            r = subprocess.run(["git", *args], cwd=cwd or self.origin, capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=300,
                               env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_LITERAL_PATHSPECS": "1"})  # 경로의 * ? [ 는 글자 그대로(벗/* 로 계획 파일을 지우지 못한다)
        except FileNotFoundError:
            raise GitError("git이 설치돼 있지 않다. git을 설치한 뒤 다시 시도한다")
        except subprocess.TimeoutExpired:
            raise GitError("git 명령이 시간 안에 끝나지 않았다")
        if r.returncode not in ok:
            raise GitError(f"git {args[0]} 실패: {(r.stderr or r.stdout).strip()[:300]}")
        return r

    # --- 제출 기록 ---
    def _load(self):
        try:
            with open(self.state_path, encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError:
            return {"next": 1, "prs": {}, "tokens": {}}

    def _save(self, st):
        os.makedirs(os.path.dirname(self.state_path), exist_ok=True)
        tmp = self.state_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False)
        os.replace(tmp, self.state_path)  # 쓰다 끊겨도 옛 파일이 남게 한다

    def _pr(self, st, number):
        pr = st["prs"].get(str(number))
        if not pr:
            raise GitError(f"제출 {number}번이 없다")
        return pr

    # --- 프로젝트 규칙이 쓰는 메서드 ---
    def ensure_base(self):
        """원본 저장소와 main을 만든다. 이미 있으면 그대로 둔다(멱등)."""
        with self._lock:
            os.makedirs(self.root, exist_ok=True)
            if not os.path.isdir(self.origin):
                self._git("init", "--bare", "--initial-branch=main", self.origin, cwd=self.root)
            # 팀원 push는 프로젝트 서버(git http-backend)를 거친다. receivepack을 켜고 규칙 훅을 깐다(매번 덮어써 최신으로 둔다)
            self._git("config", "http.receivepack", "true")
            hook = os.path.join(self.origin, "hooks", "pre-receive")
            with open(hook, "w", encoding="utf-8", newline="\n") as f:
                f.write(PRE_RECEIVE)
            os.chmod(hook, 0o755)
            if not os.path.isdir(os.path.join(self.work, ".git")):
                self._git("clone", self.origin, self.work, cwd=self.root)
            if self._git("rev-parse", "--verify", "-q", "refs/heads/main", ok=(0, 1)).returncode != 0:
                # 빈 저장소에는 main이 없어서 첫 커밋을 만든다
                self._git("checkout", "-B", "main", cwd=self.work)
                self._git(*GIT_IDENT, "commit", "--allow-empty", "-m", "시작", cwd=self.work)
                self._git("push", "origin", "main", cwd=self.work)

    def branch_sha(self, branch):
        if branch != "main":
            _branch(branch)
        r = self._git("rev-parse", "--verify", "-q", f"refs/heads/{branch}", ok=(0, 1))
        return r.stdout.strip() if r.returncode == 0 else None

    def open_pr(self, branch, title, body):
        _branch(branch)
        with self._lock:
            if not self.branch_sha(branch):
                raise GitError(f"가지가 없다: {branch}")
            st = self._load()
            n = st["next"]
            st["next"] = n + 1
            st["prs"][str(n)] = {"number": n, "branch": branch, "title": title, "body": body,
                                 "state": "open", "comments": []}
            self._save(st)
            return n

    def pr_files(self, number, sha):
        """커밋 sha가 바꾼 파일 이름(이름이 바뀐 파일은 옛 이름도). 가지 끝이 아니다: 검사와 push가 엇갈려도 저장 · 병합하는 커밋의 목록이다.
        -z는 한글 이름이 따옴표로 깨지는 것을 막는다."""
        self._pr(self._load(), number)  # 없는 제출 번호는 거부한다
        out = self._git("diff", "--name-status", "-z", "-M", f"main...{_commit_id(sha)}").stdout.split("\0")
        names, i = [], 0
        while i < len(out) and out[i]:
            n = 2 if out[i][0] in "RC" else 1  # 이름 바꾸기·복사는 옛 이름과 새 이름이 연달아 나온다
            names += out[i + 1:i + 1 + n]
            i += 1 + n
        return names

    def pr_diff(self, number, sha=None):
        """바뀐 줄을 파일마다 [{name, old?, patch, nopatch}]로 준다(nopatch = 이진 파일). git을 1번만 부른다. 못 읽는 바이트는 바꿔 넣는다(_git의 errors=replace).
        sha: 제출한 커밋. 주면 가지 끝이 아니라 그 커밋으로 만든다(사람이 보는 줄 = 승인 때 sha를 맞춰 병합하는 줄, 보안 검토 2)."""
        ref = sha if sha and re.fullmatch(r"[0-9a-f]{40}", sha) else f"refs/heads/{self._pr(self._load(), number)['branch']}"
        out = self._git("-c", "core.quotepath=off", "diff", "-M", "--no-color", "--no-ext-diff", f"main...{ref}").stdout
        return [_patch_file(c) for c in re.split(r"^(?=diff --git )", out, flags=re.M) if c.startswith("diff --git ")]

    def oversize_files(self, number, limit=MAX_FILE_BYTES):
        """한도보다 큰 변경 파일을 (이름, 바이트) 목록으로 돌려준다. 비어 있으면 통과."""
        branch = self._pr(self._load(), number)["branch"]
        big = []
        for name in self._git("diff", "--name-only", "-z", f"main...{branch}").stdout.split("\0"):
            r = self._git("cat-file", "-s", f"refs/heads/{branch}:{name}", ok=(0, 128)) if name else None
            if r and r.returncode == 0 and int(r.stdout) > limit:
                big.append((name, int(r.stdout)))
        return big

    def pr_merged(self, number):
        branch = self._pr(self._load(), number)["branch"]
        r = self._git("merge-base", "--is-ancestor", f"refs/heads/{branch}", "refs/heads/main", ok=(0, 1))
        return r.returncode == 0

    def pr_state(self, number):
        """'open', 'merged', 'closed'. 닫힌 제출(close_pr)을 재제출이 다시 쓰지 않게 한다."""
        return self._pr(self._load(), number).get("state", "open")

    def close_pr(self, number):
        with self._lock:
            st = self._load()
            pr = self._pr(st, number)
            if pr.get("state") != "merged":
                pr["state"] = "closed"
                self._save(st)

    def contains_main(self, branch):
        """가지가 main의 머리를 포함하면 True(병합 결과 = 가지의 내용, M6 4.1 단계 3)."""
        r = self._git("merge-base", "--is-ancestor", "refs/heads/main", f"refs/heads/{_branch(branch)}", ok=(0, 1))
        return r.returncode == 0

    def merge_check(self, number):
        """main에 합쳐지는지 미리 본다(K11, 충돌 예상 표지). [] = 합쳐진다, 파일 목록 = 충돌, None = 모름. 예외를 내지 않는다(제출을 실패시키지 않는다).
        merge-tree는 origin.git에 객체만 쓰고 ref · 작업 사본은 건드리지 않는다. git 2.38 이상이 필요하다(옛 git은 실패 → None)."""
        try:
            branch = self._pr(self._load(), number)["branch"]
            r = self._git("merge-tree", "--write-tree", "-z", "--name-only", "--no-messages", "refs/heads/main", f"refs/heads/{branch}", ok=(0, 1))
        except GitError:
            return None
        return [] if r.returncode == 0 else [f for f in r.stdout.split("\0")[1:] if f][:20]  # 첫 칸은 트리 번호다

    def merge_base(self, sha):
        """main과 커밋 sha가 갈라진 지점. 공통 조상이 없으면 GitError."""
        return self._git("merge-base", "refs/heads/main", _commit_id(sha)).stdout.strip()

    def merge_pr(self, number, sha):
        """승인자가 본 커밋 sha만 작업 사본에서 병합하고 원본 main으로 push한다(가지 끝이 아니다). 충돌하면 되돌리고 GitError.
        sha가 이미 main에 있으면 성공(멱등)."""
        with self._lock:
            st = self._load()
            pr = self._pr(st, number)
            if self._git("merge-base", "--is-ancestor", _commit_id(sha), "refs/heads/main", ok=(0, 1, 128)).returncode != 0:
                w = self.work
                self._git("fetch", "origin", cwd=w)
                self._git("checkout", "-B", "main", "origin/main", cwd=w)
                if self._git("cat-file", "-e", f"{sha}^{{commit}}", cwd=w, ok=(0, 1, 128)).returncode != 0:  # 강제 push로 어느 가지에도 없다
                    raise GitError(BRANCH_CHANGED)
                r = self._git(*GIT_IDENT, "merge", "--no-ff", "-m", f"병합: {pr['title']}"[:200], sha, cwd=w, ok=(0, 1))
                if r.returncode != 0:
                    files = self._git("diff", "--name-only", "--diff-filter=U", "-z", cwd=w, ok=(0, 1)).stdout.split("\0")
                    self._git("merge", "--abort", cwd=w, ok=(0, 128))
                    self._git("reset", "--hard", "origin/main", cwd=w)
                    raise MergeConflict("main과 충돌해서 병합하지 못했다", [f for f in files if f][:20])
                self._git("push", "origin", "main", cwd=w)
            pr["state"] = "merged"
            self._save(st)

    def comment(self, number, text):
        with self._lock:
            st = self._load()
            self._pr(st, number)["comments"].append(text)
            self._save(st)

    # --- 팀원 토큰 (HTTP 연결은 Q2) ---
    @staticmethod
    def _name(name):
        if not NAME_RE.fullmatch(name or ""):
            raise GitError("이름은 영문자·숫자·점·밑줄·하이픈이고 39자 이하여야 한다")
        return name

    def ensure_member(self, name, git_user=None):
        """새 토큰을 발급해 한 번만 돌려준다. 저장은 해시만 한다. 다시 부르면 옛 토큰은 못 쓴다."""
        self._name(name)
        token = secrets.token_urlsafe(32)
        with self._lock:
            st = self._load()
            st["tokens"][name] = hashlib.sha256(token.encode()).hexdigest()
            self._save(st)
        return token

    def remove_member(self, name, git_user=None):
        with self._lock:
            st = self._load()
            st["tokens"].pop(self._name(name), None)
            st.get("devices", {}).pop(name, None)
            self._save(st)

    def device_token(self, name, device):
        """기기(S17a (h))의 git 토큰을 새로 발급한다. 멤버의 기본 토큰 · 다른 기기 토큰은 그대로다."""
        self._name(name)
        token = secrets.token_urlsafe(32)
        with self._lock:
            st = self._load()
            st.setdefault("devices", {}).setdefault(name, {})[device] = hashlib.sha256(token.encode()).hexdigest()
            self._save(st)
        return token

    def device_drop(self, name, device=None):
        """기기 1개의 git 토큰을 끊는다. device가 None이면 그 멤버의 기기 git 토큰을 모두 끊는다(토큰 재발급)."""
        with self._lock:
            st = self._load()
            if device is None:
                st.get("devices", {}).pop(name, None)
            else:
                st.get("devices", {}).get(name, {}).pop(device, None)
            self._save(st)

    def verify_token(self, name, token):
        st = self._load()
        h = hashlib.sha256((token or "").encode()).hexdigest()
        return any(hmac.compare_digest(x, h) for x in [st["tokens"].get(name or ""), *st.get("devices", {}).get(name or "", {}).values()] if x)

    # --- 리더의 파일 목록·올리기·지우기 (main에 바로 커밋한다) ---
    @staticmethod
    def _rel(path):
        parts = (path or "").replace("\\", "/").split("/")
        if not path or any(p in ("", ".", "..") or p.lower() == ".git" or ":" in p for p in parts) or len(path) > 300 \
                or any(ord(ch) < 0x20 or ch == "\x7f" for ch in path):  # 제어 문자는 커밋 제목에 들어가 판 기록 구분자를 흉내 낸다
            raise GitError("파일 경로가 올바르지 않다")
        if risky_name(path):
            raise GitError("비밀 파일로 보이는 이름이라 올리지 않는다(.env, 키 파일)")
        return "/".join(parts)

    def _sync_main(self):
        w = self.work
        self._git("fetch", "origin", cwd=w)
        self._git("checkout", "-B", "main", "origin/main", cwd=w)
        return w

    def list_files(self):
        """main의 파일 [(경로, 바이트)]."""
        out = self._git("ls-tree", "-r", "-l", "-z", "refs/heads/main").stdout.split("\0")
        return [(row.split("\t", 1)[1], int(row.split("\t", 1)[0].split()[3])) for row in out if row]

    def _ref(self, ref):
        """읽을 커밋: 없으면 main, 아니면 member/… 가지나 40자 커밋 번호만 받는다(git 인자 주입 막기)."""
        if ref is None or ref == "main":
            return "refs/heads/main"
        if re.fullmatch(r"[0-9a-f]{40}", ref):
            return ref
        return "refs/heads/" + _branch(ref)

    def read_file(self, path, ref=None):
        """ref(기본 main)의 파일 내용(바이트). 없으면 None. 50MB가 넘는 파일은 읽지 않는다(GitError)."""
        spec = f"{self._ref(ref)}:{self._rel(path)}"
        kind = self._git("cat-file", "-t", spec, ok=(0, 128))
        if kind.returncode or kind.stdout.strip() != "blob":  # 폴더(tree)는 파일이 아니다
            return None
        size = self._git("cat-file", "-s", spec)
        if int(size.stdout) > MAX_FILE_BYTES:
            raise GitError("파일 하나는 50MB 이하여야 한다")
        try:
            r = subprocess.run(["git", "show", spec], cwd=self.origin, capture_output=True, timeout=300,
                               env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
        except FileNotFoundError:
            raise GitError("git이 설치돼 있지 않다. git을 설치한 뒤 다시 시도한다")
        except subprocess.TimeoutExpired:
            raise GitError("git 명령이 시간 안에 끝나지 않았다")
        if r.returncode:
            raise GitError("파일을 읽지 못했다")
        return r.stdout

    def put_file(self, path, data, by="", msg=""):
        """파일을 main에 커밋한다. 50MB가 넘으면 GitError.
        by: "이름 via". 커밋 메시지 끝에 Beot-By 줄로 남겨 판 기록(file_log)이 누가 바꿨는지 보인다(C2). 커밋 신원은 모두 Beot라서다."""
        tail = f"\n\n{BY_KEY} {by}" if by else ""
        head = (msg or f"파일 올림: {self._rel(path)}")[:max(0, 200 - len(tail))]  # put_files가 200자에서 자른다: Beot-By 줄이 잘리지 않게
        self.put_files({path: data}, head + tail)

    def on_main(self, sha):
        """sha가 main의 --first-parent 줄(화면에 보이는 판)에 있으면 True. 승인되지 않은 가지의 커밋과 병합된 가지의 중간 커밋은 되돌리지 못한다."""
        return re.fullmatch(r"[0-9a-f]{40}", sha or "") is not None and \
            sha in self._git("rev-list", "--first-parent", "refs/heads/main").stdout.split()

    def file_log(self, path, limit=30):
        """main에서 path를 바꾼 커밋(판) [{sha, ts, msg, by, via}], 새것부터. --first-parent: 서버가 만든 커밋 · 병합만 본다.
        by · via는 병합이 아닌 커밋의 마지막 Beot-By 줄만 믿는다(팀원이 쓴 커밋 메시지는 병합 뒤에 있어 보이지 않는다). 없으면 빈 글."""
        out = self._git("log", "-z", "--first-parent", f"-n{int(limit)}", "--format=%H%x00%P%x00%cI%x00%s%x00%b",
                        "refs/heads/main", "--", self._rel(path)).stdout.split("\0")  # NUL은 커밋 메시지에 들어가지 못한다
        rows = []
        for i in range(0, len(out) - 4, 5):
            sha, parents, ts, msg, body = (x.strip("\n") for x in out[i:i + 5])
            last = (body.strip().splitlines() or [""])[-1]
            by = last[len(BY_KEY):].strip() if last.startswith(BY_KEY) and len(parents.split()) == 1 else ""
            name, _, via = by.rpartition(" ")
            rows.append({"sha": sha, "ts": ts, "msg": msg, "by": name, "via": via})
        return rows

    def put_files(self, files, msg):
        """여러 파일({경로: 바이트})을 main에 커밋 1개로 넣는다. 바뀐 것이 없으면 커밋하지 않는다."""
        rels = {self._rel(p): d for p, d in files.items()}
        if any(len(d) > MAX_FILE_BYTES for d in rels.values()):
            raise GitError("파일 하나는 50MB 이하여야 한다")
        with self._lock:
            w = self._sync_main()
            for rel, data in rels.items():
                dst = os.path.join(w, *rel.split("/"))
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                with open(dst, "wb") as f:
                    f.write(data)
            self._git("add", "--", *rels, cwd=w)
            if self._git("diff", "--cached", "--quiet", cwd=w, ok=(0, 1)).returncode:
                self._git(*GIT_IDENT, "commit", "-m", msg[:200], cwd=w)
                self._git("push", "origin", "main", cwd=w)

    def delete_file(self, path):
        rel = self._rel(path)
        self.delete_files([rel], f"파일 지움: {rel}")

    def delete_files(self, paths, msg):
        """여러 파일을 main에서 커밋 1개로 지운다. 하나라도 없으면 아무것도 지우지 않는다(GitError)."""
        rels = [self._rel(p) for p in paths]
        with self._lock:
            w = self._sync_main()
            if self._git("rm", "-q", "--", *rels, cwd=w, ok=(0, 128)).returncode:
                raise GitError("없는 파일이다")
            self._git(*GIT_IDENT, "commit", "-m", msg[:200], cwd=w)
            self._git("push", "origin", "main", cwd=w)
