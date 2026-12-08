"""화면 개선 A3(홈 · 로그인 · 일 · 검토 · 기록 동작)의 [정적] 시험. 실행: python tests\\test_ui_home_a3.py
완료 기준 ① ~ ⑨ 중 정적인 것(① 홈 빨강 ▲ 수 · ⑥ 승인 진행 키 · ⑦ 범례 색 · 3.1절 · U-xx 코드 모양)을 잰다.
헤드리스로 재는 것(②③④⑤⑥⑧⑨)은 tools/ui_check/a3.js 가 한다.
화면 함수는 파일에서 떼어 node로 돌린다(node가 없으면 건너뛴다). 실패는 끝에 모아서 알린다."""
import _path  # noqa: F401
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from _js import UI, grab

BAD = []


def check(name, ok):
    print("PASS" if ok else "FAIL", name)
    if not ok:
        BAD.append(name)


def read(name):
    return (UI / name).read_text(encoding="utf-8")


def line(src, name):
    """`const NAME = ...;` 한 줄짜리 정의를 통째로 돌려준다(화살표 함수 상수를 node로 옮긴다)."""
    m = re.search(rf"^const {re.escape(name)} = .*$", src, re.M)
    return m.group(0) if m else f"/* {name} 없음 */"


app, tasks, core = read("app.js"), read("tasks.js"), read("core.js")
tcss, acss, html = read("tasks.css"), read("app.css"), read("index.html")

# ---------- ① 홈 빨강 ▲ 수 = 지연 일 수 ----------
if shutil.which("node"):
    try:
        funcs = "\n".join(grab(app, n) for n in ("whyFlags", "watchItems"))
    except ValueError:
        funcs = "const whyFlags = null, watchItems = null;"
    js = "\n".join([
        'const today = () => "2026-12-06";',
        line(app, "dleft"), line(app, "rejN"), line(core, "ids"), line(tasks, "isLate"),
        funcs,
        r"""
const T = (id, extra = {}) => ({ id, state: "assigned", due: null, blocked_by: [], stale: false, assignee: "a", title: "t" + id, ...extra });
const tasks = [T(1, { due: "2026-12-01" }), T(2, { due: "2026-12-02", state: "claimed" }), T(3), T(4, { stale: true }), T(5, { state: "submitted", due: "2026-12-07" }), T(6, { state: "submitted", due: "2026-11-30" })];
const rejMap = new Map([[3, { n: 2 }]]);
const rej = rejMap;
const stuck = tasks.filter((t) => t.state !== "approved" && whyFlags(t, rej).length);
const rev = [{ id: 5, assignee: "a" }, { id: 6, assignee: "a" }];
const items = watchItems({ rev, stuck: stuck.filter((t) => !rev.some((r) => r.id === t.id)) }, { tasks }, rej);
const late = tasks.filter(isLate).map((t) => t.id).sort();
console.log(JSON.stringify({ hot: items.filter((x) => x.hot).map((x) => x.t.id).sort(), late, n: items.length,
  rejHot: items.find((x) => x.t.id === 3).hot, revHot: items.find((x) => x.t.id === 5).hot, revLateHot: items.find((x) => x.t.id === 6).hot,
  flagsOnLate: whyFlags(tasks[0], rej).map((f) => !!f.hot) }));
""",
    ])
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "t.js"
        f.write_text(js, encoding="utf-8")
        r = subprocess.run(["node", str(f)], capture_output=True, text=True, encoding="utf-8")
    try:
        out = json.loads(r.stdout)
    except ValueError:
        out = {}
        print("node 오류:", r.stderr[-300:])
    check("① 빨강 ▲(hot) 일 = 지연 일(시험 자료로 셈)", bool(out) and out["hot"] == out["late"])
    check("① 반려 2회 · 승인 대기(지연 아님)는 빨강 ▲가 아니다", bool(out) and out["rejHot"] is False and out["revHot"] is False)
    check("① 지연이 겹친 승인 대기는 빨강 ▲다", bool(out) and out["revLateHot"] is True)
else:
    print("SKIP node가 없어 ① 시험을 건너뛴다")

