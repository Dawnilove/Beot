"""N4g: 사이드바 검색이 거르는 줄(SEARCH.<보기>의 selector)과 log 보기 .seg 단추 CSS. 소스 글자를 읽는 시험이라 node가 필요 없다."""
import _path  # noqa: F401
import re

from _js import UI


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


core = (UI / "core.js").read_text(encoding="utf-8")
sel = dict(re.findall(r'SEARCH\.(\w+) = searchRows\("\w+", "([^"]+)"\)', core))
check("tasks 검색이 칸반 카드(.kb-card)도 거른다", ".kb-card" in sel["tasks"] and ".task" in sel["tasks"])
check("record 검색은 날짜 줄(li.day) · 빈 안내(li.none)를 빼고 활동 줄(li.ev)만 거른다", sel["record"] == "#home-act > li.ev")
parts = [p.strip() for p in sel["home"].split(",")]
check("home 검색은 빈 안내(.dim)를 빼고, 지금 볼 일은 .rowbtn이 있는 줄만 센다(더 보기 줄 제외)",
      all(":not(.dim)" in p for p in parts) and any("#home-watch" in p and ":has(.rowbtn)" in p for p in parts))
css = (UI / "members.css").read_text(encoding="utf-8")
check("log .seg 단추: 겹침 마진을 풀었다", re.search(r'\[data-v="log"\] \.seg button \+ button \{[^}]*margin-left:\s*0', css) is not None)
check("log .seg 단추: 좁은 폭 · 터치에서 44px가 이긴다", re.search(r'@media \(max-width:1100px\), \(pointer:coarse\) \{[^}]*\[data-v="log"\] \.seg button \{[^}]*min-height:44px', css) is not None)
tasks_css = (UI / "tasks.css").read_text(encoding="utf-8")
home_seg = r'\.view\[data-v="home"\] \.head \.seg button'
check("홈 [주간 | 일간]은 밑줄 탭이다(상자 · 채움 없음, 선택은 아래 2px 막대)",
      re.search(home_seg + r' \{[^}]*border:0; border-bottom:2px solid transparent; border-radius:0; background:none;', tasks_css) is not None
      and re.search(home_seg + r'\[aria-pressed="true"\] \{[^}]*border-bottom-color:var\(--brand\)', tasks_css) is not None)

# A5 ④: 멤버 화면의 쓰기 동작은 act(fn, key)로 부르고(계약 2), 그리는 쪽은 actBusy(key)로 단추를 끈다
members = (UI / "members.js").read_text(encoding="utf-8")


def act_arg_counts(src):
    """act( 호출마다 인자 개수를 센다(깊이 1의 쉼표). 글 안의 괄호도 짝이 맞아야 한다"""
    out = []
    for m in re.finditer(r"(?<![\w.])act\(", src):
        depth, args = 1, 1
        for ch in src[m.end():]:
            depth += ch in "([{"
            depth -= ch in ")]}"
            if depth == 0:
                break
            args += depth == 1 and ch == ","
        out.append(args)
    return out


calls = act_arg_counts(members)
check("A5 멤버 화면 act( 호출이 모두 진행 키(2번째 인자)를 가진다", len(calls) >= 10 and all(n == 2 for n in calls))
check("A5 진행 키는 mem: 으로 시작한다(memBusy가 모은다)", len(re.findall(r'["`]mem:[\w:${}.]+["`]', members)) >= 10)
check("A5 그리는 쪽이 actBusy(key)로 단추를 끈다", len(re.findall(r"disabled:[^,}]*actBusy\(", members)) >= 10)


def key_prefix(text):
    """키 식의 앞쪽 글 부분만 남긴다: `mem:dev:${a}` · "mem:dev:" + a 모두 mem:dev: 가 된다"""
    m = re.match(r'\s*["`]([^"`$]*)', text)
    return m.group(1) if m else text.strip()


def act_keys(src):
    """act( 호출의 2번째 인자(진행 키) 식"""
    out = []
    for m in re.finditer(r"(?<![\w.])act\(", src):
        depth, last = 1, m.end()
        for i, ch in enumerate(src[m.end():], m.end()):
            depth += ch in "([{"
            depth -= ch in ")]}"
            if depth == 0:
                break
            if depth == 1 and ch == ",":
                last = i + 1
        out.append(key_prefix(src[last:i]))
    return out


busy_keys = {key_prefix(k) for k in re.findall(r"actBusy\(([^)]*)\)", members)}
check("A5 act의 진행 키와 actBusy가 보는 키가 짝이다(오타 · 빠진 단추를 잡는다)", busy_keys == set(act_keys(members)))
check("A4·A5 보완: act()의 시작 render()가 try 안에 있다(예외에도 키가 남지 않는다)", re.search(r"actKeys\.add\(key\); \}\s*try \{ if \(key !== undefined\) render\(\);", core) is not None)
check("A4·A5 보완: 보기 전용 상세에 [비밀번호 재설정]을 두지 않는다", 'm.role === "viewer" ? "" : el("button", { type: "button", class: "btn", disabled: actBusy("mem:reset:"' in members)
check("A4·A5 보완: 모달 첫 포커스가 접힌 <details> 안 요소를 건너뛴다", "inClosedDetails" in core and ".find((x) => !inClosedDetails(x))" in core)
check("A5 manage-insp의 [백업 내려받기]도 actBusy(mem:backup)로 끈다", re.search(r'disabled: actBusy\("mem:backup"\), onclick: \(\) => \$\("#backup-btn"\)\.click\(\)', members) is not None)
check("A5 진행이 바뀌면 다시 그린다: manage · m-insp의 setIf data에 memBusy()", re.search(r'setIf\("manage", \[[^\]]*memBusy\(\)', members) is not None and "claimed, memBusy()]" in members)

# B5: 줄인 움직임 블록 제거 · U-118 관리 다듬기 · U-119 josa() · U-120 접속 기록 불러오는 중
check("B5 members.css에 prefers-reduced-motion 블록 0개", "prefers-reduced-motion" not in css)
check("B5 U-118 닫기 창 결과 3줄 + 자세히 접기", 'class: "mg-sum"' in members and 'class: "mg-more"' in members and '"자세히"' in members and "room.db" not in members)
check("B5 U-118 기준 문서(.doc) 테두리가 --edge", re.search(r"#doc-text\.doc\s*\{[^}]*border:1px solid var\(--edge\)", css) is not None)
check("B5 U-118 memLimits에 runs_day(0~500) 4번째 한도 포함", re.search(r'key:\s*"runs_day"[^}]*lo:\s*0[^}]*hi:\s*500', members) is not None)
check("B5 U-118 관리 화면 끝에 이 PC 설정 위치 안내", "리더 에이전트 · API 키는 이 PC의 벗 앱 [설정]에 있다." in members)
check("B5 U-119 members.js에 을(를)/(으)로 0개 및 josa() 사용", "을(를)" not in members and "(으)로" not in members and "josa(" in members)
check("B5 U-120 접속 기록 불러오는 중 1줄 표시", '$("#lg-shown").textContent = "불러오는 중..."' in members and '"불러오는 중..."' in members)
