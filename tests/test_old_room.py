"""M1 전에 만든 프로젝트(fixtures/room_pre_m1.db)가 M1 뒤에도 켜지는지 본다(설계 M1 5절 시험 1 · 2). 실행: python test_old_room.py
프로젝트마다 새 프로세스에서 beot.server를 import한다. server는 import 때 환경 변수를 읽기 때문이다."""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURE = os.path.join(ROOT, "tests", "fixtures", "room_pre_m1.db")

# 자식 프로세스: 리더 비밀번호(고정 DB를 만들 때 정한 시험용 값)로 로그인하고 /api/state를 부른다.
CHILD = r"""
import json
from starlette.testclient import TestClient
from beot import server
c = TestClient(server.Bearer(server.mcp.streamable_http_app()))
tok = c.post("/api/login", json={"name": "alice", "password": "old-room-pw"}).json()["token"]
r = c.get("/api/state", headers={"Authorization": "Bearer " + tok})
owner = {"name": "alice", "role": "owner", "via": "session"}
print(json.dumps({"status": r.status_code, "tasks": len(r.json().get("tasks", [])), "listed": len(server.room.task_list(owner)),
                  "ms_kinds": [e["kind"] for e in server.room.task_thread(owner, 1) if e["kind"] == "task_milestone"]}))
"""


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


def run(extra, code=CHILD):
    tmp = tempfile.mkdtemp()
    db = os.path.join(tmp, "room.db")
    shutil.copy(FIXTURE, db)  # 고정 DB는 바꾸지 않는다
    env = {**os.environ, "ROOM_DB": db, "PYTHONIOENCODING": "utf-8", "PYTHONPATH": ROOT, **extra}
    for k in ("ROOM_GIT", "ROOM_GITHUB_REPO", "ROOM_GITHUB_TOKEN", "ROOM_GITHUB_API", "ROOM_FILES"):
        if k not in extra:
            env.pop(k, None)
    r = subprocess.run([sys.executable, "-c", code], env=env, cwd=tmp, capture_output=True, text=True, encoding="utf-8", timeout=120)
    return r, tmp


def state_ok(r):
    if r.returncode:
        print(r.stderr[-2000:])
        return False
    out = json.loads(r.stdout.strip().splitlines()[-1])
    return out["status"] == 200 and out["tasks"] == 2 and out["listed"] == 2 and out["ms_kinds"] == []  # 옛 마일스톤 기록은 일 기록에 보이지 않는다


r, _ = run({"ROOM_GIT": "local"})  # ROOM_FILES를 지우므로 파일 탭 원본은 임시 폴더의 files/에 생긴다
check("M1 전 로컬 방식 프로젝트: 로그인 · /api/state 200, 일 2개, 마일스톤 열이 남아도 task_list가 돈다", state_ok(r))

r, _ = run({"ROOM_GIT": "github", "ROOM_GITHUB_REPO": "owner/old-room", "ROOM_GITHUB_TOKEN": "fake-test-token",
            "ROOM_GITHUB_API": "http://127.0.0.1:9"})  # 닿지 않는 로컬 주소: 네트워크에 기대지 않는다
check("M1 전 GitHub 방식 프로젝트: 로그인 · /api/state 200, 일 2개", state_ok(r))

# M1-5 · A6: ROOM_GIT 없이 serve를 켜면 멈추고 저장소 연결을 안내한다. 관리 명령(set-password)은 된다. DB는 그대로다
with socket.socket() as _s:
    _s.bind(("127.0.0.1", 0)); _port = _s.getsockname()[1]
r, tmp = run({}, f"import sys; from beot import server; sys.exit(server.main(['serve', '--port', '{_port}']))")
check("git 없는 프로젝트의 serve는 0이 아닌 코드로 멈추고 ROOM_GIT=local을 안내한다", r.returncode != 0 and "ROOM_GIT=local" in r.stderr and os.path.exists(os.path.join(tmp, "room.db")))
r = subprocess.run([sys.executable, "-m", "beot", "server", "set-password", "alice", "--stdin"], input="new-old-room-pw\n", env={**{k: v for k, v in os.environ.items() if not k.startswith("ROOM_")}, "ROOM_DB": os.path.join(tmp, "room.db"), "PYTHONUTF8": "1", "PYTHONPATH": ROOT},
                   cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=120)
check("같은 환경에서 관리 명령 set-password는 된다", r.returncode == 0 or print(r.stderr[-1500:]))