# ---------- 코드 검토 🟡 1: 로그아웃 뒤 늦게 온 /api/state 응답이 화면을 되살리지 않는다 ----------
if shutil.which("node"):
    js = "\n".join([
        'let token = "rs_a", busy = false, state = null, view = "home", startView = null, talkInit = true, lastOkAt = "", drawn = 0;',
        'const talk = undefined, localStorage = { getItem: () => null };',
        'const $ = () => ({ hidden: false, textContent: "", title: "", classList: { remove() {}, toggle() {} } });',
        'const quiet = () => false, showFail = (e) => { throw e; }, resetUserData = () => {}, setOffline = () => {}, noteRejected = () => {}, render = () => { drawn++; };',
        'const loadLog = () => {}, loadHomeActivity = () => {}, loadConnect = () => {}, isView = () => true, allowed = () => true, setView = () => {};',
        # logout()이 하는 일: 토큰 · state 를 비운다. 응답은 그 뒤에 온다
        'const api = async () => { token = ""; state = null; return { me: { name: "앞 계정" } }; };',
        grab(app, "refresh"),
        'refresh().then(() => console.log(JSON.stringify({ state, drawn })));',
    ])
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "r.js"
        f.write_text(js, encoding="utf-8")
        r = subprocess.run(["node", str(f)], capture_output=True, text=True, encoding="utf-8")
    try:
        out = json.loads(r.stdout)
    except ValueError:
        out = {}
        print("node 오류:", r.stderr[-300:])
    check("코드검토 🟡1 로그아웃 뒤 늦은 /api/state 응답은 state 를 되살리지 않고 그리지 않는다", out == {"state": None, "drawn": 0})

# ---------- 코드 검토 🟡 2: 대화형 보기 [승인] · [반려]도 검토 화면과 같은 규칙으로 끈다 ----------
_talk = read("talk.js")
_rb = _talk[_talk.index("const reviewBtns"):_talk.index("function openThread")]
check("코드검토 🟡2 대화형 [승인] · [반려]는 offline · 진행 키(approve · reject · final)로 끈다",
      all(k in _rb for k in ('actBusy("approve:"', 'actBusy("reject:"', 'actBusy("final:"', "offline")))
_upd = grab(_talk, "update")
check("코드검토 🟡2 대화형 다시 그리기 키에 진행 키 · offline 이 들어 있다", "[...actKeys]" in _upd and "offline" in _upd)

# ---------- U-26 3.1절(정적 부분) ----------
check("U-26 팀원 카드는 button + aria-label '맡은 일 보기'", 'el("button", { type: "button", class: "member"' in app and "맡은 일 보기" in app)
check("U-26 카드를 누르면 taskWho 를 정하고 taskFilter 를 all 로 두고 전체 일로 간다", re.search(r'taskWho = r\.p;\s*taskFilter = "all";\s*go\("tasks"\)', app) is not None)
check("U-26 taskWho 는 core.js 1곳에서만 선언한다(다시 선언하지 않는다)", len(re.findall(r"\b(?:let|var|const)\s+taskWho\b", core)) == 1 and not re.search(r"\b(?:let|var|const)\s+taskWho\b", app + tasks))
check("U-26 전체 일 위의 줄(#who-line)은 #tasks 밖 뼈대이고 josa 로 조사를 고른다", 'id: "who-line"' in tasks and 'josa(taskWho, "이", "가")' in app and "모두 보기" in app)
check("U-26 [모두 보기]에 초점을 준다(들어오면)", '$("#who-all").focus()' in app)
check("U-26 상태 칩 · 목록은 그 팀원 기준으로 센다", "taskWho ?" in app and app.count("taskWho") >= 8)
check("U-26 '전체' 칩 · 레일 '전체 일' · 지표 [지연]이 거르기를 푼다", re.search(r'f\[0\] === "all"\) taskWho = ""', app) is not None and re.search(r'b\.dataset\.v === "tasks" && taskWho', app) is not None
      and re.search(r'taskWho = ""; taskFilter = "late"', app) is not None)

