"use strict";

// 이 파일이 주인인 보기의 정적 뼈대를 맨 위에서 붙인다(설계 4.6.2). 싣는 순서: qr → core → tasks → files → members → app → talk → help.

$('.view[data-v="mine"]').append(...skelMine());
$('.view[data-v="tasks"]').append(...skelTasks());
$('.view[data-v="review"]').append(...skelReview());

// ---- 오른쪽 상세 패널: 폭 1100px 이상 + 업무 화면에서만 만든다. 그보다 좁으면 아래 detail() 모달을 쓴다 ----
const wide = matchMedia("(min-width:1100px)");
let panelId = null, panelEl = null, panelKey = "";
function showDetail(t) {
  if (!wide.matches && panelEl) closePanel();  // matchMedia 알림을 놓쳐도 좁은 창에 패널이 남지 않게
  if (wide.matches && view === "tasks") { openPanel(t.id); return Promise.resolve(); }
  return detail(t).catch((e) => info("불러오지 못했다", e.message));
}
function openDepTask(id) {
  const t = state && state.tasks.find((x) => x.id === id);
  if (t) return showDetail(t);
  return info("일을 찾지 못했다", el("p", {}, `#${id} 일이 목록에 없다.`));
}
function depLinks(list, sep = ", ", withState = false) {
  return list.flatMap((id, i) => {
    const t = state && state.tasks.find((x) => x.id === id);
    const stText = t ? (STATE[t.state] || t.state) : "";
    const tip = t ? `#${id} ${t.title} (${stText})` : `#${id}`;
    const node = t
      ? el("button", { type: "button", class: "dep-link", title: tip, "aria-label": `${tip} 상세 보기`, onclick: (ev) => { ev.stopPropagation(); openDepTask(id); } }, "#" + id)
      : el("span", { class: "dep-miss" }, "#" + id);
    const part = withState && stText ? [node, " " + stText] : [node];
    return i ? [sep, ...part] : part;
  });
}
const depRow = (d) => el("div", {}, el("button", { type: "button", class: "dep-row", title: `#${d.id} ${d.title}`, onclick: () => openDepTask(d.id) },
  el("span", { class: "mono" }, "#" + d.id), ` ${d.title} · ${STATE[d.state] || d.state}`));
function closePanel(redraw = true) {
  if (panelEl) panelEl.remove();
  const v = $('#main .view[data-v="tasks"]'); if (v) v.classList.remove("has-panel");
  panelEl = null; panelId = null; panelKey = "";
  if (state && redraw) render();
}
function focusTaskRow(id) {  // 패널을 닫으면 초점이 그 일의 줄로 돌아간다(U-69). 칸반 카드는 줄이 아니라 건너뛴다
  const row = document.querySelector(`.fl-card[data-id="${id}"] .link`) || [...document.querySelectorAll(".task")].find((r) => r.querySelector(".no").textContent === "#" + id)?.querySelector(".link");
  if (row) row.focus();
}
function replyBox(id) {  // 답글 칸: Enter = 보내기, Shift+Enter = 줄바꿈. 한글 조합 중 Enter는 보내지 않는다(U-66)
  return el("textarea", { id, rows: "2", maxlength: "2000", autocomplete: "off", placeholder: "이 일에 답글 (@닉네임으로 부르기)",
    onkeydown: (ev) => { if (ev.key === "Enter" && !ev.shiftKey && !ev.isComposing && ev.keyCode !== 229) { ev.preventDefault(); ev.target.form.requestSubmit(); } } });
}
function openPanel(id) {
  panelId = id; panelKey = "";
  if (!panelEl) {
    const input = replyBox("dp-text");
    const form = el("form", { id: "dp-form", onsubmit: (ev) => {
      ev.preventDefault();
      const text = input.value.trim();
      if (text) act(async () => { await call("chat_post", { text, task: panelId }); input.value = ""; panelKey = ""; }, "reply:" + panelId);  // 내 답글 뒤에는 스레드를 다시 받는다
    } }, el("label", { class: "sr", for: "dp-text" }, "답글"), input, el("button", { class: "primary" }, "보내기"));
    panelEl = el("aside", { id: "dpanel", class: "dpanel", "aria-label": "일 상세" },
      el("div", { class: "dp-h" }, el("strong", { id: "dp-title", tabindex: "-1" }), el("button", { type: "button", class: "btn", onclick: () => { const id = panelId; closePanel(); focusTaskRow(id); } }, "닫기")),
      el("div", { id: "dp-body" }), form);
    const v = $('#main .view[data-v="tasks"]'); v.append(panelEl); v.classList.add("has-panel");
    $("#dp-title").focus({ preventScroll: true });  // 패널을 열면 초점이 패널 제목으로 간다(U-55)
  }
  const t0 = state && state.tasks.find((x) => x.id === id);  // 스레드를 받기 전에 목록에 있는 제목 · 상태를 먼저 그린다: 빈 틀이 먼저 열리지 않게(U-117)
  if (t0) { $("#dp-title").textContent = `#${t0.id} ${t0.title}`; $("#dp-body").replaceChildren(el("div", {}, st(t0.state)), el("p", { class: "dim sm" }, "불러오는 중...")); }
  $("#dp-title").focus({ preventScroll: true });
  if (state) render();
}
async function drawPanel() {
  if (!panelEl) return;
  if (!wide.matches) { closePanel(); return; }
  const t = state.tasks.find((x) => x.id === panelId), me = state.me, worker = me.role !== "viewer";
  if (!t) { closePanel(); return; }
  $("#dp-form").hidden = !worker;
  $("#dp-form button").disabled = actBusy("reply:" + panelId);  // 보내는 동안 [보내기]를 끈다(U-03). 아래 키 검사보다 앞이라 진행 키만 바뀌어도 맞춘다
  // 스레드는 선택한 일이 바뀌었거나, 그 일이나 대화에 새 변화가 있을 때만 다시 받는다(5초 갱신·필터 클릭마다 부르지 않는다)
  const key = JSON.stringify([t, state.chat.length ? state.chat[state.chat.length - 1].seq : 0, me, [...actKeys]]);  // 진행 키가 바뀌면 [맡기] 단추를 다시 그린다(U-03)
  if (key === panelKey) return;
  panelKey = key;
  let th = [], at = [];
  try { [th, at] = await Promise.all([call("task_thread", { task_id: t.id }), call("task_attachments", { task_id: t.id })]); } catch (e) { if (e.message === "401") return; }
  if (!panelEl || panelId !== t.id) return;
  const mineT = t.assignee === me.name, dep = t.deps.map((i) => state.tasks.find((x) => x.id === i)).filter(Boolean);
  const lines = th.slice(-30).map((e) => e.kind === "chat"
    ? el("div", { class: "msg" }, el("div", { class: "h" }, el("strong", {}, e.actor + whoTag(e.via)), e.data.msg_kind === "ask" ? el("strong", {}, "[질문]") : "", el("span", {}, hm(e.ts))), el("div", { class: "b" }, e.data.text), answerBtns(threadMsg(e)))
    : el("div", { class: "dim sm" }, evLine(e)));
  $("#dp-title").textContent = `#${t.id} ${t.title}`;
  $("#dp-body").replaceChildren(steps(t),
    el("dl", { class: "dp-dl" }, el("dt", {}, "상태"), el("dd", {}, st(t.state)), el("dt", {}, "담당"), el("dd", {}, t.assignee ? (mineT ? "나" : t.assignee) + tempNote(t) : "없음"),
      el("dt", {}, "마감"), el("dd", {}, t.due ? [t.due, " ", dueFlag(t)] : "없음"), el("dt", {}, "선행 일"),
      el("dd", {}, dep.length ? dep.map(depRow) : "없음"),
      el("dt", {}, "후행 일"), el("dd", {}, nextOf(t).length ? nextOf(t).map(depRow) : "없음"),
      ...(t.decided ? [el("dt", {}, t.decided.state === "approved" ? "승인" : "반려"), el("dd", {}, decidedText(t.decided))] : [])),
    el("div", { class: "dp-acts" }, worker && (!t.assignee || mineT) ? (startable(t) ? claim(t) : blockedWhy(t)) : "",
      mineT && t.state === "claimed" ? [el("button", { class: "sm-b", disabled: actBusy("note:" + t.id), onclick: () => askNote(t) }, "메모"), el("button", { class: "sm-b primary", disabled: actBusy("submit:" + t.id), onclick: () => askSubmit(t) }, "제출")] : "", ...ownerBtns(t)),
    ...attachBlock(t, at, () => { panelKey = ""; }),
    el("h3", { class: "gh" }, "스레드", el("span", { class: "mono" }, String(th.length))),
    el("div", { class: "dp-th" }, lines.length ? lines : el("p", { class: "dim" }, "기록 없음")), deleteRow(t));
}
wide.addEventListener("change", () => { if (!wide.matches && panelEl) closePanel(); });  // 좁아지면 패널을 없앤다(모달로 전환)

