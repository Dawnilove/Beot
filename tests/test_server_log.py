"""프로젝트 서버가 꺼질 때 이유를 server.log에 남기는지 시험. 실행: python test_server_log.py
임시 폴더·빈 포트에서 서버를 따로 켠다(켜진 프로젝트와 상관없다). 종료 신호 시험은 Windows에서만 돈다."""
import _path
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

d = Path(tempfile.mkdtemp())
os.environ["ROOM_DB"] = str(d / "room.db")
from beot import server

# 꺼진 이유 문구
assert "오류 없음" in server._why(None)
assert "Ctrl+C" in server._why(KeyboardInterrupt())
assert "신호 21" in server._why(SystemExit(128 + 21)) and "코드 0" in server._why(SystemExit(0))
try:
    raise ValueError("boom")
except ValueError as e:
    w = server._why(e)
assert "ValueError: boom" in w and "Traceback" in w, w

# _log: 표준 출력이 server.log가 아니면(창 없는 실행) 직접 덧붙이고, 이미 server.log면 두 번 쓰지 않는다
server._log("직접 기록")
assert (d / "server.log").read_text(encoding="utf-8").count("직접 기록") == 1
real_out = sys.stdout
try:
    with open(server.LOG, "a", encoding="utf-8") as f:
        sys.stdout = f
        server._log("트레이 방식")
finally:
    sys.stdout = real_out
assert (d / "server.log").read_text(encoding="utf-8").count("트레이 방식") == 1, "표준 출력이 server.log면 한 번만 남는다"

# 종료 신호: 출력을 버리는 서버(start --background 방식)도 이유를 남기고, 종료 코드는 3(프로젝트 닫기)이 아니다
if os.name == "nt":
    room = d / "room"; room.mkdir()
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]
    env = {k: v for k, v in os.environ.items() if not k.startswith("ROOM_")}
    env.update(ROOM_DB=str(room / "room.db"), ROOM_GIT="local", ROOM_FILES=str(room / "files"), PYTHONUTF8="1")  # A6: git 없는 프로젝트는 켜지 않는다
    p = subprocess.Popen([sys.executable, "-m", "beot", "server", "serve", "--port", str(port)], cwd=_path.ROOT, env=env,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
    log = room / "server.log"
    for _ in range(100):
        if log.exists() and "서버 시작" in log.read_text(encoding="utf-8"):
            break
        time.sleep(0.2)
    time.sleep(3)  # uvicorn이 신호 처리기를 단 뒤에 보낸다
    p.send_signal(signal.CTRL_BREAK_EVENT)
    rc = p.wait(20)
    txt = log.read_text(encoding="utf-8")
    assert "서버 시작" in txt and "종료 신호로 종료" in txt, txt
    assert rc == 128 + 21 and rc != 3, rc

print("OK: 서버 종료 이유 기록 시험 통과")
