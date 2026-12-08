"""M5b-7 무인 1차 검토의 제한 실행 준비(beot/review_run.py). 진짜 git을 쓴다. 실행: python test_review_run.py"""
import _path  # noqa: F401
import os
import subprocess
import tempfile
from pathlib import Path

from beot import agent, review_run
from beot import join as _join

_HOME = Path(tempfile.mkdtemp())
_join.beot_home = lambda: _HOME / "Beot"


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


def git(d, *a, env=None):
    r = subprocess.run(["git", *a], cwd=d, capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def repo():
    """작업 폴더: 커밋 2개(두 번째는 .mcp.json을 커밋), template, 믿는 훅 폴더의 post-checkout."""
    d = Path(tempfile.mkdtemp()) / "room"
    d.mkdir()
    git(d, "init", "-q", "-b", "main")
    git(d, "config", "user.email", "t@t")
    git(d, "config", "user.name", "t")
    (d / "a.txt").write_text("a\n")
    git(d, "add", "a.txt")
    git(d, "commit", "-qm", "1")
    git(d, "branch", "member/bob/1-x")
    good = git(d, "rev-parse", "HEAD")
    tpl = d / ".git" / "beot" / "template"
    tpl.mkdir(parents=True)
    (tpl / ".mcp.json").write_text('{"token": "x"}')
    hooks = _HOME / "trusted" / d.parent.name
    hooks.mkdir(parents=True)
    (hooks / "post-checkout").write_text(_join.POST_CHECKOUT, newline="\n")
    (hooks / "post-checkout").chmod(0o755)
    env = {**os.environ, **agent.git_env(hooks, os.environ)}
    git(d, "checkout", "-q", "-b", "leak")
    (d / ".mcp.json").write_text("{}")
    git(d, "add", "-f", ".mcp.json")
    git(d, "commit", "-qm", "2")
    leak = git(d, "rev-parse", "HEAD")
    git(d, "checkout", "-q", "main")
    return d, good, leak, env


def worktrees(d):
    return git(d, "worktree", "list", "--porcelain")


d, good, leak, env = repo()

# 대조: 훅을 끄지 않으면 post-checkout이 .mcp.json을 새 worktree에 복사한다(②가 의미 있는지)
ctl = d.parent / "ctl"
git(d, "worktree", "add", "-q", "--detach", str(ctl), good, env=env)
check("대조: 믿는 훅의 post-checkout이 보통 worktree에 .mcp.json을 복사한다", (ctl / ".mcp.json").exists())
git(d, "worktree", "remove", "--force", str(ctl))

before = agent.fingerprint(d)
with review_run.review_copy(d, 7, good, "member/bob/1-x", env) as (tree, inp):
    check("① 사본 HEAD = sha", git(tree, "rev-parse", "HEAD") == good)
    check("② 훅이 꺼져 사본에 .mcp.json이 없다", not (tree / ".mcp.json").exists())
    check("사본 · 입력 폴더가 작업 폴더 밖 copy_root 아래다", tree.is_relative_to(review_run.copy_root(d)) and inp.is_dir() and not tree.is_relative_to(d))
    root = tree.parent
check("⑥ 나간 뒤 사본 폴더가 없고 worktree 목록에 없다", not root.exists() and "detached" not in worktrees(d))
check("⑧ 작업 폴더의 GUARDED 지문이 전후 같다", agent.fingerprint(d) == before)


def raises(fn):
    try:
        fn()
    except review_run.ReviewCopyError as e:
        return str(e)
    return None


def use(sha, branch="member/bob/1-x"):
    with review_run.review_copy(d, 7, sha, branch, env):
        pass


check("③ 없는 sha → ReviewCopyError", raises(lambda: use("1" * 40)) is not None)
check("④ .mcp.json이 커밋된 sha → ReviewCopyError", ".mcp.json" in (raises(lambda: use(leak)) or ""))
check("④ 거부한 뒤에도 사본이 남지 않는다", not any(review_run.copy_root(d).iterdir()) and "detached" not in worktrees(d))

calls = []
_real_run = _join.run
_join.run = lambda *a, **k: calls.append(a) or _real_run(*a, **k)
try:
    bad = [raises(lambda: use("--x")), raises(lambda: use(good.upper())), raises(lambda: use(good, "-x")),
           raises(lambda: use(good, "main")), raises(lambda: use(good, "member/../x y")), raises(lambda: use(None))]
finally:
    _join.run = _real_run
check("⑤ 틀린 sha · branch → ReviewCopyError이고 git을 부르지 않는다", all(bad) and calls == [])

try:
    with review_run.review_copy(d, 8, good, "member/bob/1-x", env) as (tree, inp):
        raise RuntimeError("x")
except RuntimeError:
    pass
check("⑥ 예외로 나가도 사본이 지워진다", not tree.parent.exists() and "detached" not in worktrees(d))

# ⑦ 강제 종료로 남은 사본
left = review_run.copy_root(d) / "9-deadbeef"
left.mkdir(parents=True)
git(d, "worktree", "add", "-q", "--detach", str(left / "tree"), good)
(left / "input").mkdir()
review_run.sweep_copies(d)
check("⑦ sweep_copies가 남은 사본과 worktree 기록을 지운다", not left.exists() and "detached" not in worktrees(d))
review_run.sweep_copies(Path(tempfile.mkdtemp()))  # 사본 자리가 없어도 예외 없음
check("⑧ 끝까지 작업 폴더의 GUARDED 지문이 같다", agent.fingerprint(d) == before)
print("묶음 1 모두 통과")

# --- 묶음 2: 제한 실행 명령 · 옵션 확인 · 출력 검사 ---
import json  # noqa: E402
from types import SimpleNamespace  # noqa: E402

from beot import room  # noqa: E402

DATA = Path(__file__).resolve().parent / "data"
tree, inp = Path("C:/t/tree"), Path("C:/t/input")
c = review_run.review_cmd("claude", "claude", tree, inp, system="S")
joined = "\n".join(c)
check("① Claude: --tools 다음 값이 정확히 Read,Glob,Grep", c[c.index("--tools") + 1] == "Read,Glob,Grep")
check("① Claude: Bash · Edit · Write · --mcp-config · --allowedTools · --dangerously 글자가 없다",
      not any(w in joined for w in ("Bash", "Edit", "Write", "--mcp-config", "--allowedTools", "--dangerously")))
check("① Claude: --restricted · --strict-mcp-config · dontAsk가 있다", {"--restricted", "--strict-mcp-config", "dontAsk"} <= set(c))
check("① Claude: 입력 폴더 · 스키마 · 시스템 프롬프트", c[c.index("--add-dir") + 1] == str(inp) and json.loads(c[c.index("--json-schema") + 1]) == review_run.REVIEW_SCHEMA
      and c[1:3] == ["-p", review_run.REVIEW_PROMPT] and c[c.index("--append-system-prompt") + 1] == "S")
ch = review_run.review_cmd("claude", "claude", tree, inp, system="S", hide=(Path("C:/t/room"),))
check("P3 (a): Claude 검토 실행도 프로젝트 작업 폴더의 토큰 파일 읽기를 거부한다", ch[ch.index("--disallowedTools") + 1:] == list(review_run.join.read_deny((Path("C:/t/room"),)))
      and "--disallowedTools" not in c)
x = review_run.review_cmd("codex", "codex", tree, inp, system="")
offs = [x[i + 1] for i, a in enumerate(x) if a == "--disable"]
check("① Codex: -s read-only, 셸 끔, mcp_servers · workspace-write 없음",
      x[x.index("-s") + 1] == "read-only" and {"shell_tool", "unified_exec"} <= set(offs) and not any(w in "\n".join(x) for w in ("mcp_servers", "workspace-write", "--dangerously")))
check("① Codex: 사본 · 스키마 · 마지막 글 파일, 입력은 stdin", x[x.index("-C") + 1] == str(tree) and x[x.index("--output-schema") + 1] == str(inp / "schema.json")
      and x[x.index("-o") + 1] == str(inp / "last.txt") and x[-1] == "-" and set(offs) == set(review_run.CODEX_OFF))

e = review_run.review_env({"PATH": "p", "ROOM_TOKEN": "t", "ANTHROPIC_API_KEY": "k"})
check("② review_env: ROOM_TOKEN 없음, PATH · API 키 있음", "ROOM_TOKEN" not in e and e["PATH"] == "p" and e["ANTHROPIC_API_KEY"] == "k")

HELP = {("claude", "--help"): (DATA / "help_claude_2.1.325.txt").read_text(encoding="utf-8"),
        ("codex", "exec", "--help"): (DATA / "help_codex_exec_0.166.0.txt").read_text(encoding="utf-8"),
        ("codex", "features", "list"): (DATA / "codex_features_0.166.0.txt").read_text(encoding="utf-8")}


def fake(help_=HELP, code=0, exc=None):
    def run(cmd, **kw):
        assert kw.get("timeout") == 15
        if exc:
            raise exc
        return SimpleNamespace(returncode=code, stdout=help_[tuple(cmd)], stderr="")
    return run


check("③ 저장한 도움말: Claude · Codex 둘 다 (True, '')", review_run.review_support("claude", "claude", fake()) == (True, "")
      and review_run.review_support("codex", "codex", fake()) == (True, ""))
cut = {**HELP, ("claude", "--help"): HELP[("claude", "--help")].replace("--restricted", "--x")}
check("③ Claude 옵션 1개를 지우면 (False, '--restricted 없음')", review_run.review_support("claude", "claude", fake(cut)) == (False, "--restricted 없음"))
cut = {**HELP, ("codex", "features", "list"): "\n".join(ln for ln in HELP[("codex", "features", "list")].splitlines() if not ln.startswith("shell_tool "))}
check("③ Codex 기능 이름 1개(shell_tool)가 없으면 거짓", review_run.review_support("codex", "codex", fake(cut)) == (False, "shell_tool 없음"))
cut = {**HELP, ("codex", "features", "list"): "x shell_tool unified_exec hooks plugins apps browser_use in_app_browser computer_use\n"}
check("③ 기능 이름은 줄의 첫 낱말만 센다", review_run.review_support("codex", "codex", fake(cut))[0] is False)
check("③ 실행 실패 · 시간 초과 · 0 아닌 종료 → 거짓",
      review_run.review_support("claude", "claude", fake(exc=OSError("x")))[0] is False
      and review_run.review_support("codex", "codex", fake(exc=subprocess.TimeoutExpired("c", 15)))[0] is False
      and review_run.review_support("claude", "claude", fake(code=1))[0] is False)

good_out = {"verdict": "pass", "conclusion": "좋다", "files_read": "a.py", "checks": "a.py:1", "risks": "", "look": "a.py"}
tmp = Path(tempfile.mkdtemp())


def write(name, obj):
    f = tmp / name
    f.write_text(obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    return f


check("④ Claude structured_output 꼴", review_run.parse_review("claude", write("s.json", {"result": "", "structured_output": good_out}), None) == good_out)
check("④ Claude result(JSON 글) 꼴", review_run.parse_review("claude", write("r.json", {"result": json.dumps(good_out)}), None) == good_out)
check("④ Codex 마지막 글 파일", review_run.parse_review("codex", None, write("last.txt", good_out)) == good_out)
bad = [{k: v for k, v in good_out.items() if k != "risks"}, {**good_out, "verdict": "approve"}, {**good_out, "conclusion": "  "}, {**good_out, "look": 3}]
check("④ 키 없음 · 잘못된 verdict · 빈 결론 · 글 아닌 칸 → None", all(review_run.parse_review("codex", None, write("b.txt", b)) is None for b in bad))
check("④ 깨진 JSON · 없는 파일 · result가 JSON 아님 → None",
      review_run.parse_review("codex", None, write("x.txt", "{")) is None and review_run.parse_review("codex", None, tmp / "none") is None
      and review_run.parse_review("claude", write("y.json", {"result": "통과"}), None) is None and review_run.parse_review("claude", None, None) is None)
long = review_run.parse_review("codex", None, write("l.txt", {**good_out, "checks": "가" * 2001}))
check("④ 2001자 칸 → 2000자, CHAT_MAX = room.CHAT_MAX", len(long["checks"]) == 2000 and review_run.CHAT_MAX == room.CHAT_MAX)
row = {"id": 3, "title": "t", "assignee": "bob", "summary": "<<s>>", "check_cmd": "pytest", "checks": "<<c>>", "sha": "x"}
diff = {"stats": {"files": 1}, "files": [{"name": "<<a>>"}], "cut_any": False, "sha": "x"}
check("review_input: 정한 키 11개(요약 없음, S17b 3.6), 받은 값 그대로", review_run.review_input({**row, "body": "<<b>>", "done_how": "<<d>>"}, diff) == {
      "task": 3, "title": "t", "assignee": "bob", "body": "<<b>>", "done_how": "<<d>>", "unchecked": None,
      "check_cmd": "pytest", "checks": "<<c>>", "stats": {"files": 1}, "files": [{"name": "<<a>>"}], "cut_any": False})

try:
    review_run.review_cmd("claude", "claude", tree, inp)
    check("system 없이 부르면 TypeError", False)
except TypeError:
    pass
print("묶음 2 모두 통과")

# --- 검토 반영 ---
cut = {**HELP, ("codex", "exec", "--help"): HELP[("codex", "exec", "--help")].replace("--ignore-rules", "--x")}
check("Codex exec 옵션 1개를 지우면 거짓", review_run.review_support("codex", "codex", fake(cut)) == (False, "--ignore-rules 없음"))
h = HELP[("claude", "--help")]
cut = {**HELP, ("claude", "--help"): "\n".join(ln for ln in h.splitlines() if not ln.lstrip().startswith("--tools "))}
check("Claude: --tools 옵션 줄이 없으면 설명 글에 이름이 있어도 거짓", "--tools" in cut[("claude", "--help")] and review_run.review_support("claude", "claude", fake(cut)) == (False, "--tools 없음"))
f = HELP[("codex", "features", "list")]
cut = {**HELP, ("codex", "features", "list"): f.replace("shell_tool                               stable", "shell_tool                               removed")}
check("Codex: removed 기능은 없는 것으로 센다", review_run.review_support("codex", "codex", fake(cut)) == (False, "shell_tool 없음"))
check("exe=None · 깊은 JSON에서 예외가 새지 않는다", review_run.review_support("claude", None)[0] is False
      and review_run.parse_review("codex", None, write("deep.txt", "[" * 100000)) is None
      and review_run.parse_review("claude", write("deep.json", {"result": "[" * 100000}), None) is None)


def commit_with(path_, mode="100644"):
    """main 위에 파일 1개(mode 120000 = 심볼릭 링크)를 더한 커밋의 sha. 작업 폴더는 건드리지 않는다."""
    blob = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=d, input="../../room/.mcp.json", capture_output=True, text=True).stdout.strip()
    idx = d.parent / "idx"
    e = {**os.environ, "GIT_INDEX_FILE": str(idx)}
    git(d, "read-tree", "main", env=e)
    git(d, "update-index", "--add", "--cacheinfo", f"{mode},{blob},{path_}", env=e)
    t = git(d, "write-tree", env=e)
    idx.unlink()
    return git(d, "commit-tree", t, "-p", "main", "-m", "x")


check("심볼릭 링크가 든 커밋 → ReviewCopyError", "심볼릭 링크" in (raises(lambda: use(commit_with("notes.txt", "120000"))) or ""))
check(".codex/config.toml이 든 커밋 → ReviewCopyError", ".codex/config.toml" in (raises(lambda: use(commit_with(".codex/config.toml"))) or ""))

_real_run = _join.run
_join.run = lambda *a, **k: (subprocess.CompletedProcess(a, 0, "f" * 40 + "\n", "") if "rev-parse" in a else _real_run(*a, **k))
try:
    msg = raises(lambda: use(good))
finally:
    _join.run = _real_run
check("사본의 rev-parse가 sha와 다르면 ReviewCopyError", "다르다" in (msg or ""))


def slow(*a, **k):
    assert k.get("timeout") and k["env"]["GIT_TERMINAL_PROMPT"] == "0"
    raise subprocess.TimeoutExpired(a, k["timeout"])


_join.run = lambda *a, **k: slow(*a, **k) if "ls-tree" in a else _real_run(*a, **k)
try:
    msg = raises(lambda: use(good))
finally:
    _join.run = _real_run
check("git 시간 초과 → ReviewCopyError(시간 한도 · 자격 증명 창 끔)", msg is not None)
_real_net, fetched = _join.net_git, []


def slow_fetch(path, *a, env=None):
    fetched.append(_join.net_env(env)["GCM_INTERACTIVE"])
    raise SystemExit("시간 초과")


_join.net_git = slow_fetch
try:
    msg = raises(lambda: use(good))
finally:
    _join.net_git = _real_net
check("fetch 시간 초과는 로컬 커밋으로 계속한다(net_git: 손자까지 끝냄 · 자격 증명 창 끔)", msg is None and fetched == ["never"])

# Windows에서 옛 사본을 지우지 못해 폴더가 남았을 때
stale = review_run.copy_root(d) / f"7-{good[:8]}" / "input"
stale.mkdir(parents=True)
_rm = review_run.shutil.rmtree
review_run.shutil.rmtree = lambda *a, **k: None
try:
    with review_run.review_copy(d, 7, good, "member/bob/1-x", env) as (tree, inp):
        ok = git(tree, "rev-parse", "HEAD") == good
finally:
    review_run.shutil.rmtree = _rm
review_run.sweep_copies(d)
check("지우지 못한 옛 입력 폴더가 있어도 사본을 만든다", ok and "detached" not in worktrees(d))
check("검토 반영 뒤에도 작업 폴더의 GUARDED 지문이 같다", agent.fingerprint(d) == before)

print("검토 반영 모두 통과")

# --- 보안 검토 반영 ---
def commit_files(files):
    """main 위에 파일 여러 개를 더한 커밋의 sha. 작업 폴더는 건드리지 않는다."""
    idx = d.parent / "idx"
    e = {**os.environ, "GIT_INDEX_FILE": str(idx)}
    git(d, "read-tree", "main", env=e)
    for name, text in files.items():
        blob = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=d, input=text, capture_output=True, text=True).stdout.strip()
        git(d, "update-index", "--add", "--cacheinfo", f"100644,{blob},{name}", env=e)
    t = git(d, "write-tree", env=e)
    idx.unlink()
    return git(d, "commit-tree", t, "-p", "main", "-m", "x")