async function detail(t) {
  const [th, at] = await Promise.all([call("task_thread", { task_id: t.id }), call("task_attachments", { task_id: t.id })]);
  const lines = th.map((e) => el("div", {}, e.kind === "chat" ? [`${time(e.ts)} ${e.actor}${whoTag(e.via)}:${e.data.msg_kind === "ask" ? " [질문]" : ""} ${e.data.text}`, answerBtns(threadMsg(e))] : evLine(e)));
  const full = state.tasks.find((x) => x.id === t.id) || t;
  const mineFull = state.my_tasks && state.my_tasks.find((x) => x.id === full.id);
  const bodyText = full.body || (mineFull && mineFull.body) || "";
  const owner = state.me.role === "owner";
  // 좁은 창(1100px 미만)에는 오른쪽 패널이 없어 이 모달이 유일한 답글 자리다(D13). 오른쪽 패널의 입력칸과 같은 동작
  const input = replyBox("dm-text");
  const send = el("button", { class: "primary" }, "보내기");  // 창은 진행 키로 다시 그려지지 않아서 이 단추를 직접 끈다(U-03)
  const form = state.me.role === "viewer" ? "" : el("form", { class: "dm-form", onsubmit: (ev) => {
    ev.preventDefault();
    const text = input.value.trim();
    if (text) { send.disabled = true; act(async () => { await call("chat_post", { text, task: t.id }); closeModal(); detail(t); }, "reply:" + t.id).finally(() => { send.disabled = false; }); }
  } }, el("label", { class: "sr", for: "dm-text" }, "답글"), input, send);
  const dlg = el("div", { class: "dialog" }, el("h3", {}, `#${t.id} ${t.title}`), steps(full),
    el("div", {}, st(full.state), " ", ...dots(full.assignee ? "담당 " + full.assignee + tempNote(full) : "담당 없음",
      full.blocked_by.length ? flag(["먼저 승인돼야 함: ", ...depLinks(full.blocked_by)]) : "", dueFlag(full))),
    bodyText ? el("p", { class: "dm-body" }, bodyText) : "",
    full.decided ? el("div", { class: "sm" }, (full.decided.state === "approved" ? "승인: " : "반려: ") + decidedText(full.decided)) : "",
    full.deps.length ? el("div", { class: "dim sm" }, "선행 일: ", ...depLinks(full.deps, ", ", true)) : "",
    ...attachBlock(full, at, () => { closeModal(); detail(t); }),
    nextOf(full).length ? el("div", { class: "dim sm" }, "후행 일: ", ...depLinks(nextOf(full).map((d) => d.id), ", ", true)) : "",
    el("div", { class: "thread" }, lines.length ? lines : [el("span", { class: "dim" }, "기록 없음")]), form, deleteRow(full),
    el("div", { class: "actions" }, ...ownerBtns(full),
      view !== "tasks" ? el("button", { type: "button", onclick: () => { closeModal(); openTask(full.id); } }, "전체 일에서 열기") : "",
      el("button", { class: "primary", onclick: closeModal }, "닫기")));
  openModal(dlg);
}
// 결정 요청(decide)에 답하기(M0a-8): 나에게 왔고 아직 답이 없으면 선택지 버튼이나 [답하기]를 단다. 답은 원글의 채널·일에 단다
const threadMsg = (e) => ({ ...e.data, seq: e.seq, ts: e.ts, actor: e.actor, kind: e.data.msg_kind || "note" });  // task_thread 사건을 chat_read 글 모양으로
function answerBtns(m) {
  if (state.me.role === "viewer" || m.kind !== "decide" || m.answered || !(m.to || []).includes(state.me.name)) return "";  // 보기 전용은 서버가 답을 거부한다: 단추를 주지 않는다
  const key = "answer:" + m.seq, off = offline || actBusy(key);  // 답하는 동안 · 끊긴 동안은 단추를 끈다(U-03 · U-31)
  const send = (text) => act(async () => {
    await call("chat_post", { kind: "answer", reply_to: m.seq, text, ...(m.task != null ? { task: m.task } : m.channel ? { channel: m.channel } : {}) });
    panelKey = ""; if (typeof talk !== "undefined" && talk.on) talk.update(true);  // 일 스레드의 답은 기본 대화 칸에 없어서 따로 다시 그린다
    dropDecide(m.seq);  // 답한 칸은 서버 응답을 기다리지 않고 바로 뺀다
    await (view === "mine" ? taskMine.load() : loadHomeData());  // 내 차례 · 홈을 다시 읽는다(5초 갱신은 두 자료를 읽지 않는다). 끝날 때까지 이 동작의 진행 키가 유지된다
  }, key);
  const write = async () => {
    const v = await ask("결정 요청에 답하기", [{ type: "note", label: m.text }, { key: "text", type: "area", label: "답", required: true, max: 2000 }], "보내기");
    if (v && v.text) send(v.text);
  };
  if ((m.options || []).length) return el("div", { class: "dp-acts" }, m.options.map((o) => el("button", { type: "button", class: "sm-b", disabled: off, onclick: () => send(o) }, o)),
    el("button", { type: "button", class: "sm-b", disabled: off, onclick: write }, "다른 답 쓰기"));  // 선택지 밖의 답도 서버가 받는다(U-28)
  return el("div", { class: "dp-acts" }, el("button", { type: "button", class: "sm-b primary", "aria-label": `답하기 (글 #${m.seq})`, disabled: off, onclick: write }, "답하기"));
}
// 첨부 링크(설계_F): 파일은 올리지 않고 https 주소만 붙인다. 서버도 https만 받지만 화면에서 한 번 더 걸러 링크로 만든다. 새 탭으로 연다
const hostOf = (u) => { try { return new URL(u).host; } catch (e) { return ""; } };
function attachBlock(t, at, after) {
  const can = state.me.role !== "viewer" && (state.me.role === "owner" || t.assignee === state.me.name);
  const rows = at.map((a) => el("div", { class: "dp-at" },
    a.url.startsWith("https://") ? el("a", { href: a.url, target: "_blank", rel: "noopener noreferrer" }, a.name) : el("span", {}, a.name),
    el("span", { class: "dim sm" }, ` ${hostOf(a.url)} · ${a.added_by}`),
    can ? el("button", { type: "button", class: "sm-b", onclick: () => act(async () => { await call("task_detach", { task_id: t.id, attachment_id: a.id }); after(); }) }, "떼기") : ""));
  return [el("h3", { class: "gh" }, "링크", el("span", { class: "mono" }, String(at.length))),
    ...(rows.length ? rows : [el("p", { class: "dim" }, "붙은 링크 없음")]),
    can ? el("button", { type: "button", class: "sm-b", onclick: async () => {
      const v = await ask(`#${t.id} 링크 붙이기`, [{ type: "note", label: "결과물 주소(https)를 붙인다. 파일은 올리지 않는다. 구글 드라이브나 GitHub 같은 곳의 주소를 쓴다. 누가 열 수 있는지는 그쪽 서비스가 정한다." },
        { key: "name", label: "이름", required: true, max: 60 }, { key: "url", label: "주소 (https://…)", required: true, max: 500 }], "붙이기");
      if (v) act(async () => { await call("task_attach", { task_id: t.id, name: v.name, url: v.url }); after(); });
    } }, "링크 붙이기") : ""];
}
// 리더 전용 일 설정 버튼(마감일·선행 일·담당 변경·삭제): 상세 모달과 오른쪽 패널이 같이 쓴다
function ownerBtns(full) {
  if (state.me.role !== "owner") return [];
  const t = full, workers = state.members.filter((m) => m.role !== "viewer" && !m.revoked).map((m) => m.name);  // 내보낸 멤버는 서버가 거부한다
  return [
    t.state !== "approved" ? el("button", { type: "button", class: "sm-b", onclick: async () => {
      const v = await ask(`#${t.id} 고치기`, [{ key: "title", label: "제목", value: t.title, required: true, max: 200 }, { key: "body", type: "area", label: "설명 (비우면 지금 설명을 그대로 둔다)", max: 2000 }], "저장");
      if (v) act(() => call("task_edit", { task_id: t.id, title: v.title, ...(v.body ? { body: v.body } : {}) }));  // 일 목록에 설명이 없어서 빈 칸은 "그대로"로 본다
    } }, "고치기") : "",
    el("button", { type: "button", class: "sm-b", onclick: async () => {
      const v = await ask(`#${t.id} 마감일`, [{ key: "due", type: "date", label: "마감일 (비우면 마감일을 지운다)", value: t.due || "" }], "저장");  // date 칸의 max 는 달력 끝 날짜라서 글자 수 max 를 주지 않는다(U-65)
      if (v) act(() => call("task_due", { task_id: t.id, due: v.due }));
    } }, "마감일"),
    t.state !== "approved" ? el("button", { type: "button", class: "sm-b", onclick: async () => {
      const v = await ask("선행 일 변경", [{ key: "ids", type: "deps", label: "먼저 승인돼야 하는 일 (모두 해제하면 바로 시작할 수 있다)", options: state.tasks.filter((x) => x.id !== t.id), value: t.deps }]);
      if (v) act(() => call("task_depend", { task_id: t.id, blocked_by: v.ids ? v.ids.split(",").map((x) => parseInt(x, 10)) : [] }));
    } }, "선행 일 변경") : "",
    ["open", "assigned", "claimed", "rejected"].includes(t.state) ? el("button", { type: "button", class: "sm-b", disabled: actBusy("assign:" + t.id), onclick: () => askAssign(t, workers) }, t.state === "open" ? "배정" : "담당 변경") : "",  // 담당 없는 일도 여기서 배정한다(U-58)
    lendOff(t),
    ["assigned", "claimed", "rejected"].includes(t.state) && t.temp_from ? el("button", { type: "button", class: "sm-b", onclick: () => act(() => call("task_lend_return", { task_id: t.id })) }, "돌려주기") : ""];
}
// [지우기]는 편집 단추와 떨어진 맨 아래 줄의 글자 단추다(빨강 아님, U-69)
const deleteRow = (t) => state.me.role === "owner" ? el("div", { class: "dp-del" }, el("button", { type: "button", class: "sm-b", disabled: actBusy("delete:" + t.id), onclick: () => askDelete(t) }, "지우기")) : "";
const nextOf = (t) => state.tasks.filter((x) => x.deps.includes(t.id));  // 후행 일: 이 일이 먼저 승인돼야 하는 일(U-63). deps 는 승인된 뒤에도 남는다
// 병목 임시 담당(설계_병목재배정): 계획서 담당은 그대로 두고 잠시 다른 멤버에게 맡긴다
function lendOff(t) {  // 담당을 바꿀 수 있는 일이면 [임시 담당]을 늘 보인다. 계획서 담당이 없으면 끄고 이유를 곁에 쓴다(숨기면 기능을 찾을 수 없다)
  if (!["assigned", "claimed", "rejected"].includes(t.state)) return "";
  const targets = lendTargets(state.members, t);
  const off = !t.plan_who ? "계획서 담당이 있는 일만 된다" : !targets.length ? "맡길 다른 팀원이 없다" : "";  // 후보가 없으면 눌러도 이름 빈 오류만 나온다(U-111)
  if (!off) return el("button", { type: "button", class: "sm-b", onclick: () => askLend(t, targets) }, "임시 담당");
  const why = `lend-why-${t.id}`;
  return el("span", { class: "lend-off" }, el("button", { type: "button", class: "sm-b", disabled: true, "aria-describedby": why }, "임시 담당"), el("span", { id: why, class: "dim sm" }, off));
}
const tempNote = (t) => (t.temp_from ? ` (임시 · 원래 ${t.temp_from})` : "");
function lendTargets(members, t) {  // 서버(task_lend)가 받는 멤버만: 팀원 · 내보내지 않음 · 도우미 멈춤 아님 · 지금 담당과 원래 담당이 아님
  return members.filter((m) => m.role === "member" && !m.revoked && !m.agent_paused && m.name !== t.assignee && m.name !== t.temp_from).map((m) => m.name);
}
const askLend = async (t, workers) => {
  const v = await ask(`#${t.id} 임시 담당`, [
    { type: "note", label: `계획서 담당(${t.plan_who})은 그대로다. ${t.temp_from || t.assignee}의 에이전트가 다시 연결되고 아직 시작 전이면 돌려받는다. 이미 시작했으면 임시 담당이 끝낸다.` },
    { key: "who", label: "임시 담당", type: "select", options: workers },
    { key: "reason", label: "사유 (비우면 \"병목(담당 에이전트 꺼짐)\")", max: 200 }], "맡기기");
  if (v) act(() => call("task_lend", { task_id: t.id, member: v.who, reason: v.reason || "" }));
};

// 깃발(.flag)은 테두리 알약 대신 글자 사이를 가운뎃점으로 잇는다(U-34). 빈 칸은 건너뛴다
const dots = (...parts) => parts.filter(Boolean).flatMap((p, i) => (i ? [" · ", p] : [p]));
// 업무 한 줄: 번호 / 제목(+보조 글) / 상태 / 담당 / 작업
const planFlag = (t) => (t.plan_flag === "changed" ? flag("계획 바뀜", "late") : t.plan_flag === "gone" ? flag("없어진 일", "late") : "");  // M6 표지(결정 6)
function taskRow(t, buttons, sub = []) {  // 일 카드(시안 .task): 번호 · 상태 / 제목 · 표지 / 담당 · 동작
  const mine = t.assignee === state.me.name;
  const wait = t.blocked_by && t.blocked_by.length && t.state !== "submitted" ? flag(["선행 대기 ", ...depLinks(t.blocked_by)], "wait") : "";
  const notes = sub.filter(Boolean);
  return el("div", { class: "task" + (panelId === t.id ? " sel" : "") },
    el("span", { class: "no" }, "#" + t.id), st(t.state),
    el("span", { class: "tt" },
      el("span", {}, ...dots(el("button", { type: "button", class: "link", onclick: () => showDetail(t), title: t.title }, el("span", {}, t.title)),
        startable(t) ? flag("시작 가능", "go") : "", wait, t.stale ? flag("정체") : "", dueFlag(t), planFlag(t))),
      notes.length ? el("span", { class: "sub" }, notes.map((n, i) => [i ? " · " : "", n]).flat()) : ""),
    el("div", { class: "meta" }, el("span", { class: "who2" + (mine ? " me" : "") }, t.assignee ? (mine ? "나" : t.assignee) : "담당 없음"),
      el("span", { class: "acts" }, buttons)));
}

