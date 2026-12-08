"""팀원 승인 인원 묶음 2(화면) 시험(설계_승인인원.md 6절 화면 시험 5개 + evName).
1) k/N 표시(승인 카드 · 깃발 · 현황 칸 · 흐름 보기 reviewGates)
2) 이미 승인한 단추 꺼짐(reviewActs · talk.js reviewBtns · kbDrop)
3) memPct hi === lo (0으로 나누지 않음)
4) 팀원 0명이면 칸 꺼짐(approveNeedSpec · approveNeedBlock · drawManage 키)
5) 팀원 레일 숫자 · 홈 내 차례에서 내가 승인한 일 빠짐(myReviews)
6) 활동 기록 evName('review_vote') · talk.js card() review_vote 표시
실행: python tests/test_ui_approve_need.py"""
import _path  # noqa: F401
import json
import re
import shutil
import subprocess

from _js import UI, grab


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


if not shutil.which("node"):
    print("SKIP node가 없어 화면 함수 시험을 건너뛴다")
    raise SystemExit(0)

members = (UI / "members.js").read_text(encoding="utf-8")
tasks = (UI / "tasks.js").read_text(encoding="utf-8")
app = (UI / "app.js").read_text(encoding="utf-8")
core = (UI / "core.js").read_text(encoding="utf-8")
talk = (UI / "talk.js").read_text(encoding="utf-8")


def line(src, prefix):
    m = re.search(r"^" + re.escape(prefix) + r".*$", src, re.M)
    assert m, prefix
    return m.group(0)


# 가짜 DOM 생성기: 태그 · 속성 · 자식 텍스트를 JSON으로 검사한다
FAKE_DOM = r"""
const el = (tag, props = {}, ...kids) => ({ tag, props: { ...props }, style: {}, kids: kids.flat().filter((x) => x !== "" && x != null) });
const text = (n) => typeof n === "string" ? n : n && n.kids ? n.kids.map(text).join("") : "";
const findAll = (n, pred, out = []) => {
  if (!n || typeof n !== "object") return out;
  if (pred(n)) out.push(n);
  if (n.kids) for (const k of n.kids) findAll(k, pred, out);
  return out;
};
const flag = (t, cls = "") => el("span", { class: "flag" + (cls ? " " + cls : "") }, t);
const checkFlag = () => "", isDraft = () => false, planFlag = () => "", whoTag = () => "", hm = () => "12:00", prLink = () => null, diffBox = () => "", firstBox = () => "", checkText = () => "";
const finalAct = () => "", leaderCodex = () => false, CODEX_FIRST = "", ORCA_FIRST = "";
const actBusy = () => false, offline = false, go = () => {}, notify = () => {}, act = () => {}, call = () => {};
const shown = {};
"""

