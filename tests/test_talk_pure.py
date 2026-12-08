"""N4b: 대화 서랍 · 대화형 보기의 순수 함수(talk.js) — 채널 이름표 · 답 고리 · @ 나누기 · 안내 글 · 새 일 접기. 실행: python test_talk_pure.py"""
import _path  # noqa: F401
import json
import shutil
import subprocess

from _js import UI, grab

if not shutil.which("node"):
    print("SKIP node가 없어 시험을 건너뛴다")
    raise SystemExit(0)

talk = (UI / "talk.js").read_text(encoding="utf-8")
core = (UI / "core.js").read_text(encoding="utf-8")
NAMES = ("talkIsDm", "talkChLabel", "talkLede", "talkCtx", "talkWaitsMe", "talkRing", "talkParts", "talkHint", "talkPendingDmAsk", "talkChDot", "talkMoreLabel", "talkFolds")
js = grab(core, "josa") + "\n" + "\n".join(grab(talk, n) for n in NAMES) + r"""
const out = {};
out.label = [talkChLabel("전체", "a"), talkChLabel("배포", "a"), talkChLabel("dm:a:b", "a"), talkChLabel("dm:a:b", "b"), talkChLabel("dm:a:a", "a")];
out.lede = [talkLede("dm:a:b"), talkLede("전체").includes("새 일"), talkLede("배포").includes("지시가 아닌")];
const list = [
  { seq: 1, kind: "ask", actor: "k", mentions: ["me"], text: "q1" },            // 나를 부른 질문, 답 없음
  { seq: 2, kind: "ask", actor: "k", mentions: ["x"], text: "q2" },             // 남을 부른 질문
  { seq: 3, kind: "ask", actor: "k", mentions: ["me"], text: "q3" },            // 답이 목록에 있음
  { seq: 4, kind: "answer", actor: "me", reply_to: 3, text: "a3" },
  { seq: 5, kind: "decide", actor: "k", to: ["me"], answered: false, text: "d" },
  { seq: 6, kind: "decide", actor: "k", to: ["z"], answered: true, text: "d2" },
  { seq: 7, kind: "note", actor: "k", text: "n" },
  { seq: 8, kind: "ask", actor: "k", channel: "dm:k:me", text: "dm q" },        // 1:1 대화의 남의 글은 내 답을 기다린다
  { seq: 9, kind: "ask", actor: "me", channel: "dm:k:me", text: "dm mine" },    // 내가 쓴 글은 상대의 답을 기다린다
];
const ctx = talkCtx(list, "me", true);
out.ring = list.map((m) => { const r = talkRing(m, ctx); return r && [r.kw, r.state, r.text]; });
out.parts = [talkParts("hi @a.b and @ab!", ["ab", "a.b"]), talkParts("plain", []), talkParts("@x@x", ["x"]), talkParts("a+b @a+b", ["a+b"])];
const names = ["me", "kim", "lee", "가람"];
out.hint = [talkHint("hi", names, "me", "전체"), talkHint("@kim @lee @kim", names, "me", "전체"), talkHint("@me", names, "me", "전체"),
  talkHint("@nobody", names, "me", "전체"), talkHint("", names, "me", "dm:k:me"), talkHint("@가람", names, "me", "전체"), talkHint("", names, "me", "dm:k:me", { seq: 8, actor: "k" })];
out.dmAsk = [
  talkPendingDmAsk(list, "me", "dm:k:me")?.seq ?? null,
  talkPendingDmAsk([...list, { seq: 10, kind: "answer", actor: "me", reply_to: 8, channel: "dm:k:me", text: "ok" }], "me", "dm:k:me")?.seq ?? null,
  talkPendingDmAsk(list, "me", "전체")?.seq ?? null,
];
out.dot = [
  talkChDot({ name: "dm:k:me", last_seq: 8 }, "전체", { "dm:k:me": 8 }, { "dm:k:me": true }),
  talkChDot({ name: "dm:k:me", last_seq: 8 }, "전체", { "dm:k:me": 8 }, { "dm:k:me": false }),
  talkChDot({ name: "dm:k:me", last_seq: 8 }, "dm:k:me", { "dm:k:me": 0 }, { "dm:k:me": true }),
  talkChDot({ name: "배포", last_seq: 5 }, "전체", { "배포": 3 }, {}),
];
out.more = [talkMoreLabel(40), talkMoreLabel(41), talkMoreLabel(140)];
const n = (seq, made) => ({ seq, node: "n" + seq, made });
out.folds = talkFolds([n(1, true), n(2, true), n(3, false), n(4, true), n(5, false)]);
out.foldsEmpty = talkFolds([]);
console.log(JSON.stringify(out));
"""
got = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, encoding="utf-8", check=True).stdout)