mark = d.parent / "RAN.txt"
git(d, "config", "filter.evil.smudge", f"echo RAN >> '{mark.as_posix()}'; cat")
git(d, "config", "filter.evil.required", "true")
evil = commit_files({".gitattributes": "*.bin filter=evil\n", "x.bin": "data\n"})
ctl = d.parent / "ctl2"
git(d, "worktree", "add", "-q", "--detach", str(ctl), evil)
check("대조: 필터를 끄지 않으면 checkout이 저장소 설정의 smudge를 돌린다", mark.exists())
git(d, "worktree", "remove", "--force", str(ctl))
mark.unlink()
with review_run.review_copy(d, 7, evil, "member/bob/1-x", env) as (tree, inp):
    ok = (tree / "x.bin").read_text() == "data\n"
check("커밋의 .gitattributes가 고른 필터를 사본에서 돌리지 않는다(git-lfs 같은 길)", ok and not mark.exists())
e2 = review_run._safe_env(d, {}, "h")
pairs = {e2[f"GIT_CONFIG_KEY_{i}"]: e2[f"GIT_CONFIG_VALUE_{i}"] for i in range(int(e2["GIT_CONFIG_COUNT"]))}
check("필터 끄기: smudge · process = 빈 값, required = false, LFS smudge 건너뜀", pairs["filter.evil.smudge"] == "" and pairs["filter.evil.process"] == ""
      and pairs["filter.evil.required"] == "false" and e2["GIT_LFS_SKIP_SMUDGE"] == "1" and pairs["core.hooksPath"] == "h")
