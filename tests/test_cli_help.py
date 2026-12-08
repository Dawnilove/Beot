"""설치 파일 연기 시험(A94)의 빌드 없는 부분: `beot <명령> --help`가 모든 명령에서 import 오류 없이 도움말을 보이고 0으로 끝난다.
.exe 자체는 시험하지 않는다(빌드가 필요하다). 실행: python test_cli_help.py"""
import _path  # noqa: F401
import os
import subprocess
import tempfile

from beot import main as beot_main, paths

tmp = tempfile.mkdtemp()
env = {**os.environ, "PYTHONUTF8": "1", "ROOM_DB": os.path.join(tmp, "room.db")}  # server는 import 때 ROOM_DB를 읽는다
bad = []
for c in beot_main.COMMANDS:
    r = subprocess.run(paths.self_cmd(c, "--help"), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    if r.returncode != 0 or "usage:" not in r.stdout or "Traceback" in r.stderr:
        bad.append((c, r.returncode, r.stderr[-300:]))
    else:
        print("PASS", c, "--help")
assert not bad, f"FAIL --help: {bad}"
print("모두 통과")
