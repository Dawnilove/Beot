"""앱 창(ui/app-shell.html) 새 모양 확인(1.3.0 N4d). 실행: python test_app_shell_look.py
인라인 style 0 · 옛 토큰 0 · 첫 테마 자리 · 단계 길 순수 함수(node)를 본다."""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

os.environ["ROOM_DB"] = os.path.join(tempfile.mkdtemp(), "room.db")  # server.py가 import 때 이 DB를 연다

ROOT = Path(__file__).resolve().parent.parent
UI = ROOT / "ui"
shell = (UI / "app-shell.html").read_text(encoding="utf-8")

# 1. CSP 규칙: HTML의 style="" · el의 style 속성 · innerHTML 0 (CSSOM el.style.*는 막히지 않지만 클래스로 바꿨다)
assert not re.search(r'style\s*=\s*"', shell.split("</style>", 1)[1]), "인라인 style=\"가 남았다"
assert "cssText" not in shell and 'setAttribute("style"' not in shell and "innerHTML" not in shell
assert "googleapis" not in shell
print("PASS 인라인 style · innerHTML · 외부 글꼴 0")

# 2. 옛 토큰 이름 0 (새 이름은 tokens.css가 준다)
for old in ("--soft", "--off", "--line2", "--hot", "--sans", "--ok", "--no", "prefers-color-scheme"):
    assert old not in shell, old
    assert old not in (UI / "help.css").read_text(encoding="utf-8"), old
print("PASS 옛 토큰 0")

# 3. 첫 테마 자리: <title> 바로 뒤, 첫 <style> 앞. 앱 페이지에서 tokens.css · theme.js로 바뀐다
head = shell.split("<style>", 1)[0]
assert head.rstrip().endswith("<!--THEME-->") or "<!--THEME-->" in head.split("<title>", 1)[1], "<!--THEME--> 자리"
assert shell.count("<!--THEME-->") == 1 and shell.index("<!--THEME-->") > shell.index("<title>")
from beot import app  # noqa: E402

page = app.with_help(shell)
assert "<!--THEME-->" not in page and 'beot-theme-v5' in page and '--brand' in page
assert page.index("beot-theme-v5") < page.index("<main>"), "테마 스크립트는 본문보다 먼저 와야 첫 그림 전에 돈다"
assert page.count("</script>") == shell.count("</script>") + 3
print("PASS 첫 테마 자리 · 앱 페이지 삽입")

# 4. 단계 길 순수 함수(node): 화면 이름 → 길의 자리(없으면 -1)
node = shutil.which("node")
if node:
    a = shell.index("var ROAD=")
    b = shell.index("function drawRoad")
    code = shell[a:b] + "\nconsole.log(JSON.stringify(['profile','choice','new','auth','home','files','settings','constructor'].map(roadAt)));"
    r = subprocess.run([node, "-e", code], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "[0,1,1,2,3,-1,-1,-1]", r.stdout
    print("PASS 단계 길 자리 roadAt")
else:
    print("SKIP node 없음")

# 5. 단계 길의 선: 칸(li) 전체가 아니라 점 가운데에서 다음 점 가운데까지 긋는다. 칸 전체에 그으면 굵은 선이 지금 점에 닿기 전에 끝난다.
#    선언 순서 · 공백과 상관없이 본다: 세로 가운데 맞춤(top · bottom · height · margin), 굵은 선 규칙에는 top 이 없다, 옛 첫 · 끝 칸 규칙이 없다
m = re.search(r"\.road li:not\(:last-child\)::before\{([^}]*)\}", shell)
assert m, "단계 길의 선 규칙이 없다"
decl = {k.strip(): v.strip() for k, v in (d.split(":", 1) for d in m.group(1).split(";") if ":" in d)}
for k, v in {"left": "50%", "width": "100%", "top": "0", "bottom": "calc(100% - 18px)", "height": "0", "margin": "auto 0"}.items():
    assert decl.get(k) == v, f"단계 길의 선 {k}:{v} (지금 {decl.get(k)})"
assert decl.get("border-top", "").startswith("1px solid"), "단계 길의 선은 테두리로 긋는다"
p = re.search(r"\.road li\.passed::before\{([^}]*)\}", shell)
assert p and "border-top:2px" in p.group(1) and not re.search(r"(^|;)\s*(top|height)\s*:", p.group(1)), "지난 선은 굵기만 바꾼다(top · height 를 또 주지 않는다)"
assert not re.search(r"\.road li:(first|last)-child::before", shell), "옛 첫 · 끝 칸 선 규칙이 남아 있다"
print("PASS 단계 길의 선은 점에서 점까지")

# 6. 접힌 카드 · 펼친 카드의 간격 규칙이 빈 입력칸(input 은 항상 :empty)을 빼지 않는다: 빈 p · div · ul 만 뺀다
assert "summary~:not(:empty)" not in shell, "summary 뒤 간격 규칙이 input 까지 뺀다(:not(:empty))"
assert shell.count("summary~:not(:is(p,div,ul):empty)") >= 4, "빈 p · div · ul 만 빼는 간격 규칙이 4곳에 있어야 한다"
print("PASS 펼친 카드 안 입력칸 위 간격")