git(d, "config", "--remove-section", "filter.evil")

other = Path(tempfile.mkdtemp()) / "room"
check("copy_root: 이름이 같은 다른 프로젝트는 다른 자리", review_run.copy_root(other) != review_run.copy_root(d) and review_run.copy_root(d).name.startswith("room-"))
check("일 번호가 정수가 아니면 ReviewCopyError", all(raises(lambda t=t: review_run.review_copy(d, t, good, "member/bob/1-x", env).__enter__()) for t in ("7", None, True, 0, 7.0)))

stale = review_run.copy_root(d) / f"7-{good[:8]}"
(stale / "input").mkdir(parents=True)
(stale / "input" / "last.txt").write_text("옛 판정")
(stale / "nohooks").mkdir()
(stale / "nohooks" / "post-checkout").write_text("#!/bin/sh\necho x > ../../HOOKRAN\n")
_rm = review_run.shutil.rmtree
review_run.shutil.rmtree = lambda p, ignore_errors=False, **k: None if ignore_errors or k else _rm(p)  # remove_copy의 지우기(onexc)만 실패시킨다
try:
    with review_run.review_copy(d, 7, good, "member/bob/1-x", env) as (tree, inp):
        ok = not (inp / "last.txt").exists() and not any((stale / "nohooks").iterdir())
