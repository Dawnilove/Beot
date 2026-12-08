"""화면이 서버의 CSP(style-src 'self' · script-src 'self')에 걸리는 것을 글 검사로 막는다(설계 6.1).
앱 창(ui/app-shell.html)은 CSP 헤더가 없어 검사하지 않는다. 실행: python test_ui_csp.py"""
import _path  # noqa: F401
import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UI = ROOT / "ui"
SERVER = (ROOT / "beot" / "server.py").read_text(encoding="utf-8")


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


# server.py를 불러오지 않고(starlette가 없어도 돌게) UI_FILES 키만 읽는다
ui_files = next(set(ast.literal_eval(n.value).keys() if isinstance(n.value, ast.Dict) else ())
                for n in ast.parse(SERVER).body if isinstance(n, ast.Assign) and any(getattr(t, "id", "") == "UI_FILES" for t in n.targets))
check("UI_FILES를 읽었다", "/ui" in ui_files)

html = (UI / "index.html").read_text(encoding="utf-8")
check('index.html: style=" 0', 'style="' not in html and "style='" not in html)
check("index.html: <style 0", "<style" not in html)
check("index.html: src 없는 <script> 0", not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", html))
check("index.html: on*= 처리기 0", not re.search(r"<[^>]+\son[a-z]+\s*=", html))

for f in sorted(UI.rglob("*")):
    if f.suffix in (".html", ".css", ".js", ".json") and f.is_file():
        check(f"{f.relative_to(UI)}: googleapis 0", "googleapis" not in f.read_text(encoding="utf-8"))

for f in sorted(UI.glob("*.js")):
    s = f.read_text(encoding="utf-8")
    check(f"{f.name}: style= 0", not re.search(r"\bstyle\s*=", s))
    check(f"{f.name}: el() 속성 style: 0", not re.search(r"[{,]\s*[\"']?style[\"']?\s*:", s))
    check(f"{f.name}: setAttribute('style') 0", not re.search(r"setAttribute\(\s*[\"']style[\"']", s))
    check(f"{f.name}: innerHTML 0", "innerHTML" not in s)

# 싣는 파일의 /ui/ 경로는 모두 UI_FILES에 있어야 한다(글꼴 · 로고는 서버의 따로 된 경로다)
own = set(re.findall(r'(?:src|href)="(/ui/[^"#?]*)"', html))
own = {p for p in own if not p.startswith(("/ui/fonts/", "/ui/logo/"))}
check(f"싣는 /ui/ 경로가 UI_FILES에 있다 {sorted(own - ui_files)}", own <= ui_files)
for p in sorted(ui_files - {"/ui"}):
    check(f"UI_FILES {p} 파일이 있다", (UI / p.removeprefix("/ui/")).is_file())
