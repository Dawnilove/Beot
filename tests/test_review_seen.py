"""1.3.5 보안 지적 3개(설계_계획변경_자동합치기 13절): ① 승인 · 반려 · 표 · 최종 검토 허가를 화면에서 본 커밋에 묶기
② 보호 폴더 이름 자체(심볼릭 링크 · 파일)도 보호 파일 ③ GitHub compare가 파일 300개에서 잘리면 알리기.
실행: python tests/test_review_seen.py"""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)
import json
import os
import shutil
import subprocess
import tempfile

from beot.app import TaskMixin as AppTask  # app_task를 먼저 부르면 순환 import다
from beot.github_client import GitHub
from beot.room import FINAL_EFFORT, FINAL_MODEL, Room, RoomError, protected_files

from _human import human
from _js import UI, grab

failed = []


def check(name, ok):
    print("PASS" if ok else "FAIL", name)
    if not ok:
        failed.append(name)


def fails(fn, *a, **kw):
    try:
        fn(*a, **kw)
    except (RoomError, TypeError) as e:
        return str(e)
    return ""


class Git(GitHub):
    """진짜 pr_diff · pr_files를 쓰고 GitHub 요청만 흉내 낸다. n_files: 제출 커밋이 바꾼 파일 수(compare는 300개까지만 준다)."""

    def __init__(self):
        super().__init__("a/b", "x")
        self._default, self.heads, self.prs, self.merged, self.n_files = "main", {}, 0, [], 1

    def _names(self):
        return [f"f{i:04}.txt" for i in range(self.n_files)]

    def _req(self, method, path, body=None, ok=(), timeout=20):
        if "/compare/" in path:
            return 200, {"merge_base_commit": {"sha": "b" * 40},
                         "files": [{"filename": n, "patch": "@@ -0,0 +1 @@\n+x", "additions": 1, "deletions": 0} for n in self._names()[:300]]}
        if "/git/trees/" in path:
            old = path.split("/git/trees/")[1].startswith("b" * 40)
            return 200, {"truncated": False, "tree": [] if old else [{"path": n, "mode": "100644", "sha": "1", "type": "blob"} for n in self._names()]}
        raise AssertionError(f"예상 밖 요청 {method} {path}")

    def branch_sha(self, branch):
        return self.heads.get(branch)

    def open_pr(self, branch, title, body):
        self.prs += 1
        return self.prs

    def pr_state(self, number):
        return "open"

    def merge_pr(self, number, sha):
        self.merged.append(sha)

    def merge_check(self, number):
        return []

    def comment(self, number, text):
        pass

    def ensure_member(self, *a):
        pass


g = Git()
room = Room(os.path.join(tempfile.mkdtemp(), "room.db"), git=g)
room.init("alice")
O = human(room, "alice")
RA = room.auth(room.agent_token_create(O)["token"])
tokens = {n: room.admin_add(n, "member") for n in ("bob", "carol", "dave")}
B = room.auth(tokens["bob"])
for n in ("carol", "dave"):
    room.member_set_review(O, n, True)
CH, DH = human(room, "carol"), human(room, "dave")
room.room_limits_set(O, first_gate=0)
SHA1, SHA2 = "1" * 40, "2" * 40


def submit(task, sha):
    g.heads[f"member/bob/t{task}"] = sha
    room.task_claim(B, task)
    room.task_submit(B, task, f"member/bob/t{task}", "다 했다", checks=[{"cmd": "pytest", "ok": True}])


def submitted(sha=SHA1):
    t = room.task_create(O, "일")["id"]
    room.task_assign(O, t, "bob")
    submit(t, sha)
    return t


def resubmitted():
    """검토자가 SHA1을 보는 동안 다른 검토자가 반려하고 팀원이 SHA2로 다시 낸다."""
    t = submitted()
    room.review_decide(O, t, False, "다시")
    submit(t, SHA2)
    return t


def row(t):
    return next((r for r in room.review_list(O, include_files=True) if r["id"] == t), None)


