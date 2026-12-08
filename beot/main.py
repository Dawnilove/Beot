"""벗 진입점. 하나의 프로그램(beot.exe 또는 python -m beot)이 하위 명령으로 모든 일을 한다.

  start    리더 시작 도우미 (beot/start.py)
  join     팀원 도우미 (join.py)
  server   프로젝트 서버와 관리 명령 (server.py: serve, init, add-member …)
  backup   백업 (backup.py)
  owner    서버장 모드 (owner.py: setup, invite, hosts, status, revoke, teardown)
  app      앱 화면: 서버 연결·계정·내 프로젝트를 한 창에서 (app.py)
각 모듈은 쓸 때만 읽는다(server는 불러오는 순간 환경 변수를 읽는다).
"""
import atexit
import importlib
import os
import sys

COMMANDS = ("start", "join", "server", "backup", "owner", "app", "watch", "file", "agent", "proxy", "tf_check")


def console_utf8():
    """Windows 콘솔(PowerShell 5.1 등)은 기본이 한글 코드 페이지라 UTF-8 출력이 깨진다. 콘솔로 나갈 때만 UTF-8로 바꾸고, 끝나면 되돌린다(#4)."""
    if os.name != "nt" or not (sys.stdout and sys.stdout.isatty()):
        return
    import ctypes
    k = ctypes.windll.kernel32
    old = k.GetConsoleOutputCP()
    if old != 65001 and k.SetConsoleOutputCP(65001):
        atexit.register(k.SetConsoleOutputCP, old)


def main(argv=None):
    console_utf8()
    for s in (sys.stdout, sys.stderr):  # .exe는 PYTHONUTF8을 따르지 않는다. 파일·파이프(서버 기록, start의 출력 읽기)는 UTF-8로 맞춘다
        if s and hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv and getattr(sys, "frozen", False):  # .exe를 더블클릭하면 앱을 연다(프로젝트는 앱에서 만든다, A2)
        argv = ["app"]
    if argv[:1] == ["take"]:  # beot take <일 번호> = 다른 PC가 맡은 내 일을 이 PC로 옮긴다(S17a (h))
        if not argv[1:] or argv[1] in ("-h", "--help"):  # join --take 로 넘기면 join의 사용법이 나오고 종료 2가 된다
            print("사용: beot take <일 번호>\n  다른 PC가 맡은 내 일을 이 PC로 옮기고 작업 폴더를 연다.")
            return 0 if argv[1:] else 2
        argv = ["join", "--take", *argv[1:]]
    if not argv or argv[0] not in COMMANDS:
        print("사용: beot <" + "|".join(COMMANDS) + "|take> [옵션]\n  예: beot start   /   beot join --server example.com   /   beot server serve   /   beot take 12")
        return 2
    sys.argv = [f"beot {argv[0]}", *argv[1:]]  # argparse 도움말과 오류 문구에 하위 명령 이름이 나오게 한다
    try:
        return importlib.import_module("beot." + argv[0]).main(argv[1:]) or 0
    except Exception as e:  # GitHub·git 오류는 스택 대신 다음 할 일을 알려 준다(#3)
        if type(e).__name__ != "GitError":
            raise
        print(f"GitHub 오류: {e}\n저장한 저장소 설정(소유자/이름)과 토큰이 맞는지 확인한다. 설정은 내 폴더의 Beot/host 아래 프로젝트 폴더에 있는 beot.config.json의 repo 항목이다.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