# 1 + 2 + 3 + 4 + 5 + 6을 Node 1번 실행으로 검증한다
card_src = talk[talk.index("function card(e)"):talk.index("function drawSide")]
js = "\n".join([
    FAKE_DOM,
    line(core, "const EV = "),
    line(core, "const evName = "),
    line(members, "const memPct = "),
    line(members, "const memLimitText = "),
    line(members, "const memLimitNote = "),
    grab(members, "memLimitRow"),
    grab(members, "approveDropNote"),
    grab(members, "approveNeedSpec"),
    grab(members, "approveNeedBlock"),
    grab(tasks, "reviewMeta"),
    grab(tasks, "approvalCard"),
    grab(tasks, "reviewActs"),
    grab(tasks, "reviewGates"),
    grab(tasks, "kbDrop"),
    grab(app, "myReviews"),
    card_src,
    r"""
const out = {};
let state = {
  me: { name: "bob", role: "member", can_review: true, can_review_protected: false },
  members: [
    { name: "demo", role: "owner", revoked: false, can_review: true, can_review_protected: true },
    { name: "bob", role: "member", revoked: false, can_review: true, can_review_protected: false },
    { name: "carol", role: "member", revoked: false, can_review: true, can_review_protected: true },
  ],
  limits: { approve_need: 2, approve_max: 2 },
  tasks: [],
  reviews: [],
  git: null,
};

// 1) k/N 표시: approvalCard(need=2, votes=["carol"])
const r2 = { id: 10, title: "T", assignee: "dave", branch: "b", summary: "s", risky: [], first: null, first_needed: false, votes: ["carol"], need: 2, moved: false };
const card1 = approvalCard(r2);
const cardText = text(card1);
out.cardFlag = cardText.includes("팀원 승인 1/2") && cardText.includes("팀원 승인 1 / 2명 · 방장이 승인하면 바로 병합한다");
out.cardSlots = cardText.includes("✓ carol") && cardText.includes("○ 기다림") && !cardText.includes("undefined");
// moved=true면 깃발 숨김
const cardMoved = approvalCard({ ...r2, moved: true });
const flagTexts = findAll(cardMoved, (n) => n.props && String(n.props.class || "").includes("flag")).map(text);
out.movedHidesFlag = !flagTexts.some((t) => t.includes("팀원 승인"));
// 보호 파일 + 승인 가능 팀원 부족 경고
const cardRisky = approvalCard({ ...r2, risky: ["beot/room.py"] });
const riskyText = text(cardRisky);
out.riskyWarn = riskyText.includes("보호 파일 승인 권한이 있는 팀원 2명이 필요하다") && riskyText.includes("이 제출을 승인할 수 있는 팀원이 1명(필요 2명)뿐이다");
// need=1이지만 설정값 > 1: 팀원 1명(approve_max=1)일 때만 표시, 팀원 0명(approve_max=0)이면 미표시(🟡1)
state.limits = { approve_need: 2, approve_max: 1 };
const cardEff1 = approvalCard({ ...r2, votes: [], need: 1 });
out.eff1Note = text(cardEff1).includes("설정 2명 · 팀원 1명이라 1명 적용");
state.limits = { approve_need: 2, approve_max: 0 };
const cardEff0 = approvalCard({ ...r2, votes: [], need: 1 });
out.eff0NoNote = !text(cardEff0).includes("팀원 1명이라");
state.limits = { approve_need: 2, approve_max: 2 };

// 흐름 보기(reviewGates)
const gOwner = reviewGates({ ...r2, votes: ["carol"], need: 2 }, { name: "demo", role: "owner" })[2].t;
const gZero = reviewGates({ ...r2, votes: [], need: 2 }, { name: "bob", role: "member" })[2].t;
const gOther = reviewGates({ ...r2, votes: ["carol"], need: 2 }, { name: "bob", role: "member" })[2].t;
const gMine = reviewGates({ ...r2, votes: ["bob"], need: 2 }, { name: "bob", role: "member" })[2].t;
out.gates = [gOwner, gZero, gOther, gMine];

// 2) 이미 승인한 단추 꺼짐(reviewActs)
const btnsOf = (node) => findAll(node, (n) => n.tag === "button").map((b) => ({ text: text(b), disabled: !!b.props.disabled }));
// 미승인 팀원 (0/2 -> 1/2)
const actsBefore = reviewActs({ ...r2, votes: [], need: 2 });
// 이미 승인한 팀원 (1/2) + first_needed=true(1차 없이 승인 숨김 확인)
const actsVoted = reviewActs({ ...r2, votes: ["bob"], need: 2, first_needed: true, first: null });
// 인원 낮춰 이미 참 (votes=1, need=1) -> 켜 두고 "승인하면 병합한다"
const actsReady = reviewActs({ ...r2, votes: ["bob"], need: 1 });
// 이미 승인 + k>=N + 1차 미통과(noFirst) -> [1차 없이 승인] 표시(🟡2)
const actsReadyNoFirst = reviewActs({ ...r2, votes: ["bob"], need: 1, first_needed: true, first: null });
// 리더 -> "승인" 켜짐
state.me = { name: "demo", role: "owner" };
const actsOwner = reviewActs({ ...r2, votes: ["bob"], need: 2 });
state.me = { name: "bob", role: "member", can_review: true, can_review_protected: false };

out.actsBefore = btnsOf(actsBefore);
out.actsVoted = btnsOf(actsVoted);
out.actsVotedNote = text(actsVoted).includes("내가 승인함 · 다른 검토자 1명 또는 방장의 승인을 기다린다");
out.actsReady = btnsOf(actsReady);
out.actsReadyNoFirst = btnsOf(actsReadyNoFirst);
out.actsOwner = btnsOf(actsOwner);

// 🟡3 approveDropNote: 실제 적용값이 그대로(1->1)이면 빈 문자열, 줄면(2->1) 안내 반환
state.limits = { approve_need: 2, approve_max: 1 };
const dropSame = approveDropNote(true);
state.limits = { approve_need: 2, approve_max: 2 };
const dropShrink = approveDropNote(true);
out.dropNotes = [dropSame, dropShrink];

// 3) memPct hi === lo
out.memPctSame = [memPct({ lo: 1, hi: 1 }, 1), memPct({ lo: 1, hi: 1 }, 2), memPct({ lo: 1, hi: 3 }, 2), memPct({ lo: 1, hi: 2 }, 3)];

// 4) 팀원 0명이면 칸 꺼짐
const s0 = { limits: { approve_need: 2, approve_max: 0 }, members: [{ name: "demo", role: "owner", revoked: false, can_review: true }] };
const blk0 = approveNeedBlock(s0);
const inp0 = findAll(blk0, (n) => n.tag === "input")[0];
out.zeroDisabled = !!inp0.props.disabled && approveNeedSpec(s0.limits).disabled === true;
out.zeroText = text(blk0).includes("검토 권한이 있는 팀원이 없다") && text(blk0).includes("멤버 화면 열기");

const sOver = { limits: { approve_need: 3, approve_max: 2 }, members: state.members };
out.overText = text(approveNeedBlock(sOver)).includes("설정 3명 · 지금 팀원 2명이라 2명으로 적용한다") && text(approveNeedBlock(sOver)).includes("멤버 화면 열기");

const sEq = { limits: { approve_need: 2, approve_max: 2 }, members: state.members };
out.eqText = text(approveNeedBlock(sEq)).includes("검토 권한 팀원이 제출한 일은 본인을 빼면 1명뿐이라 방장 승인이 필요하다.");

// 5) 팀원 레일 숫자에서 내가 승인한 일 빠짐(myReviews)
const revs = [
  { id: 1, assignee: "bob", votes: [], need: 2 },       // 내 제출
  { id: 2, assignee: "dave", votes: ["bob"], need: 2 }, // 내가 이미 승인
  { id: 3, assignee: "dave", votes: ["carol"], need: 2 }, // 미승인 남의 일
];
out.myRevMember = myReviews({ me: { name: "bob", role: "member", can_review: true }, reviews: revs }).map((r) => r.id);
out.myRevOwner = myReviews({ me: { name: "demo", role: "owner" }, reviews: revs }).map((r) => r.id);

// 6) evName("review_vote") 및 talk.js card()
out.evVote = evName({ kind: "review_vote", data: {} });
state.reviews = [{ id: 7, votes: ["bob"], need: 2 }];
const openThread = () => {}, reviewBtns = () => "", title = () => "T";
out.talkVoteCard = text(card({ kind: "review_vote", actor: "bob", data: { task: 7 } }));

// 7) kbDrop: 이미 승인한 팀원이 완료로 끌면 막음
const KANBAN = [["대기", ["open"]], ["진행 중", ["claimed"]], ["검토 대기", ["submitted"]], ["완료", ["approved"]]];
let dropMsg = "";
const info = (t, p) => { dropMsg = text(p); };
state.reviews = [{ id: 10, assignee: "dave", risky: [], votes: ["bob"], need: 2 }];
kbDrop({ id: 10, state: "submitted" }, "완료");
out.kbDropBlocked = dropMsg;

console.log(JSON.stringify(out));
""",
])

