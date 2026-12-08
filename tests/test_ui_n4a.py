"""새 화면 N4a(내 일 · 검토)의 순수 함수: 내 일 4줄 나누기(mineLanes) · 검토 관문 4칸(reviewGates) · 표시 글(reviewFlags).
화면 함수를 파일에서 떼어 node로 돌린다(node가 없으면 건너뛴다). 실행: python test_ui_n4a.py"""
import _path  # noqa: F401
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from _js import UI, grab, ui_source


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


if not shutil.which("node"):
    print("SKIP node가 없어 화면 함수 시험을 건너뛴다")
    raise SystemExit(0)
app = ui_source()
# 화면 개선 B3(설계_화면개선.md 5.5절): 용어 통일 · 줄인 움직임 블록 · 깃발 가운뎃점 · 마감일 달력 · [더 보기]
b3_js = {n: (UI / n).read_text(encoding="utf-8") for n in ("app.js", "tasks.js", "help.json")}
check("B3 ⑤ '승인 대기' 글자가 app.js · tasks.js · help.json 에 없다(검토 대기로 통일, U-115)", all("승인 대기" not in s for s in b3_js.values()))
check("B3 ④ tasks.css 에 줄인 움직임 블록이 없다(tokens.css 공통 블록만)", "prefers-reduced-motion" not in (UI / "tasks.css").read_text(encoding="utf-8"))
check("B3 ③ 깃발은 가운뎃점으로 잇는다: dots() 도우미를 일 줄 · 상세 · 칸반이 쓴다(U-34)",
      'flatMap((p, i) => (i ? [" · ", p] : [p]))' in b3_js["tasks.js"] and "...dots(" in b3_js["tasks.js"] and "...dots(" in b3_js["app.js"])
check("B3 U-65 마감일 칸 2곳이 date 종류이고 글자 수 max 가 없다", b3_js["tasks.js"].count('key: "due", type: "date"') == 2 and 'key: "due", label' not in b3_js["tasks.js"])
def _lum(h):
    c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    c = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


_tok = (UI / "tokens.css").read_text(encoding="utf-8")
_byeoru = _tok[_tok.index('[data-theme="mun-byeoru"]'):]
_bg, _brand = (re.search(k + r":\s*(#[0-9A-Fa-f]{6})", _byeoru).group(1) for k in ("--bg", "--brand"))
_pct = int(re.search(r'mun-byeoru"\] \.view\[data-v="home"\] \.today-rule \{ background:color-mix\(in srgb, var\(--brand\) (\d+)%', (UI / "tasks.css").read_text(encoding="utf-8")).group(1)) / 100
_face = "#" + "".join(f"{round(int(_bg[i:i + 2], 16) * (1 - _pct) + int(_brand[i:i + 2], 16) * _pct):02x}" for i in (1, 3, 5))
_hi, _lo = sorted((_lum(_face), _lum(_bg)), reverse=True)
check(f"B3 ① 벼루 오늘 기둥 면과 --bg 대비 1.2:1 이상({(_hi + 0.05) / (_lo + 0.05):.2f})(4절 조건 1)", (_hi + 0.05) / (_lo + 0.05) >= 1.2)
check("B3 ② [더 보기]: 휴대폰에서 탭 4개만 두고 나머지를 #rail-more-menu 로 옮기며, 이동하면 닫고 안이 비면 숨긴다(계약 5)",
      all(s in b3_js["app.js"] for s in ('TAB_VIEWS = new Set(["home", "mine", "tasks", "chat"])', "menu.append(b)", "more.hidden = !phone.matches", "closeMore();  // 메뉴 안 단추로 이동하면")))
_b3_css = (UI / "tasks.css").read_text(encoding="utf-8")
check("B3 보완 ① 검토 diff 깃발은 앞 글자와 공백으로 띄운다(전역 .flag margin-left 0 이 붙이지 않게)", b3_js["tasks.js"].count('[" ", flag(') == 2 and '`큰 변경(${st0.files}파일)`' in b3_js["tasks.js"] and 'flag("큰 변경"' not in b3_js["tasks.js"])  # 큰 변경은 빨강 깃발이 아니라 굵은 글자다(U-41)
check("B3 보완 ② .r-flags · .kb-m 은 flex 가 아니다(가운뎃점 앞뒤 공백 보존)", not re.search(r"\.(r-flags|kb-m) \{[^}]*display:flex", _b3_css))
check("B3 보완 ③ 일 줄 3줄 자르기는 링크 안 글자 span 에만 건다(깃발 · 초점 윤곽을 자르지 않는다)",
      ".task .link span {" in _b3_css and ".task .tt > span:first-child" not in _b3_css and 'el("span", {}, t.title)),\n        startable(t)' in b3_js["tasks.js"])
