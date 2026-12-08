"""토큰 대리 옮기기(설계 S17b-T T-3): 옛 폴더(env.sh · 연결 파일 · template · 일 worktree에 프로젝트 토큰 평문)를 옮긴다.
사용자가 고친 파일은 두고 알린다. 두 번 해도 같다. 무인 실행의 환경 · 명령줄에도 프로젝트 토큰이 없다. 실행: python test_token_migrate.py"""
import _path  # noqa: F401
import json
import subprocess
import tempfile
from pathlib import Path

from beot import agent, join, proxy, secret_store


def git(*a, cwd=None):
    return subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True, text=True)


TOK = "R" * 32
old = {"room_url": "https://r.example", "name": "bob", "room_token": TOK}
dest = Path(tempfile.mkdtemp()) / "proj"
git("init", "-q", str(dest))
git("-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "--allow-empty", "-m", "a", cwd=dest)
tdir = dest / ".git" / "beot"
tdir.mkdir()
(tdir / "room.json").write_text(json.dumps({"room_url": old["room_url"], "name": "bob"}), encoding="utf-8")
(tdir / "env.sh").write_text(join.env_sh(old), encoding="utf-8")
(tdir / "env.ps1").write_text(join.env_script(old), encoding="utf-8")
files = join.plan_files(old, join.APPS)
written, _ = join.write_files(dest, files)
join.install_hooks(dest, written)
git("worktree", "add", "-q", "-b", "member/bob/1", str(dest.parent / "tasks" / "1"), cwd=dest)
wt = dest.parent / "tasks" / "1"
assert TOK in (wt / ".mcp.json").read_text(encoding="utf-8"), "post-checkout 훅이 옛 연결 파일을 복사했다(옛 폴더 재현)"
edited = dest / ".vscode" / "mcp.json"
d = json.loads(edited.read_text(encoding="utf-8"))
d["servers"]["mine"] = {"type": "http", "url": "https://x.example"}
edited.write_text(json.dumps(d), encoding="utf-8")  # 사용자가 고친 파일

checked = []
join.check_room = lambda inv: checked.append(inv["room_url"]) or (_ for _ in ()).throw(SystemExit("닿지 않는다"))
try:
    join.migrate(dest)
    raise AssertionError("첫 옮기기는 프로젝트 서버가 토큰을 받는지 본다")
except SystemExit:
    pass
assert secret_store.get(dest) is None and TOK in (dest / ".mcp.json").read_text(encoding="utf-8"), "닿지 않으면 아무것도 바꾸지 않는다"
join.check_room = lambda inv: checked.append(inv["room_url"]) or {"name": "bob", "role": "member"}
kept = join.migrate(dest)
assert checked == ["https://r.example", "https://r.example"]
assert kept == [str(edited.resolve())], kept
plain = [str(p) for root in (dest, wt) for p in root.rglob("*") if p.is_file() and "objects" not in p.parts
         and TOK in p.read_text(encoding="utf-8", errors="replace") and p.resolve() != edited.resolve()]
assert not plain, plain
e = secret_store.get(dest)
assert e["token"] == TOK and e["room_url"] == "https://r.example"
key = e["key"]
mcp = json.loads((wt / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]["beot"]
assert mcp == {"type": "http", "url": proxy.proxy_url(dest), "headers": {"Authorization": f"Bearer {key}"}}
assert json.loads((dest / ".agents" / "mcp_config.json").read_text(encoding="utf-8"))["mcpServers"]["beot"]["serverUrl"] == proxy.proxy_url(dest)
assert key in (tdir / "env.sh").read_text(encoding="utf-8") and key in (tdir / "env.ps1").read_text(encoding="utf-8")
assert join.load_local(dest) == ({"room_url": "https://r.example", "name": "bob"}, TOK), "벗 자신은 그대로 프로젝트 토큰을 쓴다"

snap = {p: p.read_bytes() for p in dest.rglob("*") if p.is_file() and "objects" not in p.parts}
assert join.migrate(dest) == kept and secret_store.get(dest)["key"] == key, "두 번 해도 같다"
assert snap == {p: p.read_bytes() for p in snap}

# 에이전트에 주는 값: 프로젝트 토큰이 없다
ainv = join.agent_inv(dest)
assert "room_token" not in ainv and join.mcp_target(ainv) == (proxy.proxy_url(dest), key)
cmd = agent.build_cmd("codex", "codex", inv=ainv, task=1)
assert TOK not in " ".join(cmd) and f"mcp_servers.beot.url={proxy.proxy_url(dest)}" in cmd
assert TOK not in join.chat_prompt(ainv, "proj") and key in join.chat_prompt(ainv, "proj")
assert TOK not in join.mcp_howto("https://r.example", dest) and proxy.proxy_url(dest) in join.mcp_howto("https://r.example", dest)

# 무인 실행: 에이전트 환경의 ROOM_TOKEN은 대리 열쇠
seen = {}


def fake_run(cwd, cmd, env=None, timeout=None, **k):
    seen.update(env=env, cmd=cmd)
    return 0, []


agent.task_turn(dest, {"room_url": "https://r.example", "name": "bob"}, TOK, set(), True, "codex", fake_run, out=lambda *a: None, agent="codex", prompt="q")
assert seen["env"]["ROOM_TOKEN"] == key and TOK not in json.dumps(seen["env"]) and TOK not in " ".join(seen["cmd"]), "무인 실행 환경 · 명령줄에 프로젝트 토큰이 없다"

# 한 파일 실행(저장소 없음)은 옛 방식 그대로
real = join.secret_store
join.secret_store = None
try:
    assert join.migrate(dest) == [] and join.agent_inv(dest, {"room_url": "https://r.example", "name": "bob"}, TOK)["room_token"] == TOK
finally:
    join.secret_store = real
print("OK test_token_migrate")