# --- ① 본 커밋에 묶기 ---
t = resubmitted()
for label, args in (("승인", (True,)), ("반려", (False, "아니다"))):
    why = fails(room.review_decide, O, t, *args, sha=SHA1)
    check(f"① 옛 커밋을 본 결정({label})은 거부","다시 제출됐다" in why and row(t) is not None and not g.merged)
check("① 지금 커밋을 본 승인은 받는다", fails(room.review_decide, O, t, True, sha=SHA2) == "" and g.merged == [SHA2])
t = resubmitted()
check("① sha 없는 승인(1.3.4 이하 앱)은 전처럼 받는다", room.review_decide(O, t, True)["state"] == "approved")
check("① sha가 글이 아니면 거부", "글이어야" in fails(room.review_decide, O, submitted(), True, sha=1))

room.room_limits_set(O, approve_need=2)
t = submitted()
room.review_decide(CH, t, True)  # SHA1에 표 1개
room.review_decide(O, t, False, "다시")
submit(t, SHA2)
check("① 재제출 뒤 옛 표는 세지 않는다", row(t)["votes"] == [])
check("① 옛 커밋을 본 팀원 표는 거부", "다시 제출됐다" in fails(room.review_decide, DH, t, True, sha=SHA1) and row(t)["votes"] == [])
check("① 지금 커밋을 본 표는 센다", fails(room.review_decide, DH, t, True, sha=SHA2) == "" and row(t)["votes"] == ["dave"])
room.room_limits_set(O, approve_need=1)
STALE_GRANT = fails(room.agent_final_grant, O, t, SHA1)
check("① 최종 검토 허가도 옛 커밋이면 거부(전부터)", "다시 제출됐다" in STALE_GRANT)
STALE = fails(room.review_decide, O, t, True, sha=SHA1)

# --- ① git 없는 프로젝트: 제출에 커밋이 없어 웹 화면이 sha=null을 보낸다 ---
plain = Room(os.path.join(tempfile.mkdtemp(), "room.db"))
plain.init("alice")
PO = human(plain, "alice")
PB = plain.auth(plain.admin_add("bob", "member"))
for label, args in (("승인", (True,)), ("반려", (False, "아니다"))):
    t = plain.task_create(PO, "일")["id"]
    plain.task_assign(PO, t, "bob")
    plain.task_claim(PB, t)
    plain.task_submit(PB, t, "member/bob/x", "다 했다")
    r = next(x for x in plain.review_list(PO) if x["id"] == t)
    why = fails(plain.review_decide, PO, t, *args, sha=r["sha"])
    check(f"① git 없는 프로젝트: sha=null {label} {why}", r["sha"] is None and why == "")
    check("① git 없는 프로젝트: 최종 검토 허가 단추는 없다(sha가 없어 부를 수 없다)", bool(r["final_block"]))


class App(AppTask):
    profile_pw = "pw"

    def __init__(self, old=False):
        self.sent, self.old = [], old

    def confirm_decide(self, tid, approve):
        return True

    def _room_ask(self, b, method, path, body=None, raw=None):
        self.sent.append(dict(body))
        if self.old and "sha" in body:
            return None, {"error": "Room.review_decide() got an unexpected keyword argument 'sha'"}
        return "loc", {"state": "approved"}


app = App()
app.do_review_decide({"task_id": 3, "approve": True, "sha": SHA1})
check("① PC 앱: 목록에서 본 sha를 보낸다", app.sent[-1].get("sha") == SHA1)
app = App(old=True)
check("① PC 앱: sha를 모르는 옛 프로젝트 서버에는 빼고 다시 보낸다", app.do_review_decide({"task_id": 3, "approve": True, "sha": SHA1}) == {"state": "approved"} and "sha" not in app.sent[-1])
shell = (UI / "app-shell.html").read_text(encoding="utf-8")
check("① PC 앱 화면: 결정에 그 줄의 sha를 싣는다", "sha:r.sha" in shell)