// ---- 전체 일 흐름 보기(1.1.8, 갈래별 줄 2026-12-05 "선이 뒤죽박죽"): 이어진 일끼리 갈래로 묶고 단계 열 + 꺾은 직각선. 배치 계산은 flow-layout.js ----
// 선후(deps)는 그물이라 나무로 그리면 같은 일이 반복됐다(옛 트리). 여기서는 일을 한 번만 그린다
function flowNear(tasks, id) {  // 고른 일 + 그 앞 일(거슬러) + 뒤 일(따라) 전부
  const byId = new Map(tasks.map((t) => [t.id, t])), kids = new Map(), out = new Set([id]);
  for (const t of tasks) for (const d of t.deps) { if (!kids.has(d)) kids.set(d, []); kids.get(d).push(t.id); }
  for (const next of [(n) => (byId.get(n)?.deps || []).filter((d) => byId.has(d)),(n) => kids.get(n) || []]) {
    const todo = [id], seen = new Set([id]);
    while (todo.length) for (const n of next(todo.pop())) if (!seen.has(n)) { seen.add(n); out.add(n); todo.push(n); }
  }
  return out;
}
let flowAll = true, flowSel = null, flowNet = null;  // flowAll: 선 모두 보기. flowNet: [상자, 배치, 강조 묶음, 도구 줄]. 창 크기가 바뀌면 선을 다시 긋는다
try { flowAll = (localStorage.getItem("tr_lines") ?? "1") === "1"; } catch (e) { /* 저장소를 못 쓰면 모든 선을 보인다 */ }  // 저장한 적이 없을 때만 켬(갈래 배치는 선이 있어야 읽힌다)
function toggleFlowAll() {
  flowAll = !flowAll;
  try { localStorage.setItem("tr_lines", flowAll ? "1" : "0"); } catch (e) { /* 저장 실패는 이번 화면에만 남는다 */ }
  render();
}
function pickFlow(id) {  // 같은 일을 다시 누르면 강조를 푼다. 다시 그린 뒤 포커스를 그 일 번호로 돌려준다
  flowSel = flowSel === id ? null : id;
  render();
  const b = document.querySelector(`.fl-card[data-id="${id}"] .fl-no`); if (b) b.focus();
}
function flowCard(t, step, near, me, taskMenu, mainActs) {
  const acts = mainActs(t).filter(Boolean);
  const note = t.state !== "approved" && t.blocked_by.length ? el("span", { class: "fl-wait", title: "먼저 승인돼야 하는 일" }, "← ", ...depLinks(t.blocked_by, " · "), " 기다림")
    : startable(t) ? el("span", {}, "시작 가능") : "";
  return el("div", { class: "fl-card" + (t.state === "approved" ? " done" : "") + (flowSel === t.id ? " on" : near ? (near.has(t.id) ? " near" : " far") : ""), "data-id": t.id,
    onclick: (ev) => { if (!ev.target.closest("button, a, [role=menu]")) pickFlow(t.id); } },
    el("div", { class: "fl-top" }, el("div", { class: "fl-tx" },
      el("button", { type: "button", class: "fl-no", "aria-pressed": String(flowSel === t.id), "aria-label": `#${t.id} 앞 일 · 뒤 일 강조`, onclick: () => pickFlow(t.id) }, "#" + t.id), " ",
      el("button", { type: "button", class: "link", title: t.title, onclick: () => showDetail(t) }, el("span", {}, t.title))), taskMenu(t)),
    el("div", { class: "fl-m" }, el("span", { class: "fl-step" }, `${step}단계`), st(t.state),
      el("span", { class: "fl-who" }, t.assignee ? (t.assignee === me ? "나" : t.assignee) : "담당 없음"), dueFlag(t)),
    note || acts.length ? el("div", { class: "fl-foot" }, note, acts.length ? el("span", { class: "fl-acts" }, acts) : "") : "");
}
const flowFolded = new Map();  // 갈래(가장 작은 일 번호) → 사용자가 고른 접힘. 다시 그려도(주기 갱신) 남는다
let flowOpened = null;  // 마지막으로 펼쳐 준 상세 패널의 일
function flowShow(grid, open) {
  grid.hidden = !open;
  grid.previousElementSibling.querySelector("button").setAttribute("aria-expanded", String(open));
}
let flowQ = "";  // flowSearch가 마지막으로 본 검색어
const flowSearchOpen = new Set();  // 이번 검색어가 편 갈래. 사용자가 접으면 뺀다
function flowFold(grid, closed) {  // 다시 그리지 않고 접는다: 초점 · 스크롤 자리가 남는다
  flowFolded.set(Number(grid.dataset.band), closed); grid.dataset.closed = closed ? "1" : "";
  if (closed) flowSearchOpen.delete(Number(grid.dataset.band));
  flowShow(grid, !closed); flowLayout();
}
const flowReveal = (row) => { const grid = row.closest(".fl-band-g"); if (grid && grid.hidden) flowFold(grid, false); };  // j/k 대상이 접힌 갈래 안이면 편다
function flowBandView(band, byId, filtered, cardFor) {
  const key = band.ids[0], ts = band.ids.map((i) => byId.get(i)), bodyId = `fl-band-${key}`;
  // 처음에는 모두 승인된 갈래만 접는다. 거른 목록(예: 완료)과 고른 · 열어 둔 일이 든 갈래는 접지 않는다
  const closed = flowFolded.get(key) ?? (!filtered && ts.every((t) => t.state === "approved") && !band.ids.includes(flowSel) && !band.ids.includes(panelId));
  const more = (n) => (n ? ` 외 ${n}개` : ""), count = (f) => ts.filter(f).length;
  const name = `#${band.first} ${byId.get(band.first).title}${more(band.moreStarts)} → #${band.last} ${byId.get(band.last).title}${more(band.moreEnds)}`;
  const sums = [`일 ${ts.length}개`, ...[["완료", "approved"], ["진행 중", "claimed"]].map(([label, s]) => [label, count((t) => t.state === s)]).filter(([, n]) => n).map(([label, n]) => `${label} ${n}`)];
  const late = count(isLate);
  const grid = el("div", { class: "fl-band-g", id: bodyId, "data-band": key, "data-closed": closed ? "1" : "" }, band.nodes.map((n) => {
    const e = n.id === null ? el("div", { class: "fl-slot" }) : cardFor(n.id);
    e.dataset.key = n.key;
    e.style.gridArea = `${n.row + 1} / ${n.col + 1} / span ${n.id === null ? 1 : 2}`;  // 빈 칸은 반 줄만: 갈래 아래에 빈 여백이 남지 않게
    if (n.id !== null) {  // 선이 많이 붙는 카드는 화살촉이 겹치지 않을 만큼 높인다
      const deg = Math.max(band.edges.filter((x) => x.to === n.id).length, new Set(band.edges.filter((x) => x.from === n.id).map((x) => x.path[1])).size);
      if (deg > 5) e.style.minHeight = `${20 + (deg - 1) * 9}px`;
    }
    return e;
  }));
  grid.hidden = closed;
  return el("section", { class: "fl-band" },
    el("h4", {}, el("button", { type: "button", class: "fl-band-h", "aria-expanded": String(!closed), "aria-controls": bodyId, onclick: () => flowFold(grid, !grid.hidden) },
      sv("svg", { width: "12", height: "12", viewBox: "0 0 12 12", "aria-hidden": "true" }, sv("path", { d: "M4 2l4 4-4 4", fill: "none", stroke: "currentColor", "stroke-width": "1.6" })),
      el("span", { class: "fl-name", title: name }, name),
      el("span", { class: "fl-sum" }, sums.join(" · "), late ? [" · ", el("span", { class: "late-t" }, `▲ 지연 ${late}`)] : ""))),
    grid);
}
function flowView(fl, all, me, taskMenu, mainActs) {
  const near = flowSel != null && fl.some((t) => t.id === flowSel) ? flowNear(all, flowSel) : null;
  const shown = new Set(fl.map((t) => t.id)), hidden = near ? [...near].filter((i) => !shown.has(i)).length : 0;
  const say = near ? `#${flowSel}의 앞 일 · 뒤 일 ${near.size - 1}개를 진하게 보여 준다.${hidden ? ` 그중 ${hidden}개는 거르기에 가려졌다.` : ""}` : "일 번호(#)를 누르면 그 일의 앞 일 · 뒤 일을 진하게 보여 준다.", live = $("#fl-live");
  if (live.textContent !== say) live.textContent = say;  // 낭독용 칸은 화면에 한 번만 있다. 다시 그려지는 칸의 aria-live는 읽히지 않는다
  const bar = el("div", { class: "fl-bar" }, el("span", {}, say),
    near ? el("button", { type: "button", class: "sm-b", onclick: () => pickFlow(flowSel) }, "강조 풀기") : "",
    el("span", { class: "grow" }), el("button", { type: "button", class: "sm-b", "aria-pressed": String(flowAll), onclick: toggleFlowAll }, "선 모두 보기"),
    el("span", { class: "fl-zoom", role: "group", "aria-label": "흐름 확대 · 축소" },
      el("button", { type: "button", class: "sm-b", "aria-label": "축소", "aria-keyshortcuts": "-", onclick: () => zoomBy(1 / 1.2) }, "−"),
      el("button", { type: "button", class: "sm-b fl-pct", "aria-label": "배율 100%로", "aria-keyshortcuts": "1", onclick: () => setZoom(1) }, "100%"),
      el("button", { type: "button", class: "sm-b", "aria-label": "확대", "aria-keyshortcuts": "+", onclick: () => zoomBy(1.2) }, "+"),
      el("button", { type: "button", class: "sm-b fl-fit", "aria-pressed": String(flowZoom == null), "aria-keyshortcuts": "0", onclick: () => setZoom(null) }, "화면에 맞춤")));
  const filtered = fl.length < all.length, layout = flowBands(all, shown), byId = new Map(all.map((t) => [t.id, t]));
  if (panelId !== flowOpened) {  // [일 열기]로 연 일이 접힌 갈래 안이면 편다
    flowOpened = panelId;
    for (const b of layout.bands) if (b.ids.includes(panelId)) flowFolded.set(b.ids[0], false);
  }
  const cardFor = (id) => flowCard(byId.get(id), layout.lv.get(id) + 1, near, me, taskMenu, mainActs);
  const net = el("div", { class: "fl-net" }, sv("svg", { "aria-hidden": "true" }),
    el("div", { class: "fl-body" },
      el("div", { class: "fl-heads" }, Array.from({ length: layout.cols }, (_, i) => el("h3", {}, i || filtered ? `${i + 1}단계` : "1단계 · 앞 일 없음"))),
      layout.bands.map((b) => flowBandView(b, byId, filtered, cardFor)),
      layout.loose.length ? el("section", { class: "fl-loose" + (filtered ? " filtered" : "") },
        el("h4", {}, `${filtered ? "이어진 선이 없는 일" : "선후 없는 일"} ${layout.loose.length}개`),
        el("div", { class: "fl-loose-g" }, layout.loose.map(cardFor))) : ""));
  net.style.setProperty("--n", Math.max(3, layout.cols));  // 선후가 없는 목록도 카드가 한 줄로만 서지 않게 3칸 폭은 둔다
  const scroll = el("div", { class: "fl-scroll", onwheel: flowWheel, onpointerdown: flowDrag, ontouchstart: flowPinch, ontouchmove: flowPinch }, el("div", { class: "fl-size" }, net));
  const old = document.querySelector(".fl-scroll"), keep = old ? [old.scrollLeft, old.scrollTop] : [0, 0];  // 다시 그려도 보던 자리를 지킨다
  flowNet = [net, layout, near, bar];
  requestAnimationFrame(() => { flowLayout(); [scroll.scrollLeft, scroll.scrollTop] = keep; });
  return [bar, scroll];
}
// 확대 · 축소(2026-11-19 "흐름에서 한눈에 다 보이지 않는다"). flowZoom: 고른 배율, null = 화면에 맞춤(기본값: 넘치면 줄이고 아니면 100%)
const ZOOM_MIN = 0.3, ZOOM_MAX = 2, FIT_MIN = 0.85;  // 85% 아래는 글자가 작아져 가로 스크롤로 넘긴다(2026-12-05 결재)
let flowZoom = null, flowZ = 1, pinch = null;  // flowZ: 지금 실제로 쓰는 배율(맞춤이면 계산한 값)
try { const z = Number(localStorage.getItem("tr_zoom")); if (z >= ZOOM_MIN && z <= ZOOM_MAX) flowZoom = z; } catch (e) { /* 저장소를 못 쓰면 화면에 맞춤으로 연다 */ }
const clampZoom = (z) => Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, Math.round(z * 100) / 100));
function fitZoom(w, h, availW, availH) {  // 모든 열과 일이 영역에 들어가는 배율. 이미 들어가면 키우지 않는다(100%)
  return w > 0 && h > 0 ? Math.min(1, Math.max(ZOOM_MIN, Math.floor(Math.min(availW / w, availH / h) * 100) / 100)) : 1;
}
function setZoom(z, cx, cy) {  // cx · cy: 영역 안의 이 점이 배율을 바꾼 뒤에도 같은 자리에 남는다. 없으면 영역 가운데
  flowZoom = z == null ? null : clampZoom(z);
  try { localStorage.setItem("tr_zoom", flowZoom == null ? "" : String(flowZoom)); } catch (e) { /* 저장 실패는 이번 화면에만 남는다 */ }
  if (!flowNet || !flowNet[0].isConnected) return;
  const sc = flowNet[0].parentNode.parentNode, old = flowZ;
  if (cx == null) { cx = sc.clientWidth / 2; cy = sc.clientHeight / 2; }
  const px = (sc.scrollLeft + cx) / old, py = (sc.scrollTop + cy) / old;
  flowLayout();
  sc.scrollLeft = px * flowZ - cx; sc.scrollTop = py * flowZ - cy;
}
const zoomBy = (k) => setZoom(flowZ * k);
const flowNarrow = matchMedia("(max-width:760px)");  // tasks.css의 세로 쌓기 폭과 같아야 한다
const flowStacked = () => flowNarrow.matches;
const flowCoarse = matchMedia("(pointer:coarse)");  // tasks.css의 터치 누를 자리 조건과 같아야 한다
function flowLayout() {  // 배율을 상자에 입히고 선을 다시 긋는다. 좁은 폭(열이 세로로 쌓임)은 배율 없이 보인다
  if (!flowNet || !flowNet[0].isConnected) return;
  const [net, , , bar] = flowNet, size = net.parentNode, sc = size.parentNode;
  if (flowStacked()) {
    flowZ = 1; net.style.transform = size.style.width = size.style.height = sc.style.maxHeight = ""; net.style.removeProperty("--fl-z");
  } else {
    const availH = Math.max(240, innerHeight - (sc.getBoundingClientRect().top + scrollY) - 24);  // 영역을 창 안에 가둔다(문서 기준 위치: 창 스크롤과 무관). 맞춤이 높이까지 보게
    sc.style.maxHeight = availH + "px";
    net.style.removeProperty("--fl-z");  // 맞춤은 터치 보정 없는 크기로 잰다
    // offsetWidth · offsetHeight = transform 앞의 크기. 맞춤이 점으로 줄지 않게 FIT_MIN 아래는 스크롤로 보인다  // clientHeight는 못 쓴다: 새로 그린 .fl-size는 높이가 0이다
    const fit = () => (sc.clientWidth > 0 ? Math.max(FIT_MIN, fitZoom(net.offsetWidth, net.offsetHeight, sc.clientWidth, availH)) : 1);
    const touchPad = () => net.style.setProperty("--fl-z", Math.max(flowZ, 0.6));  // 터치 누를 자리를 배율만큼 키운다(tasks.css). 60% 아래는 카드가 너무 커져 더 키우지 않는다
    flowZ = flowZoom ?? fit(); touchPad();
    for (let i = 0; flowZoom == null && flowCoarse.matches && i < 3; i++) {  // 터치: 키운 누를 자리로 상자가 커진다. 그 크기로 맞춤을 다시 잰다(마우스는 크기가 그대로라 돌지 않는다)
      const z = fit();
      if (z >= flowZ) break;
      flowZ = z; touchPad();
    }
    net.style.transform = `scale(${flowZ})`;
    size.style.width = net.offsetWidth * flowZ + "px"; size.style.height = net.offsetHeight * flowZ + "px";  // 터치 보정으로 커진 크기
  }
  const pct = bar.querySelector(".fl-pct");
  pct.textContent = Math.round(flowZ * 100) + "%"; pct.setAttribute("aria-label", `배율 ${pct.textContent}, 누르면 100%`);
  bar.querySelector(".fl-fit").setAttribute("aria-pressed", String(flowZoom == null));
  drawFlowLines();
}
function flowWheel(ev) {  // Ctrl+휠(터치패드 집기 포함): 커서 자리를 기준으로 확대 · 축소. 그냥 휠은 스크롤
  if (!ev.ctrlKey || flowStacked()) return;  // 좁은 폭은 배율이 없다: 브라우저 확대를 막지 않는다
  ev.preventDefault();
  const r = ev.currentTarget.getBoundingClientRect();
  setZoom(flowZ * Math.exp(-ev.deltaY * 0.002), ev.clientX - r.left, ev.clientY - r.top);
}
function flowPinch(ev) {  // 두 손가락 확대 · 축소(태블릿). 한 손가락은 브라우저가 스크롤한다
  if (ev.touches.length !== 2) { pinch = null; return; }
  const [a, b] = ev.touches, d = Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY), r = ev.currentTarget.getBoundingClientRect();
  ev.preventDefault();
  if (ev.type === "touchstart" || !pinch) { pinch = { d, z: flowZ }; return; }
  setZoom(pinch.z * d / pinch.d, (a.clientX + b.clientX) / 2 - r.left, (a.clientY + b.clientY) / 2 - r.top);
}
function flowDrag(ev) {  // 빈 곳(카드 밖)을 마우스로 끌면 영역이 따라 움직인다
  if (ev.pointerType !== "mouse" || ev.button !== 0 || ev.target.closest(".fl-card, button, a")) return;
  const sc = ev.currentTarget, x = ev.clientX + sc.scrollLeft, y = ev.clientY + sc.scrollTop;
  const move = (e) => { sc.scrollLeft = x - e.clientX; sc.scrollTop = y - e.clientY; };
  const up = () => { sc.classList.remove("drag"); removeEventListener("pointermove", move); removeEventListener("pointerup", up); removeEventListener("pointercancel", up); };
  ev.preventDefault(); sc.classList.add("drag"); addEventListener("pointermove", move); addEventListener("pointerup", up); addEventListener("pointercancel", up);
}
function drawFlowLines() {  // 선은 카드 위치를 재야 그릴 수 있어서 화면에 붙은 뒤에 긋는다. 앞 일 오른쪽 → 뒤 일 왼쪽(화살표)
  if (!flowNet || !flowNet[0].isConnected) return;
  const [net, layout, near] = flowNet, svg = net.firstChild, box = net.getBoundingClientRect(), z = flowZ;  // 화면 좌표 ÷ 배율 = 상자 안 좌표(svg도 같이 커진다)
  if ((!near && !flowAll) || flowStacked() || !box.width) { svg.replaceChildren(); return; }  // 고르지 않았거나(선 모두 보기가 꺼짐) 좁은 폭 · 숨은 칸이면 선이 없다
  const rect = (e) => { const r = e.getBoundingClientRect(); return { l: (r.left - box.left) / z, r: (r.right - box.left) / z, t: (r.top - box.top) / z, h: r.height / z }; };
  const lines = layout.bands.flatMap((band) => {
    const grid = net.querySelector(`[data-band="${band.ids[0]}"]`);
    if (grid.hidden) return [];
    const at = new Map([...grid.children].filter((e) => !e.hidden).map((e) => [e.dataset.key, rect(e)]));  // 모두 잰 뒤에 계산한다
    return flowRoute(band, at, layout.omitted, near ? flowSel : null);
  }).map((l) => {
    const on = near && near.has(l.from) && near.has(l.to);
    return { ...l, rank: l.cut ? 2 : on ? 1 : 0, cls: l.cut ? "e cut" : "e" + (near ? (on ? " on" : " far") : "") };
  }).filter((l) => flowAll || l.rank).sort((a, b) => a.rank - b.rank);  // 강조한 선을 위에 긋는다
  const mark = sv("marker", { id: "fl-arrow", viewBox: "0 0 8 8", refX: "8", refY: "4", markerWidth: "7", markerHeight: "7", markerUnits: "userSpaceOnUse", orient: "auto" }, sv("path", { d: "M0 0L8 4L0 8z" }));
  svg.replaceChildren(sv("defs", {}, mark), ...lines.map((l) => sv("path", { class: l.cls, d: roundPath(l.pts), "marker-end": "url(#fl-arrow)" })));
}
function flowSearch(q) {  // 검색하는 동안: 맞은 일이 든 갈래는 펴고, 맞은 일이 없는 갈래는 통째로 숨긴다. 줄이 숨고 나타나므로 선을 다시 긋는다
  if (!flowNet || !flowNet[0].isConnected) return;
  const net = flowNet[0], changed = flowQ !== q;
  let moved = false;
  const show = (e, on) => { if (e.hidden === on) { e.hidden = !on; moved = true; } };
  if (changed) { flowQ = q; flowSearchOpen.clear(); }
  for (const grid of net.querySelectorAll(".fl-band-g")) {
    // 맞은 접힌 갈래는 검색어가 바뀔 때만 편다. 같은 검색어로 다시 불려도(다시 그림 포함) 사용자가 검색 중에 접은 것은 둔다
    const key = Number(grid.dataset.band), hit = !!grid.querySelector(".fl-card:not([hidden])");
    if (changed && q && hit) flowSearchOpen.add(key);
    const open = !grid.dataset.closed || (hit && flowSearchOpen.has(key));
    if (grid.hidden === open) { flowShow(grid, open); moved = true; }
    show(grid.parentElement, !q || hit);
  }
  const loose = net.querySelector(".fl-loose");
  if (loose) show(loose, !q || !!loose.querySelector(".fl-card:not([hidden])"));
  if (changed || moved) flowLayout();  // 바뀐 것이 없으면 다시 긋지 않는다: 긋기가 검색을 다시 부른다(MutationObserver). 다음 부름은 바뀐 것이 없어 멈춘다
}
const searchTaskRows = SEARCH.tasks;
SEARCH.tasks = (q) => { const n = searchTaskRows(q); flowSearch(q); return n; };
document.fonts.ready.then(flowLayout);  // 글꼴이 늦게 오면 카드 높이가 바뀐다
window.addEventListener("resize", flowLayout);
document.addEventListener("keydown", (ev) => {  // Esc: 흐름 보기의 강조를 푼다(창 · 메뉴가 열려 있으면 그쪽이 먼저 닫힌다)
  if (ev.key !== "Escape" || flowSel == null || view !== "tasks" || taskView !== "tree" || !$("#modal").hidden || openMenu || typing(ev.target)) return;
  ev.preventDefault(); pickFlow(flowSel);
});
const KANBAN = [["대기",["open", "assigned", "rejected"]], ["진행 중", ["claimed"]], ["검토 대기", ["submitted"]], ["완료", ["approved"]]];
const startable = (t) => ["open", "assigned", "rejected"].includes(t.state) && !t.blocked_by.length;
const blockedWhy = (t) => (["open", "assigned", "rejected"].includes(t.state) && t.blocked_by.length ? el("p", { class: "dim sm" }, "선행 일 ", ...depLinks(t.blocked_by), " 승인 뒤에 맡을 수 있다") : "");  // [맡기]가 빠진 자리에 이유 1줄(U-110)
let taskView = "list", taskFilter = "all";
try { const v = localStorage.getItem("tr_view"); taskView = ["tree", "list", "kanban", "timeline"].includes(v) ? v : "list"; } catch (e) { /* 저장소를 못 쓰면 목록으로 시작한다 */ }

