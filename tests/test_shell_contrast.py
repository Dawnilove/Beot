"""화면 개선 B7: PC 앱(ui/app-shell.html) 꺼진 단추 4개 테마 대비 3:1 이상 · 알약 0개 · B1 토큰 정적 시험.
실행: python tests/test_shell_contrast.py"""
import _path  # noqa: F401
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOKENS_CSS = (ROOT / "ui" / "tokens.css").read_text(encoding="utf-8")
SHELL_HTML = (ROOT / "ui" / "app-shell.html").read_text(encoding="utf-8")
STYLE_M = re.search(r"<style>(.*?)</style>", SHELL_HTML, re.S)
STYLE_CSS = re.sub(r"/\*.*?\*/", "", STYLE_M.group(1), flags=re.S) if STYLE_M else ""
THEMES = ("mun-meok", "mun-hanji", "mun-but", "mun-byeoru")


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


def block(css, selector):
    m = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", css)
    return m.group(1) if m else ""


def tokens(theme):
    t = {}
    for sel in (":root", ':root, :root[data-theme="mun-meok"]', f':root[data-theme="{theme}"]'):
        for k, v in re.findall(r"(--[\w-]+)\s*:\s*([^;]+);", block(TOKENS_CSS, sel)):
            t[k] = v.strip()
    for k, v in list(t.items()):
        m = re.fullmatch(r"var\((--[\w-]+)\)", v)
        if m and m.group(1) in t:
            t[k] = t[m.group(1)]
    return t


def hex_to_rgb(h):
    return [int(h[i:i + 2], 16) for i in (1, 3, 5)]


def mix_srgb(h1, p1, h2):
    c1, c2 = hex_to_rgb(h1), hex_to_rgb(h2)
    p2 = 1.0 - p1
    rgb = [round(a * p1 + b * p2) for a, b in zip(c1, c2)]
    return "#{:02x}{:02x}{:02x}".format(*rgb)


def resolve_color(expr, t):
    expr = expr.strip()
    m = re.fullmatch(r"var\((--[\w-]+)\)", expr)
    if m:
        return t[m.group(1)]
    m = re.fullmatch(
        r"color-mix\(\s*in\s+srgb\s*,\s*var\((--[\w-]+)\)\s+(\d+(?:\.\d+)?)%\s*,\s*var\((--[\w-]+)\)\s*\)",
        expr,
    )
    if m:
        return mix_srgb(t[m.group(1)], float(m.group(2)) / 100.0, t[m.group(3)])
    if re.fullmatch(r"#[0-9A-Fa-f]{6}", expr):
        return expr
    raise ValueError(f"해석할 수 없는 색 식: {expr}")


def lum(h):
    c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def ratio(a, b):
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def decls(selector):
    m = re.search(r"(?:^|[}\n])\s*" + re.escape(selector) + r"\s*\{([^}]*)\}", STYLE_CSS)
    if not m:
        return {}
    return {k.strip(): v.strip() for k, v in (d.split(":", 1) for d in m.group(1).split(";") if ":" in d)}


# 1. 꺼진 단추 스타일 및 4개 테마 대비 3:1 이상 (설계 4절 조건 2 · U-72)
check("<style> 블록이 있다", bool(STYLE_CSS))
dis = decls("button:disabled")
check("button:disabled 규칙이 있고 opacity를 쓰지 않는다", bool(dis) and "opacity" not in dis)
check("button:disabled 색이 color-mix(--dim, --bg) 식이다", "color-mix(" in dis.get("color", ""))

pdis = decls("button.p:disabled")
check("button.p:disabled 규칙이 있고 opacity를 쓰지 않는다", bool(pdis) and "opacity" not in pdis)

for theme in THEMES:
    t = tokens(theme)
    fg_dis = resolve_color(dis["color"], t)
    r_bg = ratio(fg_dis, t["--bg"])
    r_card = ratio(fg_dis, t["--card"])
    check(f"{theme}: button:disabled({fg_dis}) vs --bg 대비 3:1 이상 ({r_bg:.2f})", r_bg >= 3.0)
    check(f"{theme}: button:disabled({fg_dis}) vs --card 대비 3:1 이상 ({r_card:.2f})", r_card >= 3.0)
    fg_pdis = resolve_color(pdis["color"], t)
    bg_pdis = resolve_color(pdis["background"], t)
    r_p = ratio(fg_pdis, bg_pdis)
    check(f"{theme}: button.p:disabled({fg_pdis}) vs {pdis['background']} 대비 3:1 이상 ({r_p:.2f})", r_p >= 3.0)

# 2. 알약(모서리 99px 넘음 · 글자 있음) 0개 정적 검사 (U-40 · B7 완료 기준 2)
pill_hits = []
for m in re.finditer(r"border-radius\s*:\s*([^;}\n]+)", STYLE_CSS):
    val = m.group(1).strip()
    for num in re.findall(r"(\d+(?:\.\d+)?)px", val):
        if float(num) >= 99:
            pill_hits.append(val)
check(f"알약(border-radius >= 99px) 0개 {pill_hits}", not pill_hits)

# 비-동그라미(50%) border-radius가 B1 토큰(--r · --r-card · --r-sheet) 또는 0만 쓰는지 확인
bad_radii = []
for m in re.finditer(r"border-radius\s*:\s*([^;}\n]+)", STYLE_CSS):
    val = m.group(1).strip()
    if val in ("0", "50%"):
        continue
    tokens_ok = all(
        part in ("0", "var(--r)", "var(--r-card)", "var(--r-sheet)")
        for part in val.split()
    )
    if not tokens_ok:
        bad_radii.append(val)
check(f"border-radius가 B1 토큰(8·12·16) · 0 · 50%만 사용 {bad_radii}", not bad_radii)

pills_lbl = decls(".pills label")
check("U-40: .pills label이 알약이 아니라 이어 붙인 칸(border-radius:0)", pills_lbl.get("border-radius") == "0")

# 3. B1 토큰 · 겉모습 통일 및 지킬 것 유지
for tok in ("var(--r)", "var(--r-card)", "var(--r-sheet)", "var(--edge-soft)", "var(--shadow-1)", "var(--shadow-2)", "var(--shadow-3)", "var(--ctl-h)", "var(--ctl-h-sm)"):
    check(f"B1 토큰 {tok} 사용", tok in STYLE_CSS)
check("지킬 것: 구역 제목 2px 먹선(.blk-h)", "border-bottom:2px solid var(--fg)" in STYLE_CSS)
check("지킬 것: 기둥 696 · 816 · 1040 유지", all(w in STYLE_CSS for w in ("696px", "816px", "1040px")))
check("U-93: 터치 44px 미디어 쿼리 존재", re.search(r"@media[^{]*pointer:\s*coarse[^{]*\{[^}]*min-height:\s*44px", STYLE_CSS) is not None)
check("U-30: 홈 프로젝트 1개 = .row 1개(이중 .row 규칙 제거 · ⋯ 메뉴 존재)",
      "#local>.row:nth-child(odd)" not in STYLE_CSS
      and 'more.className="rmore"' in SHELL_HTML
      and "primaryUsed" in SHELL_HTML)

print("ALL PASS")