assert got["label"] == ["# 전체", "# 배포", "1:1 b", "1:1 a", "1:1 a:a"], got["label"]  # 자기 자신과의 방(서버가 막는다)은 이름을 그대로 보인다
assert got["lede"] == ["두 사람만 보는 대화다.", True, True], got["lede"]
assert got["ring"] == [
    ["질문", "mine", "내 답 기다림"], ["질문", "wait", "답 기다림"], ["질문", "done", "답함"], ["답", "", ""],
    ["결정 요청", "mine", "내 답 기다림"], ["결정 요청", "done", "답함"], None,
    ["질문", "mine", "내 답 기다림"], ["질문", "wait", "답 기다림"]], got["ring"]
assert got["parts"][0] == ["hi ", {"at": "@a.b"}, " and ", {"at": "@ab"}, "!"], got["parts"][0]
assert got["parts"][1] == ["plain"] and got["parts"][2] == [{"at": "@x"}, {"at": "@x"}], got["parts"]
assert got["parts"][3] == ["a+b ", {"at": "@a+b"}], got["parts"][3]  # 이름의 정규식 글자는 글자로 읽는다
h = got["hint"]
assert h[0] == "@닉네임으로 부르면 그 사람에게 질문으로 간다.", h
assert h[1] == "@kim, @lee를 부른다. 질문으로 남아 답을 기다린다.", h  # 중복 없이 · 이름 순 · josa(U-119)
assert h[2] == h[3] == h[0], h  # 나 자신 · 없는 이름은 부른 것이 아니다
assert h[4] == "1:1 대화의 글은 질문으로 남아 상대의 답을 기다린다.", h
assert h[5] == "@가람을 부른다. 질문으로 남아 답을 기다린다.", h  # 받침 있는 이름
assert h[6] == "@k의 질문(#8)에 답으로 보낸다.", h  # U-61: 안내가 실제 전송(answer)과 같다
assert got["dmAsk"] == [8, None, None], got["dmAsk"]  # U-61: 1:1 미답변 질문만 답 연결
assert got["dot"] == ["내 답 기다리는 질문", "", "", "읽지 않은 글"], got["dot"]  # U-109: 1:1 질문 점 켜기
assert got["more"] == ["", "1건 더 · 전체 일에서 본다", "100건 더 · 전체 일에서 본다"], got["more"]  # U-100: 'N건 더'
assert got["folds"] == [{"seq": 1, "fold": ["n1", "n2"], "n": 2}, {"seq": 3, "node": "n3", "made": False},
                        {"seq": 4, "fold": ["n4"], "n": 1}, {"seq": 5, "node": "n5", "made": False}], got["folds"]
assert got["foldsEmpty"] == []
print("PASS talk 순수 함수 (이름표 · 답 고리 · @ 나누기 · 안내 · 1:1 답 · 1:1 점 · N건 더 · 접기)")