# ---------- U-03 · U-04 · ⑥ 진행 키 ----------
check("⑥ 승인은 act(fn, 'approve:' + id) 진행 키를 쓴다", '"approve:" + r.id' in tasks and len(re.findall(r'"approve:" \+ r\.id', tasks)) >= 3)
check("⑥ 승인 줄은 actBusy 로 단추를 끄고 '승인 처리 중...'을 보인다", "actBusy" in tasks and "승인 처리 중..." in tasks and re.search(r"disabled: noProt \|\| noFirst \|\| wait", tasks) is not None)
check("⑥ 검토 칸을 그리는 setIf 키에 진행 키 목록이 들어 있다(없으면 5초 뒤에도 다시 그리지 않는다)", tasks.count("[...actKeys]") >= 3)
check("U-03 맡기 · 제출 · 메모 · 배정 · 삭제 · 답하기 · 새 일에 진행 키가 있다", all(x in tasks for x in ('"claim:" + t.id', '"submit:" + t.id', '"note:" + t.id', '"assign:" + t.id', '"delete:" + t.id', '"answer:" + m.seq', '"new-task"')))
check("U-03 새 일 단추를 진행 중에 끈다(render)", 'actBusy("new-task")' in app)

# ---------- U-06 · U-07 · ⑦ ----------
check("U-06 whyFlags 에서 반려는 빨강(late)이 아니다", "반려 ${rejN" in app and not re.search(r"반려 \$\{rejN[^`]*`[^)]*late", app))
check("U-06 '지금 볼 일'의 승인 대기 줄은 hot=true 고정이 아니다", 'focusRow("승인 대기", true' not in app)
tok = lambda sel, css, prop: (re.search(re.escape(sel) + r"\s*\{[^}]*?" + prop + r":var\((--[a-z-]+)\)", css) or [None, None])[1]
legend_ok = all(tok(f".tl-bar.{k}", tcss, "fill" if k != "tl-late" else "stroke") is not None and
                tok(f".lg-sw.{k}", tcss, "background" if k != "tl-late" else "border-color") == tok(f".tl-bar.{k}", tcss, "fill" if k != "tl-late" else "stroke") for k in ("tl-done", "tl-doing", "tl-wait", "tl-late"))
check("⑦ 범례 색 견본 = 막대 색(같은 토큰 이름: done · doing · wait · late)", legend_ok)
check("⑦ 범례 글에 '검정=' · '회색=' 같은 틀린 색 이름이 없다", "검정=" not in tasks and "회색=" not in tasks and "lg-sw" in tasks and "lgItem" in tasks)

# ---------- U-08 · U-09 · U-27 · U-28 ----------
check("U-08 답한 뒤 홈이 열려 있으면 loadHomeData 를 부른다(act 가 기다린다)", re.search(r"await \(view === \"mine\" \? taskMine\.load\(\) : loadHomeData\(\)\)", tasks) is not None)
check("U-09 홈 결정 요청은 첫 4칸만 그리고 '모두 보기 N건'으로 내 일에 보낸다", "DECIDE_FIRST = 4" in app and "모두 보기 ${" in app and 'go("mine")' in app)
check("U-09 .what 은 3줄에서 자른다(line-clamp 3)", re.search(r"\.dlist \.what[^}]*-webkit-line-clamp:3", tcss) is not None)
check("U-27 결정 요청 줄에 [대화에서 보기](openChat)가 있고 검토 대기 줄은 reviewSel 을 정한 뒤 검토로 간다", "대화에서 보기" in app and "openChat(m)" in app and "taskReview.pick" in app and "pick: (id)" in tasks)
check("U-28 선택지 뒤에 [다른 답 쓰기]가 있다", "다른 답 쓰기" in tasks)

# ---------- U-12 · U-14 · U-20 · U-21 · U-22 ----------
check("U-12 내 일이 반려로 바뀌면 notify 1줄", "myRejected" in app and "반려됐다" in app and "notify(" in app)
check("U-14 .dialog .actions 는 줄바꿈한다(flex-wrap)", re.search(r"\.dialog \.actions \{[^}]*flex-wrap:wrap", acss) is not None)
check("U-20 로그인에 초대 코드 안내 1줄 · 토큰 칸 이름 '프로젝트 토큰(보기 전용은 여기)'", "초대 코드" in html.split('id="login"')[1].split('id="app"')[0] and "프로젝트 토큰(보기 전용은 여기)" in html and "로그인 토큰 또는 리더 토큰" not in html)
check("U-21 보기 전용에는 비밀번호 배너 · 점이 없다(role !== viewer)", 'me.role !== "viewer"' in app and re.search(r"needPw = !!mineRow && !mineRow\.has_password && me\.role !== \"viewer\"", app) is not None)
check("U-22 검토 옆 패널 max-height 를 164px 로 줄인다", "#review-insp { position:sticky; top:68px; max-height:calc(100dvh - 164px)" in tcss)

