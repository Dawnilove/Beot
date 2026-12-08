"""실행 진입점(PyInstaller 시작점이자 하위 프로세스 실행용). 실제 코드는 beot/main.py에 있다."""
import sys

from beot.main import main

if __name__ == "__main__":
    sys.exit(main())
