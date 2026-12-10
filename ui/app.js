"use strict";
// 프로젝트 화면. 서버의 JSON API(/api/state, /api/call/<동작>)만 부른다. 규칙은 서버가 지킨다.
// 다른 사람이 쓴 글은 글자(text node)로만 넣는다. HTML로 해석하는 방식은 쓰지 않는다.
// 이 파일이 주인인 보기의 정적 뼈대를 맨 위에서 붙인다(설계 4.6.2). 싣는 순서: qr → core → tasks → files → members → app → talk → help.
$('.view[data-v="home"]').append(...skelHome());
$('.view[data-v="record"]').append(...skelRecord());

// ---- 화면 전환: 왼쪽 레일이 유일한 메뉴다. 한 번에 한 구역만 보인다. 앱 창에는 주소창이 없으므로 이동 기록은 배열로 둔다 ----
const VIEWS = { home: "프로젝트", mine: "내 일", tasks: "전체 일", talk: "대화", members: "멤버", files: "파일", connect: "외부 연결", review: "검토", record: "기록", log: "접속 기록", manage: "프로젝트 관리" };
let view = "home", hist = [], fwd = [];
function isView(v) { return typeof v === "string" && Object.prototype.hasOwnProperty.call(VIEWS, v); }  // VIEWS[v] 만 보면 toString · constructor 같은 Object 속성 이름도 통과한다
const allowed = (v) => !state || (v === "mine" ? state.me.role !== "viewer" : v === "review" ? isReviewer() : v === "files" ? hasFiles() : v === "connect" ? ((state.connections || []).length > 0) : v === "log" || v === "manage" ? state.me.role === "owner" : true);
// 레일·하단 탭의 현재 위치 표시는 view 하나에서 계산한다(대화형이면 `대화`). 화면이 바뀌는 모든 경로와 매 갱신에서 부른다
function markRail() {
  $("#page-h").textContent = VIEWS[view];
  const cur = view === "talk" ? "chat" : view;
  for (const b of document.querySelectorAll("#rail [data-v]")) { if (b.dataset.v === cur) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current"); }
}

// 머리줄 뒤로/앞으로 이름. 휴대폰 대화형에서는 뒤로가 목록 <- 대화 <- 스레드의 한 단계 전이다(그 앞은 이동 기록)
function navLabels() {
  const prev = hist[hist.length - 1], next = fwd[fwd.length - 1];
  let label = prev ? VIEWS[prev] : "뒤로", off = !prev;
  if (view === "talk" && phone.matches && typeof talk !== "undefined" && talk.pane !== "side") { label = talk.pane === "thread" ? "대화" : "목록"; off = false; }
  $("#nav-back").disabled = off; $("#back-t").textContent = label; $("#nav-back").setAttribute("aria-label", off ? "뒤로" : "뒤로: " + label);
  $("#nav-fwd").hidden = !next; $("#fwd-t").textContent = next ? VIEWS[next] : ""; $("#nav-fwd").setAttribute("aria-label", next ? "앞으로: " + VIEWS[next] : "앞으로");
}
function setView(v) {
  if (!isView(v)) v = "home";
  view = v; if (v === "files") loadFiles(); if (v === "log") loadLog(); if (v === "home" || v === "record") { homeActSeq = -1; loadHomeActivity(); }
  if (v === "connect") loadConnect(true);
  if (v === "mine") taskMine.load();
  for (const p of document.querySelectorAll("#main .view")) p.hidden = p.dataset.v !== v;
  $("#page-h").textContent = VIEWS[v];
  syncMode(); navLabels(); runSearch(); window.scrollTo(0, 0);
  if (v !== "tasks" && panelEl) closePanel(false);
  if (v === "tasks") requestAnimationFrame(flowLayout);  // 숨은 칸에서 만든 흐름 보기는 카드 위치가 0이라 선이 없다. 보일 때 다시 긋는다
  if (v === "review" && state) queueMicrotask(render);  // 검토 칸은 이 화면이 보일 때만 그린다(뒤로 · 앞으로 · 주소로 와도)
  history.replaceState(null, "", location.pathname + location.search + (state ? "#v=" + v : ""));  // 새로 고쳐도 이 화면으로 돌아온다. 뒤로 가기 기록은 늘리지 않는다(U-38, 결정 4). 로그아웃(state 없음)이면 #v= 를 비운다
}
const remember = () => { try { localStorage.setItem("tr_talk", view === "talk" ? "1" : "0"); } catch (e) { /* 무시 */ } };  // tr_talk는 마지막으로 고른 화면이 대화형이었는지만 적는다
function go(v) {
  if (!allowed(v) || v === view) return;
  hist.push(view); if (hist.length > 50) hist.shift();
  fwd = []; setView(v); remember(); if (state) render(); focusTitle();
}
function step(dir) {  // 뒤로(-1) / 앞으로(1)
  const from = dir < 0 ? hist : fwd, to = dir < 0 ? fwd : hist;
  let v; do v = from.pop(); while (v && !allowed(v));
  if (!v) return;
  to.push(view); if (to.length > 50) to.shift();
  setView(v); remember(); if (state) render(); focusTitle();
}

// ---- 명령줄(Ctrl+K 또는 /)과 단축키: 화면 이동·동작, 일·대화 검색 ----
const typing = (t) => !!t && (["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName) || t.isContentEditable);
let palSeq = 0;
function paletteItems() {
  const owner = state && state.me.role === "owner";
  const items = Object.entries(VIEWS).filter(([k]) => allowed(k)).map(([k, name]) => ({ label: name, hint: "화면", run: () => go(k) }));
  for (const [k, name] of [["list", "목록"], ["tree", "흐름"],["kanban", "칸반"], ["timeline", "타임라인"]]) {
    items.push({ label: "전체 일 · " + name, hint: "보기", run: () => { taskView = k; try { localStorage.setItem("tr_view", k); } catch (e) { /* 무시 */ } go("tasks"); render(); } });
  }
  if (owner) items.push({ label: "새 일 만들기", hint: "동작", run: () => $("#new-task").click() }, { label: "주간 요약", hint: "동작", run: () => $("#weekly-btn").click() });
  return items;
}
function openTask(id) {
  go("tasks");
  const t = state.tasks.find((x) => x.id === id);
  if (t) showDetail(t);
}
function openChat(m) {
  if (m.task) return openTask(m.task);
  if (m.channel && m.channel !== "전체" && typeof talk !== "undefined") { talk.select(m.channel, m.seq); return go("talk"); }  // 이름 있는 채널 · 1:1은 그 채널을 연다
  if (m.channel && m.channel.startsWith("dm:")) return go("talk");
  if (typeof talk !== "undefined") talk.select("전체", m.seq);  // 채널 표시가 없는 글은 전체 채널의 글이다. 직전 채널 · 스레드를 남기지 않는다
  go("talk");
}
function openPalette() {
  if (!state || !$("#modal").hidden) return;
  const input = el("input", { type: "text", placeholder: "화면 이동 · 일과 대화 검색", autocomplete: "off", "aria-label": "명령 또는 검색어", role: "combobox", "aria-expanded": "true", "aria-controls": "pal-list" });
  const list = el("div", { id: "pal-list", class: "pal-list", role: "listbox" });
  let rows = [], sel = 0, found = null, timer = 0;
  const run = (it) => { closeModal(); it.run(); };
  const mark = () => rows.forEach((r, i) => { r.b.setAttribute("aria-selected", String(i === sel)); if (i === sel) r.b.scrollIntoView({ block: "nearest" }); });
  const draw = () => {
    rows = []; list.replaceChildren();
    const q = input.value.trim().toLowerCase();
    const add = (title, items) => {
      if (!items.length) return;
      list.append(el("div", { class: "pal-h" }, title));
      for (const it of items) {
        const b = el("button", { type: "button", class: "pal-i", role: "option", tabindex: "-1", onclick: () => run(it) }, el("span", { class: "pal-l" }, it.label), el("span", { class: "dim sm pal-d" }, it.hint || ""));
        rows.push({ it, b }); list.append(b);
      }
    };
    add("이동·동작", paletteItems().filter((c) => !q || c.label.toLowerCase().includes(q)));
    if (found && q) {
      add("일", found.tasks.map((t) => ({ label: `#${t.id} ${t.title}`, hint: [STATE[t.state] || t.state, t.assignee, t.snippet].filter(Boolean).join(" · "), run: () => openTask(t.id) })));
      add("대화", found.chats.map((m) => ({ label: m.text, hint: `${m.actor} · ${hm(m.ts)}`, run: () => openChat(m) })));
      if (!found.tasks.length && !found.chats.length) list.append(el("p", { class: "empty" }, "찾은 일·대화가 없다"));
    }
    if (!rows.length && !list.children.length) list.append(el("p", { class: "empty" }, "맞는 항목이 없다"));
    sel = Math.min(sel, Math.max(0, rows.length - 1)); mark();
  };
  input.addEventListener("input", () => {
    sel = 0; found = null; draw(); clearTimeout(timer);
    const q = input.value.trim(), my = ++palSeq;
    if (!q) return;
    timer = setTimeout(async () => {  // 글자를 멈춘 뒤 한 번만 묻는다
      try { const r = await call("search", { q }); if (my === palSeq) { found = r; draw(); } } catch (e) { if (my === palSeq && !quiet(e)) { found = { tasks: [], chats: [] }; draw(); } }
    }, 250);
  });
  input.addEventListener("keydown", (ev) => {
    if (ev.key === "ArrowDown" || ev.key === "ArrowUp") { ev.preventDefault(); if (rows.length) { sel = (sel + (ev.key === "ArrowDown" ? 1 : rows.length - 1)) % rows.length; mark(); } }
    else if (ev.key === "Enter") { ev.preventDefault(); if (rows[sel]) run(rows[sel].it); }
  });
  openModal(el("div", { class: "dialog palette" }, el("h3", { class: "sr" }, "명령줄"), input, list, el("p", { class: "dim sm" }, "↑↓ 고르기 · Enter 열기 · Esc 닫기")));
  draw(); input.focus();
}
const SHORTCUTS = [["Ctrl+K 또는 /", "명령줄(화면 이동, 일·대화 검색)"], ["?", "단축키 도움말"], ["j / k", "전체 일 목록에서 아래 / 위 일로 이동"], ["Enter", "고른 일 열기"], ["v", "전체 일 보기 바꾸기(목록→흐름→칸반→타임라인)"], ["+ / − / 1 / 0", "흐름 보기 확대 / 축소 / 100% / 화면에 맞춤(Ctrl+휠, 두 손가락도 된다)"], ["Esc", "창 닫기"]];
function showShortcuts() {
  showModal(el("h3", {}, "단축키"), el("dl", { class: "keys" }, SHORTCUTS.map(([k, d]) => [el("dt", { class: "mono" }, k), el("dd", {}, d)]).flat()),
    el("div", { class: "actions" }, el("button", { class: "primary", onclick: closeModal }, "닫기")));
}
let kbRow = -1;
function kbMove(dir) {  // 전체 일 목록(.task) · 흐름 카드(.fl-card)를 j/k로 훑는다. 고른 줄은 .kb로 표시하고 화면 안으로 가져온다
  // 검색 · 거르기로 숨은 줄은 건너뛴다. 접힌 갈래(.fl-band-g[hidden]) 안의 카드는 남긴다: 가면 flowReveal이 편다
  const rows = [...document.querySelectorAll('.view[data-v="tasks"] :is(.task, .fl-card)')].filter((r) => !r.closest("[hidden]:not(.fl-band-g)"));
  if (!rows.length) return;
  rows.forEach((r) => r.classList.remove("kb"));
  kbRow = Math.max(0, Math.min(rows.length - 1, kbRow + dir));
  flowReveal(rows[kbRow]); rows[kbRow].classList.add("kb"); rows[kbRow].scrollIntoView({ block: "nearest" });
}
document.addEventListener("keydown", (ev) => {
  if (!state || $("#app").hidden) return;
  if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === "k") { ev.preventDefault(); if ($("#modal").hidden) openPalette(); else if ($(".palette")) closeModal(); return; }
  if (ev.ctrlKey || ev.metaKey || ev.altKey || !$("#modal").hidden || typing(ev.target)) return;
  if (ev.key === "/") { ev.preventDefault(); openPalette(); }
  else if (ev.key === "?") { ev.preventDefault(); showShortcuts(); }
  else if (view === "tasks" && (ev.key === "j" || ev.key === "k")) { ev.preventDefault(); kbMove(ev.key === "j" ? 1 : -1); }
  else if (view === "tasks" && ev.key === "Enter") {
    const r = document.querySelector('.view[data-v="tasks"] :is(.task, .fl-card).kb .link'); if (r) { ev.preventDefault(); r.click(); }
  } else if (view === "tasks" && taskView === "tree" && ["+", "=", "-", "_", "1", "0"].includes(ev.key)) {
    ev.preventDefault(); if (ev.key === "0") setZoom(null); else if (ev.key === "1") setZoom(1); else zoomBy("+=".includes(ev.key) ? 1.2 : 1 / 1.2);
  } else if (view === "tasks" && ev.key === "v") {
    const order = ["list", "tree", "kanban", "timeline"]; taskView = order[(order.indexOf(taskView) + 1) % order.length];
    try { localStorage.setItem("tr_view", taskView); } catch (e) { /* 무시 */ } kbRow = -1; render();
  }
});
// ---- 프로젝트 요약 보강: 마감·내 일·검토 대기·최근 활동. 줄을 누르면 그 일이 열린다 ----
const dleft = (due) => Math.round((new Date(due) - new Date(today())) / 864e5);  // 마감까지 남은 날(지났으면 음수)
function homeLine(t, when) {  // 줄 1개: 때 · 번호 · 제목 · 담당. 누르면 그 일이 열린다
  return el("li", {}, el("button", { type: "button", class: "rowbtn", onclick: () => openTask(t.id) },
    el("span", {}, when), el("span", { class: "dim id" }, "#" + t.id), el("span", { class: "ttl", title: t.title }, t.title), el("span", { class: "sub" }, t.assignee || "담당 없음")));
}
// ---- 첫 화면 = 업무 대시보드(설계_첫화면_대시보드.md, 2026-11-17 사용자 정정 · 2026-11-18 결재): 내 차례 막대 · [주간][일간] · 진행 상황 · 담당자 · 과거 기록.
// 사람 입력 · 최근 활동은 "기록" 화면, 에이전트 상태는 멤버 목록의 접속 표시에 있다 ----
let decides = [], inputStats = null, weekly = null, decidesGen = 0;  // decidesGen: 결정 요청을 읽을 때마다 올린다. 더 새 읽기가 나갔으면 낡은 응답은 버린다(홈 · 내 일이 같이 쓴다)
let period = (() => { try { return localStorage.getItem("tr_period") === "day" ? "day" : "week"; } catch (e) { return "week"; } })();
const since = () => { const d = new Date(); if (period === "week") d.setDate(d.getDate() - 6); return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`; };
async function loadHomeData() {  // 첫 화면에 들어갈 때와 새 사건이 생겼을 때만 부른다. 반려 횟수는 주간 요약의 기록(7일)에서 센다
  const my = ++decidesGen;
  let got;
  try { got = await Promise.all([call("decides_for"), call("weekly_report", { days: 7 })]); } catch (e) { return; }
  if (my !== decidesGen) return;  // 그사이 더 새 읽기 · 답하기 · 계정 바뀜이 있었다: 낡은 응답이 답한 칸을 되살리지 않게
  [decides, weekly] = got;
  if (state) render();
}
function dropDecide(seq) {  // 답한 결정 요청을 목록에서 바로 뺀다. 이미 나간 읽기가 늦게 와도 되살리지 못하게 세대를 올린다
  decides = decides.filter((d) => d.seq !== seq); decidesGen++;
  if (state) render();
}
function resetUserData() {  // 새로 로그인할 때(앞 계정의 자료가 새 화면에 비치지 않게) 사람마다 다른 자료를 비운다. logout()은 core.js 몫이라 여기서 한다
  decides = []; weekly = null; inputStats = null; decidesGen++; homeActSeq = -1; myRejected = null;
  taskMine.reset(); taskReview.reset();
}
async function loadRecord() {
  try { inputStats = await call("input_stats", { days: 7 }); } catch (e) { return; }
  if (state) render();
}
function setPeriod(p) {
  period = p; try { localStorage.setItem("tr_period", p); } catch (e) { /* 무시 */ }
  render();
}
$("#per-week").addEventListener("click", () => setPeriod("week"));
$("#per-day").addEventListener("click", () => setPeriod("day"));
const DECIDE_FIRST = 4;  // 홈 결정 요청 첫 줄의 칸 수(최종 승인 칸 포함). 넘으면 [모두 보기]로 내 일에서 본다(결정 3 · U-09)
function myReviews(s) {  // 홈 "내 차례" · 레일 숫자에 셀 검토 대기: 리더는 전체, 팀원은 내가 승인하지 않았고 내 제출도 아닌 일만 센다
  if (!s || !s.reviews) return [];
  if (s.me.role === "owner") return s.reviews;
  return s.reviews.filter((r) => r.assignee !== s.me.name && !(r.votes || []).includes(s.me.name));
}
function myTurn(s) {  // 결정할 일이 없으면 약한 글 1줄. 있으면 칸을 나란히 둔다(승인 · 반려는 검토 화면에서 한다). 서버가 오래된 것부터 준다
  const rev = isReviewer() ? myReviews(s) : [], n = decides.length + rev.length;
  if (!n) {
    const first = allowed("mine") && !s.my_tasks.length, canOpen = first && allowed("tasks") && s.tasks.some((t) => t.state === "open");  // 받은 일이 없으면 열린 일을 직접 맡는 길이 다음 행동이다(U-51)
    return [el("p", { class: "none" }, "지금 내 차례인 일이 없다." + (canOpen ? " [전체 일]에서 맡을 일을 고른다. " : first ? " 리더가 배정하면 여기에 보인다." : ""), canOpen ? el("button", { type: "button", class: "b-more", onclick: () => go("tasks") }, "전체 일 열기") : "")];
  }
  const cap = DECIDE_FIRST - (rev.length ? 1 : 0), cut = decides.length > cap;
  return [el("h2", { id: "decide-t" }, `결정 요청 남은 ${n}건`),
    el("ul", { class: "dlist" }, ...(cut ? decides.slice(0, cap) : decides).map(decideRow),
      rev.length ? el("li", {}, el("div", { class: "top-row" }, el("span", { class: "kind" }, "최종 승인"),
        el("button", { type: "button", class: "btn sm primary", onclick: () => go("review") }, "검토 화면 열기")), el("p", { class: "what" }, `검토를 기다리는 제출 ${rev.length}건`)) : ""),
    cut ? el("p", { class: "more" }, allowed("mine") ? el("button", { type: "button", class: "b-more", onclick: () => go("mine") }, `모두 보기 ${decides.length}건`)
      : `앞 ${cap}건만 보인다. 보기 전용에는 내 일 화면이 없다.`) : ""];  // 보기 전용은 [모두 보기]로 갈 내 일이 없다
}
function rejects(from) {  // 기간 안의 반려 {일 번호: {n, reason}}
  const m = new Map();
  for (const r of (weekly && weekly.rejected) || []) if ((r.ts || "").slice(0, 10) >= from) { const v = m.get(r.id) || { n: 0 }; v.n += 1; m.set(r.id, v); }
  return m;
}
const doneIn = (s, from) => s.tasks.filter((t) => t.state === "approved" && (t.done_at || "").slice(0, 10) >= from);
const rejN = (rej, t) => (rej.get(t.id) || { n: 0 }).n;
function whyFlags(t, rej) {  // 걸린 이유 [{text, hot}]. 앞의 것이 더 급하다. hot(빨강 ▲)은 지연만이다: 반려 · 선행 대기 · 정체 · 곧 마감은 아니다(U-06)
  const now = today(), soon = t.due && t.due >= now && dleft(t.due) <= 2;
  return [isLate(t) ? { text: `마감 ${-dleft(t.due)}일 지남`, hot: true } : null, rejN(rej, t) >= 2 ? { text: `반려 ${rejN(rej, t)}회` } : null,
    t.blocked_by.length && t.state !== "submitted" ? { text: "선행 대기 " + ids(t.blocked_by) } : null, t.stale ? { text: "정체(기록 없음)" } : null,
    soon ? { text: t.due === now ? "오늘 마감" : `마감 ${dleft(t.due)}일 남음` } : null].filter(Boolean);
}
const stuckRank = (t, rej) => isLate(t) ? 0 : rejN(rej, t) >= 2 ? 1 : t.blocked_by.length ? 2 : t.stale ? 3 : 4;
const stuckOf = (s, rej) => s.tasks.filter((t) => t.state !== "approved" && whyFlags(t, rej).length).sort((a, b) => stuckRank(a, rej) - stuckRank(b, rej) || a.id - b.id);
const NO_TASKS = "아직 일이 없다. 리더가 전체 일에서 새 일을 만들거나 계획서를 올린다.";  // 홈 · 전체 일(목록 · 칸반 · 타임라인)이 같이 쓴다(U-84)
const noTasks = () => el("p", { class: "dim" }, NO_TASKS + " ",
  el("button", { type: "button", class: "btn", onclick: () => go("tasks") }, "전체 일 열기"));
function decideRow(m) {
  return el("li", {}, el("div", { class: "top-row" }, el("span", { class: "kind" }, "결정 요청"),
    m.task != null ? el("button", { type: "button", class: "tbtn", onclick: () => openTask(m.task) }, `일 #${m.task}`) : el("button", { type: "button", class: "tbtn", onclick: () => openChat(m) }, "대화에서 보기")),
    el("p", { class: "what", title: m.text }, m.text), el("p", { class: "detail" }, `${m.actor} · ${time(m.ts)}` + (m.channel && m.channel.startsWith("dm:") ? " · 1:1 대화" : m.channel ? ` · ${m.channel}` : "")),
    peerNote(m), answerBtns(m));
}
// ---- 업무 대시보드 = 팀원 카드(2026-11-19 사용자 결정 "E 팀원 카드"): 지표 줄 · 팀원 카드 · 지금 볼 일 · 최근 완료를 한 화면에 ----
const pct = (a, b) => (b ? Math.round((a * 100) / b) : 0);
const SLOTS = [["오전", 0, 12], ["오후", 12, 18], ["저녁", 18, 24]];  // 일간 보기의 시간 칸
function teamData(s, from, rej) {  // 대시보드 계산. 그리기는 하지 않는다
  const day = period === "day", done = doneIn(s, from), open = s.tasks.filter((t) => t.state !== "approved");
  const bins = day ? SLOTS.map(([name, a, b]) => [name, (t) => { const h = +t.done_at.slice(11, 13); return h >= a && h < b; }])
    : [...Array(7)].map((_, i) => { const d = new Date(); d.setDate(d.getDate() - 6 + i); const k = `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`; return [k.slice(5), (t) => t.done_at.startsWith(k), "일월화수목금토"[d.getDay()]]; });
  const rows = s.members.filter((m) => m.role !== "viewer" && !m.revoked).map((m) => {
    const mine = open.filter((t) => t.assignee === m.name), fin = done.filter((t) => t.assignee === m.name);
    return { m, p: m.name, d: fin.length, todo: mine.filter((t) => ["assigned", "rejected"].includes(t.state)).length, run: mine.filter((t) => t.state === "claimed").length,
      rev: mine.filter((t) => t.state === "submitted").length, tot: fin.length + mine.length, late: mine.filter(isLate).length, rate: pct(fin.length, fin.length + mine.length), by: bins.map(([, f]) => fin.filter(f).length) };
  }).sort((a, b) => b.d - a.d || a.p.localeCompare(b.p));
  const rev = isReviewer() ? s.reviews : [], stuck = stuckOf(s, rej).filter((t) => !rev.some((r) => r.id === t.id));  // 같은 일을 두 줄로 보이지 않는다
  return { day, done, open, rows, rev, stuck, bins: bins.map(([k]) => k), heads: bins.map(([k, , wd], i) => (day ? [k, ""] : [wd, i === 6 ? "오늘" : k])), word: day ? "오늘" : "최근 7일" };
}
function focusRow(why, hot, t, onclick) {  // 지금 볼 일 1줄: 이유 · 번호 · 제목 · 담당. 지연은 ▲를 붙인다
  return el("li", {}, el("button", { type: "button", class: "rowbtn", onclick }, el("span", { class: hot ? "late" : "" }, (hot ? "▲ " : "") + why), el("span", { class: "dim id" }, "#" + t.id),
    el("span", { class: "ttl", title: t.title }, t.title), el("span", { class: "sub" }, t.assignee || "")));
}
function kpiRow(d, s) {  // 지표 줄: 진척률 · 완료 · 진행 중 · 검토 대기 · 지연(지연이 있으면 첫 일로 가는 단추)
  const li = (cls, k, v, note) => el("li", { class: cls }, el("span", { class: "k" }, k), el("span", { class: "v" }, String(v)), el("span", { class: "d", title: note }, note));
  const late = d.open.filter(isLate);
  return [li("lead", `진척률 (${d.word})`, `${pct(d.done.length, d.done.length + d.open.length)}%`, `완료 ${d.done.length} / 전체 ${d.done.length + d.open.length}건`),
    li("s-done", `${d.word} 완료`, d.done.length, d.day ? "오늘 승인된 일" : "최근 7일에 승인된 일"),
    li("s-doing", "진행 중", d.open.filter((t) => t.state === "claimed").length, "시작했고 아직 끝나지 않은 일"),
    li("s-review", "검토 대기", s.reviews.length, "검토를 기다리는 제출"),
    late.length ? el("li", { class: "is-late" }, el("button", { type: "button", "aria-label": `지연 ${late.length}건, 일 화면에서 보기`, onclick: () => { taskWho = ""; taskFilter = "late"; go("tasks"); render(); } },
      el("span", { class: "k" }, "지연"), el("span", { class: "v late" }, el("span", { class: "tri" }, "▲"), String(late.length)), el("span", { class: "d" }, `#${late[0].id} ${late[0].title}`)))
      : li("", "지연", 0, "지연된 일이 없다.")];
}
const USAGE_NOTE = "추정 비용은 이 팀원 PC의 벗이 무인 도우미 실행에서 센 값이다. 직접 연 에이전트 대화는 빠진다. 실제 청구서와 다를 수 있다.";
function usageText(rows) {  // 멤버 1명의 사용량 카드 글(순수 함수). rows: 그 멤버의 /api/state usage 행(기기마다 1줄). 설계 3.5절 4가지 꼴
  if (!rows || !rows.length) return "사용량 보고 없음";
  const runs = rows.reduce((n, r) => n + r.runs, 0), key = rows.filter((r) => r.mode === "key"), n = `무인 도우미 실행 ${runs}번`, other = rows.length - key.length;
  if (!key.length) return `${n} · 비용 모름(구독 요금제)`;
  const usd = key.reduce((x, r) => x + r.usd, 0).toFixed(2), from = key.map((r) => r.period).sort()[0].slice(5), at = key.map((r) => r.received).sort().pop();
  return `${n} · 추정 비용 ${usd}달러${other ? ` + 모름(기기 ${other}대)` : ""} (${from}부터 · ${at.slice(5, 10)} ${at.slice(11, 16)} 받음)`;
}
const usageRows = (s, name) => (s.usage || []).filter((u) => u.member === name);
const memberQuiet = (r) => r.by.every((v) => !v);  // 이 기간에 완료가 하나도 없는 팀원: 요일 칸 대신 한 줄 요약을 보인다
const roleNote = (m, me) => [m.role === "owner" ? "리더" : "", m.name === me.name ? "나" : ""].filter(Boolean).join(" · ");  // 배지가 아니라 이름 옆 글자다(U-67)
function memberCards(d, s) {  // 팀원마다 줄 1개: 진척률 · 할 일 · 진행 · 검토 · 지연 + 기간 칸별 완료 막대(눈금은 ledger-head가 같이 쓴다)
  if (!d.rows.length) return [el("li", { class: "dim sm" }, "일을 맡을 멤버가 없다.")];
  const top = Math.max(1, ...d.rows.flatMap((r) => r.by)), last = d.bins.length - 1;
  return d.rows.map((r) => {
    const live = liveMark(s, r.m), on = live.classList.contains("on");
    const cell = (v, i) => { const h = el("span", {}); h.style.height = Math.round((v * 100) / top) + "%"; return el("span", { class: "day" + (i === last ? " today" : ""), "aria-hidden": "true" }, el("span", {}, String(v)), el("span", { class: "col" }, h), el("span", { class: "dn" }, d.heads[i][0])); };
    const pick = () => { taskWho = r.p; taskFilter = "all"; go("tasks"); $("#who-all").focus(); };  // 그 팀원의 일만 보는 전체 일로 간다. 초점은 [모두 보기]로(3.1절)
    return el("li", {}, el("button", { type: "button", class: "member", onclick: pick, "aria-label": `${r.p}${roleNote(r.m, s.me) ? ` (${roleNote(r.m, s.me)})` : ""}: 맡은 일 보기. 진척률 ${r.rate}%, ${d.word} 완료 ${r.d} / 맡은 일 ${r.tot}, 할 일 ${r.todo}, 진행 중 ${r.run}, 검토 대기 ${r.rev}${r.late ? `, 지연 ${r.late}` : ""}` },
      el("span", { class: "who" },
        el("span", { class: "name", title: r.p }, r.p, roleNote(r.m, s.me) ? el("small", {}, " " + roleNote(r.m, s.me)) : ""), el("span", { class: "presence" + (on ? " on" : "") }, el("i", {}), live.title),
        el("span", { class: "pct" }, r.rate + "%"), el("span", { class: "bar" }, (() => { const f = el("span", {}); f.style.width = r.rate + "%"; return f; })()),
        el("span", { class: "done" }, `${d.word} 완료 ${r.d} / 맡은 일 ${r.tot}`),
        el("span", { class: "counts" }, el("span", {}, `할 일 ${r.todo}`), el("span", { class: r.run ? "c-doing" : "" }, `진행 중 ${r.run}`), el("span", { class: r.rev ? "c-review" : "" }, `검토 대기 ${r.rev}`),
          r.late ? el("span", { class: "late" }, `▲ 지연 ${r.late}`) : ""),
        usageRows(s, r.p).length ? el("span", { class: "usage", title: USAGE_NOTE }, usageText(usageRows(s, r.p))) : ""),  // 보고가 없으면 줄을 그리지 않는다(U-116: "사용량 보고 없음"이 카드마다 반복됐다)
      ...(memberQuiet(r) ? [el("span", { class: "quiet", "aria-hidden": "true" }, "이 기간 완료한 일이 없다")] : r.by.map(cell))));
  });
}
const WATCH_ROWS = 4;  // 한 화면에 들도록 지금 볼 일은 4줄까지. 나머지는 전체 일에서 본다
function watchItems(d, s, rej) {  // "지금 볼 일" 줄 자료(계산만). hot 은 지연일 때만 참이다: 검토 대기가 지연과 같은 빨강 ▲로 읽히지 않게(U-06)
  return [...d.rev.map((r) => ({ why: "검토 대기", hot: isLate(s.tasks.find((t) => t.id === r.id) || r), t: { ...r, assignee: r.assignee || "" }, review: true })),
    ...d.stuck.map((t) => { const f = whyFlags(t, rej)[0]; return { why: f.text, hot: !!f.hot, t, review: false }; })];
}
function watchRows(d, s, rej) {
  if (!s.tasks.length) return [el("li", { class: "dim" }, noTasks())];
  const rows = watchItems(d, s, rej).map((x) => focusRow(x.why, x.hot, x.t, x.review ? () => { taskReview.pick(x.t.id); go("review"); } : () => openTask(x.t.id)));  // 검토 줄은 그 제출을 골라 둔 채 검토로 간다(U-27)
  if (!rows.length) return [el("li", { class: "dim" }, "막히거나 기다리는 일이 없다.")];
  return [...rows.slice(0, WATCH_ROWS), rows.length > WATCH_ROWS ? el("li", {}, el("button", { type: "button", class: "b-more", onclick: () => go("tasks") }, `${rows.length - WATCH_ROWS}건 더 · 전체 일`)) : ""];
}
const recentRows = (d) => d.done.length ? d.done.sort(byKey("done_at", true)).slice(0, WATCH_ROWS).map((t) => homeLine(t, d.day ? hm(t.done_at) : t.done_at.slice(5, 10)))
  : [el("li", { class: "dim" }, `${d.word} 완료한 일이 없다.`)];
function peerNote(m) {  // S17a (f): 에이전트끼리 먼저 물은 대화를 결정 칸에 같이 보인다
  if (m.peer === "none") return el("p", { class: "warn sm" }, "에이전트끼리 묻지 않음(물을 담당이 없다고 했다)");
  if (m.peer === "brake") return el("p", { class: "warn sm" }, "연쇄 한도로 에이전트끼리 묻지 못함");
  if (typeof m.peer !== "number") return "";
  if (m.peer_dm) return el("p", { class: "dim sm" }, `에이전트끼리 1:1 대화로 먼저 물음 (글 #${m.peer}, 내용은 두 사람만 본다)`);
  return el("details", { class: "sm" }, el("summary", {}, `에이전트끼리 먼저 물음 (글 #${m.peer})`),
    el("p", {}, "질문: " + (m.peer_ask || "")),
    ...(m.peer_answer || []).map((a) => el("p", {}, `${a.actor}의 답: ${a.text}`)),
    (m.peer_answer || []).length ? "" : el("p", { class: "dim" }, "30분 동안 답이 없었다"));
}
const byKey = (k, desc = false) => (a, b) => ((a[k] || "￿").localeCompare(b[k] || "￿")) * (desc ? -1 : 1);
function inputTable() {  // "기록" 화면: 사람 입력 횟수(서버 기록으로 센 화면 조작, 설계 G5 5절)
  if (!inputStats) return [el("p", { class: "dim" }, "불러오는 중...")];
  const th = (t) => el("th", { scope: "col" }, t), td = (t) => el("td", { class: "mono" }, String(t));
  const busy = inputStats.tasks.filter((x) => x.total).sort((a, b) => b.total - a.total).slice(0, 10);
  return [el("table", { class: "itab" }, el("thead", {}, el("tr", {}, th("날"), th("결정 답"), th("최종 승인 · 반려"), th("그 밖"), th("사람 합계"), th("에이전트 쓰기"))),
    el("tbody", {}, inputStats.days.map((d) => el("tr", { class: d.day === today() ? "today" : "" }, el("td", { class: "mono" }, d.day.slice(5)), td(d.decide), td(d.review), td(d.other), el("td", { class: "mono b" }, String(d.total)), td(d.agent))))),
    el("p", { class: "rec-note" }, `1차 통과를 받은 제출의 사람 판정(7일): 최종 승인 ${inputStats.first.approved} · 최종 반려 ${inputStats.first.rejected}. 만들기 · 배정은 빼고 센다.`),
    busy.length ? el("h3", { class: "gh" }, "사람 입력이 많은 일") : "", ...busy.map((x) => el("p", { class: "sm" }, `#${x.id} ${x.title || ""} · 사람 입력 ${x.total}`))];
}

let homeActSeq = -1;
// 반려 이유(사람의 반려 · 에이전트의 1차 반려 · 최종 검토 반려). 통과 · 승인 · 다른 사건은 빈 글이다
const rejectWhy = (e) => (e.kind === "review_decide" ? e.data.state === "rejected" : (e.kind === "review_first" || e.kind === "review_final") && e.data.verdict === "reject") ? e.data.reason || "" : "";
async function loadHomeActivity() {  // 첫 화면 · 기록 화면에서 갱신마다 부른다. 새 기록이 있을 때만 대시보드 자료를 다시 읽고 최근 활동 30건을 그린다
  if ((view !== "home" && view !== "record") || !state) return;
  try {
    const rows = (await call("activity", { limit: 30 })).slice().reverse();
    const top = rows.length ? rows[0].seq : 0;
    if (top === homeActSeq) return;
    homeActSeq = top;
    if (view === "home") loadHomeData(); else loadRecord();
    const title = (e) => e.data.title || ((state.tasks.find((t) => t.id === e.data.task) || {}).title) || "";
    const lanes = []; let day = "";  // 날짜 줄 + 사건 줄(가운데 시각). 사람 화면에서 한 일은 왼쪽, 에이전트 · 시스템이 한 일은 오른쪽(시안 log.html)
    for (const e of rows) {
      if (e.ts.slice(0, 10) !== day) { day = e.ts.slice(0, 10); lanes.push(el("li", { class: "day" }, el("span", {}, day.slice(5)))); }
      const human = e.via === "session", t = title(e), no = e.data.task, why = rejectWhy(e);  // 반려는 이유를 붙인다(U-29)
      lanes.push(el("li", { class: "ev " + (human ? "human" : "agent") }, el("div", { class: "tm" }, el("b", {}, hm(e.ts))),
        el("div", { class: "card" }, el("span", { class: "tag" }, human ? "(사람) " : "(에이전트) "), el("span", { class: "w" }, e.actor), " ", el("span", { class: "k" }, evName(e)),
          no != null && state.tasks.some((x) => x.id === no) ? [" ", el("button", { type: "button", class: "tbtn", onclick: () => openTask(no) }, "#" + no)] : "", t ? " · " + t : "", why ? ` · 이유: ${why}` : "")));
    }
    $("#home-act").replaceChildren(...(lanes.length ? lanes : [el("li", { class: "none" }, "아직 활동이 없다.")]));
  } catch (e) { /* 요약의 보조 정보라 조용히 넘어간다 */ }
}

// 휴대폰에서는 레일이 하단 탭이 되므로, 레일 아래 묶음(연결·비밀번호·내 정보·나가기)은 머리줄의 내 정보 시트로 옮긴다
const phone = matchMedia("(max-width:760px)");
const placeFoot = () => { const f = $("#rail-foot"); if (phone.matches) $("#stage").querySelector(".top").after(f); else { $("#rail-aside").append(f); $("#app").classList.remove("me-open"); $("#me-btn").setAttribute("aria-expanded", "false"); } };
// A. 접근 순서: 휴대폰에서는 레일(하단 탭)을 DOM 맨 뒤로 옮겨, Tab 순서가 화면 위에서 아래가 되게 한다
const placeRail = () => { const r = $("#rail-aside"), sh = $(".shell"); if (phone.matches) sh.append(r); else sh.prepend(r); };
// [더 보기](계약 5 · U-10): 휴대폰 하단 탭에는 역할에 맞는 앞 4개(보기 전용은 [내 일]이 숨어 3개)만 두고, 나머지 단추는 #rail-more-menu 로 옮긴다. 숫자 합 · 현재 위치 표시는 [더 보기]에 하지 않는다
const railBtns = [...document.querySelectorAll("#rail > [data-v]")], TAB_VIEWS = new Set(["home", "mine", "tasks", "chat"]);  // 레일 마크업의 앞 4개가 TAB_VIEWS 라서, 데스크톱으로 돌아올 때 [더 보기] 앞에 차례대로 붙이면 원래 순서가 된다
function syncMore() {
  const more = $("#rail-more"), menu = $("#rail-more-menu");
  const canPop = "showPopover" in menu;
  menu.hidden = !canPop;  // 팝오버를 모르는 브라우저는 popover 속성만으로 안 숨는다. 단추도 옮기지 않는다
  for (const b of railBtns) {
    const inMenu = canPop && phone.matches && !TAB_VIEWS.has(b.dataset.v);
    if (inMenu === (b.parentNode === menu)) continue;
    if (inMenu) { menu.append(b); b.setAttribute("role", "menuitem"); } else { more.before(b); b.removeAttribute("role"); }
  }
  more.hidden = !phone.matches || [...menu.children].every((b) => b.hidden);  // 메뉴 안이 비면 [더 보기]도 없다
  if (more.hidden) closeMore();
}
const moreItems = () => [...$("#rail-more-menu").children].filter((b) => !b.hidden);
$("#rail-more-menu").addEventListener("toggle", (ev) => { if (ev.newState === "open") { const f = moreItems()[0]; if (f) f.focus(); } });
$("#rail-more-menu").addEventListener("keydown", (ev) => {  // role=menu 약속: ↑ ↓ Home End 이동, Esc 로 닫고 [더 보기]로 초점 복귀
  const b = moreItems(), i = b.indexOf(document.activeElement);
  if (ev.key === "Escape") { ev.preventDefault(); closeMore(); $("#rail-more").focus(); return; }
  const to = ev.key === "ArrowDown" ? (i + 1) % b.length : ev.key === "ArrowUp" ? (i + b.length - 1) % b.length : ev.key === "Home" ? 0 : ev.key === "End" ? b.length - 1 : -1;
  if (to >= 0 && b.length) { ev.preventDefault(); b[to].focus(); }
});
function closeMore() { try { $("#rail-more-menu").hidePopover(); } catch (e) { /* 이미 닫혀 있으면 던진다 */ } }
phone.addEventListener("change", () => { placeFoot(); placeRail(); syncMore(); navLabels(); });
const focusTitle = () => $("#page-h").focus({ preventScroll: true });  // 화면이 바뀌면 화면 제목으로 포커스를 옮겨 스크린 리더가 읽게 한다
$("#skip").addEventListener("click", (ev) => { ev.preventDefault(); (view === "talk" ? $("#tk-main") : $("#main")).focus(); });

function render() {
  const s = state, me = s.me, owner = me.role === "owner", worker = owner || me.role === "member";
  $("#ver").textContent = s.version ? "v" + s.version : "";
  $("#me-name").textContent = me.name; $("#avatar").textContent = me.name.slice(0, 1); $("#me-ini").textContent = me.name.slice(0, 1);
  $("#me-role").textContent = owner ? "리더" : me.role === "member" ? (me.can_review ? "팀원 · 검토자" : "팀원") : "보기 전용";
  const reviewer = isReviewer();
  for (const id of ["#new-task", "#plan-btn"]) $(id).hidden = !owner;
  $("#qr-btn").hidden = !s.tablet_url;  // 눌러도 안내만 나오는 막다른 단추는 숨긴다(U-116)
  $("#new-task").disabled = actBusy("new-task");  // 만드는 동안 한 번 더 누르지 못하게(U-03)
  $("#review-box").hidden = !reviewer;
  for (const b of document.querySelectorAll('#rail [data-v="review"]')) b.hidden = !reviewer;
  for (const b of document.querySelectorAll('#rail [data-v="log"], #rail [data-v="manage"]')) b.hidden = !owner;
  for (const b of document.querySelectorAll('#rail [data-v="files"]')) b.hidden = !hasFiles();
  drawFilesBox(s);
  for (const b of document.querySelectorAll('#rail [data-v="connect"]')) b.hidden = !allowed("connect");
  if (owner) drawManage(s);
  $("#mine-box").hidden = !worker; $('#rail [data-v="mine"]').hidden = !worker;  // 보기 전용은 맡은 일이 없다
  if (!allowed(view)) setView("home");
  markRail(); syncMore();
  if (taskFilter === "mine" && !worker) taskFilter = "all";
  for (const [k, n] of [["review", myReviews(s).length], ["mine", s.my_tasks.length]]) { const b = $(`[data-nb="${k}"]`); b.hidden = !n; b.textContent = n; }

  const urgent = s.chat.filter((m) => m.urgent).slice(-1);  // 가장 최근 긴급 공지 하나
  $("#notice-box").hidden = !urgent.length;
  setIf("notice", urgent, () => urgent.map((m) => el("div", { class: "notice-i" }, el("span", { class: "tagm" }, "긴급"),
    el("strong", {}, m.text), el("span", { class: "m" }, `${m.actor} · ${hm(m.ts)}`))));

  const from = since(), rej = rejects(from), tkey = [s.tasks.map((t) => [t.id, t.state, t.due, t.assignee, t.done_at, t.blocked_by, t.stale]), from, today()];
  $("#per-week").setAttribute("aria-pressed", String(period === "week")); $("#per-day").setAttribute("aria-pressed", String(period === "day"));
  $("#per-range").textContent = period === "day" ? "오늘 " + today().slice(5) : `${from.slice(5)} – ${today().slice(5)}`;
  setIf("my-turn", [decides, s.reviews.map((r) => [r.id, r.votes, r.need]), reviewer, [...actKeys], offline], () => myTurn(s));
  let td = null; const team = () => td || (td = teamData(s, from, rej));  // 다시 그릴 칸이 있을 때만 한 번 계산한다
  const rkey = [tkey, s.reviews.map((r) => r.id), reviewer, weekly && weekly.rejected];
  setIf("home-kpi", rkey, () => kpiRow(team(), s));
  // 키에는 접속 여부만 넣는다: agents의 마지막 시각까지 넣으면 1분마다 다시 그린다
  const whoKey = [tkey, s.members.map((m) => [m.name, m.role, m.revoked]), (s.agents || []).map((a) => [a.member, a.online]), s.usage];
  setIf("home-who", whoKey, () => memberCards(team(), s));
  setIf("ledger-head", [tkey, period], () => [el("h2", { id: "who-h", class: "t" }, "팀원별 실적", el("small", {}, `숫자는 ${period === "day" ? "시간 칸" : "요일"}별 완료한 일 수`)),
    ...team().heads.map(([a, b], i, all) => el("div", { class: "d" + (i === all.length - 1 ? " today" : ""), "aria-hidden": "true" }, a, b ? el("br") : "", b))]);
  $(".ledger").classList.toggle("quiet", team().rows.length > 0 && team().rows.every(memberQuiet));  // 모두 조용하면 요일 눈금 · 오늘 틀도 접는다(CSS)
  $(".ledger").style.setProperty("--n", team().bins.length);  // 칸 수(주간 7 · 일간 3)는 CSS 변수로 알려 준다. 인라인 style 속성이 아니라 CSSOM이다
  setIf("home-watch", rkey, () => watchRows(team(), s, rej));
  setIf("home-past", [tkey], () => recentRows(team()));
  setIf("home-inputs", [inputStats], () => inputTable());
  $("#tasks-n").textContent = `${s.tasks.length}건`;
  if (worker) taskMine.draw(s);

  const workers = s.members.filter((m) => m.role !== "viewer").map((m) => m.name);
  // ⋯ 메뉴: 칸반 끌기의 키보드 길로 [맡기] · [승인으로 보내기]를 둔다(U-117). 항목이 [상세 보기] 하나뿐이면 메뉴를 그리지 않는다(U-105)
  const canClaim = (t) => worker && startable(t) && (t.state === "open" || (t.assignee === me.name && ["assigned", "rejected"].includes(t.state)));
  const taskMenu = (t, board = false) => {  // [맡기] · [승인으로 보내기]는 칸반 카드에만 둔다. 목록 · 흐름은 밖의 [맡기] 단추가 있다
    const items = [...(board && canClaim(t) ? [{ text: "맡기", fn: () => kbDrop(t, "진행 중") }] : []),
      ...(board && t.state === "submitted" && isReviewer() ? [{ text: "승인으로 보내기", fn: () => kbDrop(t, "완료") }] : []),
      ...(owner && ["assigned", "claimed", "rejected"].includes(t.state) ? [{ text: "담당 변경", fn: () => askAssign(t, workers) }] : []),
      ...(owner ? [{ text: "지우기", danger: true, fn: () => askDelete(t) }] : [])];
    return items.length ? moreMenu(`#${t.id} 더 보기`, [{ text: "상세 보기", fn: () => showDetail(t) }, ...items]) : "";
  };
  const mainActs = (t) => [  // 주 동작(맡기 · 배정)만 밖에 둔다. 나머지는 ⋯ 메뉴에 둔다. 목록 줄과 흐름 카드가 같이 쓴다
    worker && (t.state === "open" || (t.assignee === me.name && ["assigned", "rejected"].includes(t.state))) ? claim(t) : "",
    owner && t.state === "open" ? el("button", { class: "sm-b", disabled: actBusy("assign:" + t.id), "aria-label": `배정 #${t.id} ${t.title}`, onclick: () => askAssign(t, workers) }, "배정") : ""];
  const rowFor = (t) => taskRow(t, [...mainActs(t), taskMenu(t)], [t.state === "submitted" && t.submitted_at ? `${hm(t.submitted_at)} 제출` : ""]);
  for (const v of ["tree", "list", "kanban", "timeline"]) $("#view-" + v).setAttribute("aria-pressed", taskView === v);
  const scoped = taskWho ? s.tasks.filter((t) => t.assignee === taskWho) : s.tasks;  // 홈 팀원 카드로 건 "그 팀원의 일만 보기". 상태 칩의 숫자도 이 기준이다(3.1절 7)
  const pick = (FILTERS.find((f) => f[0] === taskFilter) || FILTERS[0])[2], fl = scoped.filter((t) => pick(t, me.name));
  const counts = FILTERS.map((f) => scoped.filter((t) => f[2](t, me.name)).length);
  setIf("who-line", [taskWho], () => (taskWho ? [el("span", {}, josa(taskWho, "이", "가") + " 맡은 일만 보는 중"),
    el("button", { id: "who-all", type: "button", class: "sm-b", onclick: () => { taskWho = ""; render(); $("#t-chips button").focus(); } }, "모두 보기")] : []));
  $("#who-line").hidden = !taskWho;
  setIf("t-chips", [counts, taskFilter, worker], () => FILTERS.map((f, i) => [f, i]).filter(([f]) => f[0] !== "mine" || worker).map(([f, i]) =>
    el("button", { type: "button", class: [f[3] === "aux" ? "aux" : "", HOT.includes(f[0]) && counts[i] ? "hot" : ""].join(" ").trim() || false, "aria-pressed": String(taskFilter === f[0]), title: f[0] === "start" ? "지금 시작할 수 있는 일" : false, onclick: () => { taskFilter = f[0]; if (f[0] === "all") taskWho = ""; render(); } },
      f[0] === "late" ? el("span", { class: "mk" }, "▲") : "", f[1], el("span", { class: "n" }, String(counts[i])))));
  setIf("tasks", [s.tasks, workers, me, taskView, taskFilter, taskWho, panelId, flowAll, flowSel, [...actKeys]], () => {
    if (!s.tasks.length) return empty(NO_TASKS);
    if (taskView === "timeline") return timelineView({ ...s, tasks: fl });
    if (!fl.length) return empty("이 조건에 맞는 일이 없다");
    if (taskView === "kanban") return [worker ? el("p", { class: "dim sm kb-hint kb-drag" }, "카드를 끌어서 옮길 수 있다: 대기→진행 중(맡기), 검토 대기→완료(승인) 또는 대기(반려). 단추와 메뉴도 그대로 쓸 수 있다.") : el("p", { class: "dim sm kb-hint" }, "보기만 한다. 카드를 눌러 상세를 본다."), el("div", { class: "kanban" }, KANBAN.map(([name, states]) => {
      const col = fl.filter((t) => states.includes(t.state));
      const colEl = el("section", { class: "kb-col", "aria-label": name,
        ondragover: (ev) => { ev.preventDefault(); colEl.classList.add("drop"); }, ondragleave: () => colEl.classList.remove("drop"),
        ondrop: (ev) => { ev.preventDefault(); colEl.classList.remove("drop"); const t = state.tasks.find((x) => String(x.id) === ev.dataTransfer.getData("text/plain")); if (t) kbDrop(t, name); } },
        el("h3", {}, name, el("span", { class: "mono dim" }, " " + col.length)),
        col.length ? col.map((t) => el("div", { class: "kb-card", draggable: worker && DRAGGABLE.includes(t.state) ? "true" : false,
          ondragstart: (ev) => { ev.dataTransfer.setData("text/plain", String(t.id)); ev.dataTransfer.effectAllowed = "move"; ev.currentTarget.classList.add("dragging"); },
          ondragend: (ev) => ev.currentTarget.classList.remove("dragging") }, el("div", { class: "kb-top" }, el("div", {}, el("span", { class: "mono dim" }, "#" + t.id + " "),
          el("button", { type: "button", class: "link", title: t.title, onclick: () => showDetail(t) }, t.title)), taskMenu(t, true)),
          el("div", { class: "kb-m" }, ...dots(startable(t) ? flag("시작 가능", "go") : "", t.assignee ? (t.assignee === me.name ? "나" : t.assignee) : "담당 없음", dueFlag(t), t.blocked_by.length ? flag(["선행 대기 ", ...depLinks(t.blocked_by)]) : "")))) : el("p", { class: "dim sm" }, "없음"));
      return colEl;
    }))];
    if (taskView === "tree") return flowView(fl, s.tasks, me.name, taskMenu, mainActs);
    return GROUPS.flatMap(([name, sts]) => {  // 목록: 상태별로 묶는다. 같은 일은 한 번만 나온다
      const g = fl.filter((t) => sts.includes(t.state));
      return g.length ? [el("h3", { class: "gh" }, name, el("span", { class: "mono" }, String(g.length))), el("div", { class: "lst" }, g.map(rowFor))] : [];
    });
  });

  drawPanel();
  taskReview.draw(s);

  drawChat(s);

  drawMembers(s);
  const mineRow = s.members.find((m) => m.name === me.name);
  const needPw = !!mineRow && !mineRow.has_password && me.role !== "viewer";  // 보기 전용은 토큰으로 들어온다: 없는 비밀번호를 정하라고 하지 않는다(U-21)
  $("#pw-banner").hidden = !needPw; $("#pw-banner-btn").hidden = me.via !== "session"; $("#pw-banner-text").textContent = me.via === "session" ? "" : pwHelp(); $("#avatar").classList.toggle("dot", needPw); $("#me-btn").classList.toggle("needpw", needPw); $("#me-btn").title = needPw ? "내 정보 · 비밀번호를 정해야 한다" : "내 정보";
  let seenVer = ""; try { seenVer = localStorage.getItem("tr_ver_seen") || ""; } catch (e) { /* 무시 */ }
  $("#ver-banner").hidden = !(owner && s.latest && s.latest !== seenVer);  // 새 버전은 리더에게만, 닫으면 그 버전은 다시 안 띄운다
  $("#ver-text").textContent = s.latest ? `새 버전이 올라왔다: v${s.latest}(지금 v${s.version}). 리더 PC의 벗을 새로 받아 바꾼다.` : "";
}

// 처음 화면 복원(tr_talk=1)은 hist에 쌓지 않는다: 뒤로는 비활성
let busy = false, talkInit = false;
let offline = false, lastOkAt = "", myRejected = null;  // offline: 서버에 닿지 않는 동안 참(U-31). myRejected: {who, ids} 지난 갱신의 내 반려 일(U-12)

function setOffline(on) {  // 끊기면 머리줄 아래에 띠를 띄우고, 승인 · 답하기 단추는 그리는 쪽이 offline 을 보고 끈다(U-31)
  if (on === offline) return;
  offline = on;
  const old = $("#net-band"); if (old) old.remove();
  if (on) $("#main").before(el("p", { id: "net-band", class: "net-band", role: "alert" }, `연결이 끊겼다. 마지막 갱신 ${lastOkAt || "—"}. 보이는 자료는 낡았을 수 있다. 승인 · 답하기는 연결이 돌아오면 쓴다.`));
  if (state) render();
}
function noteRejected(s) {  // 내 일이 반려로 바뀌면 알림 1줄(U-12). 처음 읽을 때와 다른 사람으로 로그인했을 때는 알리지 않는다
  const now = (s.my_tasks || []).filter((t) => t.state === "rejected").map((t) => t.id);
  if (myRejected && myRejected.who === s.me.name) for (const id of now) if (!myRejected.ids.includes(id)) notify(`#${id} 일이 반려됐다. 내 일에서 이유를 본다`);
  myRejected = { who: s.me.name, ids: now };
}

async function refresh() {
  if (!token || busy) return;
  busy = true;
  try {
    const fresh = !state;  // state 가 없다 = 처음이거나 로그아웃한 뒤: 앞 계정의 자료를 비우고 시작한다
    const sent = token, got = await api("/api/state");
    if (token !== sent) return;  // 요청 중에 로그아웃 · 계정 전환이 있었다: 앞 계정의 응답으로 화면을 되살리지 않는다
    state = got;
    if (fresh) resetUserData();
    $("#login").hidden = true; $("#app").hidden = false;
    lastOkAt = new Date().toLocaleTimeString("ko-KR", { hour12: false, hour: "2-digit", minute: "2-digit" }); setOffline(false); noteRejected(state);
    render(); if (fresh) { navLabels(); focusTitle(); }  // 새로 고침 · 로그인 뒤 머리줄 이름과 초점(U-53 · U-55)
    // 내 일(briefing · my_asks · mentions)은 5초마다 읽지 않는다: 보기를 열 때와 답한 뒤만(설계 7.1)
    if (view === "log") loadLog(); loadHomeActivity(); loadConnect();  // 연결 요청은 기다리지 않는다: busy가 연결 응답에 묶이지 않게
    const picked = !!startView;  // 주소로 첫 화면을 골랐으면(앱 창의 [프로젝트 화면에서 보기]) 대화형 복원을 건너뛴다
    if (startView) { if (isView(startView) && allowed(startView)) setView(startView); startView = null; }
    let talkErr;
    if (typeof talk !== "undefined") { if (!talkInit) { talkInit = true; try { if (!picked && localStorage.getItem("tr_talk") === "1") { setView("talk"); render(); } } catch (e) { /* 무시 */ } } else talkErr = await talk.update(); }
    setStatus((talkErr ? "대화를 불러오지 못했다 · " : "연결됨 · 갱신 ") + new Date().toLocaleTimeString("ko-KR", { hour12: false, hour: "2-digit", minute: "2-digit" }), !talkErr); $("#status").title = talkErr ? talkErr.message : ""; $(".live").classList.remove("off"); $("#me-dot").classList.remove("off");
  } catch (e) { if (!quiet(e)) showFail(e); }
  finally { busy = false; }
}
// 갱신 실패의 이유를 나눠 보인다(A2): DB 잠금 503을 터널 끊김으로 오해하지 않게 한다. 자세한 문구는 title에 둔다
let linkOk = true;
function setStatus(text, ok) {  // 연결 상태 글. 연결됨에서 벗어나거나 돌아올 때만 낭독한다. 갱신 시각은 읽지 않는다(U-94)
  $("#status").textContent = text;
  if (ok !== linkOk) { linkOk = ok; $("#live").textContent = ok ? "연결이 돌아왔다" : text; }
}
function showFail(e) {
  setStatus(e.net ? "연결 끊김" : e.status === 503 ? "서버가 처리 중" : e.status >= 500 ? "프로젝트 서버 오류 " + e.status : e.status ? "요청 거부 " + e.status : "화면 오류(콘솔 확인)", false);
  $("#status").title = e.message;
  setOffline(!!e.net);
  if (!$("#login").hidden) $("#login-err").textContent = e.message;  // 로그인 화면이 보이는 동안의 실패(서버 오류 · 끊김)는 그 화면에 보인다(U-33)
  const off = !!(e.net || e.status >= 500);  // 그리기 오류는 연결이 살아 있다
  $(".live").classList.toggle("off", off); $("#me-dot").classList.toggle("off", off);
  if (!e.net && !e.status) console.error(e);
}

const loginErr = (e, hint = "") => { $("#login-err").textContent = e.message + (hint && e.message !== NET_FAIL ? hint : ""); };
async function loginBusy(form, run) {  // 진행 중에는 단추를 끄고 옛 오류를 지운다. 끝나면 되돌린다(U-33)
  const b = form.querySelector("button"), label = b.textContent;
  b.disabled = true; b.textContent = "확인 중..."; $("#login-err").textContent = "";
  try { await run(); } finally { b.disabled = false; b.textContent = label; }
}
$("#pw-form").addEventListener("submit", (ev) => {
  ev.preventDefault();
  loginBusy(ev.currentTarget, async () => {
    try {
      const j = await pubPost("/api/login", { name: $("#nick").value.trim(), password: $("#pw").value });
      $("#pw").value = ""; setToken(j.token, $("#remember").checked); await refresh();
    } catch (e) { loginErr(e, " 비밀번호를 잃었으면 아래 [다른 방법으로 로그인]에서 재설정 코드를 쓴다."); }
  });
});
$("#login-form").addEventListener("submit", (ev) => {  // 비상용·처음 입장: 토큰으로 들어간다
  ev.preventDefault();
  const typed = $("#token").value.trim();
  if (!typed) return;
  loginBusy(ev.currentTarget, async () => {
    if (/^[a-z]+-[a-z]+-[a-z]+-[0-9]{3}$/i.test(typed)) {  // 프로젝트 코드를 토큰 칸에 넣는 일이 실제 시험에서 여러 번 있었다. 서버에 보내지 않고 바로 알려 준다
      $("#login-err").textContent = "그건 프로젝트 코드다. 팀원은 PC에서 beot.exe join --open (join.py만 있으면 python join.py --open)을 실행한다. 리더는 입구(서버장의 접속 창구)의 리더 탭에서 '프로젝트 화면 열기'를 누른다.";
      return;
    }
    $("#token").value = ""; setToken(typed, $("#remember").checked); await refresh();
  });
});
$("#reset-form").addEventListener("submit", (ev) => {
  ev.preventDefault();
  loginBusy(ev.currentTarget, async () => {
    try {
      const j = await pubPost("/api/reset", { name: $("#rs-nick").value.trim(), code: $("#rs-code").value.trim(), password: $("#rs-pw").value });
      $("#rs-pw").value = ""; $("#rs-code").value = ""; setToken(j.token, $("#remember").checked); await refresh();
    } catch (e) { loginErr(e); }
  });
});
$("#logout").addEventListener("click", () => logout());
$("#pw-banner-btn").addEventListener("click", () => askPassword());
$("#ver-close").addEventListener("click", () => { try { localStorage.setItem("tr_ver_seen", state.latest || ""); } catch (e) { /* 무시 */ } $("#ver-banner").hidden = true; focusTitle(); });
for (const b of railBtns) b.addEventListener("click", () => {
  closeMore();  // 메뉴 안 단추로 이동하면 메뉴를 닫는다
  if (b.dataset.v === "tasks" && taskWho) { taskWho = ""; if (state) render(); }  // 레일 [전체 일]은 "그 팀원의 일만 보기"를 푼다(3.1절 5)
  if (b.dataset.v !== "chat") return go(b.dataset.v);
  if (view !== "talk") return go("talk");  // 진입점은 `대화` 하나
  $("#talk").dataset.pane = "main"; navLabels(); const i = $("#tk-text"); if (i) i.focus();  // 이미 대화형이면 대화 입력칸으로 간다
});

$("#me-btn").addEventListener("click", (ev) => { ev.stopPropagation(); const o = $("#app").classList.toggle("me-open"); $("#me-btn").setAttribute("aria-expanded", String(o)); });
document.addEventListener("click", (ev) => { if ($("#app").classList.contains("me-open") && !ev.target.closest("#rail-foot")) { $("#app").classList.remove("me-open"); $("#me-btn").setAttribute("aria-expanded", "false"); } });
$("#nav-back").addEventListener("click", () => { if (view === "talk" && phone.matches && talk.back()) return; step(-1); });
$("#nav-fwd").addEventListener("click", () => step(1));

// ---- 주간 요약(서버가 기록에서 모은 글. 그대로 복사해 보고서로 쓴다) ----
async function showWeekly(days = 7) {
  const r = await call("weekly_report", { days });
  const copy = el("button", { type: "button", onclick: async () => {
    try { await navigator.clipboard.writeText(r.markdown); copy.textContent = "복사했다"; } catch (e) { copy.textContent = "복사하지 못했다. 글을 직접 고른다"; }
  } }, "복사");
  showModal(el("h3", {}, `주간 요약 ${r.since} ~ ${r.until}`),
    el("div", { class: "seg", role: "group", "aria-label": "기간" }, [7, 14, 30].map((d) => el("button", { type: "button", "aria-pressed": String(d === r.days), onclick: () => showWeekly(d).catch((e) => info("불러오지 못했다", e.message)) }, d + "일"))),
    el("pre", { class: "weekly" }, r.markdown),
    el("div", { class: "actions" }, copy, el("button", { class: "primary", onclick: closeModal }, "닫기")), { cls: "w-task" });
}
for (const id of ["#weekly-btn", "#home-weekly"]) $(id).addEventListener("click", () => showWeekly().catch((e) => info("불러오지 못했다", e.message)));  // 홈과 일 화면의 [주간 요약]이 같은 창을 연다

// 태블릿으로 열기(2026-11-19 결정 "그냥 QR로 해도 될지도"): QR에는 프로젝트 화면 주소만 넣는다. 로그인 정보 · 토큰은 넣지 않는다
function tabletQrText(url, m) {  // QR 창의 안내 1줄(순수 함수)
  if (!url) return "이 프로젝트 서버는 이 PC 안에서만 열려 있다. 태블릿에서 열려면 프로젝트를 공개 터널 주소로 켠다.";
  if (!m) return "주소가 너무 길어 QR을 만들지 못했다. 아래 주소를 태블릿에 직접 친다.";
  return "태블릿 카메라로 찍는다. QR에는 주소만 들어 있다. 태블릿에서 닉네임과 비밀번호로 로그인한다.";
}
function drawQr(canvas, m) {  // 1칸 = 1px, 둘레 4칸 여백. 키우기는 CSS(pixelated)가 한다
  const q = 4, n = m.length + q * 2, g = canvas.getContext("2d");
  canvas.width = canvas.height = n;
  g.fillStyle = "#FFFFFF"; g.fillRect(0, 0, n, n); g.fillStyle = "#0A0A0A";
  m.forEach((row, y) => row.forEach((dark, x) => { if (dark) g.fillRect(x + q, y + q, 1, 1); }));
}
function showTabletQr() {
  const url = state.tablet_url, m = url ? qrMatrix(url) : null, qr = m ? el("canvas", { class: "qr", role: "img", "aria-label": "프로젝트 화면 주소 QR" }) : "";
  if (m) drawQr(qr, m);
  return info("태블릿으로 열기", qr, url ? el("p", { class: "qr-url mono" }, url) : "", el("p", { class: "dim sm" }, tabletQrText(url, m)), { cls: "w-task" });
}
$("#qr-btn").addEventListener("click", showTabletQr);

for (const v of ["tree", "list", "kanban", "timeline"]) $("#view-" + v).addEventListener("click", () => {
  taskView = v; try { localStorage.setItem("tr_view", v); } catch (e) { /* 무시 */ } render();
});


placeFoot(); placeRail(); syncMore();
document.addEventListener("DOMContentLoaded", () => { if (token) refresh(); else logout(); });
setInterval(() => { if (!document.hidden) refresh(); }, 5000);

// ---- 정적 뼈대 ----
function skelHome() {
  return [
    el("div", { class: "head", "data-help": "dash" },
      el("h1", {}, "프로젝트 대시보드", el("span", { id: "per-range", class: "range" })),
      el("div", { class: "tools" },
        el("div", { class: "seg", role: "group", "aria-label": "기간" },
          el("button", { id: "per-week", type: "button" }, "주간"),
          el("button", { id: "per-day", type: "button" }, "일간")),
        el("button", { id: "home-weekly", class: "btn", type: "button" }, "주간 요약"))),
    el("section", { id: "my-turn", class: "decide", "data-help": "turn", "aria-label": "결정 요청" }),
    el("ul", { id: "home-kpi", class: "stats", "data-help": "flow" }),
    el("section", { class: "ledger", "data-help": "who", "aria-labelledby": "who-h" },
      el("div", { id: "ledger-head", class: "ledger-head" }),
      el("div", { class: "today-rule", "aria-hidden": "true" }),
      el("ul", { id: "home-who", class: "members" })),
    el("div", { class: "below" },
      el("section", { "data-help": "watch", "aria-labelledby": "watch-h" },
        el("h2", { id: "watch-h" }, "지금 볼 일"),
        el("ul", { id: "home-watch", class: "rows" })),
      el("section", { "data-help": "past", "aria-labelledby": "past-h" },
        el("h2", { id: "past-h" }, "최근 완료"),
        el("ul", { id: "home-past", class: "rows" }))),
  ];
}

function skelRecord() {
  return [
    el("div", { class: "head" }, el("div", {},
      el("h1", {}, "기록"),
      el("p", { class: "lede" }, "왼쪽은 사람이 화면에서 한 일, 오른쪽은 에이전트가 한 일이다. 가운데가 시각이다. 에이전트 기록이 없으면 에이전트 칸을 접고 시각을 오른쪽에 둔다. 오른쪽 표는 사람이 화면을 조작한 횟수다."))),
    el("div", { class: "rec" },
      el("section", { "data-help": "rec_act", "aria-labelledby": "act-h" },
        el("h2", { id: "act-h" }, "최근 활동"),
        el("div", { class: "lanes-head", "aria-hidden": "true" }, el("span", {}, "사람"), el("span", {}, "시각"), el("span", {}, "에이전트")),
        el("ul", { id: "home-act", class: "lanes" })),
      el("section", { "data-help": "rec_inputs", "aria-labelledby": "in-h" },
        el("h2", { id: "in-h" }, "사람 입력 (최근 7일)"),
        el("div", { id: "home-inputs" }))),
  ];
}