finally:
    review_run.shutil.rmtree = _rm
review_run.sweep_copies(d)
check("지우지 못한 옛 사본의 출력 · 훅을 지우고 쓴다", ok)

for ch in ("\u202e", "\x1b[31m", "\ud800", "\x00"):
    check(f"제어 · 양방향 문자 {ch!r} → None", review_run.parse_review("codex", None, write("c.txt", json.dumps({**good_out, "risks": "a" + ch}))) is None)
check("줄바꿈 · 탭은 받는다", review_run.parse_review("codex", None, write("n.txt", {**good_out, "checks": "a.py:1\n\tb.py:2"}))["checks"] == "a.py:1\n\tb.py:2")
check("보안 반영 뒤에도 작업 폴더의 GUARDED 지문이 같다(.git/config는 필터 줄을 지워 되돌림)", agent.fingerprint(d) == before)

# --- 리더 폴더(origin 없음): 서버가 준 source(원본 bare 저장소)에서 혼자 서는 사본(설계_리더폴더_검토사본) ---
src = d.parent / "한글 원본" / "origin.git"
src.parent.mkdir()
git(d.parent, "init", "-q", "--bare", str(src))
git(d, "push", "-q", str(src), "member/bob/1-x")
owner = d.parent / "owner"
owner.mkdir()
git(owner, "init", "-q")
LOCAL = "http://127.0.0.1:9"
snap = lambda: [git(owner, *a) for a in (("config", "--list", "--local"), ("remote",), ("worktree", "list"), ("count-objects",))]
s0 = snap()
with review_run.review_copy(owner, 7, good, "member/bob/1-x", env, str(src), LOCAL) as (tree, inp):
    ok = git(tree, "rev-parse", "HEAD") == good and (tree / "a.txt").exists() and (tree / ".git").is_dir() and not (tree / ".mcp.json").exists()
    ok = ok and not (tree / ".git" / "FETCH_HEAD").exists() and str(src) not in (tree / ".git" / "config").read_text(encoding="utf-8")
    root = tree.parent
