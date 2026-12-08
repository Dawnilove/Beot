"""beot_main(하위 명령)·paths(.exe 안팎의 경로) 시험. 실행: python test_main.py"""
import _path
import importlib
import os
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp())
from beot import paths

# 묶이지 않은 상태: 읽기 전용 파일과 곁 파일이 같은 폴더, 자기 자신은 beot_main.py 하위 명령
assert not paths.FROZEN and paths.RES == paths.APP == _path.ROOT
assert paths.self_cmd("server", "serve") == [sys.executable, str(paths.RES / "beot_main.py"), "server", "serve"]
assert os.path.exists(paths.data_file("ui", "app.js")) and os.path.exists(paths.data_file("VERSION"))

# 묶인 상태 흉내: _MEIPASS(읽기 전용 묶음)와 .exe 위치가 다르다
fake_exe = tmp / "app" / "beot.exe"; (tmp / "meipass").mkdir(); fake_exe.parent.mkdir()
real_exe = sys.executable
sys.frozen, sys._MEIPASS, sys.executable = True, str(tmp / "meipass"), str(fake_exe)
try:
    importlib.reload(paths)
    assert paths.FROZEN and paths.RES == tmp / "meipass" and paths.APP == fake_exe.parent
    assert paths.self_cmd("server", "serve") == [str(fake_exe), "server", "serve"]
    assert paths.data_file("worker", "index.js") == str(tmp / "meipass" / "worker" / "index.js")
    from beot import join
    assert join._hint() == "beot join"
finally:
    del sys.frozen, sys._MEIPASS
    sys.executable = real_exe
    importlib.reload(paths)
from beot import join
assert join._hint() == "python join.py"

# 하위 명령 분기
import beot_main
assert beot_main.main([]) == 2 and beot_main.main(["nope"]) == 2
# A2: .exe를 인자 없이 열면 앱으로 간다(마법사를 지웠다). 앱 모듈은 가짜로 바꿔 끼운다
import types
_went = []
sys.modules["beot.app"], _real_app = types.SimpleNamespace(main=lambda a: _went.append(a) or 0), sys.modules.get("beot.app")
sys.frozen = True
try:
    assert beot_main.main([]) == 0 and _went == [[]], _went
finally:
    del sys.frozen
    sys.modules.pop("beot.app")
    if _real_app:
        sys.modules["beot.app"] = _real_app
env = {**os.environ, "ROOM_DB": str(tmp / "room.db"), "PYTHONUTF8": "1"}
sqlite3.connect(tmp / "room.db").execute("create table t(x)").connection.commit()
r = subprocess.run(paths.self_cmd("backup", str(tmp / "out")), env=env, capture_output=True, text=True, encoding="utf-8")
assert r.returncode == 0 and "백업 완료" in r.stdout and len(list((tmp / "out").glob("backup-*.zip"))) == 1, r
r = subprocess.run(paths.self_cmd("server", "serve", "--help"), env=env, capture_output=True, text=True, encoding="utf-8")
assert r.returncode == 0 and "--port" in r.stdout, r.stderr[-300:]
r = subprocess.run(paths.self_cmd("join", "--help"), env=env, capture_output=True, text=True, encoding="utf-8")
assert r.returncode == 0 and "--start" in r.stdout, r.stderr[-300:]
r = subprocess.run(paths.self_cmd("start", "--help"), env=env, capture_output=True, text=True, encoding="utf-8")
assert r.returncode == 0 and "--dry-run" in r.stdout, r.stderr[-300:]
r = subprocess.run(paths.self_cmd("owner", "--help"), env=env, capture_output=True, text=True, encoding="utf-8")
assert r.returncode == 0 and "invite" in r.stdout and "teardown" in r.stdout, r.stderr[-300:]
# U4: Edge·Chrome이 있으면 앱 창(--app)으로 열고, 토큰(#t=)이 든 주소는 프로세스 인수에 남으므로 기본 브라우저로 연다
_calls, _wb = [], []
_real = (paths.app_browser, paths.subprocess.Popen, paths.webbrowser.open)
paths.app_browser = lambda: "/x/msedge.exe"
paths.subprocess.Popen = lambda a, **k: _calls.append(a)
paths.webbrowser.open = lambda u: _wb.append(u) or True
paths.open_url("http://127.0.0.1:8780/ui"); paths.open_url("http://127.0.0.1:8780/ui#t=SECRET")
assert _calls == [["/x/msedge.exe", "--app=http://127.0.0.1:8780/ui", paths.APP_WINDOW_SIZE]] and paths.APP_WINDOW_SIZE == "--window-size=1180,780" and _wb == ["http://127.0.0.1:8780/ui#t=SECRET"], (_calls, _wb)
paths.app_browser = lambda: None; paths.open_url("http://127.0.0.1:8780/ui")
assert _wb[-1] == "http://127.0.0.1:8780/ui", "Edge·Chrome이 없으면 기본 브라우저"
paths.app_browser, paths.subprocess.Popen, paths.webbrowser.open = _real
# #2 사용자에게 보이는 명령 글: 소스는 python -m beot, exe는 beot.exe. #3 GitHub 오류는 스택 없이 안내. #4 콘솔 코드 페이지는 콘솔일 때만
assert paths.cli("start", "--room", "team-a") == "python -m beot start --room team-a" and "<" not in paths.cli("server", "set-password", "kim")
paths.FROZEN = True; assert paths.cli("owner", "unbind-admin") == "beot.exe owner unbind-admin"; paths.FROZEN = False
import beot.main as _bm, io, contextlib
from beot.git_error import GitError
import beot.start as _bs
_old = _bs.main
_bs.main = lambda argv: (_ for _ in ()).throw(GitError("GitHub GET /repos/a/test -> 404: Not Found"))
_err = io.StringIO()
with contextlib.redirect_stderr(_err):
    _rc = _bm.main(["start"])
_bs.main = _old
assert _rc == 1 and "GitHub 오류" in _err.getvalue() and "404" in _err.getvalue() and "Traceback" not in _err.getvalue(), _err.getvalue()
_bs.main = lambda argv: (_ for _ in ()).throw(ValueError("다른 오류는 그대로 던진다"))
try:
    _bm.main(["start"]); raise AssertionError("ValueError가 삼켜졌다")
except ValueError:
    pass
_bs.main = _old
_bm.console_utf8()  # 파이프·파일로 나갈 때(isatty 아님)는 아무것도 바꾸지 않는다. 예외 없이 끝나야 한다
print("OK: main·paths 검사 통과")