# --- ② 보호 폴더 이름 자체 ---
check("② .claude 파일 · 링크 자체가 보호 파일", protected_files([".claude", "x/.GitHub", "a.claude", "docs/claude"]) == [".claude", "x/.GitHub"])
check("② 보호 폴더 아래 파일은 전처럼", protected_files([".claude/settings.json"]) == [".claude/settings.json"])

# --- ③ GitHub 300개 잘림 ---
for n_files, cut in ((299, False), (301, True)):
    g.n_files = n_files
    room.review_settings_set(O, model="claude-sonnet-5-5", effort="medium")
    t = submitted(SHA1)
    room.review_first(RA, t, "pass", "충족", "a", "통과", "없음", "a", model="claude-sonnet-5-5", effort="medium")
    d, r = room.review_diff(O, t), row(t)
    check(f"③ 파일 {n_files}개: review_diff의 cut_any={cut} · 더 있음 표지", d["cut_any"] is cut and bool(d["stats"].get("more")) is cut)
    check(f"③ 파일 {n_files}개: 검토 목록의 파일 이름은 전부", len(r["files"]) == n_files)
    check(f"③ 파일 {n_files}개: 줄 수를 다 모르면 diff_stats를 비운다", (r["diff_stats"] is None) is cut)
    if cut:
        room.agent_final_grant(O, t, SHA1)
        why = fails(room.review_final, RA, t, "approve", "좋다", SHA1, FINAL_MODEL, FINAL_EFFORT, "충족")
        check("③ 잘린 목록은 에이전트 최종 승인이 거부", "잘렸" in why and row(t) is not None)

# --- 화면 함수(①: 본 커밋을 보낸다, ③: 잘림을 보인다) ---
if not shutil.which("node"):
    print("SKIP node가 없어 화면 함수 시험을 건너뛴다")