check("리더 폴더: 한글 · 공백 경로의 bare 저장소에서 혼자 서는 사본(HEAD = sha, 훅 꺼짐)", ok)
check("리더 폴더: 나간 뒤 사본이 없다(읽기 전용 객체 파일도 지운다)", not root.exists())
check("리더 폴더: config · remote · worktree · 객체 수가 전후 같다", snap() == s0)
alone = lambda sha=good, branch="member/bob/1-x": raises(lambda: review_run.review_copy(owner, 7, sha, branch, env, str(src), LOCAL).__enter__())
check("리더 폴더: 가지 끝이 제출 sha와 다르면 '검토 중 재제출'", alone(sha=leak) == "검토 중 재제출")
check("리더 폴더: 받지 못하면 고정 문구(경로를 싣지 않는다)", alone(branch="member/bob/none") == "제출 가지를 받지 못했다")
check("리더 폴더: 실패한 뒤에도 사본 · 리더 폴더 변화가 없다", not any(review_run.copy_root(owner).iterdir()) and snap() == s0)
bad_src = [raises(lambda s=s, u=u: review_run.source_arg(s, u)) for s, u in (
    (str(src), "http://10.0.0.5:8443"), ("\\\\host\\share\\o.git", LOCAL), ("//host/share/o.git", LOCAL), (str(d), LOCAL), ("rel/o.git", LOCAL),
    ("-uhack", LOCAL), ("https://x y", LOCAL), ("ext::sh -c x", LOCAL), (None, LOCAL), (str(src) + "\n", LOCAL))]
check("source: 다른 PC · UNC · bare 아님 · 상대 경로 · 옵션 · 공백 주소 · 다른 전송 · 제어 문자는 거부", all(b == review_run.SOURCE_BAD for b in bad_src))
check("source: https 주소와 같은 PC의 bare 경로는 받는다",
      review_run.source_arg("https://github.com/o/r.git", None) == ("https://github.com/o/r.git", "https") and review_run.source_arg(str(src), LOCAL)[1] == "file")
print("보안 검토 반영 모두 통과")