# 알림·검색에서 대화로 갈 때: 일이 없으면 그 채널(표시가 없으면 전체)을 골라 직전 채널·스레드가 남지 않는다
js = grab((UI / "app.js").read_text(encoding="utf-8"), "openChat") + r"""
const log = [];
const talk = { select: (c) => log.push("select " + c) }, go = (v) => log.push("go " + v), openTask = (id) => log.push("task " + id);
for (const m of [{}, { channel: "전체" }, { channel: "배포" }, { task: 3 }]) openChat(m);
console.log(JSON.stringify(log));
"""
log = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, encoding="utf-8", check=True).stdout)
assert log == ["select 전체", "go talk", "select 전체", "go talk", "select 배포", "go talk", "task 3"], log
print("PASS openChat 채널 고르기")

# A4 ②-1: card()에 검토 사건 3종 줄이 있고 evName으로 이름을 쓴다. 기본 줄("채널 … 만듦")로 떨어지지 않는다
card = talk[talk.index("function card(e)"):talk.index("function drawSide")]
for kind in ("review_first", "review_final", "agent_final_grant"):
    line = next((ln for ln in card.splitlines() if f'"{kind}"' in ln), "")
    assert "evName(e)" in line, f"card()에 {kind} 줄이 없거나 evName을 안 쓴다: {line!r}"
    assert "만듦" not in line, line
assert card.index('"agent_final_grant"') < card.index("채널 ${d.channel} 만듦")  # 기본 줄보다 먼저 가른다
print("PASS card() 검토 사건 3종 줄")

# card()를 Node로 실제 돌린다: 줄 글만 보면 d.task 오타 · EV 누락이 안 잡힌다
core = (UI / "core.js").read_text(encoding="utf-8")
js = next(ln for ln in core.splitlines() if ln.startswith("const EV = ")) + "\n" + next(ln for ln in core.splitlines() if ln.startswith("const evName = ")) + "\n" + card.rstrip() + r"""
const el = (tag, props, ...kids) => ({ tag, kids: kids.flat() });
const text = (n) => typeof n === "string" ? n : n && n.kids ? n.kids.map(text).join("") : "";
const openThread = () => {}, reviewBtns = () => "", title = () => "T";
const out = ["review_first", "review_final", "agent_final_grant", "channel_create"].map((kind) =>
  text(card({ kind, actor: "kim", data: { task: 7, reason: "r", channel: "배포" } })));
console.log(JSON.stringify(out));
"""
got = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, encoding="utf-8", check=True).stdout)
assert got == ["알림kim: #7 1차 검토 · r열기", "알림kim: #7 최종 검토 · r열기", "알림kim: #7 최종 검토 허가 · r열기", "알림kim: 채널 배포 만듦"], got
print("PASS card() 실행 결과")

