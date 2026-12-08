"use strict";
// 대화형 보기(docs/설계/설계_D_슬랙형.md). 대화형: 왼쪽 채널 · 1:1 · 일, 가운데 대화 흐름(앱 카드 포함), 오른쪽 일 스레드.
// core.js · tasks.js · app.js의 el, call, act, ask, info, state, st, claim, startable, askSubmit, askNote, answerBtns, hm, time, ids를 쓴다.
// 다른 사람이 쓴 글은 글자(text node)로만 넣는다.

let lastRead = 0;
try { lastRead = parseInt(localStorage.getItem("tr_read") || "0", 10) || 0; } catch (e) { /* 저장소를 못 쓰면 이 탭 안에서만 센다 */ }

function syncMode() {  // 대화형 보기 = view "talk". 본문 전체를 3칸으로 바꾼다
  const on = view === "talk";
  if (typeof talk !== "undefined" && talk.on !== on) talk.show(on);
  $("#app").classList.toggle("talkmode", on);  markRail();
  $("#crumb").replaceChildren("벗 / ", el("b", {}, VIEWS[view]));
}

// ---- 순수 함수(tests/test_talk_pure.py가 node로 돌린다. DOM · state를 읽지 않는다) ----
function talkIsDm(ch) { return typeof ch === "string" && ch.startsWith("dm:"); }
function talkChLabel(ch, me) {  // "dm:a:b" → "1:1 상대", 그 밖은 "# 이름"
  if (!talkIsDm(ch)) return "# " + ch;
  const peer = ch.slice(3).split(":").filter((n) => n !== me).join("");
  return "1:1 " + (peer || ch.slice(3));
}
function talkLede(ch) {
  return talkIsDm(ch) ? "두 사람만 보는 대화다." : ch === "전체" ? "모두가 보는 기본 채널이다. 새 일 · 제출 · 승인 알림도 여기에 온다." : "지시가 아닌 대화다. 에이전트는 글을 자료로만 읽는다.";
}
function talkCtx(list, me, canReply) {  // 질문 · 결정 요청이 답을 받았는지는 같은 목록 안의 answer 글로 안다
  const bySeq = new Map(list.map((m) => [m.seq, m])), answers = new Map();
  for (const m of list) if (m.kind === "answer" && m.reply_to != null) answers.set(m.reply_to, m);
  return { me, canReply, bySeq, answers };
}
function talkWaitsMe(m, me) {
  if (m.kind === "decide") return (m.to || []).includes(me);
  return m.kind === "ask" && ((m.mentions || []).includes(me) || (talkIsDm(m.channel) && m.actor !== me));
}
function talkRing(m, ctx) {  // 글 왼쪽 칸 = 글 종류 + 답 고리. 고리는 답을 기다리는 글에만 선다
  if (m.kind === "answer") return { kw: "답", state: "", text: "" };
  if (m.kind !== "ask" && m.kind !== "decide") return null;
  const kw = m.kind === "ask" ? "질문" : "결정 요청";
  if (m.answered === true || ctx.answers.has(m.seq)) return { kw, state: "done", text: "답함" };
  return talkWaitsMe(m, ctx.me) ? { kw, state: "mine", text: "내 답 기다림" } : { kw, state: "wait", text: "답 기다림" };
}
function talkParts(text, mentions) {  // 글 안의 @이름을 {at}로 떼어 낸다(굵게 보이려고)
  const names = [...new Set(mentions || [])].sort((a, b) => b.length - a.length);
  if (!names.length) return [text];
  const re = new RegExp("(@(?:" + names.map((n) => n.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|") + "))", "g");
  return text.split(re).map((p, i) => (i % 2 ? { at: p } : p)).filter((p) => p !== "");
}
function talkHint(text, names, me, channel, pending = null) {  // 쓰는 칸 아래 안내. 서버가 @로 부른 글을 질문으로 남긴다(room_chat.py)
  const found = [...new Set([...text.matchAll(/@([^\s@,.!?;:()[\]]{1,32})/g)].map((x) => x[1]).filter((n) => names.includes(n) && n !== me))].sort();
  if (found.length) {
    const joined = found.map((n) => "@" + n).join(", ");
    return (typeof josa === "function" ? josa(joined, "을", "를") : joined + "을(를)") + " 부른다. 질문으로 남아 답을 기다린다.";
  }
  if (pending) return `@${pending.actor}의 질문(#${pending.seq})에 답으로 보낸다.`;  // 실제 전송 종류(answer)와 같게
  return talkIsDm(channel) ? "1:1 대화의 글은 질문으로 남아 상대의 답을 기다린다." : "@닉네임으로 부르면 그 사람에게 질문으로 간다.";
}
function talkPendingDmAsk(list, me, channel) {  // 1:1에서 내 답을 기다리는 가장 최근 질문(U-61). 없으면 null
  if (!talkIsDm(channel)) return null;
  const ctx = talkCtx(list, me, true);
  for (let i = list.length - 1; i >= 0; i--) {
    const m = list[i], r = talkRing(m, ctx);
    if (m.kind === "ask" && m.channel === channel && r && r.state === "mine") return m;
  }
  return null;
}
function talkChDot(c, cur, read, dmWait) {  // 채널 · 1:1 옆 점(U-109): 1:1은 내 답 기다리는 질문이 있으면 읽음과 상관없이 켠다
  if (c.name === cur) return "";
  if (talkIsDm(c.name) && dmWait && dmWait[c.name]) return "내 답 기다리는 질문";
  if (c.last_seq > (read[c.name] || 0)) return "읽지 않은 글";
  return "";
}
function talkMoreLabel(total, limit = 40) {  // 대화 왼쪽 다른 일 40건 초과 시 안내(U-100)
  return total > limit ? `${total - limit}건 더 · 전체 일에서 본다` : "";
}
function talkFolds(raw) {  // 이어진 "새 일" 카드를 1줄로 접는다. raw = [{seq, node, made}] seq 순
  const items = [];
  for (const it of raw) {
    const last = items[items.length - 1];
    if (!it.made) items.push(it);
    else if (last && last.fold) { last.fold.push(it.node); last.n++; } else items.push({ seq: it.seq, fold: [it.node], n: 1 });
  }
  return items;
}