# ---------- U-23 · U-24 · U-25 · U-29 ----------
check("U-23 기록 줄은 evName 으로 사건 이름을 쓴다(review_first · review_final · agent_final_grant 포함)", "evName(e)" in app and all(k in core for k in ("review_first", "review_final", "agent_final_grant")))
check("U-29 기록 줄에 일 번호 단추(openTask)와 반려 이유가 있다", re.search(r'class: "tbtn", onclick: \(\) => openTask\(no\) \}, "#" \+ no\)', app) is not None and "e.data.task" in app)
check("U-29 반려 이유를 붙인다", "이유: " in app)
if shutil.which("node"):
    try:
        pl = grab(tasks, "patchLines")
    except ValueError:
        pl = "const patchLines = null;"
    js = "\n".join([line(tasks, "GIT_HEAD") if "GIT_HEAD" in tasks else "const GIT_HEAD = /^$/;", pl, r"""
const p = "diff --git a/x b/x\nindex 1..2 100644\n--- a/x\n+++ b/x\n@@ -1,2 +1,2 @@\n 같음\n-옛\n+새\n-- 두 줄 지움\n";
const r = patchLines(p);
console.log(JSON.stringify({ k: r.map((x) => x.k) }));
"""])
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "t.js"
        f.write_text(js, encoding="utf-8")
        r = subprocess.run(["node", str(f)], capture_output=True, text=True, encoding="utf-8")
    try:
        k = json.loads(r.stdout)["k"]
    except (ValueError, KeyError):
        k = []
        print("node 오류:", r.stderr[-200:])
    check("U-24 바뀐 줄을 git 머리 · @@ · 더함 · 뺌 · 그대로로 나눈다(본문의 '-- '는 뺀 줄)", k[:4] == ["head"] * 4 and k[4:] == ["hunk", "ctx", "del", "add", "del"])
check("U-24 더한 줄은 --s-done 옅은 면, 뺀 줄은 회색 면(빨강 없음). pre-wrap", ".patch .ln.add" in tcss and ".patch .ln.del" in tcss and "var(--late)" not in re.search(r"\.patch \.ln\.del[^}]*\}", tcss).group(0) and re.search(r"\.patch \{[^}]*pre-wrap", tcss) is not None)
check("U-25 계획서 옮기기: 결과 글에서 커밋 번호를 빼고, 도는 동안 단추를 끄고 '옮기는 중...'", "옮기는 중..." in tasks and "r.commit.slice" not in tasks and "화면에서 만든 일" in tasks)

# ---------- U-31 · U-33 · U-38 · 이월 · U-99 ----------
check("U-31 끊김 띠(#net-band) · 승인 · 답하기 단추 끄기(offline)", "net-band" in app and "offline" in app and "offline" in tasks and ".net-band" in tcss)
check("U-33 로그인 3개 폼이 진행 중 단추를 끄고 '확인 중...'을 보이고 옛 오류를 비운다", app.count("loginBusy(") >= 4 and "확인 중..." in app)
check("U-33 틀린 비밀번호 오류에 [다른 방법으로 로그인] 안내를 붙인다(pw-form 의 loginErr 호출 인자)", re.search(r'loginErr\(e, "[^"]*다른 방법으로 로그인[^"]*"\)', app) is not None)
if shutil.which("node"):  # loginErr 를 실제로 돌린다: 힌트는 붙이되 연결 끊김 글에는 붙이지 않는다(문자열 검색이 아니라 동작)
    js = "\n".join(['const NET_FAIL = "연결 끊김";', "const box = { textContent: \"\" }; const $ = () => box;", line(app, "loginErr"), r"""
loginErr({ message: "틀림" }, " 힌트"); const a = box.textContent;
loginErr({ message: NET_FAIL }, " 힌트"); const b = box.textContent;
loginErr({ message: "틀림" }); const c = box.textContent;
console.log(JSON.stringify({ a, b, c }));"""])
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "t.js"
        f.write_text(js, encoding="utf-8")
        r = subprocess.run(["node", str(f)], capture_output=True, text=True, encoding="utf-8")
    try:
        o = json.loads(r.stdout)
    except ValueError:
        o = {}
        print("node 오류:", r.stderr[-200:])
    check("U-33 loginErr: 힌트는 붙고, 연결 끊김 글 · 힌트 없음에는 안 붙는다", o == {"a": "틀림 힌트", "b": "연결 끊김", "c": "틀림"})
