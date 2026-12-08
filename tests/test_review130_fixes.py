"""1.3.0 코드 · 보안 검토 지적 고치기(fix-review-130). 항목 번호는 지시서 2절이다. 실행: python test_review130_fixes.py"""
import _path  # noqa: F401
import json
import os
import re
import tempfile

os.environ["ROOM_DB"] = os.path.join(tempfile.mkdtemp(), "room.db")  # server.py가 읽기 전에 정한다
from starlette.testclient import TestClient

from beot import diff_view, server
from beot.room import Room, RoomError
from _human import human
from _js import UI, grab, ui_source


FAILED = []


def check(name, ok):  # 실패해도 끝까지 돌아 한 번에 전부 보인다
    if not ok:
        FAILED.append(name)
    print("PASS" if ok else "FAIL", name)


def fails(fn, *a, **kw):
    try:
        fn(*a, **kw)
    except RoomError as e:
        return str(e)
    return ""


# ---- 항목 1: /api/state는 화면이 쓰지 않는 칸을 계산하지 않는다(설계 D5) ----
room = server.room
tok_o = room.init("alice")
tok_b = room.admin_add("bob", "member")
room.admin_add("carol", "member")
O, B = room.auth(tok_o), room.auth(tok_b)
HO = human(room, "alice")
c = TestClient(server.Bearer(server.mcp.streamable_http_app()), raise_server_exceptions=False)  # 500도 응답으로 받는다
H = lambda t: {"Authorization": f"Bearer {t}"}
room.task_create(HO, "일1")

real = (room.channel_list, room.decides_for)
room.channel_list = room.decides_for = lambda *a, **k: (_ for _ in ()).throw(AssertionError("계산하면 안 된다"))
try:
    body = server._state(O)
    err = ""
except AssertionError as e:
    body, err = {}, str(e)
room.channel_list, room.decides_for = real
check("항목1 _state가 channel_list · decides_for를 부르지 않는다", err == "" and "tasks" in body)
st = c.get("/api/state", headers=H(tok_o)).json()
check("항목1 /api/state에 channels · decides · stage_counts · seq가 없다", not {"channels", "decides", "stage_counts", "seq"} & set(st))
used = ("me", "members", "tasks", "my_tasks", "reviews", "chat", "usage", "version", "connections", "git")
check("항목1 화면이 쓰는 칸은 남는다", all(k in st for k in used))

# ---- 항목 6(M1): answer 상속이 스레드 브레이크를 건너뛰지 않는다 ----
room.room_limits_set(HO, chain_max=3, runaway_posts=500, thread_day_posts=20)
tid = room.task_list(O)[0]["id"]
room.chat_post(O, "@bob 질문", task=tid, kind="ask")
with room._db() as db:
    ask = db.execute("SELECT MAX(seq) FROM events WHERE kind='chat'").fetchone()[0]
ok_n = 0
for i in range(30):
    try:
        room.chat_post(B, f"답 {i}", kind="answer", reply_to=ask)
        ok_n += 1
    except RoomError:
        break
check("항목6 M1: task 없이 보낸 answer도 chain_max(3)에서 거부된다", ok_n <= 3)
check("항목6 M1: 거부 이유가 스레드 한도다", "스레드" in fails(room.chat_post, B, "또 답", kind="answer", reply_to=ask) or "연쇄" in fails(room.chat_post, B, "또 답", kind="answer", reply_to=ask))

# ---- 항목 7(M2): hunks도 diff 크기 한도 안이다 ----
HM = getattr(diff_view, "HUNKS_MAX", 0)  # 아직 없으면 0이라 항목7 시험이 실패로 보인다
patch = "".join(f"@@ -{i} +{i} @@\n-a\n+b\n" for i in range(1, 30001))
one = diff_view.cut([{"name": "big.txt", "patch": patch}], lambda f: False)
check("항목7 M2: 한 파일의 hunks는 상한(HUNKS_MAX) 안이고 잘림 표시가 선다", 0 < HM and len(one[0]["hunks"]) <= HM and one[0]["cut"])
check("항목7 M2: cut 결과 JSON이 한도(LIMIT) 안이다", len(json.dumps(one, ensure_ascii=False).encode()) <= diff_view.LIMIT)
single = diff_view.cut_single([{"name": "big.txt", "patch": patch}], lambda f: False)
check("항목7 M2: cut_single도 hunks 상한과 잘림 표시", 0 < HM and len(single[0]["hunks"]) <= HM and single[0]["cut"]
      and len(json.dumps(single, ensure_ascii=False).encode()) <= diff_view.PER_FILE_SINGLE * 2)  # 단건 한도는 256KB. JSON이 줄바꿈을 \n으로 늘리므로 2배까지 본다(재현은 2.8MB였다)
many = diff_view.cut([{"name": f"f{i:04d}.txt", "patch": "@@ -1 +1 @@\n-a\n+b\n" * 200} for i in range(500)], lambda f: False)
empties = [f for f in many if not f["patch"]]
check("항목7 M2: patch가 빈 파일은 hunks도 비어 있다", len(empties) > 0 and all(f["hunks"] == [] and f["cut"] for f in empties))
check("항목7 M2: 파일 500개의 JSON이 LIMIT의 2배 안이다", len(json.dumps(many, ensure_ascii=False).encode()) <= diff_view.LIMIT * 2)
small = diff_view.cut([{"name": "s.txt", "patch": "@@ -1 +1 @@\n-a\n+b\n"}], lambda f: False)
check("항목7 M2: 작은 diff는 그대로(잘림 없음 · hunk 1개)", not small[0]["cut"] and len(small[0]["hunks"]) == 1)

