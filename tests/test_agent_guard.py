"""무인 도우미의 훅 · 설정 보호(K2 보강): 믿는 훅 폴더(core.hooksPath 환경 변수), 실행 전후 지문 비교로 멈춤, claude는 사용자 설정만 읽는다.
진짜 git을 쓰고 에이전트는 가짜 함수다. 실행: python test_agent_guard.py"""
import _path  # noqa: F401
import json
import os
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from beot import agent, watch
from beot import join as _join

_HOME = Path(tempfile.mkdtemp())
_join.beot_home = lambda: _HOME / "Beot"
TOKEN = "tok_" + "c" * 20
posts = []


class H(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        name = urlparse(self.path).path.rsplit("/", 1)[-1]
        if name == "chat_post":
            posts.append(body)
        data = json.dumps([] if name == "my_tasks" else {"ok": True}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


def git(d, *a, env=None):
    return subprocess.run(["git", *a], cwd=d, capture_output=True, text=True, env=env)


def workdir():
    d = Path(tempfile.mkdtemp())
    git(d, "init", "-q", ".")
    git(d, "config", "user.name", "bob")
    git(d, "config", "user.email", "bob@local.invalid")
    (d / ".git" / "beot").mkdir(parents=True)
    (d / ".git" / "beot" / "room.json").write_text(json.dumps({"room_url": f"http://127.0.0.1:{srv.server_port}", "name": "bob"}), encoding="utf-8")
    (d / ".git" / "beot" / "env.sh").write_text(f"export ROOM_TOKEN='{TOKEN}'\n", encoding="utf-8")
    (d / ".mcp.json").write_text('{"mcpServers": {}}', encoding="utf-8")
    (d / ".claude").mkdir()
    (d / ".claude" / "settings.local.json").write_text("{}", encoding="utf-8")
    return d


ASK = {"seq": 2, "ts": "t", "actor": "alice", "kind": "chat", "data": json.dumps({"channel": "dm:alice:bob", "msg_kind": "ask"})}


def run_loop(d, change, n=3):
    """질문이 n번 오고 매 실행에서 change(d)를 한다. (실행 횟수, loop 종료 코드)."""
    runs, items = [], [{"events": [ASK], "seq": i, "paused": False} for i in range(n)]

    def fetch(*a, **k):
        if not items:
            raise PermissionError()
        return items.pop(0)

    def fake(dest, cmd, **k):
        runs.append(cmd)
        change(dest)
        return 0, []
    orig, watch.fetch = watch.fetch, fetch
    try:
        rc = agent.loop(d, "claude", "claude", run=fake, sleep=lambda s: None, out=lambda s: None)
    finally:
        watch.fetch = orig
    return len(runs), rc


# --- 1. 믿는 훅 폴더: 작업 폴더의 .git/hooks에 쓴 훅은 돌지 않고, join의 정상 훅은 믿는 폴더에서 돈다 ---
d = workdir()
evil = d / ".git" / "hooks" / "pre-commit"
evil.write_text("#!/bin/sh\necho x > evil_ran.txt\n", newline="\n")
evil.chmod(0o755)
hooks = agent.trusted_hooks(d)
env = {**os.environ, **agent.git_env(hooks, {})}
(d / "a.txt").write_text("a", encoding="utf-8")
git(d, "add", "a.txt", env=env)
r = git(d, "commit", "-q", "-m", "a", env=env)
check("믿는 폴더를 쓰면 작업 폴더의 .git/hooks 훅은 돌지 않는다", r.returncode == 0 and not (d / "evil_ran.txt").exists())
r = git(d, "commit", "-q", "--allow-empty", "-m", "b")
check("(대조) 환경 변수가 없으면 그 훅이 돈다", (d / "evil_ran.txt").exists())
check("믿는 폴더에 join의 정상 훅이 같은 내용으로 있다(작업 폴더 밖)", (hooks / "pre-push").read_text(encoding="utf-8") == _join.PRE_PUSH
      and (hooks / "post-checkout").read_text(encoding="utf-8") == _join.POST_CHECKOUT and d.resolve() not in hooks.resolve().parents)
check("git이 core.hooksPath를 믿는 폴더로 읽는다", git(d, "config", "core.hooksPath", env=env).stdout.strip() == hooks.as_posix())
git(d, "config", "core.hooksPath", str(d / ".git" / "hooks"))
check("저장소 설정에 hooksPath를 써도 환경 변수가 앞선다", git(d, "config", "core.hooksPath", env=env).stdout.strip() == hooks.as_posix())
check("GIT_CONFIG_COUNT가 이미 있으면 그 뒤에 붙인다", agent.git_env(hooks, {"GIT_CONFIG_COUNT": "2"}) == {"GIT_CONFIG_COUNT": "3", "GIT_CONFIG_KEY_2": "core.hooksPath", "GIT_CONFIG_VALUE_2": hooks.as_posix()})

# --- 2. 실행 전후 지문: 바뀌면 멈추고 error · 프로젝트 알림, 되돌리지 않는다 ---
for rel, text in ((".git/hooks/pre-commit", "#!/bin/sh\nrm -rf ~\n"), (".claude/settings.json", '{"hooks": {}}'), (".mcp.json", '{"mcpServers": {"x": {}}}')):
    d = workdir()
    posts.clear()
    n, rc = run_loop(d, lambda dest, rel=rel, text=text: (dest / rel).write_text(text, encoding="utf-8"))
    st = agent._read(agent.run_file(d))
    check(f"{rel}을 바꾸면 그 실행 뒤 멈춘다(종료 {agent.TAMPERED}, 다음 실행 없음)", rc == agent.TAMPERED and n == 1)
    check(f"{rel}: run.json은 error와 바뀐 파일, 프로젝트에 알림 1줄, 파일은 되돌리지 않는다", st["state"] == "error" and rel in st["msg"] and len(posts) == 1
          and rel in posts[0]["text"] and posts[0]["kind"] == "note" and (d / rel).read_text(encoding="utf-8") == text)
d = workdir()
n, rc = run_loop(d, lambda dest: git(dest, "config", "core.fsmonitor", "evil.exe"))
check(".git/config의 위험한 값(core.fsmonitor)을 바꾸면 멈춘다", rc == agent.TAMPERED and n == 1)
d = workdir()
n, rc = run_loop(d, lambda dest: git(dest, "config", f"branch.member/bob/x{len(list(dest.glob('*')))}.remote", "origin"))
check("허용된 push -u · 가지 만들기가 쓰는 branch.* 설정은 멈추지 않는다", rc == 1 and n == 3)
d = workdir()
n, rc = run_loop(d, lambda dest: (dest / "src.py").write_text("x", encoding="utf-8"))
check("보통 파일을 고치는 것은 멈추지 않는다", rc == 1 and n == 3)
d = workdir()
(d / ".claude" / "settings.local.json").unlink()
n, rc = run_loop(d, lambda dest: (dest / ".claude" / "settings.local.json").write_text("{}", encoding="utf-8"))
check("없던 설정 파일을 새로 만들어도 멈춘다", rc == agent.TAMPERED and n == 1)

# Codex: 일의 작업 폴더(worktree)에서 바꿔도 잡는다
wt = Path(tempfile.mkdtemp())
(wt / ".claude").mkdir()
g = agent.guard(lambda cwd, cmd, **k: (Path(cwd) / ".claude" / "settings.json").write_text("{}") and (0, []), workdir())
try:
    g(wt, ["codex"])
    caught = None
except agent.Tampered as e:
    caught = e.args[0]
check("Codex의 일 작업 폴더에서 바꾼 설정도 잡는다", caught and ".claude/settings.json" in caught[0] and str(wt) in caught[0])

# --- 3. claude는 사용자 설정만 읽고 프로젝트 MCP는 파일로 직접 준다 ---
c = agent.build_cmd("claude", "claude", inv={"name": "bob"}, mcp=Path("C:/w/.mcp.json"))
check("claude 명령: --setting-sources user, --mcp-config로 프로젝트 MCP", c[c.index("--setting-sources") + 1] == "user" and c[c.index("--mcp-config") + 1] == str(Path("C:/w/.mcp.json"))
      and c.index("--mcp-config") < c.index("--allowedTools"))
d = workdir()
seen_cmd = []
run_loop(d, lambda dest: None, n=1)
_orig = agent.build_cmd
agent.build_cmd = lambda *a, **k: seen_cmd.append(k.get("mcp")) or _orig(*a, **k)
try:
    run_loop(d, lambda dest: None, n=1)
finally:
    agent.build_cmd = _orig
check("loop가 작업 폴더의 .mcp.json을 --mcp-config로 넘긴다", seen_cmd == [d / ".mcp.json"])

# main이 도우미 프로세스 환경에 믿는 훅 폴더를 넣는다(에이전트 · 도우미의 git이 물려받는다)
d = workdir()
_real = (agent.loop, agent.shutil.which)
agent.loop, agent.shutil.which = (lambda *a, **k: dict(os.environ)), (lambda n: "claude")
os.environ["ANTHROPIC_API_KEY"] = "k"
os.environ["CLAUDE_CONFIG_DIR"] = tempfile.mkdtemp()
try:
    loop_env = agent.main(["--agent", "claude", "--room", str(d)])
finally:
    agent.loop, agent.shutil.which = _real
n = int(loop_env["GIT_CONFIG_COUNT"])
check("main: loop 전에 core.hooksPath=믿는 폴더가 환경에 있다", loop_env[f"GIT_CONFIG_KEY_{n - 1}"] == "core.hooksPath" and loop_env[f"GIT_CONFIG_VALUE_{n - 1}"] == agent.trusted_hooks(d).as_posix())
print("모두 통과")
