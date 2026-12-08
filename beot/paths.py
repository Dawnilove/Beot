"""파일 위치와 자기 자신을 다시 실행하는 명령. .exe(PyInstaller)로 묶어도 같은 코드가 동작하게 한다.

RES: 읽기 전용으로 묶이는 파일(ui/, VERSION, worker/ 등). 묶으면 임시 폴더(_MEIPASS), 아니면 이 파일의 폴더.
APP: 사용자가 곁에 두는 파일(tools/, backups/). 묶으면 .exe가 있는 폴더, 아니면 RES와 같다.
"""
import os
import subprocess
import sys
import webbrowser
from pathlib import Path

FROZEN = bool(getattr(sys, "frozen", False))
RES = Path(sys._MEIPASS) if FROZEN else Path(__file__).resolve().parent.parent  # 소스일 때는 저장소 루트(ui/, VERSION이 있는 곳)
APP = Path(sys.executable).resolve().parent if FROZEN else RES


def portable_root(frozen, exe_dir):
    """포터블 판정: 묶은 앱이고 beot.exe 옆에 표시 파일 portable이 있으면 그 옆 data 폴더. 아니면 None(설치판과 똑같다)."""
    return exe_dir / "data" if frozen and (exe_dir / "portable").is_file() else None


PORTABLE = portable_root(FROZEN, APP.parent)  # 같은 PC의 설치판(리더)과 다른 계정으로 동시에 쓰려고 계정 상태를 모두 여기로 옮긴다


def beot_home():
    """~/Beot: 앱 · 호스트 · owner 설정과 팀원 작업 폴더의 뿌리. 포터블이면 data/Beot."""
    return PORTABLE / "Beot" if PORTABLE else Path.home() / "Beot"


def local_home():
    """%LOCALAPPDATA%\\Beot: 토큰 저장소 · 안내 폴더. ~/Beot와 형제로 둔다(~/Beot는 Codex 샌드박스 사용자가 읽는다, 결정 기록 ⑪-3)."""
    if PORTABLE:
        return PORTABLE / "Local"
    la = os.environ.get("LOCALAPPDATA") if os.name == "nt" else None
    return Path(la) / "Beot" if la else Path.home() / ".config" / "beot"


def env_prefix():
    """사용자 환경 변수 이름의 머리. 포터블은 설치판 · 다른 포터블과 겹치지 않게 data 경로의 해시를 붙인다."""
    if not PORTABLE:
        return "BEOT_"
    import hashlib
    return f"BEOT_P{hashlib.sha256(str(PORTABLE).lower().encode()).hexdigest()[:6].upper()}_"


def cli(*args):
    """사용자에게 보여 줄 명령 글. exe면 beot.exe, 소스면 python -m beot. <>나 자리표시자 없이 그대로 칠 수 있게 쓴다."""
    return " ".join(["beot.exe" if FROZEN else "python -m beot", *args])


def self_cmd(*args):
    """이 프로그램을 하위 명령으로 다시 실행하는 명령 목록. 예: self_cmd("server", "serve") """
    return [sys.executable, *args] if FROZEN else [sys.executable, str(RES / "beot_main.py"), *args]


def data_file(*parts):
    """묶인 읽기 전용 파일의 경로. 예: data_file("ui", "app.js"), data_file("worker", "index.js")"""
    return os.path.join(RES, *parts)


APP_WINDOW_SIZE = "--window-size=1180,780"  # 앱 창의 시작 크기. 사용자가 줄일 수 있고, 760px 이하가 되면 화면이 휴대폰 배치(아래 탭)로 바뀐다


def app_browser():
    """주소창 없는 앱 창을 여는 Edge나 Chrome의 경로. 없으면 None(Windows만)."""
    if os.name != "nt":
        return None
    for var, rel in (("ProgramFiles(x86)", r"Microsoft\Edge\Application\msedge.exe"), ("ProgramFiles", r"Microsoft\Edge\Application\msedge.exe"),
                     ("ProgramFiles", r"Google\Chrome\Application\chrome.exe"), ("LOCALAPPDATA", r"Google\Chrome\Application\chrome.exe")):
        exe = Path(os.environ.get(var, "")) / rel
        if os.environ.get(var) and exe.is_file():
            return str(exe)
    return None


def webview_window_exe():
    """WebView2 창을 여는 런처(beot.exe)의 경로. 앱 서버의 로컬 주소일 때만 쓰고, 런처가 없거나 WebView2 런타임이 없으면 None(그러면 Edge 앱 창으로 돌아간다)."""
    exe = os.environ.get("BEOT_WINDOW_EXE") or (str(APP.parent / "beot.exe") if FROZEN else "")
    if os.name != "nt" or not exe or not os.path.isfile(exe) or os.environ.get("BEOT_FORCE_NO_WEBVIEW2") == "1":  # 마지막 조건: 런타임이 있는 PC에서 폴백을 시험하는 용도
        return None
    import winreg
    guid = r"SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"  # WebView2 런타임 설치 표시
    for root, sub in ((winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node" + guid[8:]), (winreg.HKEY_LOCAL_MACHINE, guid), (winreg.HKEY_CURRENT_USER, guid)):
        try:
            with winreg.OpenKey(root, sub) as k:
                if winreg.QueryValueEx(k, "pv")[0] not in ("", "0.0.0.0"):
                    return exe
        except OSError:
            continue
    return None


def open_app_window(url):
    """벗 앱 화면(앱 서버 주소)을 연다: WebView2 창, 안 되면 open_url(Edge 앱 창·기본 브라우저). 프로젝트 화면 같은 다른 주소는 open_url을 쓴다(창이 하나라 앞으로 가져오기만 하기 때문)."""
    if win := webview_window_exe():
        try:  # 창 프로세스만 따로 뜬다. 창을 닫아도 앱 서버·트레이는 남는다. 이미 창이 있으면 앞으로 가져온다
            subprocess.Popen([win, "--webview-window", url], creationflags=0x00000008 | 0x00000200, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except OSError:
            pass
    return open_url(url)


def open_url(url):
    """주소를 연다. Edge·Chrome이 있으면 앱 창(--app)으로, 없으면 기본 브라우저.
    '#t=' 토큰이 든 주소는 앱 창의 프로세스 인수에 남아 다른 프로그램이 읽을 수 있어서(2026-11-05 확인) 기본 브라우저로 연다."""
    exe = None if "#t=" in url else app_browser()
    if exe:
        try:
            subprocess.Popen([exe, f"--app={url}", APP_WINDOW_SIZE], creationflags=0x00000008 | 0x00000200)  # DETACHED_PROCESS | NEW_PROCESS_GROUP
            return True
        except OSError:
            pass
    return webbrowser.open(url)