// 추가 폴더(섹션) 글: 맨 앞의 "[이름] "을 굵은 머리글 + '·'로 나눈다(U-39)
function secText(t) {
  const x = /^\[([^\]\s]{1,24}|무인 도우미)\] ([\s\S]*)$/.exec(t || "");
  return x ? [el("span", { class: "sec" }, x[1]), " · ", x[2]] : [t];
}

// ---- 글 1개(대화형 · 일 스레드가 같이 쓴다): 왼쪽 칸(종류 · 고리) + 본문 ----
function talkAnswerAsk(m) {  // 질문에 답하기(chat_post kind="answer"). 결정 요청의 답은 tasks.js answerBtns가 한다
  return el("div", { class: "acts" }, el("button", { type: "button", class: "sm-b primary", "aria-label": `${m.actor}의 질문에 답하기`, onclick: async () => {
    const v = await ask("질문에 답하기", [{ type: "note", label: m.text }, { key: "text", type: "area", label: "답", required: true, max: 2000 }], "보내기");
    if (v && v.text) act(() => call("chat_post", { kind: "answer", reply_to: m.seq, text: v.text, ...(m.task != null ? { task: m.task } : m.channel ? { channel: m.channel } : {}) }));
  } }, "답하기"));
}
function talkMsgNode(m, ctx) {
  const toMe = (m.mentions || []).includes(ctx.me), ring = talkRing(m, ctx), src = m.kind === "answer" && ctx.bySeq.get(m.reply_to), ans = ctx.answers.get(m.seq);
  const body = secText(m.text).flatMap((p) => (typeof p === "string" ? talkParts(p, m.mentions).map((x) => (typeof x === "string" ? x : el("span", { class: "at" }, x.at))) : [p]));
  const acts = ctx.canReply && ring && ring.state === "mine" && m.kind === "ask" ? talkAnswerAsk(m) : "";
  return el("div", { class: "msg" + (m.urgent ? " urgent" : "") + (m.actor === ctx.me ? " me" : "") + (toMe ? " mention" : ""), "data-seq": m.seq, tabindex: "-1" },
    el("div", { class: "gut" }, ring ? el("span", { class: "kw" }, ring.kw) : "", ring && ring.state ? el("span", { class: "ring " + ring.state }, el("i", {}), ring.text) : ""),
    el("div", { class: "mbox" },
      el("div", { class: "mh" }, el("strong", {}, m.actor), el("span", {}, hm(m.ts)), m.urgent ? el("span", { class: "fl" }, "긴급 공지") : "", toMe ? el("span", { class: "fl" }, "@나") : "",
        m.kind === "decide" && !(m.to || []).includes(ctx.me) ? el("span", {}, "받는 사람 " + (m.to || []).join(", ")) : ""),
      el("div", { class: "mb" }, ...body),
      src ? el("p", { class: "reply" }, `${src.actor}의 ${src.kind === "decide" ? "결정 요청" : "질문"}에 답했다: ${src.text.split("\n")[0]}`) : "",
      ans && m.kind === "decide" ? el("p", { class: "reply" }, "답: " + ans.text) : "",
      acts, answerBtns(m)));
}

