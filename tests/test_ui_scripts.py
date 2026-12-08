"""화면 스크립트 묶음(UI_SCRIPTS 순서)이 한 전역 범위에서 문법 오류 · 이름 겹침 없이 이어지는지 본다(설계 8.2).
실행: python test_ui_scripts.py"""
import _path  # noqa: F401
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from _js import UI, UI_SCRIPTS, ui_source


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


check("UI_SCRIPTS 파일이 모두 있다", all((UI / n).is_file() for n in UI_SCRIPTS))
html = (UI / "index.html").read_text(encoding="utf-8")
body = html.split("</head>", 1)[1]  # <head>의 theme.js(동기, 첫 그림 전)는 UI_SCRIPTS 밖이다
check("index.html 본문이 UI_SCRIPTS와 같은 순서로 싣는다", re.findall(r'<script src="/ui/([^"]+)"', body) == list(UI_SCRIPTS))
check("<head>가 theme.js를 동기로 싣는다", '<script src="/ui/theme.js"></script>' in html.split("</head>", 1)[0])

src = ui_source()
# 맨 위(들여쓰기 없음) 선언만 센다. const/let/class가 겹치면 SyntaxError, function은 조용히 덮어쓴다.
names = re.findall(r"^(?:async\s+)?(?:function\*?|const|let|var|class)\s+([A-Za-z_$][\w$]*)", src, re.M)
dup = sorted({n for n in names if names.count(n) > 1})
check(f"맨 위 선언 이름 중복 0 {dup}", not dup)

if not shutil.which("node"):
    print("SKIP node가 없어 문법 검사를 건너뛴다")
else:
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "all.js"
        f.write_text(src, encoding="utf-8")
        r = subprocess.run(["node", "--check", str(f)], capture_output=True, text=True, encoding="utf-8")
        check("node --check 통과 " + r.stderr[:300], r.returncode == 0)