check("U-38 setView 가 주소의 #v= 를 history.replaceState 로 쓴다(pushState 는 쓰지 않는다)", re.search(r'history\.replaceState\(null, "", location\.pathname \+ location\.search \+ \(state \? "#v=" \+ v : ""\)\)', app) is not None and "pushState" not in app)
check("이월② 모달 Tab 가두기가 닫힌 details 안 요소를 뺀다(inClosedDetails)", re.search(r'FOCUSABLE\)\]\.filter\(\(x\) => !x\.closest\("\[hidden\]"\) && !inClosedDetails\(x\)\)', tasks) is not None)
check("이월① #pw-banner 는 needPw(보기 전용 제외)로만 보인다", re.search(r'\$\("#pw-banner"\)\.hidden = !needPw', app) is not None and re.search(r"const needPw = [^;]*me\.role !== \"viewer\"", app) is not None)
check("U-99 tasks.js · app.js 에 '학습 PC'가 없다", "학습 PC" not in tasks and "학습 PC" not in app)

# ---------- 네온 교차 검토 보완(🔴 1 ~ 3 · 🟡 4 ~ 11) ----------
def node_json(parts):  # node 로 돌려 JSON 한 줄을 받는다(node 가 없으면 None)
    if not shutil.which("node"):
        print("SKIP node가 없어 동작 시험을 건너뛴다")
        return None
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "t.js"
        f.write_text("\n".join(parts), encoding="utf-8")
        r = subprocess.run(["node", str(f)], capture_output=True, text=True, encoding="utf-8")
    try:
        return json.loads(r.stdout)
    except ValueError:
        print("node 오류:", r.stderr[-300:])
        return {}


check("보완 1(🔴1) 폭 760 이하에서 검토 패널 판정 줄(.foot)은 하단 탭 막대 위에 붙는다", re.search(r"@media \(max-width:760px\) \{[^@]*?\.insp \.foot \{[^}]*bottom:60px", tcss, re.S) is not None)
check("보완 2(🔴2) 새로 로그인할 때 앞 계정 자료를 비운다(resetUserData · taskMine.reset · taskReview.reset)",
      "function resetUserData(" in app and "taskMine.reset()" in app and "taskReview.reset()" in app and "diffs.clear()" in tasks and re.search(r"reset: \(\) =>", tasks) is not None and "const fresh = !state" in app)
check("보완 3(🔴3) 결정 요청 읽기에 세대 번호가 있고(홈 · 내 일 같이 쓴다) 낡은 응답은 버린다",
      "decidesGen" in app and "decidesGen" in tasks and len(re.findall(r"my !== decidesGen", app + tasks)) >= 2)
check("보완 3(🔴3) 답한 직후 그 결정 요청을 로컬에서 빼고(dropDecide) 재조회를 기다린다", "function dropDecide(" in app and "dropDecide(m.seq)" in tasks)
o = node_json(["const VIEWS = { home: 1, tasks: 2 };", grab(app, "isView"), 'console.log(JSON.stringify([isView("home"), isView("toString"), isView("constructor"), isView(null), isView("__proto__")]));']) if "function isView(" in app else None
check("보완 4(🟡4) isView: 보기 이름만 통과하고 Object 속성 이름 · null 은 거른다", o == [True, False, False, False, False])
check("보완 4(🟡4) 첫 화면 고르기 · setView 가 isView 를 쓴다", "VIEWS[startView]" not in app and "isView(startView)" in app and re.search(r"function setView\(v\) \{\s*if \(!isView\(v\)\) v = \"home\";", app) is not None)
check("보완 6(🟡6) 로그인 화면이 보일 때 showFail 이 #login-err 에도 쓴다", re.search(r'if \(!\$\("#login"\)\.hidden\) \$\("#login-err"\)\.textContent = e\.message', app) is not None)
check("보완 7(🟡7) 제출 · 메모 · 배정 · 담당 변경 · 삭제 단추는 진행 키가 돌면 꺼진다",
      all(f'disabled: actBusy("{k}:" + t.id)' in tasks + app for k in ("submit", "note", "assign", "delete")) and (tasks + app).count('actBusy("assign:" + t.id)') >= 2)