else:
    tasks = (UI / "tasks.js").read_text(encoding="utf-8")
    top = "\n".join(x for x in tasks.splitlines() if x.startswith(("const seenSha", "const sawDiff", "const seenOf", "const forgetSeen", "const forgetStale", "const draftSha", "const isDraft", "const diffs")))
    funcs = "\n".join(grab(tasks, n) for n in ("fillDiff", "diffBox", "decideCall", "reviewApprove", "reviewReject", "reviewSkipFirst", "reviewFinalGrant"))
    act_src = grab((UI / "core.js").read_text(encoding="utf-8"), "act").replace("function act(", "function realAct(")
    js = r"""
const el =(tag, props = {}, ...kids) => ({ tag, props, kids: kids.flat().filter((x) => x !== "" && x != null), isConnected: true,
  replaceChildren(...k) { this.kids = k; } });
const text = (n) => typeof n === "string" ? n : (n.kids || []).map(text).join("");
const flag = () => "", patchBox = () => "", safeUrl = () => true, checkBad = () => false, checkFields = () => [], conflictNext = () => "", conflictInfo = () => {}, notify = () => {};
const PW_FIELD = {}, TASK_OPINION = {}, ORCA_FIRST = "", shown = {}, state = { me: { role: "owner", name: "demo", via: "session" } };
const pwLogin = async () => {}, ask = async () => ({ pw: "x", reason: "사유" });
const tick = () => new Promise((r) => setTimeout(r, 0));
const row = (sha) => ({ id: 7, sha, risky: [], votes: [], final_want: {} });
const diffOf = (sha, more) => ({ sha, files: more ? [{ name: "a" }] : [], stats: { files: more ? 300 : 0, added: 0, removed: 0, ...(more ? { more: true } : {}) }, cut_any: !!more });
let job, server, listRow, panel, sent = [], failNext = "", stale = "";
// 진짜 act를 쓴다: 거부 뒤 render()가 refresh()보다 먼저 도는 순서가 지적의 원인이다
const actKeys = new Set(), quiet = () => false, info = async () => {};
function render() {  // drawReview처럼: 목록이 바뀌었거나 shown이 지워졌을 때만 패널을 새로 그린다
  if (shown["review-insp"] === listRow.sha) return;
  shown["review-insp"] = listRow.sha; if (panel) panel.isConnected = false; panel = diffBox(listRow);
}
const refresh = () => { listRow = row(server.sha); render(); };
__ACT__
const act = (fn, key) => { job = realAct(fn, key); };
const call = async (name, args) => {
  if (name === "review_diff") return server;
  sent.push(args.sha);
  if (failNext) { const m = failNext; failNext = ""; throw new Error(m); }
  if (args.sha !== server.sha) throw new Error(stale);
  return {};
};
__TOP__
__FUNCS__
(async () => {
  const [STALE, STALE_GRANT, STALE_DRAFT] = __MSGS__;
  const open = async () => { seenSha.clear(); diffs.clear(); sent = []; delete shown["review-insp"]; server = diffOf("s1"); refresh(); await tick(); };
  const redraw = async () => { refresh(); await tick(); };
  const press = async (fn) => { await fn(listRow); await job; await tick(); };
  const out = { late: {}, early: {}, other: {} };
  for (const [key, fn, msg] of [["approve", reviewApprove, STALE], ["reject", reviewReject, STALE], ["skip", reviewSkipFirst, STALE], ["grant", reviewFinalGrant, STALE_GRANT], ["draft", reviewApprove, STALE_DRAFT]]) {
    stale = msg;
    await open(); server = diffOf("s2"); await redraw();  // 갱신이 새 바뀐 줄을 그린 뒤에 누른다
    await press(fn); await press(fn);
    out.late[key] = sent;
    await open(); server = diffOf("s2");  // 갱신 전에 누른다(화면은 아직 s1)
    await press(fn);
    const after = [seenSha.get(7), text(panel).includes("커밋 s2")];
    await press(fn);
    out.early[key] = [...sent, ...after];
    await open(); server = diffOf("s2"); await redraw();
    failNext = "비밀번호가 맞지 않다";
    await press(fn);
    const kept = seenSha.get(7);
    failNext = "서버에 닿지 않았다";
    await press(fn);
    out.other[key] = [kept, seenSha.get(7)];
  }
  seenSha.clear(); diffs.clear(); sent = []; server = diffOf("s3"); listRow = row("s3");
  await press(reviewApprove);
  out.noDiff = sent[0];
  const box = el("div"); fillDiff(box, { s: "ok", open: {}, d: diffOf("s1", true) });
  out.moreText = text(box);
  console.log(JSON.stringify(out));
})();
""".replace("__ACT__", act_src).replace("__TOP__", top).replace("__FUNCS__", funcs).replace(
        "__MSGS__", json.dumps([STALE, STALE_GRANT, "초안이 바뀌었다. 다시 보고 결정한다"], ensure_ascii=False))
    r = subprocess.run(["node", "-e", js], capture_output=True, text=True, encoding="utf-8")
    if r.returncode:
        check("화면 함수 node 실행\n" + r.stderr[:1500], False)
    else:
        got = json.loads(r.stdout)
        for key, label in (("approve", "승인"), ("reject", "반려"), ("skip", "1차 없이 승인"), ("grant", "에이전트 최종 검토 허가"), ("draft", "초안 승인")):
            check(f"① 화면 {label}: 갱신 뒤에도 처음 본 커밋을 보내고, 거부 뒤에는 새 커밋 {got['late'][key]}", got["late"][key] == ["s1", "s2"])
            check(f"① 화면 {label}: 갱신 전에 거부돼도 보인 새 커밋을 적고 다음 1번에 통과 {got['early'][key]}", got["early"][key] == ["s1", "s2", "s2", True])
            check(f"① 화면 {label}: 비밀번호 · 네트워크 실패는 본 커밋을 바꾸지 않는다 {got['other'][key]}", got["other"][key] == ["s1", "s1"])
        check("① 화면: 바뀐 줄을 연 적이 없으면 목록의 sha", got["noDiff"] == "s3")
        check("③ 화면: 잘린 목록을 사람에게 보인다", "300개 이상" in got["moreText"] and "바뀐 파일 1개 이상" in got["moreText"] and "더 있다" in got["moreText"])

if failed:
    raise SystemExit(f"FAIL {len(failed)}개")
print("OK")