// 업무 화면: 상태 묶음, 필터 칩(이름, 조건), 지연 판단
// 진행 중 = 실제로 맡아 하는 일(claimed)만. 배정됨 · 반려됨은 다시 맡기 전까지 대기다(사용자 2026-11-19, 칸반과 같은 기준)
const WAIT_STATES = ["open", "assigned", "rejected"];
const GROUPS = [["검토 대기", ["submitted"]], ["진행 중", ["claimed"]], ["대기", WAIT_STATES], ["완료", ["approved"]]];
const isLate = (t) => !!t.due && t.state !== "approved" && t.due < today();
// [키, 이름, 조건, 기호]. 기호가 icon 종류면 상태 칩, "aux"면 작은 보조 칩이다
const FILTERS = [["all", "전체", () => true, ""], ["review", "검토 대기", (t) => t.state === "submitted", "review"],
  ["doing", "진행 중", (t) => t.state === "claimed", "doing"], ["open", "대기", (t) => WAIT_STATES.includes(t.state), "wait"],
  ["done", "완료", (t) => t.state === "approved", "done"], ["mine", "내 일", (t, me) => t.assignee === me, "aux"], ["late", "지연", isLate, "aux"], ["start", "시작 가능", startable, "aux"]];
const HOT = ["review", "late"];  // 강조색은 검토 대기와 지연에만 쓴다

// ⋯ 메뉴: 버튼으로 열고(Enter/Space), 위아래 화살표로 고르고, Esc로 닫는다. 한 번에 하나만 열린다
let openMenu = null;
function closeMenu(focus = false) {
  if (!openMenu) return;
  const { btn, menu } = openMenu;
  menu.hidden = true; btn.setAttribute("aria-expanded", "false"); openMenu = null;
  if (focus) btn.focus();
}
function moreMenu(label, items) {
  const menu = el("div", { class: "menu", role: "menu", hidden: true });
  const btn = el("button", { type: "button", class: "btn mb", "aria-label": label, "aria-haspopup": "menu", "aria-expanded": "false" }, "⋯");
  const wrap = el("span", { class: "mwrap" }, btn, menu);
  items.forEach((it) => menu.append(el("button", { type: "button", role: "menuitem", class: it.danger ? "del" : "", onclick: () => { closeMenu(); it.fn(); } }, it.text)));
  btn.addEventListener("click", (ev) => {
    ev.stopPropagation();
    const was = openMenu && openMenu.menu === menu;
    closeMenu();
    if (was) return;
    menu.classList.remove("up"); menu.hidden = false; btn.setAttribute("aria-expanded", "true"); openMenu = { btn, menu };
    const sc = wrap.closest(".fl-scroll");  // 흐름 영역(overflow:auto) 아래가 모자라면 위로 연다: 맨 아래 카드의 메뉴가 잘리지 않게
    if (sc) { const s = sc.getBoundingClientRect(), b = btn.getBoundingClientRect(); menu.classList.toggle("up", menu.getBoundingClientRect().bottom > s.bottom && b.top - s.top > s.bottom - b.bottom); }
    menu.querySelector("button").focus();
  });
  menu.addEventListener("keydown", (ev) => {
    const b = [...menu.children], i = b.indexOf(document.activeElement);
    if (ev.key === "ArrowDown" || ev.key === "ArrowUp") { ev.preventDefault(); b[(i + (ev.key === "ArrowDown" ? 1 : b.length - 1)) % b.length].focus(); }
  });
  wrap.addEventListener("focusout", (ev) => { if (openMenu && openMenu.menu === menu && !wrap.contains(ev.relatedTarget)) closeMenu(); });
  return wrap;
}
document.addEventListener("click", () => closeMenu());
document.addEventListener("keydown", (ev) => {
  if (ev.key !== "Escape") return;
  if (!$("#modal").hidden) { ev.preventDefault(); (modalCancel || closeModal)(); }
  else if (openMenu) { ev.preventDefault(); closeMenu(true); }
  else if ($("#app").classList.contains("me-open")) { ev.preventDefault(); $("#app").classList.remove("me-open"); $("#me-btn").setAttribute("aria-expanded", "false"); $("#me-btn").focus(); }
});
document.addEventListener("keydown", (ev) => {  // 모달 안에서 Tab이 밖으로 새지 않게 한다
  if (ev.key !== "Tab" || $("#modal").hidden) return;
  const f = [...$("#modal").querySelectorAll(FOCUSABLE)].filter((x) => !x.closest("[hidden]") && !inClosedDetails(x));  // 접힌 details 안은 포커스를 받지 못한다(core.js openModal 과 같은 기준)
  if (!f.length) { ev.preventDefault(); return; }
  const i = f.indexOf(document.activeElement);
  if (ev.shiftKey && i <= 0) { ev.preventDefault(); f[f.length - 1].focus(); } else if (!ev.shiftKey && (i === -1 || i === f.length - 1)) { ev.preventDefault(); f[0].focus(); }
});

const STEPS = ["접수", "진행", "검토", "승인"];
const STEP_AT = { open: 0, assigned: 0, rejected: 1, claimed: 1, submitted: 2, approved: 4 };  // 승인되면 네 단계 모두 지난 단계다
const steps = (t) => el("ol", { class: "steps", "aria-label": "진행 단계" }, STEPS.map((n, i) => {
  const cur = STEP_AT[t.state] ?? 0;
  return el("li", { class: i === cur ? "now" : i < cur ? "past" : "", "aria-current": i === cur ? "step" : false }, el("i", {}), n);
}));
const turn = (t) => ({ assigned: "내가 맡을 차례", claimed: "내가 작업할 차례", rejected: "반려됨 · 내가 고칠 차례",
  submitted: `${ownerName()}의 검토 차례`, approved: "승인됨" })[t.state] || "";
const askSubmit = async (t, pre = {}) => {
  if (actBusy("submit:" + t.id)) return;  // 같은 일의 앞 동작이 도는 중이면 창을 열지 않는다(열어도 act 가 조용히 무시한다)
  const v = await ask(`#${t.id} 결과 제출`, [{ type: "note", label: "먼저 git push로 가지를 프로젝트 서버에 보낸다. 가지 이름은 member/내이름/ 으로 시작한다." },
    { key: "branch", label: "가지 이름", value: pre.branch ?? `member/${state.me.name}/t${t.id}-`, required: true },  // 번호까지 채워 둔다: 이름 뒤가 비면 가지가 없어 서버가 거부한다(U-106)
    { key: "summary", label: "요약 (검토하는 사람이 읽는다)", type: "area", value: pre.summary }], "제출");
  if (v && /[\/-]$/.test(v.branch)) { await info("가지 이름을 마저 쓴다", el("p", {}, "가지 이름 끝에 일을 나타내는 말을 더 쓴다. 예: " + `member/${state.me.name}/t${t.id}-login`)); return askSubmit(t, v); }  // 쓴 요약을 버리지 않고 다시 연다
  if (v) act(() => call("task_submit", { task_id: t.id, branch: v.branch, summary: v.summary }), "submit:" + t.id);
};
const askNote = async (t) => {
  if (actBusy("note:" + t.id)) return;
  const v = await ask("메모", [{ key: "note", label: "진행 상황이나 막힌 사유", type: "area", required: true }]);
  if (v && v.note) act(() => call("task_note", { task_id: t.id, note: v.note }), "note:" + t.id);
};
const askAssign = async (t, workers) => {
  if (actBusy("assign:" + t.id)) return;
  const moving = t.state === "claimed";
  const v = await ask(moving ? `#${t.id} 담당 변경` : `#${t.id} 배정`, [
    ...(moving ? [{ type: "note", label: `지금 작업 중인 일이다(담당: ${t.assignee}). 바꾸면 새 담당이 다시 맡아야 하고, 이전 가지는 이어받지 않는다.` }] : []),
    { key: "who", label: moving ? "새 담당" : "배정할 멤버", type: "select", options: workers.filter((w) => w !== t.assignee) }], moving ? "담당 변경" : "배정");
  if (v) act(() => call("task_assign", { task_id: t.id, member: v.who }), "assign:" + t.id);
};
const claim = (t, extra = {}) => { const text = t.state === "rejected" ? "다시 시작" : "맡기";  // 반려된 일은 서버 규칙 그대로 맡기를 부르되 이름만 다르다(U-59)
  return el("button", { class: "sm-b primary", disabled: t.blocked_by.length > 0 || actBusy("claim:" + t.id), "aria-label": `${text} #${t.id} ${t.title}`, onclick: () => act(() => call("task_claim", { task_id: t.id }), "claim:" + t.id), ...extra }, text); };

