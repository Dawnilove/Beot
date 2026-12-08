"""ui/tokens.css의 테마 4개 hex에서 WCAG 대비를 계산한다(설계 8.2 · REPORT_테마4.md의 기준). 표준 라이브러리만 쓴다.
실행: python test_ui_tokens.py"""
import _path  # noqa: F401
import re
from pathlib import Path

CSS = (Path(__file__).resolve().parent.parent / "ui" / "tokens.css").read_text(encoding="utf-8")
THEMES = ("mun-meok", "mun-hanji", "mun-but", "mun-byeoru")


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


def block(selector):
    """selector { ... } 안의 글(중괄호 짝 1단계)."""
    m = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", CSS)
    return m.group(1) if m else ""


def tokens(theme):
    """공통 :root 위에 테마 블록을 덮은 {이름: 값}. var(--x)는 같은 표에서 풀어 준다."""
    t = {}
    for sel in (":root", ":root, :root[data-theme=\"mun-meok\"]", f':root[data-theme="{theme}"]'):
        for k, v in re.findall(r"(--[\w-]+)\s*:\s*([^;]+);", block(sel)):
            t[k] = v.strip()
    for k, v in list(t.items()):
        m = re.fullmatch(r"var\((--[\w-]+)\)", v)
        if m:
            t[k] = t[m.group(1)]
    return t


def lum(h):
    c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def ratio(a, b):
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


for theme in THEMES:
    t = tokens(theme)
    check(f"{theme}: 토큰 블록이 있다", "--fg" in t and "--brand" in t)
    hexes = {k: v for k, v in t.items() if re.fullmatch(r"#[0-9A-Fa-f]{6}", v)}
    for k in ("--bg", "--side", "--card", "--hover", "--fg", "--sub", "--dim", "--line", "--edge", "--brand", "--on-brand",
              "--s-doing", "--s-review", "--s-done", "--late", "--t-doing", "--t-review", "--t-done", "--t-late"):
        check(f"{theme}: {k}가 #RRGGBB", k in hexes)
    faces = [hexes[k] for k in ("--bg", "--card", "--side")]
    for f in faces:
        check(f"{theme}: --fg 대비 7 이상 16 이하 ({ratio(hexes['--fg'], f):.2f})", 7 <= ratio(hexes["--fg"], f) <= 16)
        check(f"{theme}: --sub 4.5 이상 ({ratio(hexes['--sub'], f):.2f})", ratio(hexes["--sub"], f) >= 4.5)
        check(f"{theme}: --dim 4.5 이상 ({ratio(hexes['--dim'], f):.2f})", ratio(hexes["--dim"], f) >= 4.5)
        check(f"{theme}: --edge 3 이상 ({ratio(hexes['--edge'], f):.2f})", ratio(hexes["--edge"], f) >= 3)
    for f in faces[:2]:
        check(f"{theme}: --brand 글자 4.5 이상 ({ratio(hexes['--brand'], f):.2f})", ratio(hexes["--brand"], f) >= 4.5)
        for k in ("--t-doing", "--t-review", "--t-done", "--t-late"):
            check(f"{theme}: {k} 4.5 이상 ({ratio(hexes[k], f):.2f})", ratio(hexes[k], f) >= 4.5)
    check(f"{theme}: --on-brand/--brand 4.5 이상", ratio(hexes["--on-brand"], hexes["--brand"]) >= 4.5)
    for k in ("--s-doing", "--s-review", "--s-done", "--late"):
        check(f"{theme}: {k} 선 3 이상 ({ratio(hexes[k], hexes['--card']):.2f})", ratio(hexes[k], hexes["--card"]) >= 3)

# 저장소 토큰(4.5.2): 공통 :root에 남는다
root = tokens("mun-meok")
check("공통 :root에 --r · --mono", "--r" in root and "--mono" in root)
check("공통 :root에 --font는 Noto Sans KR Variable", "Noto Sans KR Variable" in root["--font"] and "IBM Plex" not in root["--font"])
check("--soft 별칭이 --hover를 가리킨다(N4e가 지운다)", root.get("--soft") == root["--hover"])

# 화면 개선 B1 토큰 · 깊이 · 모션 · 껍데기 검증(설계_화면개선.md 4절 · 5.3절 계약 5 · 5.5절 B1)
UI = Path(__file__).resolve().parent.parent / "ui"
check("모서리 3단 토큰(--r 8px · --r-card 12px · --r-sheet 16px)", root.get("--r") == "8px" and root.get("--r-card") == "12px" and root.get("--r-sheet") == "16px")
for k in ("--edge-soft", "--shadow-1", "--shadow-2", "--shadow-3", "--tint", "--ctl-h", "--ctl-h-sm"):
    check(f"새 토큰 {k} 존재", k in root)
fs_keys = ("--fs-xs", "--fs-sm", "--fs-md", "--fs-lg", "--fs-xl", "--fs-2xl", "--fs-3xl")
check("글자 토큰 7개 모두 rem", all(k in root and root[k].endswith("rem") for k in fs_keys))
sp_keys = ("--sp-1", "--sp-2", "--sp-3", "--sp-4", "--sp-5", "--sp-6", "--sp-8")
check("간격 토큰 7개 존재", all(k in root for k in sp_keys))
check("조작 높이: (any-pointer: coarse) · 1100px 이하 44px, 기본 32px/28px",
      root.get("--ctl-h") == "32px" and root.get("--ctl-h-sm") == "28px"
      and re.search(r"@media\s*\(max-width:\s*1100px\),\s*\(any-pointer:\s*coarse\)\s*\{[^}]*--ctl-h:\s*44px", CSS) is not None)