check("보완 7(🟡7) 일 상세 답글 [보내기]도 진행 중 꺼진다(패널 · 창)", 'actBusy("reply:" + panelId)' in tasks and "send.disabled" in tasks)
check("보완 7(🟡7) 칸반 맡기(kbDrop)에도 claim 진행 키가 있다", re.search(r'act\(\(\) => call\("task_claim", \{ task_id: t\.id \}\), "claim:" \+ t\.id\)', tasks) is not None)
check("보완 7(🟡7) 진행 키가 도는 일의 [제출] · [메모] · [배정] · [삭제] 창은 열지 않는다(ask 앞 확인)", tasks.count("if (actBusy(") >= 4)
check("보완 7(🟡7) planMigrate 는 끝난 뒤 state 가 null 이어도 죽지 않는다", re.search(r"state \? state\.tasks\.length - r\.tasks : 0", tasks) is not None)
check("보완 8(🟡8) 보기 전용에게는 답하기 단추를 주지 않는다(answerBtns)", re.search(r'function answerBtns\(m\) \{\s*if \(state\.me\.role === "viewer"[^\n]*return "";', tasks) is not None)
check("보완 8(🟡8) 홈 결정 요청 자르기는 보기 전용에도 적용된다", "cut = allowed(" not in app and "cut = decides.length > cap" in app)
o = node_json(["const e = (kind, data) => ({ kind, data });", line(app, "rejectWhy") if "const rejectWhy" in app else "const rejectWhy = null;", r"""
console.log(JSON.stringify([
  rejectWhy(e("review_decide", { state: "rejected", reason: "사람 반려" })), rejectWhy(e("review_decide", { state: "approved", reason: "의견" })),
  rejectWhy(e("review_first", { verdict: "reject", reason: "1차 반려: 이유" })), rejectWhy(e("review_first", { verdict: "pass" })),
  rejectWhy(e("review_final", { verdict: "reject", reason: "최종 반려 이유" })), rejectWhy(e("review_final", { verdict: "approve", reason: "승인 문구" })), rejectWhy(e("task_note", {}))]));"""])
check("보완 9(🟡9) rejectWhy: 사람 · 1차 · 최종 반려의 이유만 돌려준다(통과 · 승인 · 다른 사건은 빈 글)", o == ["사람 반려", "", "1차 반려: 이유", "", "최종 반려 이유", "", ""])
check("보완 9(🟡9) 기록 줄이 rejectWhy 를 쓴다", "rejectWhy(e)" in app)
check("보완 10(🟡10) [에이전트 최종 검토]는 승인 · 반려가 도는 동안 꺼지고, 승인 · 반려는 최종 검토가 도는 동안 꺼진다",
      re.search(r'wait = offline \|\| merging \|\| actBusy\("reject:" \+ r\.id\) \|\| actBusy\("final:" \+ r\.id\)', tasks) is not None and re.search(r'disabled: offline \|\| actBusy\("final:" \+ r\.id\) \|\| actBusy\("approve:" \+ r\.id\) \|\| actBusy\("reject:" \+ r\.id\)', tasks) is not None)
dr = grab(tasks, "drawReview")
km = re.search(r"const key = (\[[^\n]*\]);", dr)
check("보완 10(🟡10) 검토 패널은 진행 키 · 끊김이 바뀌어도 통째로 다시 그리지 않는다(판정 줄만 다시 그린다)", bool(km) and "actKeys" not in km.group(1) and "offline" not in km.group(1) and "foot.dataset.k" in dr)

print(f"실패 {len(BAD)}건" if BAD else "DONE")
if BAD:
    raise SystemExit("FAIL " + " | ".join(BAD))
