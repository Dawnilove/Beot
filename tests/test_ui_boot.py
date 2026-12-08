"""화면 스크립트의 시작 순서를 정적으로 본다(설계 4.6.2 · 4.6.3, 브라우저 없이).
1) skel*()가 배열을 돌려주면 맨 위 append가 `...`로 펼친다. 펼치지 않으면 서랍이 비고 시작 스크립트가 멈춘다.
2) 파일 맨 위(들여쓰기 없음)에서 `$("#id").addEventListener`로 처리기를 다는 id는 index.html이나
   같은 파일 · 앞서 실리는 파일의 skel*() 안(`id: "x"`)에 있다. 뒤에 실리는 파일이 만드는 id는 맨 위에서 잡을 수 없다.
실행: python test_ui_boot.py"""
import _path  # noqa: F401
import re

from _js import UI, UI_SCRIPTS, grab


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


texts = {n: (UI / n).read_text(encoding="utf-8") for n in UI_SCRIPTS}
html = (UI / "index.html").read_text(encoding="utf-8")
static_ids = set(re.findall(r'\bid="([^"]+)"', html))

# 1) skel*() 정의별 돌려주는 꼴(배열 / 노드 하나)
skels = {m: n for n, t in texts.items() for m in re.findall(r"^function (skel\w+)\(", t, re.M)}
check("skel 함수가 있다", len(skels) >= 10)  # 대화 서랍 뼈대(skelDrawer)를 지워 11 → 10
bad = []
for name, owner in skels.items():
    returns_list = re.search(r"\breturn \[", grab(texts[owner], name)) is not None
    for f, t in texts.items():
        for m in re.finditer(rf"\.append\((\.\.\.)?{name}\(\)\)", t):
            if bool(m.group(1)) != returns_list:
                bad.append(f"{f}: {name}() {'펼침 없음' if returns_list else '펼침 있음'}")
check(f"맨 위 append가 skel 반환 꼴과 맞다 {bad}", not bad)
check("모든 skel을 맨 위에서 붙인다", all(re.search(rf"\.append\((\.\.\.)?{n}\(\)\)", texts[o]) for n, o in skels.items()))

# 2) 처리기 id가 맨 위에서 이미 있다
made = {n: set(re.findall(r'id: "([^"]+)"', "".join(grab(t, s) for s, o in skels.items() if o == n for t in [texts[n]]))) for n in UI_SCRIPTS}
late = []
for i, n in enumerate(UI_SCRIPTS):
    ready = static_ids.union(*(made[p] for p in UI_SCRIPTS[:i + 1]))
    for m in re.finditer(r"^\$\(\"#([\w-]+)\"\)\.(?:addEventListener|on\w+\s*=)", texts[n], re.M):
        if m.group(1) not in ready:
            late.append(f"{n}: #{m.group(1)}")
check(f"맨 위 처리기의 id가 그 줄 앞에 만들어져 있다 {late}", not late)

# 3) 5초 갱신이 [외부 연결]을 다시 읽는다(1.3.0에서 호출이 주석 안으로 들어갔다)
code = re.sub(r"//.*", "", grab(texts["app.js"], "refresh"))
check("refresh()가 loadConnect()를 부른다", "loadConnect()" in code)