check("prefers-contrast: more 에서 --edge-soft 는 --edge", re.search(r"@media\s*\(prefers-contrast:\s*more\)\s*\{[^}]*--edge-soft:\s*var\(--edge\)", CSS) is not None)
check("벼루 테마 그림자에 inset 위쪽 빛 1px", all("inset 0 1px 0" in tokens("mun-byeoru").get(k, "") for k in ("--shadow-1", "--shadow-2", "--shadow-3")))
check("prefers-reduced-motion 공통 1블록이 tokens.css에 있고 transform 전환 제외",
      re.search(r"@media\s*\(prefers-reduced-motion:\s*reduce\)\s*\{[^}]*transition-property:\s*opacity,\s*background-color,\s*color,\s*border-color\s*!important", CSS) is not None)

# 입력칸 면 --card · 선 --edge(3:1 이상)
APP_CSS = (UI / "app.css").read_text(encoding="utf-8")
inp_m = re.search(r"input\[type=text\][^{]*\{([^}]*)\}", APP_CSS)
check("app.css 입력칸이 면 --card · 선 --edge를 쓴다",
      inp_m is not None and "background:var(--card)" in inp_m.group(1) and "border:1px solid var(--edge)" in inp_m.group(1))
for theme in THEMES:
    t = tokens(theme)
    check(f"{theme}: 입력칸 선(--edge) vs 면(--card) 대비 3:1 이상 ({ratio(t['--edge'], t['--card']):.2f})",
          ratio(t["--edge"], t["--card"]) >= 3.0)

# U-34: .flag 테두리 · 배경 채움 없음
flag_blocks = re.findall(r"(?:^|[}\n])\s*(\.flag(?:\.[a-z-]+)?)\s*\{([^}]*)\}", APP_CSS)
check(".flag 규칙이 있다", len(flag_blocks) >= 1)
bad_flag = [
    sel for sel, body in flag_blocks
    if re.search(r"border(?:-color|-style)?\s*:\s*(?!0\b|none\b)", body)
    or re.search(r"background(?:-color)?\s*:\s*(?!none\b|transparent\b)", body)
]
check(f".flag 테두리 · 배경 채움 없음 {bad_flag}", not bad_flag)

# --edge-soft 는 ui/*.css 에서 틀 선택자에만 쓰인다(조작 요소 금지)
FRAME_OK = re.compile(r"^(?:\.dialog|\.insp|#dpanel|\.theme-menu|\.rail-more-menu|\.banner|\.stage\s*>\s*\.rail-foot|\.help-panel|\.member|\.mrow)$")
CTL_BAD = re.compile(r"(?:^|[\s>+~,])(?:button|input|select|textarea|\.btn\b|\.sm-b\b|\.search\b|\.seg\b|summary\b)")
bad_soft = []
used_soft = 0
for css_path in sorted(UI.glob("*.css")):
    if css_path.name == "tokens.css":
        continue
    raw = re.sub(r"/\*.*?\*/", "", css_path.read_text(encoding="utf-8"), flags=re.S)
    for m in re.finditer(r"([^{}@;]+)\{([^{}]*var\(--edge-soft\)[^{}]*)\}", raw):
        sels = [s.strip() for s in m.group(1).split(",") if s.strip()]
        used_soft += len(sels)
        for s in sels:
            if CTL_BAD.search(s) or not FRAME_OK.match(s):
                bad_soft.append(f"{css_path.name}: {s}")
check(f"--edge-soft가 ui/*.css 틀 선택자에만 쓰임 (사용 {used_soft}건, 위반 {bad_soft})", used_soft > 0 and not bad_soft)

# 계약 5(#rail-more 단추 + 빈 popover 틀이 #rail 안에, 기존 11개 단추 유지) · U-54 · U-62 · U-81
HTML = (UI / "index.html").read_text(encoding="utf-8")
rail_m = re.search(r'<nav\s+id="rail"[^>]*>(.*?)</nav>', HTML, flags=re.S)
check("#rail nav가 있다", rail_m is not None)
rail_html = rail_m.group(1) if rail_m else ""
check("#rail 안에 기존 메뉴 단추 11개 유지", len(re.findall(r'<button\b[^>]*\bdata-v="', rail_html)) == 11)
check("#rail 안에 #rail-more 단추 존재", re.search(r'<button\b[^>]*\bid="rail-more"[^>]*\bpopovertarget="rail-more-menu"', rail_html) is not None)
check("#rail 안에 빈 popover 틀 존재", re.search(r'<div\b[^>]*\bid="rail-more-menu"[^>]*\bpopover\b[^>]*>\s*</div>', rail_html) is not None)
check("U-62: #page-h가 h1이 아니다", '<h1 id="page-h"' not in HTML and 'id="page-h"' in HTML)
check("U-54: 재설정 폼 입력칸 3개에 sr label", all(f'for="{fid}"' in HTML for fid in ("rs-nick", "rs-code", "rs-pw")))
check("U-81: 로그인 둘째 단추 2개에 class=btn", '<button class="btn">토큰으로 로그인</button>' in HTML and '<button class="btn">새 비밀번호로 로그인</button>' in HTML)