// ---- 승인 칸 1장(설계 U-D 2.2): 서버가 만든 사실 · 에이전트의 글(검사 출처 · 1차 의견) · 바뀐 줄 · [반려] [승인]. 검토 화면이 쓴다 ----
const diffs = new Map();  // "일:sha" -> {s: wait|ok|err, d, m, boxes}. render()는 갱신마다 돌아서 sha가 바뀔 때만 다시 부른다
const seenSha = new Map();  // 일 번호 -> 사람에게 처음 보인 바뀐 줄의 커밋. 갱신이 새 커밋을 그려도 바꾸지 않는다: 옛 내용을 보고 누른 결정이 새 커밋에 붙지 않게
const sawDiff = (id, v) => { if (v.s === "ok" && !seenSha.has(id)) seenSha.set(id, v.d.sha); };
const seenOf = (r) => seenSha.get(r.id) || r.sha;  // 바뀐 줄을 연 적이 없으면(대화 · 칸반) 단추가 그려진 목록의 커밋
const forgetSeen = (id) => { seenSha.delete(id); for (const k of diffs.keys()) if (k.startsWith(id + ":")) diffs.delete(k); delete shown["review-insp"]; };  // 캐시도 버린다: 갱신 전 목록으로 다시 그릴 때 남은 옛 바뀐 줄이 또 "본 것"이 된다
const forgetStale = (id) => (e) => { if (/다시 제출됐다|초안이 바뀌었다/.test(e.message)) forgetSeen(id); throw e; };  // 다른 실패(비밀번호 · 네트워크)까지 지우면 읽지 않은 새 커밋이 "본 것"이 된다
// 서버가 준 주소는 http · https(또는 같은 출처의 상대 경로)만 링크로 만든다: javascript: · data: 는 글자로만 보인다
function safeUrl(u) {
  try { return /^https?:$/.test(new URL(String(u), location.href).protocol); } catch (e) { return false; }  // URL 해석기가 "java\nscript:" 같은 꼼수도 풀어서 본다
}
function fillDiff(box, v) {
  if (v.s === "wait") { box.replaceChildren(el("p", { class: "dim sm" }, "바뀐 줄을 불러오는 중...")); return; }
  if (v.s === "err") { box.replaceChildren(el("p", { class: "dim sm" }, "바뀐 줄을 못 읽었다: " + v.m)); return; }
  const d = v.d, st0 = d.stats;
  const fold = (k, dflt) => Object.prototype.hasOwnProperty.call(v.open, k) ? v.open[k] : dflt;  // 5초 갱신으로 다시 그려도 사용자가 접고 편 상태를 지킨다
  const remember = (k) => (e) => { v.open[k] = e.currentTarget.open; };
  const over = st0.more ? " 이상" : "";  // GitHub가 파일 목록을 잘랐다: 센 값은 모두 하한이다
  box.replaceChildren(
    el("p", { class: "sm" }, el("span", { class: "mono" }, "프로젝트 서버가 직접 센 값 "), `바뀐 파일 ${st0.files}개${over} · 더한 줄 ${st0.added}${over} · 뺀 줄 ${st0.removed}${over} · 커밋 ${(d.sha || "").slice(0, 8) || "—"}`, st0.big ? [" ", el("b", {}, `큰 변경(${st0.files}파일)` + over)] : ""),  // 빨강은 지연만 쓴다(U-41)
    d.moved ? el("p", { class: "warn" }, "제출 뒤 가지가 바뀌었다. 아래 줄은 제출한 커밋의 것이다. 승인할 수 없다: 팀원이 다시 제출해야 한다") : "",
    d.url ? el("p", { class: "sm" }, safeUrl(d.url) ? el("a", { href: d.url, target: "_blank", rel: "noopener" }, "GitHub에서 바뀐 내용 보기 ↗") : el("span", { class: "dim" }, "바뀐 내용 주소(링크로 열지 않는다): " + d.url)) : "",
    st0.more ? el("p", { class: "warn" }, "GitHub가 바뀐 파일을 300개까지만 줬다. 아래에 없는 파일이 더 있다. 승인하기 전에 GitHub에서 전부 확인한다")
      : d.cut_any ? el("p", { class: "warn" }, "길어서 일부를 잘랐다." + (d.cmd ? " 터미널에서 전부 본다: " + d.cmd : "")) : "",
    d.files.length ? el("details", { class: "chg", open: fold("*", d.files.length <= 3 || d.files.some((f) => f.keep)), ontoggle: remember("*") },  // 보호 파일 경고는 접어서 숨기지 않는다
      el("summary", { class: "sm" }, `바뀐 파일 ${d.files.length}개${over}`),
      ...d.files.map((f) => el("details", { class: "chg", open: fold(f.name, f.keep || d.files.length <= 3 ? true : false), ontoggle: remember(f.name) },
        el("summary", { class: "sm" }, el("span", { class: "mono" }, f.name), f.old ? el("span", { class: "dim" }, " ← " + f.old) : "", f.keep ? [" ", flag("보호 · 계획서")] : "", f.cut ? [" ", flag("잘림")] : ""),
        f.nopatch ? el("p", { class: "dim sm" }, "내용 없음(이진 파일이거나 너무 크다)") : patchBox(f.patch || "(내용이 잘렸다)")))) : el("p", { class: "dim sm" }, "바뀐 파일이 없다."));
}
// patchBox 묶음은 fillDiff 와 diffBox 사이에 둔다: tests/fold_files_check.js 가 이 구간만 잘라 읽는다
const GIT_HEAD = /^(diff --git|index |--- |\+\+\+ |new file mode|deleted file mode|old mode|new mode|similarity index|rename (from|to)|Binary files)/;
function patchLines(text) {  // 바뀐 줄 글을 줄 종류로 나눈다(계산만): head(git 머리) · hunk(@@) · add · del · ctx. 첫 @@ 앞의 머리만 head 다: 본문의 "-- 글"은 뺀 줄이다
  let body = false;
  return String(text).replace(/\n$/, "").split("\n").map((s) => {
    if (s.startsWith("@@")) { body = true; return { k: "hunk", s }; }
    if (!body && GIT_HEAD.test(s)) return { k: "head", s };
    return { k: s[0] === "+" ? "add" : s[0] === "-" ? "del" : "ctx", s };
  });
}
function patchBox(text) {  // 더한 줄 · 뺀 줄을 면으로 가르고, git 머리는 접는다(U-24)
  const rows = patchLines(text), head = rows.filter((x) => x.k === "head"), ln = (x) => el("span", { class: "ln " + x.k }, x.s || " ");
  return el("pre", { class: "patch" }, head.length ? el("details", { class: "ph" }, el("summary", {}, `git 머리 ${head.length}줄`), ...head.map(ln)) : "", ...rows.filter((x) => x.k !== "head").map(ln));
}
function diffBox(r) {
  const key = `${r.id}:${r.sha || ""}`, box = el("div", { class: "diff", "aria-label": "바뀐 줄" });
  let v = diffs.get(key);
  if (!v) {
    v = { s: "wait", boxes: [], open: {} }; diffs.set(key, v);
    call("review_diff", { task_id: r.id }).then((d) => { v.s = "ok"; v.d = d; }).catch((e) => { v.s = "err"; v.m = e.message; diffs.delete(key); })
      .finally(() => { if (v.boxes.some((b) => b.isConnected)) sawDiff(r.id, v); v.boxes.forEach((b) => fillDiff(b, v)); });
  }
  v.boxes = v.boxes.filter((b) => b.isConnected); v.boxes.push(box);
  sawDiff(r.id, v);
  fillDiff(box, v);
  return box;
}
const FIRST_LABEL = [["conclusion", "결론"], ["files_read", "읽은 파일"], ["checks", "검사 결과"], ["risks", "위험"], ["look", "사람이 볼 곳"]];
function firstBox(f) {
  return el("div", { class: "first" }, el("p", { class: "sm" }, flag("1차 통과", "go"), ` ${f.by}의 에이전트${f.model ? ` · ${f.model} · ${f.effort}` : ""} · ${time(f.ts)} · 에이전트 의견이다. 최종 승인은 사람이 한다`),
    el("dl", {}, ...FIRST_LABEL.filter(([k]) => f.report[k]).flatMap(([k, n]) => [el("dt", {}, n), el("dd", {}, f.report[k])])));
}
function prLink(st, r) {  // GitHub 방식이고 repo · PR 번호가 정상일 때만 PR 주소. 아니면 null(링크를 숨긴다)
  const g = st && st.git;
  return g && g.provider === "github" && /^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/.test(g.repo || "") && Number.isInteger(r && r.pr) ? `https://github.com/${g.repo}/pull/${r.pr}` : null;
}
function reviewMeta(r, me, members, limits) {  // 순수 함수: 승인 인원 · 모인 표 · 내 승인 여부 · 승인 가능 팀원 수
  const need = r.need || 1, votes = r.votes || [], k = votes.length, owner = me && me.role === "owner";
  const voted = !owner && !!me && votes.includes(me.name), cfg = (limits && limits.approve_need) || 1, risky = (r.risky || []).length > 0;
  const eligible = (members || []).filter((m) => m.role === "member" && !m.revoked && m.can_review && m.name !== r.assignee && (!risky || m.can_review_protected)).length;
  return { need, votes, k, owner, voted, cfg, risky, eligible };
}
function approvalCard(r) {
  const s = state, opens = s.tasks.filter((x) => x.blocked_by.length === 1 && x.blocked_by[0] === r.id);
  const m = reviewMeta(r, s.me, s.members, s.limits);
  const slots = m.need >= 2 ? Array.from({ length: Math.max(m.need, m.k) }, (_, i) =>
    i < m.k ? el("span", { class: "v-slot on" }, `✓ ${m.votes[i]}`) : el("span", { class: "v-slot" }, "○ 기다림")) : [];
  const voteBox = m.need >= 2 ? el("div", { class: "r-votes" },
    el("p", { class: "sm" }, `팀원 승인 ${m.k} / ${m.need}명 · 방장이 승인하면 바로 병합한다`),
    el("div", { class: "v-slots" }, ...slots),
    m.risky ? el("p", { class: "dim sm" }, `보호 파일 승인 권한이 있는 팀원 ${m.need}명이 필요하다`) : "",
    m.eligible < m.need ? el("p", { class: "warn" }, `이 제출을 승인할 수 있는 팀원이 ${m.eligible}명(필요 ${m.need}명)뿐이다. 방장이 승인하면 바로 통과한다.`) : "")
    : m.cfg > 1 && s.limits && s.limits.approve_max === 1 ? el("p", { class: "dim sm" }, `설정 ${m.cfg}명 · 팀원 1명이라 1명 적용`) : "";
  return el("div", { class: "r-item" }, el("span", { class: "no" }, "#" + r.id),
    el("div", { class: "r-body" }, el("div", { class: "r-flags" }, ...[r.risky.length ? flag("보호 경로 · 승인 때 직접 확인", "late") : "", r.first ? flag("1차 통과", "go") : "",
        m.need >= 2 && !r.moved ? flag(`팀원 승인 ${m.k}/${m.need}`) : "", checkFlag(r), isDraft(r) ? flag("초안", "go") : "", planFlag(r)].filter(Boolean).flatMap((f, i) => (i ? [" · ", f] : [f]))),  // dots()와 같다. approvalCard 는 시험이 이 함수만 떼어 돌려서 밖의 도우미를 부르지 않는다
      (r.conflict || []).length ? el("p", { class: "warn" }, "충돌 예상: 파일 " + (r.conflict[0] === "?" ? "이름을 알 수 없음(GitHub)" : r.conflict.join(", ")) + " — 승인하면 충돌 반려가 된다") : "",
      r.plan_summary ? el("p", { class: "warn" }, `${isDraft(r) ? "계획서 초안(리더 에이전트가 PLAN.md에서 만듦)" : "계획 변경 제안"} · 새 일 ${r.plan_summary.new} · 바뀐 일 ${r.plan_summary.changed} · 없어진 일 ${r.plan_summary.gone} · 담당 바뀜 ${r.plan_summary.reassigned}`
        + (r.plan_summary.unassigned ? ` · 담당 없는 일 ${r.plan_summary.unassigned}` : "") + " — 승인하면 일 목록이 이대로 바뀐다(리더만 승인한다)") : "",
      r.plan_summary && (r.plan_summary.no_done || r.plan_summary.vague || r.plan_summary.overlap)  // 흐린 완료 기준 경고(S17b 4.5). 거부하지 않는다
        ? el("p", { class: "warn" }, `확인 방법 없음 ${r.plan_summary.no_done || 0} · 흐린 말 ${r.plan_summary.vague || 0} · 범위 겹침 ${r.plan_summary.overlap || 0}`) : "",
      el("dl", {}, el("dt", {}, "제출"), el("dd", {}, `${r.assignee ? r.assignee + whoTag(r.submitted_via) : "프로젝트 밖 병합(GitHub 화면)"} · ${hm(r.submitted_at)}`),
        el("dt", {}, "가지"), el("dd", { class: "mono" }, r.branch),
        el("dt", {}, "메모"), el("dd", {}, r.summary || "—"),
        ...(r.check_state ? [el("dt", {}, "검사"), el("dd", { class: r.check_state === "pass" ? "" : "warn" }, checkText(r), el("span", { class: "dim sm" }, " · 에이전트 보고(프로젝트 서버는 실행하지 않았다)"))] : [])),
      voteBox,
      r.first ? firstBox(r.first) : el("p", { class: "dim sm" }, "1차 검토 없음(리더 에이전트가 꺼져 있거나 아직 보지 않았다)."),
      opens.length ? el("span", { class: "dim sm" }, "승인하면 열리는 일: " + opens.map((x) => `#${x.id} ${x.title}`).join(", ")) : "",
      prLink(s, r) ? el("p", { class: "sm" }, el("a", { href: prLink(s, r), target: "_blank", rel: "noopener" }, "GitHub에서 보기 ↗")) : "",
      s.git && s.git.provider ? diffBox(r) : ""),
    r.risky.length ? el("p", { class: "warn" }, el("b", {}, "보호 경로의 파일 변경: " + r.risky.join(", ") + "."), " 병합되면 다른 팀원의 에이전트가 따른다. 내용을 직접 확인한다") : "");
}

// 검토 버튼. 검토자는 자기가 제출한 일을 승인·반려하지 못하고, 보호 파일 일은 [보호 파일도 승인] 권한이 있어야 승인한다(서버도 같은 규칙이다)
// 최종 승인 · 반려는 결정마다 비밀번호를 다시 받는다(서버 PW_CONFIRM_ACTS, 2026-11-19 사용자 결정). 로그인된 화면을 조작하는 에이전트가 결정하지 못하게 한다
const PW_FIELD = { key: "pw", type: "password", auto: "current-password", label: "내 비밀번호(결정마다 확인)", required: true };
const TASK_OPINION = { key: "reason", type: "area", label: "의견 (선택. 비워도 된다. 제출한 사람이 읽는 짧은 글)", max: 2000 };  // 승인의 reason으로 보낸다(서버 review_decide가 받는다). 검사 실패 승인은 checkFields의 필수 사유가 대신한다
async function pwLogin(pw) {  // 프로젝트 토큰 화면: 같은 비밀번호로 먼저 로그인한다(두 번 묻지 않게)
  if (state.me.via !== "session") { setToken((await pubPost("/api/login", { name: state.me.name, password: pw })).token); state.me.via = "session"; }
}
async function decideCall(args, pw) {
  await pwLogin(pw);
  return call("review_decide", { ...args, password: pw }).catch(forgetStale(args.task_id));
}
// 서버 에이전트의 최종 검토(2026-11-20 결재): 리더가 단추 + 비밀번호로 이 제출 1건 · 이 커밋 · 30분 · 1번의 허가를 준다. 보호 경로 · 계획 변경은 서버가 final_block으로 막는다
async function reviewFinalGrant(r) {
  const sha = seenOf(r);  // 창을 열기 전에 잡는다: 비밀번호를 치는 동안의 갱신이 값을 바꾸지 않게(아래 승인 · 반려도 같다)
  const v = await ask(`#${r.id} 에이전트 최종 검토`, [{ type: "note", label: `승인되면 바로 main에 병합된다. ${r.leader_agent === "orca" ? "Orca 봇이 다시 엄격히 검토한다(" + ORCA_FIRST + ")." : `리더 에이전트가 다시 엄격히 검토한다(${r.final_want.model} · ${r.final_want.effort}).`} 에이전트가 스스로 승인(병합) · 반려 문구를 쓴다. 허가는 이 커밋 1개 · 30분 · 1번이다. 확신하지 못하면 사람에게 돌린다.` }, PW_FIELD], "에이전트에게 맡긴다", true);
  if (v && v.pw) act(async () => { await pwLogin(v.pw); return call("agent_final_grant", { task_id: r.id, sha, password: v.pw }).catch(forgetStale(r.id)); }, "final:" + r.id);
}
function finalAct(r) {  // 리더에게만: 명령 단추 · 진행 중 표시 · 맡길 수 없는 사유(1차 통과가 있을 때만)
  if (state.me.role !== "owner" || !r.final_want || r.review_mode === "note") return "";
  if (r.final_grant) return el("span", { class: "dim sm" }, `에이전트 최종 검토 중(${r.final_grant.by}, ${r.final_grant.expires.slice(11, 16)}까지)`);
  if (!r.final_block) return el("button", { type: "button", class: "btn", disabled: offline || actBusy("final:" + r.id) || actBusy("approve:" + r.id) || actBusy("reject:" + r.id), onclick: () => reviewFinalGrant(r) }, "에이전트 최종 검토");  // 사람의 승인 · 반려가 도는 동안은 에이전트 판정을 같이 보내지 않는다
  return r.first ? el("span", { class: "dim sm" }, "에이전트 최종 검토 불가: " + r.final_block) : "";
}
async function reviewReject(r) {
  const sha = seenOf(r);
  const voted = state.me.role !== "owner" && (r.votes || []).includes(state.me.name);
  const v = await ask(`#${r.id} 반려`, [...(voted ? [{ type: "note", label: "이미 승인한 제출이다. 반려하면 모인 승인이 모두 없어진다" }] : []),
    { key: "reason", label: "반려 의견(필수: 서버가 사유를 요구한다. 제출한 사람과 PR에 남는다)", type: "area", required: true, max: 2000 }, PW_FIELD], "반려", true);
  if (v && v.reason && v.pw) act(() => decideCall({ task_id: r.id, approve: false, reason: v.reason, sha, ...draftSha(r) }, v.pw), "reject:" + r.id);
}
// 계획서 초안 행(S17a (a)): 본 초안의 sha를 보낸다. 그사이 초안이 바뀌었으면 서버가 거부한다
const isDraft = (r) => r.kind === "plan" && (r.sha || "").startsWith("draft:");
const draftSha = (r) => (isDraft(r) ? { draft_sha: r.sha } : {});
// 요청 D(#16): 검사 실패 · 미실행 제출의 승인은 경고와 사유(필수)를 받는다(서버도 사유 없으면 거부한다)
const CHECK_WARN = { fail: "이 제출은 에이전트가 보고한 검사가 실패했다. 실패한 검사: ", none: "이 제출은 검사 결과가 없다(검사 미실행: 시험을 돌리는 PC에서 확인이 필요하다). " };
const checkFields = (r) => checkBad(r) ? [{ type: "note", label: CHECK_WARN[r.check_state] + (r.check_state === "fail" ? r.checks.filter((c) => !c.ok).map((c) => c.cmd).join(", ") : "") },
  { key: "reason", label: "그래도 승인하는 사유(필수)", type: "area", required: true }] : [];