# A4 보완: @ 읽음 위치(mentSync · mentClear · mentPrune). 저장소 · 서버 호출은 가짜로 갈아 끼운다
ment = talk[talk.index("let chatCnt"):talk.index("const talk = (")]
js = r"""
const store = new Map();
const localStorage = { getItem: (k) => (store.has(k) ? store.get(k) : null), setItem: (k, v) => store.set(k, String(v)) };
const badge = { hidden: true, textContent: "" }, $ = () => badge;
const talk = { on: false, cur: "전체" };
let db = [], hold = null, calls = 0;
const call = async (name, a) => { calls++; const rows = db.filter((m) => m.seq > a.seq); return hold ? hold(rows) : rows; };
""" + ment + r"""
const S = (seq, me = "bob") => ({ mention_seq: seq, me: { name: me } });
const M = (seq, channel) => ({ seq, channel, actor: "alice" });
const chs = () => mentList.map((m) => m.channel);
(async () => {
  const out = {};
  // 1: 읽기 실패 뒤 채널을 열어도 읽은 자리가 "null"로 덮이지 않는다
  mentLoad("bob"); mentList = [M(15, "배포")]; mentSeen = null; mentRead = 14;
  mentClear("배포");
  out.nullSave = [mentRead, store.get("tr_ment_read:bob")];
  // 2: 채널 2개 미읽음 중 뒤 채널을 읽고, 새 @가 오면 읽은 채널이 되살아나지 않는다
  store.clear(); mentLoad("bob"); db = [M(12, "A"), M(15, "B")]; mentRead = 10;
  await mentSync(S(15)); out.two1 = chs();
  mentClear("B"); out.two2 = chs(); out.two2read = mentRead;
  db.push(M(20, "C")); await mentSync(S(20)); out.two3 = chs();
  // 3: 겹친 응답이 거꾸로 와도 마지막 호출의 결과가 남는다
  store.clear(); mentMe = ""; mentSeen = null; mentRead = null; mentLoad("bob"); mentRead = 10; mentList = []; mentSeen = null; db = [M(12, "A")];
  const waits = []; hold = (rows) => new Promise((res) => waits.push(() => res(rows)));
  const p1 = mentSync(S(12)); db.push(M(15, "B")); const p2 = mentSync(S(15));  // 응답 1은 B가 생기기 전의 목록이다
  waits[1](); await p2; out.race1 = chs();
  waits[0](); await p1; out.race2 = chs(); hold = null;
  // 4: 지운 채널의 @는 지워지고 다시 읽어도 되살아나지 않는다
  mentPrune(["전체", "A"]); out.prune1 = chs();
  mentSeen = null; await mentSync(S(15)); out.prune2 = chs();
  // 5: 계정이 바뀌면 앞 계정의 목록 · 읽은 자리를 버린다
  mentSeen = null; await mentSync(S(15, "carol")); out.acct = [mentMe, chs(), store.get("tr_ment_read:carol"), store.get("tr_ment_read:bob")];
  // 11: 옛 서버(번호 없음)는 건너뛴다
  const n0 = calls, k0 = store.size; await mentSync({ me: { name: "carol" } }); out.old = [calls === n0, store.size === k0];
  console.log(JSON.stringify(out));
})();
"""
got = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, encoding="utf-8", check=True).stdout)
assert got["nullSave"] == [14, "14"], got["nullSave"]  # 지적 1
assert got["two1"] == ["A", "B"] and got["two2"] == ["A"] and got["two2read"] == 11 and got["two3"] == ["A", "C"], got  # 지적 2
assert got["race1"] == ["A", "B"] and got["race2"] == ["A", "B"], got  # 지적 3
assert got["prune1"] == ["A"] and got["prune2"] == ["A"], got  # 지적 4
assert got["acct"][0] == "carol" and got["acct"][1] == [] and got["acct"][2] is not None, got["acct"]  # 지적 5
assert got["old"] == [True, True], got["old"]  # 지적 11
print("PASS @ 읽음 위치 (null 저장 · 채널별 읽음 · 겹친 응답 · 지운 채널 · 계정 전환 · 옛 서버)")

# B4 정적 검사: 줄인 움직임 블록 0개 · 알약 0개 · Esc 닫힘 · textarea · 보기 전용 안내
talk_css = (UI / "talk.css").read_text(encoding="utf-8")
assert "prefers-reduced-motion" not in talk_css, "talk.css에 prefers-reduced-motion 블록이 남아 있다"
assert "border-radius:10px" not in talk_css and "border-radius: 10px" not in talk_css, "talk.css .sec 알약 모서리가 남아 있다"
assert "99px" not in talk_css and "999px" not in talk_css, "talk.css에 99px+ 알약이 남아 있다"
assert 'el("textarea"' in talk and "closeThread" in talk and 'ev.key !== "Escape"' in talk and "ev.defaultPrevented" in talk and "dmDone" in talk, "talk.js B4(textarea · Esc 닫힘 · 창 우선 · 1:1 점 1번) 누락"
assert "보기 전용은 글을 쓰지 않는다" in talk, "talk.js U-107 보기 전용 안내 누락"
print("PASS B4 정적 검사 (줄인 움직임 0 · 알약 0 · textarea · Esc 닫힘 · 보기 전용 안내)")
