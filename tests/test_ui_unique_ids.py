"""N4f: 화면 파일 하나 안에 같은 id가 두 번 나오면 안 된다(getElementById는 첫째만 준다: 새 비밀번호 칸 `rp`와 공개 확인 상자가 겹쳐
confirm_public이 늘 false였다). 정적 id(`id="..."`)만 센다. 실행: python test_ui_unique_ids.py"""
import _path  # noqa: F401
import re
from collections import Counter
from pathlib import Path

UI = Path(__file__).resolve().parent.parent / "ui"


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


for page in ("index.html", "app-shell.html"):
    ids = re.findall(r'\bid="([^"]+)"', (UI / page).read_text(encoding="utf-8"))
    dup = sorted(i for i, n in Counter(ids).items() if n > 1)
    check(f"{page}: 같은 id가 두 번 나오지 않는다 {dup}", not dup)

shell = (UI / "app-shell.html").read_text(encoding="utf-8")
check("프로젝트 만들기 창: 공개 확인 상자는 rpub, 비밀번호 칸 rp와 따로 읽는다", 'id="rpub"' in shell and '$("rpub").checked' in shell and '$("rp").checked' not in shell)