check("B3 보완 ④ #rail-more-menu: 열면 첫 항목 초점, ↑ ↓ Home End 이동, Esc 로 닫고 [더 보기]로 복귀",
      all(s in b3_js["app.js"] for s in ('addEventListener("toggle"', '"Home"', '"End"', 'ev.key === "Escape"', '$("#rail-more").focus()')))
check("B3 보완 ⑤ [맡기] · [승인으로 보내기]는 칸반 카드(taskMenu(t, true))에서만 ⋯ 메뉴에 둔다",
      "taskMenu = (t, board = false)" in b3_js["app.js"] and "board && canClaim(t)" in b3_js["app.js"] and "taskMenu(t, true)" in b3_js["app.js"])
check("승인에 의견칸(선택)이 있고 reason으로 보낸다", "TASK_OPINION" in app and 'key: "reason", type: "area", label: "의견 (선택' in app and "v.reason ? { reason: v.reason }" in app)
js = "\n".join([grab(app, n) for n in ("mineLanes", "reviewGates", "reviewFlags")] + [r"""
const MINE_TURN = ["assigned", "claimed", "rejected"], MINE_ORDER = { rejected: 0, claimed: 1, assigned: 2 };
const isLate = (t) => !!t.due && t.state !== "approved" && t.due < "2026-12-03";
const isDraft = (r) => r.kind === "plan" && (r.sha || "").startsWith("draft:");
const T = (id, state, extra = {}) => ({ id, state, blocked_by: [], due: null, ...extra });
const tasks = [T(1, "assigned"), T(2, "claimed", { due: "2026-12-01" }), T(3, "rejected"), T(4, "assigned", { blocked_by: [9] }), T(5, "submitted"), T(6, "approved"), T(7, "assigned", { due: "2026-12-02" })];
const toMe = [{ seq: 10, kind: "decide" }, { seq: 11, kind: "ask" }];
const ex = { mine: [{ seq: 20, answered: false }, { seq: 21, answered: true }], calls: [{ seq: 10 }, { seq: 30 }] };
const L = mineLanes(tasks, toMe, ex);
const empty = mineLanes([], [], { mine: [], calls: [] });
const R = (extra) => ({ risky: [], conflict: [], check_state: "pass", ...extra });
console.log(JSON.stringify({
  me: L.me.map((x) => x.key), wait: L.wait.map((x) => x.key), call: L.call.map((x) => x.key), done: L.done.map((x) => x.key),
  empty: [empty.me.length, empty.wait.length, empty.call.length, empty.done.length],
  g1: reviewGates(R({ first_needed: true, first: null })).map((g) => g.t),
  g2: reviewGates(R({ first_needed: true, first: { by: "a" } })).map((g) => g.t),
  g3: reviewGates(R({ first_needed: false, first: null, conflict: ["a.py"], final_grant: { by: "x" } })).map((g) => g.t),
  now: reviewGates(R({ first_needed: true, first: null })).map((g) => g.cls.includes("now")),
  f: reviewFlags(R({ risky: ["a"], check_state: "fail", conflict: ["a"], plan_summary: {}, sha: "draft:1", kind: "plan" })),
  f0: reviewFlags(R({})),
}));
"""])
with tempfile.TemporaryDirectory() as d:
    f = Path(d) / "t.js"
    f.write_text(js, encoding="utf-8")
    out = json.loads(subprocess.run(["node", str(f)], capture_output=True, text=True, encoding="utf-8", check=True).stdout)

check("내 차례: 답할 글 먼저, 지연 → 반려 → 작업 중 → 맡을 일 순서, 선행 대기는 뺀다", out["me"] == ["m:10", "m:11", "t:2", "t:7", "t:3", "t:1"])
check("남을 기다리는 것: 검토 중 · 선행 대기 + 답 없는 내 질문(답한 것은 뺀다)", out["wait"] == ["t:4", "t:5", "q:20"])
check("나를 부른 글: 이미 내 차례에 든 글은 한 번만 보인다", out["call"] == ["c:30"])
check("끝난 것: 승인된 일", out["done"] == ["t:6"])
check("빈 자료: 4줄 모두 비어도 깨지지 않는다", out["empty"] == [0, 0, 0, 0])
check("관문: 1차 검토 전이면 에이전트 차례, 사람 차례는 아직 기다림", out["g1"][1] == "에이전트 차례" and out["g1"][2] == "기다림" and out["now"] == [False, True, False, False])
check("관문: 1차 통과면 사람 차례", out["g2"][1] == "통과" and out["g2"][2] == "사람 차례")
check("관문: 1차 대상 아님 · 에이전트 최종 검토 중 · 충돌 예상", out["g3"][1] == "대상 아님" and out["g3"][2] == "에이전트가 최종 검토 중" and out["g3"][3] == "충돌 예상")
check("표시 글: 보호 경로 · 검사 실패 · 충돌 예상 · 계획서 초안. 없으면 빈 목록", out["f"] == ["보호 경로", "검사 실패", "충돌 예상", "계획서 초안"] and out["f0"] == [])
print("모두 통과")