r = subprocess.run(["node", "-e", js], capture_output=True, text=True, encoding="utf-8")
if r.returncode != 0:
    raise SystemExit("FAIL node 실행\n" + r.stderr[:1500])
got = json.loads(r.stdout)

check("1-1) 승인 카드 깃발 · 현황 칸 k/N 표시", got["cardFlag"] and got["cardSlots"])
check("1-2) moved=true이면 팀원 승인 깃발 숨김", got["movedHidesFlag"])
check("1-3) 보호 파일 필요 권한 안내 · 승인 가능 팀원 부족 경고", got["riskyWarn"])
check("1-4) need=1 · 설정값>1이면 팀원 1명일 때만 1명 적용 보조 글(팀원 0명이면 미표시, 🟡1)", got["eff1Note"] and got["eff0NoNote"])
check("1-5) 흐름 보기 reviewGates(리더 · 0표 · 미승인 · 내 승인 완료)", got["gates"] == ["사람 차례", "사람 차례 (0/2)", "승인 1/2", "내 승인 완료 · 1/2"])

check("2-1) 미승인 팀원 [승인 (1/2)] 켜짐", any(b["text"] == "승인 (1/2)" and not b["disabled"] for b in got["actsBefore"]))
check("2-2) 이미 승인한 팀원 [승인함 · 1/2] 꺼짐 · [1차 없이 승인] 숨김 · [반려] 켜짐",
      any(b["text"] == "승인함 · 1/2" and b["disabled"] for b in got["actsVoted"])
      and not any("1차 없이" in b["text"] for b in got["actsVoted"])
      and any(b["text"] == "반려" and not b["disabled"] for b in got["actsVoted"])
      and got["actsVotedNote"])
