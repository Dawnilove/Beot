"""도우미의 네트워크 git 한도(구상 1장 T5): 응답하지 않는 원격에 fetch하면 한도 안에 끝나고 agent.log에 실패 1줄. 실행: python test_net_git.py"""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)
import os
import socket
import subprocess
import tempfile
import time
from pathlib import Path

from beot import agent, join

fails = []


def check(name, ok):
    print(("PASS " if ok else "FAIL ") + name)
    if not ok:
        fails.append(name)


env = join.net_env({"PATH": "p"})
check("net_env: 터미널 · 자격 증명 창을 막는다", env["GIT_TERMINAL_PROMPT"] == "0" and env["GCM_INTERACTIVE"] == "never" and env["PATH"] == "p")
check("C5 net_env: 빈 GIT_ASKPASS는 지우고 값이 있으면 둔다", "GIT_ASKPASS" not in join.net_env({"GIT_ASKPASS": ""}) and join.net_env({"GIT_ASKPASS": "a"})["GIT_ASKPASS"] == "a")

srv = socket.socket()  # 연결은 받고 답하지 않는 원격(멈춘 네트워크)
srv.bind(("127.0.0.1", 0))
srv.listen(5)
repo = Path(tempfile.mkdtemp())
subprocess.run(["git", "init", "-q", str(repo)], check=True)
subprocess.run(["git", "-C", str(repo), "remote", "add", "origin", f"http://127.0.0.1:{srv.getsockname()[1]}/r.git"], check=True)
(repo / ".git" / "beot").mkdir()
join.GIT_TIMEOUT = 2

t = time.time()
try:
    join.net_git(repo, "fetch", "-q", "origin")
    got = None
except SystemExit as e:
    got = str(e)
check("net_git: 한도를 넘으면 손자(git-remote-http)까지 끝내고 SystemExit", got is not None and "2초" in got and time.time() - t < 30)

t = time.time()
r = agent.merge_main(repo, 7, repo)
log = (repo / ".git" / "beot" / "agent.log").read_text(encoding="utf-8")
check("merge_main: fetch 시간 초과는 병합하지 않고 실패 1줄", r is None and time.time() - t < 30 and log.count("fetch 실패") == 1)
srv.close()

# 콘솔 없는 도우미가 git을 띄울 때 터미널 창이 뜨지 않는다(2026-11-21: 실행마다 창이 열렸다)
r = join.run("git", "--version", check=False)
check("run: git을 창 없이 실행하고 결과를 돌려준다", r.returncode == 0 and "git" in r.stdout)
_seen = []


def _fake(*a, **kw):
    _seen.append(kw.get("creationflags", 0))
    raise OSError("stop")  # 인자만 보고 실제로 띄우지 않는다


_orig = (join.subprocess.run, join.subprocess.Popen)
join.subprocess.run = join.subprocess.Popen = _fake
try:
    for call in (lambda: join.run("git", "status"), lambda: join.net_git(repo, "fetch")):
        try:
            call()
        except OSError:
            pass
finally:
    join.subprocess.run, join.subprocess.Popen = _orig
check("run · net_git: CREATE_NO_WINDOW로 띄운다", os.name != "nt" or (len(_seen) == 2 and all(f & 0x08000000 for f in _seen)))

print("모두 통과" if not fails else f"실패 {len(fails)}개")
raise SystemExit(1 if fails else 0)