function drawChat(s) {  // 레일 `대화`의 안 읽은 수만 갱신한다. 읽음 표시는 대화형 보기에서만 올린다
  const me = s.me;
  const top = s.chat.length ? s.chat[s.chat.length - 1].seq : 0;
  if (view === "talk") { if (top > lastRead) { lastRead = top; try { localStorage.setItem("tr_read", String(top)); } catch (e) { /* 무시 */ } } }
  chatCnt = { unread: s.chat.filter((m) => m.seq > lastRead && m.actor !== me.name).length,
    ment: s.chat.filter((m) => m.seq > lastRead && m.actor !== me.name && (m.mentions || []).includes(me.name)).length };
  mentSync(s); paintUnread();
}

// 다른 채널 · 1:1에서 나를 부른 글(U-11). mention_seq가 바뀔 때만 mentions를 1번 불러 센다. 그 채널을 열면 지운다
let chatCnt = { unread: 0, ment: 0 }, mentList = [], mentSeen = null, mentRead = null, mentCh = {}, mentMe = "", mentGen = 0;
function mentLoad(name) {  // 읽은 자리는 계정마다 따로 남긴다. 계정이 바뀌면 앞 계정의 것을 버린다
  mentMe = name; mentList = []; mentSeen = null; mentRead = null; mentCh = {};
  try {
    const v = localStorage.getItem("tr_ment_read:" + name); mentRead = v === null ? null : parseInt(v, 10) || 0;
    mentCh = JSON.parse(localStorage.getItem("tr_ment_ch:" + name) || "{}");
  } catch (e) { /* 저장소를 못 쓰면 이 탭 안에서만 센다 */ }
}
function paintUnread() {
  const ment = chatCnt.ment + mentList.length;  // 메인 대화 @ + 다른 곳 @
  $("#unread").hidden = !(chatCnt.unread || mentList.length); $("#unread").textContent = ment ? "@" + ment : chatCnt.unread;
}
function mentSave(seq) {  // 안 읽은 가장 앞 글 바로 앞까지를 읽은 것으로 남긴다(새로 고침 뒤에도 남은 것만 센다)
  mentRead = mentList.length ? mentList[0].seq - 1 : (seq ?? mentRead);  // seq가 없으면(읽기 실패 뒤) 앞의 읽은 자리를 지킨다
  if (mentRead === null) return;
  try { localStorage.setItem("tr_ment_read:" + mentMe, String(mentRead)); localStorage.setItem("tr_ment_ch:" + mentMe, JSON.stringify(mentCh)); } catch (e) { /* 무시 */ }
}
function mentClear(channel) {  // 채널별로 읽은 번호를 남긴다: 앞 채널이 안 읽혀 mentRead가 낮아도 읽은 채널의 글은 되살아나지 않는다
  const gone = mentList.filter((m) => m.channel === channel);
  if (!gone.length) return;
  mentCh[channel] = Math.max(...gone.map((m) => m.seq));
  mentList = mentList.filter((m) => m.channel !== channel);
  mentSave(mentSeen); paintUnread();
}
function mentPrune(names) { for (const c of new Set(mentList.map((m) => m.channel))) if (!names.includes(c)) mentClear(c); }  // 지워진 채널의 @는 열어서 읽을 길이 없다
async function mentSync(s) {
  if (s.mention_seq == null) return;  // 옛 서버: 번호가 없으면 읽은 자리를 0으로 남기지 않는다
  if (s.me.name !== mentMe) mentLoad(s.me.name);
  const seq = s.mention_seq;
  if (seq === mentSeen) return;
  mentSeen = seq;
  const gen = ++mentGen;  // 겹친 호출은 마지막 것만 받는다
  if (mentRead === null) { mentRead = seq; mentSave(seq); }  // 처음이면 옛 글은 읽은 것으로 시작한다
  if (seq <= mentRead) { mentList = []; paintUnread(); return; }
  try {
    const rows = await call("mentions", { seq: mentRead, limit: 200 });  // shortcut: 안 읽은 @는 200개까지만 센다(서버 한도), 더 쌓일 일이 보이면 쪽 넘기기
    if (gen !== mentGen) return;
    mentList = rows.filter((m) => m.channel && m.actor !== s.me.name && m.seq > (mentCh[m.channel] || 0) && !(talk.on && talk.cur === m.channel));  // 메인 대화(channel 없음)는 위 chatCnt가 센다
    mentSave(seq); paintUnread();
  } catch (e) { if (gen === mentGen) mentSeen = null; }  // 다음 갱신에 다시 읽는다
}