// 병합 충돌 안내는 승인한 리더에게 하는 말이다: 무슨 일이 일어났고 다음에 누가 무엇을 하는지(U-112)
const conflictNext = (r) => `${r.assignee || "제출자"}의 에이전트가 고친 뒤 다시 제출한다.`;
const conflictInfo = (r, res) => info("병합 충돌", el("p", {}, "합쳐지지 않아 일을 반려로 돌렸다. " + conflictNext(r) + (res.reason ? " " + res.reason : "")));
async function reviewApprove(r) {
  const sha = seenOf(r);
  const risky = r.risky.length > 0;  // 보호 대상 파일을 바꾼 일은 확인했다고 밝혀야 승인된다(서버도 같은 규칙으로 거부한다)
  const owner = state.me.role === "owner", need = r.need || 1, votes = r.votes || [], k = votes.length;
  const partial = !owner && need >= 2 && !votes.includes(state.me.name) && k + 1 < need;
  const fields = [...((r.conflict || []).length ? [{ type: "note", label: `충돌 예상: 승인해도 합쳐지지 않아 반려로 돌아간다. ${conflictNext(r)}` }] : []),  // 맨 위에 둔다(U-112)
    ...(partial ? [{ type: "note", label: `아직 ${need}명이 모이지 않아 병합하지 않는다. 다른 검토자 ${need - k - 1}명 또는 방장이 승인하면 병합한다` }] : []),
    ...checkFields(r), ...(checkBad(r) ? [] : [TASK_OPINION]), PW_FIELD];
  const okLabel = partial ? `승인(병합은 ${need}명이 차면)` : risky ? "확인했고 승인" : "승인하고 병합";
  const v = await ask(`#${r.id} 승인` + (risky ? " (보호 경로 변경을 확인했다)" : ""), fields, okLabel, risky || checkBad(r));
  if (v && v.pw && (!checkBad(r) || v.reason))
    act(async () => {
      const res = await decideCall({ task_id: r.id, approve: true, ...(risky ? { confirm_protected: true } : {}), ...(v.reason ? { reason: v.reason } : {}), sha, ...draftSha(r) }, v.pw);
      if (res && res.conflict) await conflictInfo(r, res);
      else if (res && res.state === "submitted") notify(`승인을 받았다(${res.votes}/${res.need}). 다른 검토자를 기다린다`);
    }, "approve:" + r.id);  // 병합까지 15 ~ 90초 걸린다: 그동안 [승인]을 끄고 "승인 처리 중..."을 보인다(U-04)
}
async function reviewSkipFirst(r) {  // 리더 도우미가 꺼졌거나 1차 검토가 실패했을 때: 사유를 남기고 승인한다(서버 기록 skipped_first)
  const sha = seenOf(r);
  const risky = r.risky.length > 0;  // 보호 경로 · 계획 제출도 1차 관문 대상이다: 확인했다고 밝혀야 서버가 받는다
  const v = await ask(`#${r.id} 1차 없이 승인` + (risky ? " (보호 경로 변경을 확인했다)" : ""), [{ key: "reason", label: "1차 검토 없이 승인하는 사유(필수)", type: "area", required: true }, PW_FIELD], risky ? "확인했고 1차 없이 승인" : "1차 없이 승인", true);
  if (v && v.reason && v.pw) act(async () => {
    const res = await decideCall({ task_id: r.id, approve: true, skip_first: true, reason: v.reason, ...(risky ? { confirm_protected: true } : {}), sha }, v.pw);
    if (res && res.conflict) await conflictInfo(r, res);
    else if (res && res.state === "submitted") notify(`승인을 받았다(${res.votes}/${res.need}). 다른 검토자를 기다린다`);
  }, "approve:" + r.id);
}
// 칸반 끌어서 옮기기: 기존 동작(맡기·승인·반려)만 부른다. 규칙은 서버가 지킨다. 제출은 가지를 올려야 해서 끌기로 못 한다
const DRAGGABLE = ["open", "assigned", "rejected", "submitted"];
async function kbDrop(t, target) {
  const from = KANBAN.find(([, st]) => st.includes(t.state))[0];
  if (from === target) return;
  const me = state.me, say = (m) => info("옮길 수 없다", el("p", {}, m));
  if (from === "대기" && target === "진행 중") {
    if (me.role === "viewer") return say("보기 전용은 일을 맡을 수 없다");
    if (t.assignee && t.assignee !== me.name) return say(`${t.assignee}님에게 배정된 일이다`);
    if (t.blocked_by.length) return say("선행 일이 승인돼야 맡을 수 있다");
    return act(() => call("task_claim", { task_id: t.id }), "claim:" + t.id);  // 단추의 [맡기]와 같은 진행 키: 끌어서 두 번 놓아도 한 번만 간다(U-03)
  }
  if (from === "검토 대기" && (target === "완료" || target === "대기")) {
    const r = state.reviews.find((x) => x.id === t.id);
    if (!r) return say("검토 권한이 있는 사람만 승인·반려할 수 있다");
    if (me.role !== "owner" && r.assignee === me.name) return say("내가 제출한 일이라 승인·반려할 수 없다. 리더나 다른 검토자가 검토한다");
    if (target === "완료" && me.role !== "owner" && (r.votes || []).includes(me.name) && (r.votes || []).length < (r.need || 1)) return say("이미 승인했다. 다른 검토자의 승인을 기다린다");
    if (target === "완료" && r.risky.length && me.role !== "owner" && !me.can_review_protected) return say("보호 경로 변경은 리더 또는 [보호 경로도 승인] 권한이 있는 검토자만 승인한다");
    return target === "완료" ? (r.first_needed && !r.first ? reviewSkipFirst(r) : reviewApprove(r)) : reviewReject(r);
  }
  if (target === "검토 대기") return say("제출은 가지(branch)를 push한 뒤 [제출]로 한다. 끌어서 옮길 수 없다");
  say("이 이동은 지원하지 않는다. 대기→진행 중(맡기), 검토 대기→완료(승인) 또는 대기(반려)만 된다");
}
function reviewActs(r) {
  const me = state.me, own = me.role !== "owner" && r.assignee === me.name;
  if (own) return el("div", { class: "r-acts" }, el("span", { class: "dim sm" }, "내가 제출한 일이라 승인·반려할 수 없다. 리더나 다른 검토자가 검토한다"));
  const noProt = r.risky.length > 0 && me.role !== "owner" && !me.can_review_protected;
  const noFirst = r.first_needed && !r.first;  // 1차 관문(S17a (g)): 1차 통과 전에는 [승인]을 끄고 사유를 받는 [1차 없이 승인]을 보인다
  const merging = actBusy("approve:" + r.id), wait = offline || merging || actBusy("reject:" + r.id) || actBusy("final:" + r.id);  // 판정이 도는 동안(에이전트 최종 검토 포함) · 끊긴 동안은 판정 단추를 끈다(U-04 · U-31)
  const owner = me.role === "owner", need = r.need || 1, votes = r.votes || [], k = votes.length;
  const voted = !owner && votes.includes(me.name), votedLock = voted && k < need;
  const whyOff = noProt ? "보호 경로 변경은 리더 또는 [보호 경로도 승인] 권한이 있는 검토자만 승인한다" : noFirst && !votedLock ? "1차 검토를 통과하지 않았다. 아래 [1차 없이 승인]을 쓴다" : "", whyId = "why-approve-" + r.id;  // votedLock이면 [1차 없이 승인]이 숨는다
  const appLabel = owner ? "승인" : voted ? (k >= need ? "승인하면 병합한다" : `승인함 · ${k}/${need}`) : need >= 2 && k + 1 < need ? `승인 (${k + 1}/${need})` : "승인";
  return el("div", { class: "r-acts" },
    merging ? el("span", { class: "dim sm", role: "status" }, "승인 처리 중... 병합까지 시간이 걸린다. 다시 누르지 않는다") : actBusy("reject:" + r.id) ? el("span", { class: "dim sm", role: "status" }, "반려 처리 중...") : "",
    el("button", { type: "button", class: "btn", "aria-label": `반려 #${r.id} ${r.title}`, disabled: wait, onclick: () => reviewReject(r) }, "반려"),
    el("button", { type: "button", class: "btn primary", "aria-label": `${appLabel} #${r.id} ${r.title}`, "aria-describedby": whyOff ? whyId : false, disabled: noProt || noFirst || wait || votedLock, onclick: () => reviewApprove(r) }, appLabel),
    noFirst && !noProt && !votedLock ? el("button", { type: "button", class: "btn", disabled: wait, onclick: () => reviewSkipFirst(r) }, "1차 없이 승인") : "",
    votedLock ? el("span", { class: "dim sm" }, `내가 승인함 · 다른 검토자 ${need - k}명 또는 방장의 승인을 기다린다`) : "",
    finalAct(r),
    (r.first ? r.first.model === "Codex" : leaderCodex()) ? el("span", { class: "dim sm" }, CODEX_FIRST) : "",
    (r.first ? r.first.model === "Orca 봇" : r.leader_agent === "orca") ? el("span", { class: "dim sm" }, ORCA_FIRST) : "",
    whyOff ? el("span", { id: whyId, class: "dim sm" }, whyOff) : "");  // 꺼진 [승인]의 이유는 title 이 아니라 보이는 글이다(U-60)
}

async function askDelete(t) {  // 리더 전용
  if (actBusy("delete:" + t.id)) return;
  const note = t.state === "submitted" ? "제출된 일이다. 열린 PR과 가지는 GitHub에 남는다. 필요하면 거기서 닫는다."
    : t.state === "approved" ? "승인된 일이다. 합쳐진 코드는 그대로 남고 이 목록에서만 사라진다."
    : "담당자의 작업 폴더와 가지는 그대로 남는다.";
  if (await ask(`#${t.id} 지우기`, [{ type: "note", label: `일 "${t.title}"을 지운다. ${note} 되돌릴 수 없다.` }], "지우기", true))
    act(() => call("task_delete", { task_id: t.id }), "delete:" + t.id);
}

// 옮기기(M6-0 · M6-1): 계획서와 기준 문서를 저장소 main의 벗/ 폴더로 옮긴다. 옮긴 뒤에는 계획서 파일이 원본이다
function planMigrate() {
  const github = state.git && state.git.provider === "github";
  const ok = el("input", { type: "checkbox" });
  const doIt = el("button", { type: "button", class: "primary", onclick: async () => {
    doIt.disabled = true; doIt.textContent = "옮기는 중...";  // 서버가 git 일을 하는 동안(수십 초) 눌러도 반응이 없던 것을 고친다(U-25)
    try {
      const r = await call("plan_migrate", { confirm_public: github ? ok.checked : false });
      closeModal(); await refresh();
      const left = state ? state.tasks.length - r.tasks : 0;  // 계획서 밖에서 화면으로 만든 일은 계획서에 담기지 않고 그대로다. 기다리는 동안 로그인이 풀려 state 가 없으면 0
      await info("옮겼다", el("p", {}, `계획서에 일 ${r.tasks}개를 담았다.` + (left > 0 ? ` 화면에서 만든 일 ${left}개는 그대로 둔다.` : "") + (r.renamed ? ` 키 ${r.renamed}개를 새로 정했다.` : "") + (r.warnings.length ? " " + r.warnings.join(" ") : "")));
    } catch (e) { doIt.disabled = false; doIt.textContent = "옮기기"; if (!quiet(e)) await info("옮기지 못했다", el("p", {}, e.message)); }
  } }, "옮기기");
  showModal(el("h3", {}, "계획서를 저장소로 옮기기"),
    el("p", { class: "note" }, "지금 일 목록으로 벗/계획서.md를 만들고 작업문서 · 지시서와 같이 main에 커밋 1개로 넣는다. 일은 바뀌지 않는다. 옮긴 뒤에는 계획서 파일을 고쳐서 계획을 바꾼다."),
    el("p", { class: "dim sm" }, "먼저 프로젝트를 백업한다(멤버 칸의 [백업])."),
    github ? el("label", { class: "chk" }, ok, " 계획서와 지시서가 공개 저장소에 들어가는 것을 확인한다") : "",
    el("div", { class: "actions" }, el("button", { type: "button", onclick: closeModal }, "닫기"), doIt), { cls: "w-task" });
}
async function planStart() {
  if (state.git && state.git.provider && !state.plan_migrated) return planMigrate();
  if (!state.plan_migrated) return info("계획서", el("p", {}, "git 저장소가 없는 프로젝트는 계획서를 쓰지 않는다. 화면에서 일을 만든다."));
  const github = state.git.provider === "github";
  const copy = el("button", { type: "button", class: "primary", onclick: async () => {
    try { await navigator.clipboard.writeText((await call("plan_prompt")).text); copy.textContent = "복사됨"; } catch (e) { if (!quiet(e)) copy.textContent = "복사하지 못했다"; }
  } }, "계획서 만들기 프롬프트 복사");
  showModal(el("h3", {}, "계획서"),
    el("p", { class: "note" }, "1) 프롬프트를 리더 폴더의 에이전트 창에 붙여 넣고 목표를 답한다. 2) 에이전트가 벗/계획서.md를 쓴다. 3) "
      + (github ? "GitHub 화면에서 그 파일을 올리는 PR을 만들고 병합한다. 프로젝트가 일 목록을 맞춘다." : "파일 탭에서 폴더 칸에 벗을 넣고 그 파일을 올린다. 올리면 바로 일 목록이 바뀐다.")),
    el("p", { class: "dim sm" }, "그 뒤의 계획 변경은 팀원 에이전트가 제안(plan_propose)하고 리더가 승인한다."),
    el("div", { class: "actions" }, copy, el("button", { type: "button", onclick: closeModal }, "닫기")), { cls: "w-task" });
}
$("#plan-btn").addEventListener("click", planStart);