# ---- 항목 8(N-1): 큰 정수는 500이 아니라 400 ----
big = 2 ** 70
for name, args in (("search", {"q": "x", "task": big}), ("mentions", {"seq": big}), ("chat_post", {"text": "x", "task": big}),
                   ("chat_post", {"text": "x", "kind": "answer", "reply_to": big})):
    r = c.post(f"/api/call/{name}", headers=H(tok_o), json=args)
    check(f"항목8 N-1: {name} {sorted(args)[-1]}=2**70 -> 400", r.status_code == 400 and r.json().get("error"))

# ---- 항목 4 · 5: 검토 목록(가짜 git) ----


class FakeGit:
    def __init__(self):
        self.n, self.moved = 0, False

    def branch_sha(self, b):
        return "sha-" + b

    def open_pr(self, b, title, body):
        self.n += 1
        return self.n

    def pr_state(self, n):
        return "open"

    def pr_files(self, n, sha):
        return ["notes.md"]

    def pr_diff(self, n, sha=None):
        return [{"name": "notes.md", "old": "CLAUDE.md", "patch": "@@ -1 +1 @@\n-a\n+b\n"}]

    def comment(self, n, text):
        pass

    def merge_pr(self, n, sha):
        pass

    def ensure_member(self, *a):
        pass


g = FakeGit()
r2 = Room(os.path.join(tempfile.mkdtemp(), "room.db"), git=g)
r2.init("alice")
O2 = human(r2, "alice")
RA = r2.auth(r2.agent_token_create(O2)["token"])
B2 = r2.auth(r2.admin_add("bob", "member"))
t = r2.task_create(O2, "이름 바꾸기")["id"]
r2.task_assign(O2, t, "bob")
r2.task_claim(B2, t)
r2.task_submit(B2, t, f"member/bob/t{t}", "다 했다")
rv = r2.review_list(O2, include_files=True)[0]
check("항목4 앱 창 검토 목록의 files에 바뀐 파일의 옛 이름이 있다", "CLAUDE.md" in rv["files"] and "notes.md" in rv["files"])

r2.review_first(RA, t, "pass", "완료", model="claude-sonnet-5-5", effort="medium")
check("항목5 준비: 1차 통과가 보인다", r2.review_list(O2)[0]["first"] is not None and r2.review_list(O2)[0]["moved"] is False)
with r2._db() as db:
    db.execute("UPDATE tasks SET sha='' WHERE id=?", (t,))
rv = r2.review_list(O2)[0]
check("항목5 sha가 비면 1차 통과를 유효로 두지 않는다(moved)", rv["moved"] is True and rv["first"] is None)

# ---- 항목 2 · 3: 내 일 보기(화면 코드) ----
ui = ui_source()
refresh = grab(ui, "refresh")
check("항목2 refresh()가 5초마다 내 일 읽기(taskMine)를 부르지 않는다", "taskMine" not in refresh)
check("항목2 보기를 열 때(setView)는 내 일을 읽는다", "taskMine.load()" in grab(ui, "setView"))
mine = ui[ui.index("const taskMine = (() => {"):]
mine = mine[:mine.index("return { load: loadMineData")]
check("항목3 loadMineData가 decides_for를 읽어 decides를 채운다(홈을 거치지 않는다)", "decides_for" in grab(mine, "loadMineData") and "decides =" in grab(mine, "loadMineData"))
check("항목3 결정에 답한 뒤에도 내 일을 다시 읽는다(내 일 보기일 때)", 'view === "mine"' in grab(ui, "answerBtns") and "taskMine.load()" in grab(ui, "answerBtns"))

# ---- 항목 9: 미결 3개 ----
talk = (UI / "talk.js").read_text(encoding="utf-8")
check("항목9-19 1:1 빈 상태 글이 없는 길을 안내하지 않는다", "팀원 화면에서 1:1 대화를 연다" not in talk and "에이전트끼리 1:1로 물으면 여기에 보인다" in talk)
heads = {"members.js": ("mem-h", "manage-h", "fail-h"), "files.js": ("files-h", "cn-h")}
for fn, hs in heads.items():
    src = (UI / fn).read_text(encoding="utf-8")
    for h in hs:
        check(f"항목9-16 {fn} #{h}는 h1이다", re.search(rf'el\("h1", \{{ id: "{h}"', src) is not None)
css = (UI / "members.css").read_text(encoding="utf-8") + (UI / "files.css").read_text(encoding="utf-8")
check("항목9-16 CSS 제목 규칙이 h1을 가리킨다(.head h2 없음)", ".head h2" not in css and css.count(".head h1") >= 2)
core = (UI / "core.js").read_text(encoding="utf-8")
check("항목9-10 st()가 진행 · 완료 상태 이름을 클래스로 단다", "st-" in core[core.index("const st = "):core.index("const flag")])
appcss = (UI / "app.css").read_text(encoding="utf-8")
check("항목9-10 app.css가 기존 토큰 --t-doing · --t-done을 쓴다", re.search(r"\.st\.st-claimed\s*\{[^}]*var\(--t-doing\)", appcss) and re.search(r"\.st\.st-approved\s*\{[^}]*var\(--t-done\)", appcss))
if FAILED:
    raise SystemExit(f"{len(FAILED)}개 실패")
print("ALL PASS")