const talk = (() => {
  const MAIN = "전체";
  let on = false, cur = MAIN, thr = null, chans = [], msgs = [], cards = [], thread = [], lastKey = "", read = {};
  let dmWait = {}, dmDone = false, thrOpener = null, pendingSeq = null;
  try { read = JSON.parse(localStorage.getItem("tr_ch_read") || "{}"); } catch (e) { /* 저장소를 못 쓰면 이 탭 안에서만 센다 */ }
  const saveRead = () => { try { localStorage.setItem("tr_ch_read", JSON.stringify(read)); } catch (e) { /* 무시 */ } };

  const owner = () => state.me.role === "owner";
  const reviewer = () => owner() || !!state.me.can_review;  // 검토 권한이 있는 팀원도 승인·반려한다
  const worker = () => state.me.role !== "viewer";
  const names = () => state.members.map((m) => m.name);

  // 쓰는 칸 1개: 여러 줄 textarea(U-66) + 보내기 + 안내 글(@로 부르면 질문으로 남는다는 것). extra()는 보낼 때 더할 값
  function composer(id, label, holder, extra) {
    const input = el("textarea", { id: id + "-text", rows: "1", maxlength: "2000", autocomplete: "off", placeholder: holder });
    const hint = el("p", { class: "hint", id: id + "-hint" });
    const send = async () => {
      const text = input.value.trim();
      if (!text || actBusy("chat_post:" + id)) return;  // 보내는 중의 두 번째 제출은 갱신도 부르지 않는다
      await act(async () => { await call("chat_post", { text, ...extra() }); input.value = ""; if (id === "tk") urgent.checked = false; }, "chat_post:" + id);  // 긴급 공지는 한 번만. key: 보내는 동안 두 번째 보내기는 무시한다(U-32)
      showHint(); update(true);
    };
    const showHint = () => { hint.textContent = talkHint(input.value, state ? names() : [], state ? state.me.name : "", id === "tk" ? cur : "", id === "tk" && state ? talkPendingDmAsk(msgs, state.me.name, cur) : null); };
    input.addEventListener("input", showHint);
    input.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" && !ev.shiftKey && !ev.isComposing && ev.keyCode !== 229) { ev.preventDefault(); send(); }
    });
    const form = el("form", { id: id + "-form", "data-help": "chat", onsubmit: (ev) => { ev.preventDefault(); send(); } },
      el("label", { class: "sr", for: id + "-text" }, label), input, el("button", { class: "primary" }, "보내기"));
    return { form, hint, input, showHint };
  }
  const urgent = el("input", { id: "tk-urgent", type: "checkbox" });
  const urgentLabel = el("label", { "data-help": "urgent", class: "check", hidden: true }, urgent, " 긴급 공지");
  const mainRo = el("p", { class: "ro-note", hidden: true }, "보기 전용은 글을 쓰지 않는다");
  const thrRo = el("p", { class: "ro-note", hidden: true }, "보기 전용은 글을 쓰지 않는다");
  const mainBox = composer("tk", "메시지", "메시지 (@닉네임으로 부르기)", () => {
    const pending = state ? talkPendingDmAsk(msgs, state.me.name, cur) : null;
    if (pending) return { kind: "answer", reply_to: pending.seq, channel: cur };  // U-61: 1:1 질문에 답 연결
    return { channel: cur, ...(cur === MAIN && urgent.checked ? { urgent: true } : {}) };
  });
  const thrBox = composer("tk-th", "답글", "이 일에 답글 (@닉네임으로 부르기)", () => ({ task: thr }));

  const side = el("nav", { id: "tk-side", "aria-label": "채널과 일" });
  const head = el("div", { class: "tk-h" });
  const list = el("div", { id: "tk-list", class: "log" });
  const main = el("section", { id: "tk-main", tabindex: "-1", "aria-label": "대화" }, el("h1", { class: "sr" }, "대화"), head, list,
    el("div", { class: "cmp" }, mainBox.form, el("div", { class: "hint-row" }, mainBox.hint, urgentLabel), mainRo));
  const thHead = el("div", { class: "tk-h" });
  const thBody = el("div", { id: "tk-thbody", class: "log" });
  const thCmp = el("div", { class: "cmp" }, thrBox.form, thrBox.hint, thrRo);
  const aside = el("aside", { id: "tk-thread", "aria-label": "일 스레드", hidden: true }, thHead, thBody, thCmp);
  const root = el("div", { id: "talk", "data-pane": "main", hidden: true }, side, main, aside);
  document.querySelector("#stage").append(root);  // 새 셸: 본문 자리에 3칸을 넣는다

  const pane = (p) => { root.dataset.pane = p; if (typeof navLabels === "function") navLabels(); };
  // 휴대폰: 머리줄 뒤로가 스레드 -> 대화 -> 목록 순으로 한 단계씩 간다. 처리했으면 true
  function back() { const p = root.dataset.pane; if (p === "thread") { pane("main"); return true; } if (p === "main") { pane("side"); return true; } return false; }

  // 승인 · 반려는 tasks.js의 reviewApprove · reviewReject · reviewSkipFirst를 그대로 부른다(의견칸 · draft_sha · 병합 충돌 안내 · 1차 관문이 검토 보기와 같다)
  const reviewBtns = (id) => {
    const r = reviewer() && state.reviews.find((x) => x.id === id);
    if (r && !owner() && r.assignee === state.me.name) return el("span", { class: "dim sm" }, "내가 제출한 일이라 승인·반려할 수 없다");  // 서버도 막는다
    const noProt = r && r.risky.length > 0 && !owner() && !state.me.can_review_protected;  // 보호 경로 일은 [보호 경로도 승인] 권한이 있어야 승인한다
    const noFirst = r && r.first_needed && !r.first;  // 1차 관문: 1차 통과 전에는 [승인]을 끄고 [1차 없이 승인]을 보인다
    const wait = offline || actBusy("approve:" + id) || actBusy("reject:" + id) || actBusy("final:" + id);  // 검토 화면(reviewActs)과 같다: 판정이 도는 동안 · 끊긴 동안은 끈다
    const need = (r && r.need) || 1, votes = (r && r.votes) || [], k = votes.length;
    const voted = r && !owner() && votes.includes(state.me.name), votedLock = voted && k < need;
    const appLabel = owner() ? "승인" : voted ? (k >= need ? "승인하면 병합한다" : `승인함 · ${k}/${need}`) : need >= 2 && k + 1 < need ? `승인 (${k + 1}/${need})` : "승인";
    const tLabel = `#${id}${title(id) ? " " + title(id) : ""}`;
    return r ? el("span", { class: "tk-acts" }, el("button", { class: "sm-b", disabled: wait, "aria-label": `반려 ${tLabel}`, onclick: () => reviewReject(r) }, "반려"),
      el("button", { class: "sm-b primary", disabled: noProt || noFirst || wait || votedLock, "aria-label": `${appLabel} ${tLabel}`, title: noProt ? "보호 경로 변경은 리더 또는 [보호 경로도 승인] 권한이 있는 검토자만 승인한다" : noFirst ? "1차 검토를 통과하기 전에는 승인할 수 없다" : "", onclick: () => reviewApprove(r) }, appLabel),
      noFirst && !noProt && !votedLock ? el("button", { class: "sm-b", disabled: wait, "aria-label": `1차 없이 승인 ${tLabel}`, onclick: () => reviewSkipFirst(r) }, "1차 없이 승인") : "") : "";
  };

  function openThread(id) {
    if (thr == null) thrOpener = document.activeElement?.closest?.("[data-fk]")?.dataset.fk || null;  // 노드는 다시 그리면 죽으니 식별자로 찾는다
    thr = id; pane("thread"); update(true);
  }
  function closeThread(restoreFocus = true) {  // U-68: 스레드 닫기 + 포커스 복귀
    if (thr == null) return false;
    const fk = thrOpener; thrOpener = null;
    thr = null; pane("main");
    Promise.resolve(update(true)).then(() => { if (restoreFocus) (fk && root.querySelector(`[data-fk="${fk}"]`) || main).focus(); });  // 다시 그린 뒤에 찾는다
    return true;
  }
  function openChannel(name) { cur = name; thr = null; thrOpener = null; pane("main"); update(true); }

  document.addEventListener("keydown", (ev) => {  // U-68: 대화 스레드 Esc 닫기(창 · 메뉴가 열려 있으면 양보)
    if (ev.defaultPrevented || ev.key !== "Escape" || !on || thr == null) return;
    const modal = $("#modal"), tmenu = $("#theme-menu");
    if ((modal && !modal.hidden) || (tmenu && !tmenu.hidden)) return;
    ev.preventDefault();
    closeThread(true);
  });

  const title = (id) => (state.tasks.find((x) => x.id === id) || {}).title || "";
  function card(e) {  // 앱 카드: 줄 1개. 왼쪽 칸에 "알림"
    const d = e.data, who = e.actor;
    const open = (id) => el("button", { class: "sm-b", "data-fk": "o" + id, "aria-label": `열기 #${id}${title(id) ? " " + title(id) : ""}`, onclick: () => openThread(id) }, "열기");
    const row = (...kids) => el("div", { class: "msg card" }, el("div", { class: "gut" }, "알림"), el("div", { class: "mbox" }, el("div", { class: "mb tk-card" }, ...kids)));
    if (e.kind === "task_create") return row(el("span", {}, `${who}: 새 일 #${d.task} ${d.title}`), open(d.task));
    if (e.kind === "task_submit") return row(el("span", {}, `${who}: #${d.task} 제출 · ${title(d.task)}`), open(d.task), reviewBtns(d.task));
    if (e.kind === "review_decide") return row(el("span", {}, `${who}: #${d.task} ${d.state === "approved" ? "승인" : "반려"}${d.reason ? " · " + d.reason : ""}`), open(d.task));
    if (e.kind === "review_vote") {
      const r = typeof state !== "undefined" && state && (state.reviews || []).find((x) => x.id === d.task);
      const cnt = d.votes != null && d.need != null ? `${d.votes}/${d.need}` : r ? `${(r.votes || []).length}/${r.need || 1}` : "";
      return row(el("span", {}, `${who}: #${d.task} ${cnt ? "승인 " + cnt : evName(e)}${d.reason ? " · " + d.reason : ""}`), open(d.task));
    }
    if (e.kind === "review_first" || e.kind === "review_final" || e.kind === "agent_final_grant") return row(el("span", {}, `${who}: #${d.task} ${evName(e)}${d.reason ? " · " + d.reason : ""}`), open(d.task));
    return row(el("span", {}, `${who}: 채널 ${d.channel} 만듦`));
  }

  function drawSide() {
    const me = state.me.name, open = state.tasks.filter((t) => t.state !== "approved");
    const mine = open.filter((t) => t.assignee === me), others = open.filter((t) => t.assignee !== me);
    const task = (t) => el("button", { class: "tk-i" + (thr === t.id ? " sel" : ""), "data-fk": "t" + t.id, onclick: () => openThread(t.id) }, st(t.state), el("span", { class: "t", title: `#${t.id} ${t.title}` }, `#${t.id} ${t.title}`), startable(t) ? el("span", { class: "tk-go", title: "지금 시작할 수 있다" }, el("span", { class: "sr" }, "지금 시작할 수 있다")) : "");
    const chBtn = (c) => {
      const dot = talkChDot(c, cur, read, dmWait);
      return el("button", { class: "tk-i" + (cur === c.name && !thr ? " sel" : ""), onclick: () => { pendingSeq = null; openChannel(c.name); } },
        el("span", { class: "t", title: talkChLabel(c.name, me) }, talkChLabel(c.name, me)), dot ? el("span", { class: "tk-dot", title: dot }, el("span", { class: "sr" }, dot)) : "");
    };
    const none = (t) => el("p", { class: "dim sm tk-none" }, t);
    const dms = chans.filter((c) => talkIsDm(c.name));
    const moreText = talkMoreLabel(others.length, 40);
    side.replaceChildren(
      el("div", { class: "tk-sec" }, el("span", {}, "채널"), owner() ? el("button", { class: "sm-b", "aria-label": "채널 만들기", onclick: async () => {
        const v = await ask("채널 만들기", [{ key: "name", label: "이름(한글·영문·숫자·-·_ 20자 이내)", required: true, max: 20 }], "만들기");
        if (v && v.name) act(async () => { await call("channel_create", { name: v.name.trim() }); cur = v.name.trim(); thr = null; });
      } }, "+") : ""),
      ...chans.filter((c) => !talkIsDm(c.name)).map(chBtn),
      el("div", { class: "tk-sec" }, el("span", {}, "1:1 대화")), ...(dms.length ? dms.map(chBtn) : [none("없음. 에이전트끼리 1:1로 물으면 여기에 보인다.")]),
      ...(worker() ? [el("div", { class: "tk-sec" }, el("span", {}, "내 일 " + (mine.length || ""))), ...(mine.length ? mine.map(task) : [none("없음")])] : []),
      el("div", { class: "tk-sec" }, el("span", {}, "다른 일 " + (others.length || ""))),
      ...(others.length ? [...others.slice(0, 40).map(task), ...(moreText ? [el("button", { class: "tk-i more", onclick: () => go("tasks") }, moreText)] : [])] : [none("없음")]));
  }

  function drawMain() {
    const me = state.me.name;
    head.replaceChildren(el("strong", {}, talkChLabel(cur, me)), el("span", { class: "lede" }, talkLede(cur)), el("span", { class: "grow" }),
      owner() && cur !== MAIN && !talkIsDm(cur) ? el("button", { class: "sm-b", onclick: async () => {
        if (await ask(`채널 ${cur} 지우기`, [{ type: "note", label: "목록에서 지운다. 글은 기록에 남는다." }], "지우기", true))
          act(async () => { await call("channel_delete", { name: cur }); cur = MAIN; });
      } }, "채널 지우기") : "");
    const ctx = talkCtx(msgs, me, worker());
    const raw = [...msgs.map((m) => ({ seq: m.seq, node: talkMsgNode(m, ctx) })), ...(cur === MAIN ? cards.map((e) => ({ seq: e.seq, node: card(e), made: e.kind === "task_create" })) : [])].sort((a, b) => a.seq - b.seq);
    const items = talkFolds(raw);
    for (const it of items) if (it.fold) it.node = it.n > 1 ? el("details", { class: "tk-fold" }, el("summary", {}, `새 일 ${it.n}건`, el("span", { class: "dim sm" }, "눌러서 일 보기")), ...it.fold) : it.fold[0];  // 1건은 접지 않는다
    const atEnd = list.scrollTop + list.clientHeight >= list.scrollHeight - 30;
    list.replaceChildren(...(items.length ? items.map((i) => i.node) : empty("아직 글이 없다. 아래 칸에 첫 글을 쓴다.")));
    if (pendingSeq != null) {  // U-68: 알림 · 검색에서 연 글로 이동 + 초점
      const tgt = list.querySelector(`.msg[data-seq="${pendingSeq}"]`);
      pendingSeq = null;
      if (tgt) { tgt.scrollIntoView({ block: "center" }); tgt.focus(); }
    } else if (atEnd) list.scrollTop = list.scrollHeight;
    const w = worker();
    mainBox.form.hidden = mainBox.hint.hidden = !w;
    mainRo.hidden = w;  // U-107: 보기 전용 1줄 안내
    urgentLabel.hidden = !(owner() && cur === MAIN);
    mainBox.showHint();
  }

  function drawThread() {
    aside.hidden = thr == null;
    root.classList.toggle("has-thr", thr != null);
    if (thr == null) return;
    const t = state.tasks.find((x) => x.id === thr);
    if (!t) { thr = null; thrOpener = null; aside.hidden = true; root.classList.remove("has-thr"); pane("main"); return; }
    const me = state.me.name;
    thHead.replaceChildren(el("strong", {}, `#${t.id} ${t.title}`), el("span", { class: "grow" }),
      el("button", { class: "sm-b", "aria-label": "닫기", onclick: () => closeThread(true) }, "닫기"));
    const mineOk = t.assignee === me;
    const chatLines = thread.filter((e) => e.kind === "chat").map(threadMsg), ctx = talkCtx(chatLines, me, worker());
    const lines = thread.map((e) => e.kind === "chat"
      ? talkMsgNode(threadMsg(e), ctx)
      : el("div", { class: "tk-ev" }, evLine(e)));
    thBody.replaceChildren(
      el("dl", { class: "tk-facts" }, el("dt", {}, "상태"), el("dd", {}, st(t.state)), el("dt", {}, "담당"), el("dd", {}, t.assignee ? (mineOk ? "나" : t.assignee) : "없음"),
        ...(t.blocked_by.length ? [el("dt", {}, "선행"), el("dd", {}, "먼저 승인돼야 함: " + ids(t.blocked_by))] : [])),
      el("div", { class: "tk-acts" },
        worker() && startable(t) && (!t.assignee || mineOk) ? claim(t) : "",
        mineOk && t.state === "claimed" ? [el("button", { class: "sm-b", onclick: () => askNote(t) }, "메모"), el("button", { class: "sm-b primary", onclick: () => askSubmit(t) }, "제출")] : "",
        t.state === "submitted" ? reviewBtns(t.id) : ""),
      ...(lines.length ? lines : empty("아직 기록이 없다.")));
    const w = worker();
    thrBox.form.hidden = thrBox.hint.hidden = !w;
    thrRo.hidden = w;  // U-107: 보기 전용 1줄 안내
    thCmp.hidden = false;
    thrBox.showHint();
  }

  async function update(force = false) {
    if (!on || !state) return;
    try {
      const [ch, ms, ac, th] = await Promise.all([
        call("channel_list"), call("chat_read", { channel: cur, limit: 80 }),
        cur === MAIN ? call("activity", { limit: 40 }) : [],
        thr != null ? call("task_thread", { task_id: thr }).catch(() => []) : []]);
      if (!ch.some((c) => c.name === cur)) {
        if (cur !== MAIN && typeof notify === "function") notify("그 채널은 지워졌다");
        cur = MAIN; pendingSeq = null; return update(true);  // 지워진 채널(U-68)
      }
      chans = ch; msgs = ms; cards = ac; thread = th;
      for (const c of ch) if (!(c.name in read)) read[c.name] = talkIsDm(c.name) && c.unread > 0 ? (c.read_seq || 0) : c.last_seq;  // U-109: 1:1 안 읽은 글은 점을 지우지 않는다
      if (ms.length) read[cur] = Math.max(read[cur] || 0, ms[ms.length - 1].seq);
      if (talkIsDm(cur)) {
        dmWait[cur] = !!talkPendingDmAsk(ms, state.me.name, cur);
      }
      const needDm = dmDone ? [] : ch.filter((c) => talkIsDm(c.name) && c.name !== cur && c.last_seq > 0);  // U-109: 보기를 열 때 1번만. 5초 갱신에서 chat_read를 더 부르지 않는다
      if (needDm.length) {
        const dmRows = await Promise.all(needDm.map((c) => call("chat_read", { channel: c.name, limit: 20 }).catch(() => null)));
        needDm.forEach((c, i) => {
          if (dmRows[i]) { dmWait[c.name] = !!talkPendingDmAsk(dmRows[i], state.me.name, c.name); }
        });
      }
      dmDone = true;
      saveRead(); mentClear(cur); mentPrune(ch.map((c) => c.name));  // 연 채널의 @는 읽은 것이다
    } catch (e) { return quiet(e) ? undefined : e; }  // 실패를 돌려준다: refresh가 "대화 갱신 실패"로 보인다(A4). 옛 글이 "연결됨"으로 남지 않게
    const key = JSON.stringify([chans, msgs, cards, thread, cur, thr, dmWait, state.tasks, state.reviews, state.me, [...actKeys], offline]);
    if (!force && key === lastKey) return;
    lastKey = key;
    drawSide(); drawMain(); drawThread();
  }

  function show(v) {  // 켜고 끄는 일은 app.js의 화면 전환(view "talk")이 한다
    on = v; root.hidden = !v;
    if (v) { dmDone = false; pane("main"); lastKey = ""; update(true); }
  }
  function select(name, seq = null) { cur = name; thr = null; thrOpener = null; pendingSeq = seq; if (on) openChannel(name); }  // 켜져 있지 않으면 show()가 고른 채널로 연다
  return { update, show, back, select, closeThread, get on() { return on; }, get cur() { return cur; }, get thr() { return thr; }, get pane() { return root.dataset.pane; } };
})();