// ---- 타임라인(SVG. 인라인 style은 쓰지 않는다: 위치·크기는 속성으로만 준다) ----
const dayNo = (iso) => Math.floor(Date.parse(iso.slice(0, 10) + "T00:00:00Z") / 864e5);
function timelineView(s) {
  const now = dayNo(today());
  const startOf = (t) => dayNo(t.created_at || today()), endOf = (t) => (t.done_at ? dayNo(t.done_at) : t.due ? dayNo(t.due) : now);
  const all = [now, ...s.tasks.flatMap((t) => [startOf(t), endOf(t), ...(t.due ? [dayNo(t.due)] : [])])];
  const d0 = Math.min(...all) - 1, span = Math.max(14, Math.max(...all) - d0 + 3);
  const host = document.querySelector("#tasks-box");  // 그림 폭을 본문 영역 폭에 맞춘다(상세 패널이 열려도 패널 폭은 뺀다): 이름 열이 배율에 늘어나지 않는다
  const LW = 230, CW = Math.max(620, Math.min(1500, (host ? host.clientWidth : 0) - 230 - 12)), RH = 28, AH = 30, X = (d) => LW + ((d - d0) / span) * CW;
  const tasks = [...s.tasks].sort((a, b) => (a.due || "9999").localeCompare(b.due || "9999") || a.id - b.id);  // 마감 순서(마감 없는 일은 뒤)
  const H = AH + tasks.length * RH + 6;
  const svg = sv("svg", { viewBox: `0 0 ${LW + CW + 10} ${H}`, class: "tl", role: "img", "aria-label": "일정 타임라인" });
  const step = Math.max(1, Math.ceil(span / 8));
  const tick = (x, y, cls, text) => sv("text", x > LW + CW - 36 ? { x: x - 3, y, class: cls, "text-anchor": "end" } : { x: x + 3, y, class: cls }, text);  // 오른쪽 끝 글자는 선 왼쪽에 맞춰 잘리지 않게
  for (let d = d0; d <= d0 + span; d += step) {  // 날짜 눈금
    const iso = new Date(d * 864e5).toISOString().slice(5, 10);
    svg.append(sv("line", { x1: X(d), x2: X(d), y1: AH - 4, y2: H, class: "tl-grid" }), tick(X(d), 14, "tl-t dim", iso));
  }
  svg.append(sv("line", { x1: X(now), x2: X(now), y1: AH - 4, y2: H, class: "tl-today" }), tick(X(now), 26, "tl-t", "오늘"));
  let y = AH;
  for (const t of tasks) {
    const a = startOf(t), b = Math.max(endOf(t), a + 1), late = t.state !== "approved" && t.due && t.due < today();
    const cls = t.state === "approved" ? "tl-done" : late ? "tl-late" : ["claimed", "submitted"].includes(t.state) ? "tl-doing" : "tl-wait";
    const label = sv("text", { x: 8, y: y + 18, class: "tl-t link" }, `#${t.id} ${t.title.length > 20 ? t.title.slice(0, 19) + "…" : t.title}`);
    label.addEventListener("click", () => showDetail(t));
    svg.append(label, sv("rect", { x: X(a), y: y + 7, width: Math.max(6, X(b) - X(a)), height: 14, rx: 2, class: "tl-bar " + cls }, sv("title", {}, `#${t.id} ${t.title} · ${STATE[t.state]}${t.due ? " · 마감 " + t.due : ""}`)));
    if (t.due && t.state !== "approved") svg.append(sv("line", { x1: X(dayNo(t.due)), x2: X(dayNo(t.due)), y1: y + 3, y2: y + 25, class: "tl-due" }));
    y += RH;
  }
  const lgItem = (cls, text) => el("span", { class: "lg-i" }, el("i", { class: "lg-sw " + cls, "aria-hidden": "true" }), text);  // 막대와 같은 토큰 색 견본 + 글자(색만으로 뜻을 전하지 않는다, U-07)
  const legend = el("div", { class: "tl-lg dim sm" }, "막대: 만든 날 → 마감일(없으면 오늘, 승인되면 승인한 날). ",
    lgItem("tl-doing", "진행 중"), lgItem("tl-done", "완료"), lgItem("tl-wait", "대기"), lgItem("tl-late", "마감 지남"), " 세로 점선=오늘.");
  return [el("div", { class: "tl-wrap" }, svg), legend];
}

$("#new-task").addEventListener("click", async () => {
  const workers = state.members.filter((m) => m.role !== "viewer").map((m) => m.name);
  const v = await ask("새 일", [{ key: "title", label: "제목", required: true }, { key: "body", label: "설명", type: "area" },
    { key: "who", label: "담당 (선택)", type: "select", options: ["없음", ...workers] },
    { key: "due", type: "date", label: "마감일 (선택)" },
    { key: "deps", type: "deps", label: "먼저 승인돼야 하는 일 (선택)", options: state.tasks }], "만들기", false, "w-task");
  if (v && v.title) act(async () => {
    const r = await call("task_create", { title: v.title, body: v.body, due: v.due || null, blocked_by: v.deps ? v.deps.split(",").map((x) => parseInt(x, 10)) : [] });
    if (v.who !== "없음") await call("task_assign", { task_id: r.id, member: v.who });
  }, "new-task");
});

// ---- 내 일: "공이 어디 있나"(시안 mine.html). 내 차례 · 남을 기다리는 것 · 나를 부른 글 · 끝난 것 4줄 ----
const taskMine = (() => {  // 맨 위 이름을 늘리지 않으려고 IIFE 1개로 묶는다(설계 4.7 이름 겹침 규칙). 밖에서는 load · draw만 부른다
const MINE_TURN = ["assigned", "claimed", "rejected"], MINE_ORDER = { rejected: 0, claimed: 1, assigned: 2 };
function mineLanes(tasks, toMe, ex) {  // 계산만 한다. tasks: 내 일 · toMe: 답할 질문 · 결정 요청 · ex: {mine: 내가 낸 질문, calls: 나를 부른 글}
  const myTurn = tasks.filter((t) => MINE_TURN.includes(t.state) && !t.blocked_by.length)
    .sort((a, b) => isLate(b) - isLate(a) || MINE_ORDER[a.state] - MINE_ORDER[b.state] || a.id - b.id);  // 지연 먼저, 반려 → 작업 중 → 맡을 일
  const asked = new Set(toMe.map((m) => m.seq));
  const T = (t) => ({ key: "t:" + t.id, t });
  return {
    me: [...toMe.map((m) => ({ key: "m:" + m.seq, m })), ...myTurn.map(T)],
    wait: [...tasks.filter((t) => t.state === "submitted" || (MINE_TURN.includes(t.state) && t.blocked_by.length)).map(T),
      ...ex.mine.filter((q) => !q.answered).map((q) => ({ key: "q:" + q.seq, q }))],
    call: ex.calls.filter((c) => !asked.has(c.seq)).map((c) => ({ key: "c:" + c.seq, c })),
    done: tasks.filter((t) => t.state === "approved").map(T),
  };
}
let mineSel = null, mineMe = new Set(), mineEx = { asks: [], mine: [], calls: [] };  // mineMe: 지난번 그릴 때 내 차례였던 항목 키
async function loadMineData() {  // 내 일 화면을 열 때와 답한 뒤에만 부른다(5초 갱신에서는 부르지 않는다. /api/state는 바꾸지 않는다). 결정 요청도 여기서 읽어 홈을 거치지 않는다
  const my = ++decidesGen;  // 홈의 loadHomeData 와 같은 세대 번호를 쓴다: 더 새 읽기가 나갔으면 이 응답은 버린다
  let got;
  try { got = await Promise.all([call("briefing"), call("my_asks"), call("mentions"), call("decides_for")]); } catch (e) { return; }
  if (my !== decidesGen) return;
  const [b, mine, calls, dec] = got;
  mineEx = { asks: b.asks.map((m) => ({ ...m, kind: "ask" })), mine, calls };
  decides = dec;
  if (state) render();
}
const MINE_KIND = { ask: "질문", decide: "결정 요청" };
const mineWhere = (m) => m.task != null ? `일 #${m.task}` : m.channel && m.channel.startsWith("dm:") ? "1:1 대화" : `# ${m.channel || "전체"}`;
const mineWho = (m) => m.actor === "system" ? "벗" : m.actor + whoTag(m.via);
function mineRow(x, sel) {
  const md = (d) => (d || "").slice(5);
  let k, ttl, meta, why;
  if (x.t) {
    const t = x.t;
    k = t.state === "rejected" ? "고칠 일" : t.state === "claimed" ? "작업할 일" : t.state === "submitted" ? "검토 중" : t.state === "approved" ? "끝난 일" : t.blocked_by.length ? "선행 대기" : "맡을 일";
    ttl = [el("span", { class: "id" }, "#" + t.id), t.title];
    meta = isLate(t) ? el("span", { class: "late" }, `▲ 마감 지남 ${md(t.due)}`) : t.due ? `마감 ${md(t.due)}` : "마감 없음";
    why = t.state === "rejected" && t.reason ? [el("b", {}, "반려 이유: "), t.reason]
      : t.state === "approved" && t.reason ? [el("b", {}, "승인 의견: "), t.reason]
      : t.blocked_by.length && !["submitted", "approved"].includes(t.state) ? ["선행 일 ", ...depLinks(t.blocked_by), " 승인 뒤에 맡을 수 있다"]  // 숫자 뒤 조사는 받침이 갈려서 조사 없이 쓴다(U-119)
      : t.state === "submitted" ? `${(t.submitted_at || "").slice(5, 16).replace("T", " ")} 제출 · ${turn(t)}` : "";
  } else {
    const m = x.m || x.q || x.c;
    k = x.m ? MINE_KIND[m.kind] : x.q ? "내 질문" : "부른 글";
    ttl = (m.text || "").split("\n")[0];
    meta = (m.ts || "").slice(11, 16);
    why = x.q ? `${(m.to || []).join(", ") || "상대"}의 답을 기다린다 · ${mineWhere(m)}` : `${mineWho(m)} · ${mineWhere(m)}`;
  }
  const pick = () => { mineSel = x.key; render(); };
  return el("li", {}, el("div", { class: "it", "aria-current": x.key === sel ? "true" : false,
    onclick: (ev) => { if (!ev.target.closest("button, a")) pick(); } },
    el("span", { class: "k" }, k),
    el("button", { type: "button", class: "ttl it-pick", "aria-current": x.key === sel ? "true" : false, onclick: pick }, ttl),
    el("span", { class: "meta" }, meta),
    why ? el("span", { class: "why" }, why) : ""));
}
const mineReply = (m) => el("button", { type: "button", class: "btn primary", "aria-label": `답하기 (글 #${m.seq})`, disabled: offline || actBusy("answer:" + m.seq), onclick: async () => {
  const v = await ask("질문에 답하기", [{ type: "note", label: m.text }, { key: "text", type: "area", label: "답", required: true, max: 2000 }], "보내기");
  if (v && v.text) act(async () => {
    await call("chat_post", { kind: "answer", reply_to: m.seq, text: v.text, ...(m.task != null ? { task: m.task } : m.channel ? { channel: m.channel } : {}) });
    await loadMineData();
  }, "answer:" + m.seq);
} }, "답하기");
function mineInsp(x) {  // 오른쪽 상세 기둥: 고른 항목의 사실과 바로 할 수 있는 동작
  if (!x) return [el("p", { class: "empty-insp" }, "항목을 고르면 여기에 내용과 할 일이 보인다.")];
  const close = el("button", { type: "button", class: "tbtn", onclick: () => { mineSel = null; render(); } }, "닫기");
  if (x.t) {
    const t = x.t, blocked = t.blocked_by.length > 0 && !["submitted", "approved"].includes(t.state);
    const acts = [["assigned", "rejected"].includes(t.state) ? claim(t, { class: "btn primary" }) : "",
      t.state === "claimed" ? el("button", { type: "button", class: "btn primary", disabled: actBusy("submit:" + t.id), onclick: () => askSubmit(t) }, "제출") : "",
      !["submitted", "approved"].includes(t.state) ? el("button", { type: "button", class: "btn", disabled: actBusy("note:" + t.id), onclick: () => askNote(t) }, "메모") : "",
      el("button", { type: "button", class: "tbtn", "aria-label": `일 열기 #${t.id} ${t.title}`, onclick: () => openTask(t.id) }, "일 열기")];
    return [el("div", { class: "insp-top" }, el("h2", {}, el("span", { class: "id" }, "#" + t.id), t.title), close),
      el("dl", { class: "facts" }, ...(t.body ? [el("dt", {}, "내용"), el("dd", { class: "body" }, t.body)] : []), el("dt", {}, "차례"), el("dd", {}, blocked ? "선행 일을 기다린다" : turn(t) || STATE[t.state]),
        el("dt", {}, "마감"), el("dd", {}, t.due ? [t.due, " ", dueFlag(t)] : "없음"),
        ...(t.branch && t.state !== "assigned" ? [el("dt", {}, "가지"), el("dd", { class: "mono" }, t.branch)] : []),
        ...(t.submitted_at ? [el("dt", {}, "제출"), el("dd", {}, t.submitted_at.slice(5, 16).replace("T", " "))] : [])),
      t.state === "rejected" && t.reason ? el("p", { class: "warn" }, el("b", {}, "반려 이유: "), t.reason) : "",
      t.state === "approved" && t.reason ? el("p", {}, el("b", {}, "승인 의견: "), t.reason) : "",
      blocked ? el("p", { class: "warn" }, el("b", {}, "먼저 승인돼야 하는 일: ", ...depLinks(t.blocked_by), "."), " 그 전에는 맡지 못한다.") : "",
      el("div", { class: "sect" }, el("h3", {}, "진행 단계"), steps(t)),
      el("div", { class: "foot" }, el("div", { class: "row" }, ...acts))];
  }
  const m = x.m || x.q || x.c, h = x.m ? `${mineWho(m)}의 ${MINE_KIND[m.kind]}` : x.q ? `${(m.to || []).join(", ") || "상대"}에게 낸 질문` : `${mineWho(m)}가 나를 불렀다`;
  const reply = x.m ? (m.kind === "decide" ? answerBtns(m) : mineReply(m)) : "";
  return [el("div", { class: "insp-top" }, el("h2", {}, h), close),
    el("dl", { class: "facts" }, el("dt", {}, "자리"), el("dd", {}, mineWhere(m)), el("dt", {}, "시각"), el("dd", {}, (m.ts || "").slice(5, 16).replace("T", " "))),
    el("p", { class: "quote" }, m.text), x.q ? el("p", { class: "warn" }, "답이 오면 여기에서 사라지고 대화에 답이 보인다.") : "",
    el("div", { class: "foot" }, el("div", { class: "row" }, reply, el("button", { type: "button", class: "tbtn", onclick: () => openChat(m) }, "대화에서 보기")))];
}
function drawMine(s) {
  const toMe = [...decides.map((m) => ({ ...m, kind: "decide" })), ...mineEx.asks.filter((a) => !decides.some((d) => d.seq === a.seq))].sort((a, b) => a.seq - b.seq);
  const L = mineLanes(s.my_tasks, toMe, mineEx), all = [...L.me, ...L.wait, ...L.call, ...L.done];
  const left = mineSel && mineMe.has(mineSel) && !L.me.some((x) => x.key === mineSel);  // 처리해서 내 차례를 벗어났다(U-64)
  mineMe = new Set(L.me.map((x) => x.key));
  if (left || (mineSel && !all.some((x) => x.key === mineSel))) mineSel = L.me.length ? L.me[0].key : null;  // 다음 내 차례 첫 항목으로 간다
  $("#mine-n").textContent = `내 차례 ${L.me.length}건`;
  const lane = (cls, id, head, list, none) => el("section", { class: "lane " + cls, "aria-labelledby": id },
    el("h2", { id }, ...head), el("ul", { class: "items" }, list.length ? list.map((x) => mineRow(x, mineSel)) : [el("li", { class: "none" }, none)]));
  const depKey = [...new Set(s.my_tasks.flatMap((t) => t.blocked_by || []))].map((id) => { const d = s.tasks.find((x) => x.id === id); return d ? [id, d.title, d.state] : [id]; });
  setIf("mine", [L, mineSel, depKey], () => [
    lane("me", "l-me", [L.me.length ? `내 차례 ${L.me.length}건 ` : "내 차례인 것이 없다", ...(L.me.length ? [el("small", {}, "누르면 오른쪽에서 바로 처리한다")] : [])], L.me, "지금 할 일이 없다. 새 일은 리더가 배정하거나 일 화면에서 맡는다."),
    lane("quiet", "l-wait", [`남을 기다리는 것 ${L.wait.length}건 `, el("small", {}, "검토 · 선행 일 · 내가 낸 질문의 답")], L.wait, "기다리는 것이 없다."),
    lane("quiet", "l-call", [`나를 부른 글 ${L.call.length}건 `, el("small", {}, "답을 기다리지 않는 글이다")], L.call, "나를 부른 글이 없다."),
    lane("quiet done", "l-done", [`끝난 것 ${L.done.length}건`], L.done, "아직 끝난 일이 없다.")]);
  setIf("mine-insp", [L, mineSel, depKey, s.me, [...actKeys], offline], () => mineInsp(all.find((x) => x.key === mineSel)));
}
return { load: loadMineData, draw: drawMine, reset: () => { mineEx = { asks: [], mine: [], calls: [] }; mineSel = null; mineMe = new Set(); } };  // reset: 다른 계정으로 들어올 때 앞 계정의 질문 · 선택을 비운다
})();