check("2-3) 인원 낮춰 이미 찬 경우(k>=N) [승인하면 병합한다] 켜짐", any(b["text"] == "승인하면 병합한다" and not b["disabled"] for b in got["actsReady"]))
check("2-3b) 이미 승인 + k>=N + 1차 미통과(noFirst)일 때 [1차 없이 승인] 표시(🟡2)",
      any(b["text"] == "1차 없이 승인" and not b["disabled"] for b in got["actsReadyNoFirst"])
      and "noFirst && !noProt && !votedLock" in talk)
check("2-4) 리더는 [승인] 그대로 켜짐", any(b["text"] == "승인" and not b["disabled"] for b in got["actsOwner"]))
check("2-5) approveDropNote: 실제 적용값 1->1이면 빈 문자열, 2->1이면 안내 반환(🟡3)",
      got["dropNotes"][0] == "" and "실제 승인 인원이 1명으로 줄어 적용된다(설정 2명)" in got["dropNotes"][1])

check("3) memPct hi === lo이면 0 반환(NaN 없음)", got["memPctSame"] == [0, 0, 50, 100])
check("4-1) 팀원 0명이면 승인 인원 칸 꺼짐 + 멤버 화면 열기 안내", got["zeroDisabled"] and got["zeroText"])
check("4-2) 설정값 > 팀원 수 안내 + 멤버 화면 열기", got["overText"])
check("4-3) 적용값 = 팀원 수 >= 2 안내", got["eqText"])
check("4-4) drawManage 다시 그리기 키에 can_review · can_review_protected · revoked 포함",
      all(k in members for k in ("m.revoked", "m.can_review", "m.can_review_protected")))

check("5) 팀원 레일 숫자 · 내 차례에서 내 제출 · 이미 승인한 일 빠짐(리더는 전체)", got["myRevMember"] == [3] and got["myRevOwner"] == [1, 2, 3])
check("6-1) evName('review_vote') === '승인(모으는 중)'", got["evVote"] == "승인(모으는 중)")
check("6-2) talk.js card()에서 review_vote를 '#7 승인 1/2' 꼴로 표시", "#7 승인 1/2" in got["talkVoteCard"])
check("7) 칸반 끌기(kbDrop)에서 이미 승인한 팀원 완료 이동 막힘", got["kbDropBlocked"] == "이미 승인했다. 다른 검토자의 승인을 기다린다")
print("DONE")