// ---- 검토: 제출 줄 + 관문 4칸(제출 · 1차 검토 · 최종 검토 · 병합), 고른 제출은 오른쪽에서 승인 · 반려(시안 review.html) ----
const taskReview = (() => {
function reviewGates(r, me) {  // 계산만 한다. 4칸 [{cls, t}]. 병합은 아직 기다림이다(승인된 제출은 목록에서 빠진다)
  const who = me !== undefined ? me : (typeof state !== "undefined" && state ? state.me : null);
  const g2 = r.first ? { cls: "done passed", t: "통과" } : !r.first_needed ? { cls: "passed", t: "대상 아님" } : { cls: "now", t: "에이전트 차례" };
  const humanTurn = g2.cls !== "now";
  const need = r.need || 1, votes = r.votes || [], k = votes.length;
  const owner = !who || who.role === "owner", voted = !owner && votes.includes(who.name);
  const g3 = r.final_grant ? { cls: "now", t: "에이전트가 최종 검토 중" }
    : !humanTurn ? { cls: "", t: "기다림" }
    : need < 2 || owner ? { cls: "now", t: "사람 차례" }
    : voted ? { cls: "", t: `내 승인 완료 · ${k}/${need}` }
    : k === 0 ? { cls: "now", t: `사람 차례 (0/${need})` }
    : { cls: "now", t: `승인 ${k}/${need}` };
  return [{ cls: "done passed", t: (r.submitted_at || "").slice(5, 16).replace("T", " ") || "제출" }, g2, g3,
    { cls: "", t: (r.conflict || []).length ? "충돌 예상" : "기다림" }];
}
function reviewFlags(r) {  // 줄 아래 짧은 표시 글
  return [r.risky.length ? "보호 경로" : "", r.check_state === "fail" ? "검사 실패" : r.check_state === "none" ? "검사 미실행" : "", (r.conflict || []).length ? "충돌 예상" : "",
    r.plan_summary ? (isDraft(r) ? "계획서 초안" : "계획 변경 제안") : ""].filter(Boolean);
}
const GATE_NAMES = ["제출", "1차 검토", "최종 검토", "병합"];
let reviewSel = null, reviewShut = false;  // reviewShut: 사용자가 [닫기]로 옆 패널을 닫았다. 줄을 다시 고르면 풀린다
function closeInsp() {  // 고른 제출을 풀고 초점을 그 줄로 돌려준다(U-60)
  const i = state.reviews.findIndex((x) => x.id === reviewSel);
  reviewSel = null; reviewShut = true; render();
  const b = document.querySelectorAll("#reviews .subm")[i]; if (b) b.focus();
}
function reviewRow(r) {
  const G = reviewGates(r), f = reviewFlags(r), by = r.assignee ? r.assignee + whoTag(r.submitted_via) : "프로젝트 밖 병합";
  return el("li", {}, el("button", { type: "button", class: "subm", "aria-current": r.id === reviewSel ? "true" : false, onclick: () => { reviewSel = r.id; reviewShut = false; render(); },
    "aria-label": `#${r.id} ${r.title}. 제출 ${by}. ${G.map((g, i) => `${GATE_NAMES[i]}: ${g.t}`).join(", ")}.${f.length ? " " + f.join(", ") + "." : ""}` },
    el("span", { class: "sw-who", "aria-hidden": "true" }, el("span", { class: "ttl", title: r.title }, el("span", { class: "id" }, "#" + r.id), r.title),
      el("span", { class: "by" }, `${by} · ${hm(r.submitted_at)}`), f.length ? el("span", { class: "flags" }, f.map((x) => el("span", {}, x))) : ""),
    ...G.map((g, i) => el("span", { class: `gate ${g.cls} ${i === 2 ? "human-col" : ""}`, "aria-hidden": "true" }, el("i", {}), el("span", {}, g.t), el("span", { class: "gn" }, GATE_NAMES[i])))));
}
function drawReview(s) {
  const reviewer = isReviewer();
  for (const id of seenSha.keys()) if (!s.reviews.some((r) => r.id === id)) seenSha.delete(id);  // 판정이 끝난 일의 값은 버린다: 다시 제출되면 새로 본다
  if (!s.reviews.some((r) => r.id === reviewSel)) reviewSel = s.reviews.length && !reviewShut ? s.reviews[0].id : null;
  $("#review-insp").hidden = !s.reviews.length;  // 검토할 제출이 없으면 옆 패널은 없다(U-84)
  $("#review-n").textContent = `남은 ${s.reviews.length}건`;
  $(".human-rule").hidden = !s.reviews.length;
  $(".gates").classList.toggle("empty", !s.reviews.length);  // 줄이 없으면 단계 머리글도 숨긴다(CSS)
  const key = [s.reviews, s.tasks.map((t) => [t.id, t.blocked_by]), state.me, s.git, s.limits, s.members.map((m) => [m.name, m.role, m.revoked, m.can_review, m.can_review_protected]), view === "review", reviewSel];  // 숨은 검토 화면은 그리지 않는다(제출마다 바뀐 줄을 부르지 않게)
  setIf("reviews", key, () => view !== "review" || !reviewer ? [] : s.reviews.length ? s.reviews.map(reviewRow) : [el("li", { class: "none" }, "검토할 제출이 없다. 다음: 팀원이 제출하면 여기서 승인한다")]);
  setIf("review-insp", key, () => {
    const r = view === "review" && s.reviews.find((x) => x.id === reviewSel);
    if (!r) return [el("p", { class: "empty-insp" }, "제출을 고르면 여기에 내용과 승인 · 반려가 보인다.")];
    return [el("div", { class: "insp-top" }, el("h2", {}, el("span", { class: "id" }, "#" + r.id), r.title), el("button", { type: "button", class: "tbtn", onclick: closeInsp }, "닫기")), approvalCard(r), el("div", { class: "foot" })];  // 판정 줄은 아래에서 채운다
  });
  // 판정 줄만 따로 그린다: 진행 키 · 끊김이 바뀌어도 바뀐 줄의 git 머리 펼침 · 스크롤이 남는다. 패널을 새로 그렸으면 dataset.k 가 없어 다시 채운다
  const foot = $("#review-insp .foot"), r = foot && s.reviews.find((x) => x.id === reviewSel);
  if (foot && r) {
    const fk = JSON.stringify([r, state.me, [...actKeys], offline]);
    if (foot.dataset.k !== fk) { foot.dataset.k = fk; foot.replaceChildren(reviewActs(r)); }
  }
}
return { draw: drawReview, pick: (id) => { reviewSel = id; reviewShut = false; }, reset: () => { reviewSel = null; reviewShut = false; diffs.clear(); seenSha.clear(); } };  // pick: 홈의 "검토 대기" 줄이 그 제출을 골라 둔 채 검토로 간다(U-27). reset: 다른 계정으로 들어올 때 앞 계정의 선택 · 바뀐 줄을 비운다
})();

// ---- 정적 뼈대 ----

function skelMine() {
  return [
    el("section", { id: "mine-box", "data-help": "mine", "aria-labelledby": "mine-h" },
      el("div", { class: "head" }, el("div", {},
        el("h1", { id: "mine-h" }, "내 일", el("span", { id: "mine-n", class: "range" })),
        el("p", { class: "lede" }, "공이 나에게 있는 것만 위에 둔다. 맡을 일 · 작업할 일 · 고칠 일 · 나에게 온 질문과 결정 요청이다. 남을 기다리는 것과 끝난 일은 아래에 조용히 둔다."))),
      el("div", { class: "rv" }, el("div", { id: "mine" }), el("aside", { id: "mine-insp", class: "insp", "aria-label": "고른 항목" }))),
  ];
}

function skelTasks() {
  return [
    el("section", { id: "tasks-box", "aria-labelledby": "tasks-h" },
      el("div", { class: "head" },
        el("h1", { id: "tasks-h", "data-help": "tasks" }, "일", el("span", { id: "tasks-n", class: "range" })),
        el("div", { class: "tools" },  // 보기 고르기 4개는 제목 줄 오른쪽 이어 붙인 칸이다: 거르기 탭과 같은 줄 2개로 겹쳐 보이지 않게(U-117)
          el("span", { class: "seg", role: "group", "aria-label": "보기 방식" },
            el("button", { id: "view-tree", type: "button" }, "흐름"),
            el("button", { id: "view-list", type: "button" }, "목록"),
            el("button", { id: "view-kanban", type: "button" }, "칸반"),
            el("button", { id: "view-timeline", type: "button" }, "타임라인")),
          el("button", { id: "weekly-btn", "data-help": "weekly", class: "btn", type: "button" }, "주간 요약"),
          el("button", { id: "plan-btn", "data-help": "plan_btn", class: "btn", type: "button", hidden: true }, "계획서"),
          el("button", { id: "new-task", "data-help": "new_task", class: "btn primary", type: "button", hidden: true }, "새 일"))),
      el("div", { id: "who-line", class: "who-line", hidden: true }),  // 홈 팀원 카드로 건 "그 팀원의 일만 보기" 안내. #tasks 밖이다: setIf 가 #tasks 를 통째로 바꾼다(3.1절 3)
      el("div", { "data-help": "task_tools" }, el("div", { id: "t-chips", class: "filters", role: "group", "aria-label": "필터" })),
      el("div", { id: "tasks" }),
      el("p", { id: "fl-live", class: "sr-only", "aria-live": "polite" })),
  ];
}

function skelReview() {
  return [
    el("section", { id: "review-box", hidden: true, "aria-labelledby": "review-h" },
      el("div", { class: "head" }, el("div", {},
        el("h1", { id: "review-h", "data-help": "review" }, "검토", el("span", { id: "review-n", class: "range" })),
        el("p", { class: "lede" }, "제출은 1차 검토(리더 에이전트) → 최종 검토(사람) → 병합 순서로 간다. 최종 승인 · 반려는 결정마다 비밀번호를 다시 넣는다."))),
      el("div", { class: "rv" },
        el("div", {}, el("section", { class: "gates", "aria-label": "검토 대기 제출" },
          el("div", { class: "gates-head" }, el("h2", { class: "t" }, "검토 대기 제출", el("small", {}, "줄을 누르면 오른쪽에 내용과 승인 · 반려가 보인다")),
            el("div", { class: "g", "aria-hidden": "true" }, "제출"), el("div", { class: "g", "aria-hidden": "true" }, "1차 검토"),
            el("div", { class: "g human", "aria-hidden": "true" }, "최종 검토", el("br"), "사람 차례"), el("div", { class: "g", "aria-hidden": "true" }, "병합")),
          el("div", { class: "human-rule", "aria-hidden": "true" }),
          el("ul", { id: "reviews", class: "subs" }))),
        el("aside", { id: "review-insp", class: "insp", "aria-label": "고른 제출" }))),
  ];
}
