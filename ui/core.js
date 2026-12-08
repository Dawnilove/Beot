"use strict";
// 프로젝트 화면 공통 도구(설계 4.5.4). 시안 shell.js + toast.js를 벗 화면에 맞춰 줄였다. 이 파일은 app.js보다 먼저 읽힌다.
// 여기의 이름은 전역이다. 다른 화면 파일은 같은 이름을 다시 선언하지 않는다(tests/test_ui_scripts.py).

// ---- 작은 도구 ----
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const num = (n) => Number(n).toLocaleString("ko-KR");
const say = (msg) => { $("#live").textContent = ""; setTimeout(() => { $("#live").textContent = msg; }, 50); };
const clone = (o) => JSON.parse(JSON.stringify(o));
const narrow = () => matchMedia("(max-width: 1180px)").matches;
const reduced = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

// 조사: 마지막 글자의 받침으로 을/를, 이/가, 과/와, 으로/로를 고른다(ㄹ 받침은 "로")
function josa(word, withB, without) {
  const c = String(word).trim().slice(-1).charCodeAt(0) - 0xAC00;
  const jong = c >= 0 && c <= 11171 ? c % 28 : 0;
  if (withB === "으로") return word + (jong && jong !== 8 ? "으로" : "로");
  return word + (jong ? withB : without);
}

// 칸 검사 결과를 창 안의 .err 1곳에 모아 보인다. bad = [[칸, 글], ...]. 통과면 true
function showErr(box, bad) {
  box.querySelectorAll("[aria-invalid]").forEach((e) => e.removeAttribute("aria-invalid"));
  const err = box.querySelector(".err");
  if (!bad.length) { if (err) err.textContent = ""; return true; }
  bad.forEach(([e]) => e && e.setAttribute("aria-invalid", "true"));
  if (err) err.textContent = bad.map((b) => b[1]).join(" ");
  (bad[0][0] || err).focus();
  return false;
}

// ---- 사이드바 검색: 보기마다 SEARCH.<보기> = (q) => 찾은 수 를 달면 그 보기에서 셈을 알린다(N4 묶음이 단다) ----
const SEARCH = {};
// 보기 안의 줄(selector)을 글자 포함으로 거른다: 안 맞는 줄은 hidden으로 접고 찾은 수를 돌려준다. q가 비면 모두 편다
const searchRows = (v, selector) => (q) => {
  let n = 0;
  for (const row of document.querySelectorAll(`.view[data-v="${v}"] :is(${selector})`)) { row.hidden = !!q && !row.textContent.toLowerCase().includes(q); if (!row.hidden) n++; }
  return n;
};
// 이름은 .view의 data-v. 지금 보기에 줄이 있는 곳만 단다(관리 · 연결 · 파일 트리 · 대화형은 거를 줄이 없거나 트리라서 뺐다)
SEARCH.home = searchRows("home", "#home-who > li:not(.dim), #home-watch > li:not(.dim):has(.rowbtn), #home-past > li:not(.dim)");  // 빈 안내(.dim)와 "N건 더" 줄은 결과가 아니다
SEARCH.record = searchRows("record", "#home-act > li.ev");  // 날짜 줄(li.day) · 빈 안내(li.none) 제외
SEARCH.mine = searchRows("mine", "#mine .items > li:not(.none)");
SEARCH.tasks = searchRows("tasks", ".task, .fl-card, .kb-card");
SEARCH.review = searchRows("review", "#reviews > li:not(.none)");
SEARCH.members = searchRows("members", "#members > li:not(.none)");
SEARCH.log = searchRows("log", "#log > li:not(.none)");
let searchQ = "", searchView = "";
function clearSearch() {  // 화면이 바뀌거나 로그아웃할 때 검색어 · 입력칸 · 결과 알림을 비우고 거르기를 푼다(U-116)
  const had = !!searchQ;
  searchQ = "";
  const inp = $("#search"), box = $("#search-msg");
  if (inp) inp.value = "";
  if (box) { box.hidden = true; box.textContent = ""; }
  if (had && searchView && SEARCH[searchView]) SEARCH[searchView]("");
}
function runSearch() {  // 입력 · 보기 바꿈 · 다시 그림 뒤에 부른다. 보기가 바뀌면 검색어를 비운다(U-116). 같은 보기에서는 여러 번 불러도 같다
  if (searchView && searchView !== view) clearSearch();
  searchView = view;
  const box = $("#search-msg"), count = SEARCH[view];
  if (!box) return;
  const n = count ? count(searchQ) : 0;
  box.hidden = !searchQ || !count;  // 셈 함수가 없는 보기는 알림 글을 숨긴다
  if (!box.hidden) box.textContent = n ? `결과 ${num(n)}건` : "결과 없음";
}
function wireSearch() {
  const inp = $("#search");
  if (!inp || !$("#search-msg")) return;
  inp.addEventListener("input", (e) => { searchQ = e.target.value.trim().toLowerCase(); runSearch(); });
  // 목록이 다시 그려지면 새 줄은 거르기가 풀려 있다: 글자가 있을 때만 한 번(rAF로 묶어) 다시 건다. hidden만 바꾸므로 되먹임은 없다
  let queued = false;
  new MutationObserver(() => { if (!searchQ || queued) return; queued = true; requestAnimationFrame(() => { queued = false; runSearch(); }); })
    .observe($("#main"), { childList: true, subtree: true });
}

// ---- 알림(#toast): 5초 뒤 사라진다. 초점이나 마우스가 안에 있으면 멈춘다(시간 조절, WCAG 2.2.1). 되돌리기는 없다 ----
let toastTimer = 0;
function startToastTimer() { clearTimeout(toastTimer); toastTimer = setTimeout(hideToast, 5000); }
function hideToast() {
  clearTimeout(toastTimer);
  const t = $("#toast");
  if (t.hidden) return;
  if (t.contains(document.activeElement) || t.matches(":hover")) return startToastTimer();
  t.hidden = true;
}
function notify(label) {
  $("#toast-t").textContent = label; say(label);
  $("#toast").hidden = false; startToastTimer();
}
{
  const t = $("#toast");
  t.addEventListener("mouseenter", () => clearTimeout(toastTimer));
  t.addEventListener("mouseleave", () => { if (!t.contains(document.activeElement)) startToastTimer(); });
  t.addEventListener("focusin", () => clearTimeout(toastTimer));
  t.addEventListener("focusout", (e) => { if (!t.contains(e.relatedTarget) && !t.matches(":hover")) startToastTimer(); });
}

// ---- app.js에서 옮김: 그리기 도구 · 로그인 · 대화상자 · 갱신 도구(설계 5.3) ----
const SVGNS = "http://www.w3.org/2000/svg";
const sv = (tag, attrs = {}, ...kids) => { const n = document.createElementNS(SVGNS, tag); for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v); n.append(...kids); return n; };
const el = (tag, props = {}, ...kids) => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "class") e.className = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (v !== false && v != null) e.setAttribute(k, v === true ? "" : v);
  }
  for (const c of kids.flat()) e.append(c instanceof Node ? c : document.createTextNode(c ?? ""));
  return e;
};
const STATE = { open: "대기", assigned: "배정됨", claimed: "진행 중", submitted: "검토 대기", approved: "완료", rejected: "반려됨" };
const EV = { channel_create: "채널 만듦", create: "만듦", assign: "배정", claim: "맡음", note: "메모", submit: "제출", due: "마감일 변경", depend: "선행 일 변경", delete: "삭제", unassign: "배정 해제", chat: "글", attach: "링크 붙임", detach: "링크 뗌", conflict_hint: "충돌 예상", review_first: "1차 검토", review_final: "최종 검토", review_vote: "승인(모으는 중)", agent_final_grant: "최종 검토 허가", edit: "일 수정", device_move: "기기 이동" };
const evName = (e) => e.kind === "review_decide" ? (e.data.state === "approved" ? "승인" : "반려") : EV[e.kind.replace("task_", "")] || e.kind;
// B2: 사람 · 에이전트 판정은 이 함수 1곳만 한다. 서버 HUMAN_VIA · PERSON_VIA(beot/room.py)와 같은 값. 내부 행위자(system · admin)와 옛 기록은 빈 글
const whoTag = (via) => via === "session" ? "(사람)" : ["room", "agent", "host"].includes(via) ? "(에이전트)" : "";
const evLine = (e) => `${time(e.ts)} ${e.actor}${whoTag(e.via)} · ${evName(e)}` + (e.data.note ? ": " + e.data.note : e.data.reason ? ": " + e.data.reason : e.data.summary ? ": " + e.data.summary : "");
const time = (ts) => (ts || "").slice(5, 16).replace("T", " ");

let token = "", state = null, shown = {};
let taskWho = "";  // 홈 팀원 카드로 건 "그 팀원의 일만 보기" 거르기(A3이 쓴다). logout이 비운다
try { token = sessionStorage.getItem("tr_token") || localStorage.getItem("tr_token") || ""; } catch (e) { /* 저장소를 못 쓰면 탭 안에서만 유지한다 */ }
// 자동 로그인: 프로그램(start, join)이 주소의 # 뒤에 토큰을 실어 연다. # 뒤는 서버로 가지 않는다. 읽은 즉시 주소에서 지운다(방문 기록에 남지 않게)
const hp = new URLSearchParams(location.hash.slice(1));
let openInvite = hp.has("invite"), startView = hp.get("v");  // #v=manage 처럼 주소로 첫 화면을 고른다  // 입구의 "팀원 초대"로 열면 로그인 뒤 팀원 추가 창을 바로 띄운다
if (hp.get("t")) {  // 자동 로그인: 프로그램(start, join)이나 입구가 # 뒤에 토큰을 실어 연다
  token = hp.get("t");
  try { sessionStorage.setItem("tr_token", token); } catch (e) { /* 탭 안에서만 유지한다 */ }
}
// 앱 화면(beot app)이 같은 창에서 이 프로젝트 화면으로 보낸 때만 "‹ 앱으로"를 보인다: back 은 http://127.0.0.1:<숫자>/ 꼴일 때만 믿는다(그 밖의 값은 무시)
{
  let back = hp.get("back");
  try { if (back) sessionStorage.setItem("tr_back", back); else back = sessionStorage.getItem("tr_back"); } catch (e) { /* 새로 고치면 버튼이 사라질 뿐이다 */ }
  if (back && /^http:\/\/127\.0\.0\.1:\d{1,5}\/$/.test(back)) { const a = document.getElementById("to-app"); a.href = back; a.hidden = false; }
}
if (location.hash) history.replaceState(null, "", location.pathname + location.search);
// 이미 열린 탭에서 #t=…로 옮기면 페이지가 다시 읽히지 않는다(같은 문서 안의 이동). 위의 처리를 다시 돌리려고 새로 읽는다. #main(건너뛰기)은 그대로 둔다
// v(보기 이름)만 있으면 setView가 주소에 쓴 것이므로 새로 읽지 않는다
const hashNeedsReload = (hash) => { const h = new URLSearchParams(hash.slice(1)); return ["t", "k", "invite", "back"].some((k) => h.has(k)); };
window.addEventListener("hashchange", () => { if (hashNeedsReload(location.hash)) location.reload(); });

// 프로젝트 토큰으로 연 화면에서 사람 전용 동작이 403 need=human이면 비밀번호를 묻고 사람 세션을 받아 1번 다시 보낸다(M0a-19)
// send는 fetch의 Response를 돌려주는 함수다(같은 요청을 다시 보내려고 함수로 받는다). 취소하면 Error("취소")를 던진다
async function withHuman(send) {
  const r = await send();
  if (r.status !== 403 || (await r.clone().json().catch(() => ({}))).need !== "human") return r;
  const v = await ask("비밀번호 확인", [{ type: "note", label: "이 동작은 사람이 로그인한 화면에서 한다. 닉네임 " + state.me.name + "의 프로젝트 비밀번호를 넣는다." },
    { key: "pw", type: "password", auto: "current-password", label: "비밀번호", required: true }], "확인");
  if (!v) throw new Error("취소");
  let j;
  try { j = await pubPost("/api/login", { name: state.me.name, password: v.pw }); } catch (e) { throw new Error(e.message + ". " + pwHelp()); }
  setToken(j.token);
  return send();
}
const quiet = (e) => e.message === "401" || e.message === "취소";  // 따로 알릴 필요가 없는 실패(로그인 화면으로 갔거나 사용자가 취소했다)
const pwHelp = () => state.me.role === "owner" ? `비밀번호를 잃었으면 프로젝트 서버 PC에서 beot.exe server set-password ${state.me.name} 을 실행한다.`
  : "비밀번호가 없거나 잃었으면 리더에게 재설정 코드를 받는다. 로그인 화면의 [다른 방법으로 로그인]에서 재설정 코드로 비밀번호를 정한다.";
// 서버가 에이전트 토큰(rs_ 아님) 응답의 글을 데이터 표식으로 감싼다. 문자열 전체에서 벗긴다. 조건은 beot/untrusted.py unwrap과 같다
function unwrapData(v) {
  if (typeof v === "string") { const end = "⟦데이터 끝⟧", i = v.indexOf("⟧"); return v.startsWith("⟦") && v.endsWith(end) && i >= 0 && i < v.length - end.length ? v.slice(i + 1, -end.length) : v; }
  if (Array.isArray(v)) return v.map(unwrapData);
  return v && typeof v === "object" ? Object.fromEntries(Object.entries(v).map(([k, x]) => [k, unwrapData(x)])) : v;
}
const NET_FAIL = "서버에 닿지 않았다. 잠시 뒤 다시 한다. 쓰던 글은 칸에 남아 있다";
async function api(path, opts) {  // opts에 객체 기본값을 쓰지 않는다: tests/_js.py grab이 첫 여는 중괄호를 본문 시작으로 읽는다
  let sent = token;  // 늦은 401이 그 사이 새로 받은 토큰을 지우지 않게, 요청을 보낼 때의 토큰을 기억한다
  const r = await withHuman(() => { sent = token; return fetch(path, { ...opts, cache: "no-store", headers: { Authorization: "Bearer " + token, "Content-Type": "application/json" } })
    .catch((e) => { e.net = true; if (e instanceof TypeError) e.message = NET_FAIL; throw e; }); });  // 서버에 닿지 않았다(터널 · 네트워크): showFail이 다른 실패와 나눠 보인다
  const j = await r.json().catch(() => ({}));
  if (r.status === 401) {
    if (sent && sent === token) logout(sent.startsWith("rs_") ? "다른 곳에서 로그아웃했거나 비밀번호를 바꿔 로그인이 풀렸다. 다시 로그인한다." : "토큰이 맞지 않다. 리더에게 새 토큰을 받는다.");
    throw new Error("401");
  }
  if (!r.ok) throw Object.assign(new Error(j.error || "오류 " + r.status), { status: r.status });
  return sent.startsWith("rs_") ? j : unwrapData(j);
}
const call = (name, args = {}) => api("/api/call/" + name, { method: "POST", body: JSON.stringify(args) });

// 로그인 성공: 세션 토큰(rs_…)을 쓴다. 기억하기를 고르면 이 기기에 남고, 아니면 이 탭을 닫을 때까지만 남는다
function setToken(tok, remember = false) {
  token = tok;
  try {
    const keep = remember || (localStorage.getItem("tr_token") !== null);  // 이미 기억 중이면 바뀐 세션도 기억한다
    (keep ? localStorage : sessionStorage).setItem("tr_token", tok);
    (keep ? sessionStorage : localStorage).removeItem("tr_token");
  } catch (e) { /* 저장소를 못 쓰면 이 탭 안에서만 유지한다 */ }
}
async function pubPost(path, body) {  // 토큰이 없는 사람이 쓰는 경로(로그인·재설정)
  const r = await fetch(path, { method: "POST", cache: "no-store", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
    .catch((e) => { if (e instanceof TypeError) e.message = NET_FAIL; throw e; });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || "오류 " + r.status);
  return j;
}
function logout(msg = "") {
  if (token.startsWith("rs_")) fetch("/api/logout", { method: "POST", headers: { Authorization: "Bearer " + token } }).catch(() => {});  // 서버의 세션도 끝낸다
  token = ""; state = null; shown = {}; connCache = {}; connName = ""; connPath = "";
  try { sessionStorage.removeItem("tr_token"); localStorage.removeItem("tr_token"); } catch (e) { /* 무시 */ }
  hist = []; fwd = []; taskFilter = "all"; taskWho = ""; clearSearch();
  if (!$("#modal").hidden) (modalCancel || closeModal)();  // 열린 창이 로그인 화면을 가리지 않게(ask는 취소로 끝나 기다리던 호출이 풀린다)
  if (panelEl) closePanel(); $("#app").classList.remove("me-open"); setView("home");
  $("#app").hidden = true; $("#login").hidden = false; $("#login-err").textContent = msg;
}

// ---- 대화상자(Electron 기반 브라우저는 prompt()를 막으므로 직접 만든다) ----
// 모달은 openModal/closeModal 한 곳에서 연다: role=dialog, 레이블, 안으로 포커스, Esc로 닫기(취소 함수), Tab 가두기, 닫은 뒤 포커스 복귀
let modalFrom = null, modalCancel = null;
const FOCUSABLE = 'button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), a[href], summary, [tabindex]:not([tabindex="-1"])';
const inClosedDetails = (x) => x.tagName !== "SUMMARY" && !!x.closest("details:not([open])");  // 접힌 곳 안은 포커스를 받지 못한다
function openModal(node, cancel = null, cls = "") {
  const m = $("#modal");
  if (m.hidden) modalFrom = document.activeElement;  // 이미 열려 있으면(창 위의 창) 처음 포커스를 지킨다
  if (cls) node.classList.add(...cls.split(" "));  // 창 범위 클래스(N4 묶음이 단다)
  node.setAttribute("role", "dialog"); node.setAttribute("aria-modal", "true"); node.setAttribute("tabindex", "-1");
  const h = node.querySelector("h3"); if (h) { h.id = "dlg-h"; node.setAttribute("aria-labelledby", "dlg-h"); }
  modalCancel = cancel || closeModal;
  m.replaceChildren(node); m.hidden = false;
  ([...node.querySelectorAll(FOCUSABLE)].find((x) => !inClosedDetails(x)) || node).focus();
}
function closeModal() {
  const m = $("#modal"); m.hidden = true; m.replaceChildren(); modalCancel = null;
  if (modalFrom && document.contains(modalFrom)) modalFrom.focus();
  modalFrom = null;
}
// 맨 끝 인자가 { cls } 일반 객체이면 창 클래스로 읽고 목록에서 뺀다(DOM 노드 · 글 · 배열은 그대로 둔다)
const popCls = (list) => { const l = list[list.length - 1]; return l && l.constructor === Object ? list.pop().cls : ""; };
const showModal = (...nodes) => { const cls = popCls(nodes); return openModal(el("div", { class: "dialog" }, ...nodes), null, cls); };
// 선행 일 고르기: 번호를 외워 쓰지 않고 목록에서 체크한다. value는 "1,2" 꼴 글자다
function depsPicker(f) {
  const boxes = f.options.map((t) => el("input", { type: "checkbox", value: String(t.id), checked: (f.value || []).includes(t.id) }));
  const box = el("fieldset", { class: "deps" }, el("legend", {}, f.label),
    f.options.length ? f.options.map((t, i) => el("label", { class: "chk" }, boxes[i], `#${t.id} ${t.title}`, t.state === "approved" ? el("span", { class: "dim" }, " (승인됨)") : "")) : el("span", { class: "dim" }, "고를 일이 없다"));
  Object.defineProperty(box, "value", { get: () => boxes.filter((b) => b.checked).map((b) => b.value).join(","), set() {} });
  return box;
}
function ask(title, fields, ok = "확인", danger = false, cls = "") {
  return new Promise((resolve) => {
    const nodes = fields.map((f) => f.type === "area" ? el("textarea", { rows: 3 }) : f.type === "deps" ? depsPicker(f) : f.type === "password" ? el("input", { type: "password", autocomplete: f.auto || "new-password" }) :
      (f.type === "date" || f.kind === "date") ? el("input", { type: "date", min: f.min !== undefined ? f.min : (f.value && f.value < today() ? false : today()), max: f.max || false }) :
      f.type === "note" ? el("p", { class: "note" }, f.label) : f.type === "select" ? el("select", {}, f.options.map((o) => el("option", { value: o }, o))) : el("input", { type: "text" }));
    nodes.forEach((n, i) => { if (fields[i].max && fields[i].type !== "date" && fields[i].kind !== "date") n.maxLength = fields[i].max; if (fields[i].type !== "deps" && (fields[i].value !== undefined || n.tagName !== "SELECT")) n.value = fields[i].value ?? ""; n.required = !!fields[i].required; });  // 필수 칸이 비면 브라우저가 제출을 막는다
    const close = (v) => { closeModal(); resolve(v); };
    const form = el("form", { class: "dialog", onsubmit: (ev) => { ev.preventDefault(); close(Object.fromEntries(fields.filter((f) => f.key).map((f) => [f.key, f.type === "password" ? nodes[fields.indexOf(f)].value : nodes[fields.indexOf(f)].value.trim()]))); } },
      el("h3", {}, title), ...fields.map((f, i) => f.type === "note" || f.type === "deps" ? nodes[i] : el("label", {}, f.label, nodes[i])),
      el("div", { class: "actions" }, el("button", { type: "button", onclick: () => close(null) }, "취소"),
        el("button", { class: "primary" }, ok)));
    openModal(form, () => close(null), cls); (nodes.find((n) => n.tagName !== "P") || form).focus();
  });
}
function info(title, ...body) {
  const cls = popCls(body);
  return new Promise((resolve) => {
    const close = () => { closeModal(); resolve(); };
    openModal(el("div", { class: "dialog" }, el("h3", {}, title), ...body,
      el("div", { class: "actions" }, el("button", { class: "primary", onclick: close }, "닫기"))), close, cls);
  });
}
// key가 있으면 같은 key의 동작이 끝날 때까지 두 번째 부름을 무시하고, 그리는 쪽이 actBusy(key)로 단추를 끈다(U-03 · U-04)
const actKeys = new Set();
const actBusy = (key) => actKeys.has(key);
async function act(fn, key) {  // 서버 규칙 위반은 문장 그대로 보여 준다
  if (key !== undefined) { if (actKeys.has(key)) return; actKeys.add(key); }
  try { if (key !== undefined) render(); await fn(); } catch (e) { if (!quiet(e)) await info("실행하지 못했다", el("p", {}, e.message)); }
  finally { if (key !== undefined) { actKeys.delete(key); if (state) render(); } }  // refresh가 건너뛰거나 실패해도 단추가 풀리게 바로 다시 그린다
  refresh();
}

// ---- 그리기: 데이터가 바뀐 구역만 다시 그린다 ----
function setIf(id, data, build) {
  const key = JSON.stringify(data);
  if (shown[id] === key) return;
  shown[id] = key;
  $("#" + id).replaceChildren(...build());
}
const empty = (t) => [el("p", { class: "empty" }, t)];
const hm = (ts) => (ts || "").slice(11, 16);
const pad = (n) => String(n).padStart(2, "0");
const ids = (a) => a.map((i) => "#" + i).join(", ");

// 상태 아이콘: 모양 + 글자. 모양은 고정 값이고 사용자 글은 들어가지 않는다. [태그, 속성]을 DOM으로 만든다.
const RING = ["circle", { cx: 8, cy: 8, r: 6.5, fill: "none", stroke: "currentColor", "stroke-width": 1.4 }];
const ICON = {  // ○ 대기, ◐ 진행, ◉ 검토 대기, ● 완료
  review: [RING, ["circle", { cx: 8, cy: 8, r: 3.2, fill: "currentColor" }]],
  doing: [RING, ["path", { d: "M8 1.5a6.5 6.5 0 0 1 0 13z", fill: "currentColor" }]],
  wait: [RING],
  done: [["circle", { cx: 8, cy: 8, r: 7, fill: "currentColor" }]],
};
const KIND = { open: "wait", assigned: "wait", claimed: "doing", rejected: "wait", submitted: "review", approved: "done" };
function icon(kind) {
  const NS = "http://www.w3.org/2000/svg", svg = document.createElementNS(NS, "svg");
  for (const [k, v] of Object.entries({ width: 14, height: 14, viewBox: "0 0 16 16", "aria-hidden": "true" })) svg.setAttribute(k, v);
  for (const [tagName, attrs] of ICON[kind]) {
    const n = document.createElementNS(NS, tagName);
    for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
    svg.append(n);
  }
  return svg;
}
const st = (stateName) => el("span", { class: "st" + (stateName === "submitted" ? " on" : "") + (stateName === "claimed" || stateName === "approved" ? " st-" + stateName : "") },icon(KIND[stateName] || "wait"), STATE[stateName] || stateName);
const flag = (text, cls = "") => el("span", { class: "flag" + (cls ? " " + cls : "") }, text);

const today = () => { const d = new Date(); return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`; };
function dueFlag(t) {  // 마감일 표시: 승인된 일은 조용히, 지난 일은 강조한다
  if (!t.due) return "";
  const md = t.due.slice(5), now = today();
  if (t.state === "approved") return flag("마감 " + md);
  if (t.due < now) return flag(`▲ ${Math.round((new Date(now) - new Date(t.due)) / 864e5)}일 지연 (${md})`, "late");
  return flag(t.due === now ? "오늘 마감" : "마감 " + md, t.due === now ? "today" : "");
}
const CHECK_LABEL = { pass: "통과", fail: "실패", none: "결과 없음(에이전트가 검사를 보고하지 않았다)" };
// 요청 B: 검사 실패 · 미실행 제출은 1차 통과를 받지 못한다(서버 규칙). 검사 칸 옆 깃발
const checkFlag = (r) => r.check_state === "fail" ? flag("검사 실패", "late") : r.check_state === "none" ? flag("검사 미실행: 학습 PC 확인 필요", "late") : r.check_state ? "" : flag("검사 기록 없음");
const checkBad = (r) => r.check_state === "fail" || r.check_state === "none";
// 요청 D: 승인 · 반려한 사람 줄. 옛 기록은 없는 값을 뺀다. via=session은 사람이 로그인한 화면이다
const DECIDE_CHECK = { pass: "검사 통과", fail: "검사 실패", none: "검사 미실행" };
const decidedText = (d) => [d.by + whoTag(d.via), time(d.ts),
  d.first === "pass" ? "1차 통과" + (d.first_model ? " " + d.first_model : "") : d.first === "none" ? (d.skipped_first ? "1차 없이 승인" : d.state === "rejected" ? "" : "1차 없음") : "",
  DECIDE_CHECK[d.check] || "", d.reason ? "사유: " + d.reason : ""].filter(Boolean).join(" · ");
const checkText = (r) => `${CHECK_LABEL[r.check_state]}${r.check_cmd ? " · " + r.check_cmd : ""}` + (r.check_state === "fail" ? " — " + r.checks.filter((c) => !c.ok).map((c) => c.cmd).join(", ") : "");
const isReviewer = () => state.me.role === "owner" || !!state.me.can_review;  // 리더 또는 검토 권한이 있는 팀원
const ownerName = () => (state.members.find((m) => m.role === "owner") || {}).name || "리더";
// Codex 리더 도우미도 1차 검토를 하지만 모델 · 노력 플래그가 없다(사용자 2026-11-19 "약한 검토라도 하자"). 켜진 리더 도우미가 Codex일 때만 안내한다
const CODEX_FIRST = "Codex 리더 에이전트의 1차 검토는 모델 · 노력이 고정되지 않은 약한 검토다";
// Orca 봇 모드(2026-11-22 결재): 봇의 1차 통과 · 최종 검토는 서버가 모델 · 노력을 확인할 수 없는 약한 검토다
const ORCA_FIRST = "Orca 봇의 검토는 모델 · 노력을 확인할 수 없는 약한 검토다";
const leaderCodex = () => (state.agents || []).some((a) => a.member === ownerName() && a.helper === "codex" && a.online);

const ago = (ts) => { const m = Math.round((Date.now() - new Date(ts).getTime()) / 60000); return m < 1 ? "방금" : m < 60 ? `${m}분 전` : m < 1440 ? `${Math.round(m / 60)}시간 전` : `${Math.round(m / 1440)}일 전`; };
async function copyText(text) {  // https나 localhost가 아닌 주소(http로 연 LAN 주소)에서는 clipboard API가 없어 textarea 복사로 되돌아간다
  try { await navigator.clipboard.writeText(text); return true; } catch (e) { /* 아래로 */ }
  const ta = el("textarea", { "aria-hidden": "true", class: "copy-buf" }); ta.value = text; document.body.append(ta); ta.select();
  try { return document.execCommand("copy"); } catch (e) { return false; } finally { ta.remove(); }
}
function copyField(text) {  // 값과 복사 버튼을 한 칸으로 묶는다. 누르면 잠시 "복사됨"으로 바뀐다
  const b = el("button", { type: "button", class: "mg-copy", "aria-label": `${text} 복사`, onclick: async () => {
    const ok = await copyText(text); b.textContent = ok ? "✓ 복사됨" : "복사 못 함"; b.classList.toggle("ok", ok);
    setTimeout(() => { b.textContent = "복사"; b.classList.remove("ok"); }, 1800);
  } }, "복사");
  return el("span", { class: "mg-field" }, el("span", { class: "mono" }, text), b);
}

// ---- 테마: 문방사우 4개(먹 · 한지 · 붓 · 벼루). 첫 그림 전의 적용은 theme.js가 한다. 여기는 메뉴와 사용자의 선택 저장만 한다 ----
const THEMES = [
  { id: "mun-meok", label: "먹 (墨)" },
  { id: "mun-hanji", label: "한지 (紙)" },
  { id: "mun-but", label: "붓 (筆)" },
  { id: "mun-byeoru", label: "벼루 (硯)" },
];
const THEME_KEY = "beot-theme-v5", THEME_DEFAULT = "mun-meok";
const themeRoot = document.documentElement;
const swatch = (id) => { themeRoot.dataset.theme = id; const s = getComputedStyle(themeRoot); return ["--side", "--brand", "--s-done"].map((v) => s.getPropertyValue(v).trim()); };
function setTheme(id, save) {
  const t = THEMES.find((x) => x.id === id) || THEMES.find((x) => x.id === THEME_DEFAULT);
  themeRoot.dataset.theme = t.id;
  if (save) { try { localStorage.setItem(THEME_KEY, t.id); } catch (_) { /* 저장소를 못 쓰면 이번 방문만 바뀐다 */ } }
  $$("#theme-menu [role=menuitemradio]").forEach((b) => b.setAttribute("aria-checked", String(b.dataset.theme === t.id)));
  $("#theme").setAttribute("aria-label", `테마: 문방사우 ${t.label}. 바꾸기`);
}
// 사용자가 고를 때만 색을 섞는다(처음 열 때는 섞지 않는다). 움직임 줄이기 설정이면 바로 바꾼다.
let fadeTimer = 0;
function fadeTheme() {
  if (reduced()) return;
  themeRoot.classList.add("theme-fade"); clearTimeout(fadeTimer);
  fadeTimer = setTimeout(() => themeRoot.classList.remove("theme-fade"), 260);
}
const themeItems = () => $$("#theme-menu [role=menuitemradio]");
function openThemeMenu() {
  $("#theme-menu").hidden = false; $("#theme").setAttribute("aria-expanded", "true");
  (themeItems().find((b) => b.getAttribute("aria-checked") === "true") || themeItems()[0]).focus();
}
function closeThemeMenu(refocus) {
  if ($("#theme-menu").hidden) return;
  $("#theme-menu").hidden = true; $("#theme").setAttribute("aria-expanded", "false");
  if (refocus) $("#theme").focus();
}
// 메뉴는 createElement로 만든다(글을 HTML로 해석하지 않는다). el()은 app.js에 있어서 이 파일이 먼저 읽힐 때는 아직 없다.
function themeMenuItem(t) {
  const li = document.createElement("li"), b = document.createElement("button"), chk = document.createElement("span"), sw = document.createElement("span");
  li.setAttribute("role", "none");
  b.type = "button"; b.setAttribute("role", "menuitemradio"); b.tabIndex = -1; b.setAttribute("aria-checked", "false"); b.dataset.theme = t.id;
  chk.className = "chk"; chk.setAttribute("aria-hidden", "true"); chk.textContent = "✓";
  sw.className = "sw"; sw.setAttribute("aria-hidden", "true");
  swatch(t.id).forEach((c) => { const i = document.createElement("i"); i.style.background = c; sw.append(i); });  // CSSOM은 CSP가 막지 않는다
  b.append(chk, t.label, sw); li.append(b);
  return li;
}
function initTheme() {
  const current = themeRoot.dataset.theme || THEME_DEFAULT;  // theme.js가 붙인 값. swatch()가 잠깐 바꾸므로 기억해 둔다
  const grp = document.createElement("li");
  grp.setAttribute("role", "none"); grp.className = "grp"; grp.setAttribute("aria-hidden", "true"); grp.textContent = "문방사우";
  $("#theme-menu").replaceChildren(grp, ...THEMES.map(themeMenuItem));
  setTheme(current, false);  // 메뉴 표시만 맞춘다. OS 값을 저장하지 않는다
  $("#theme").addEventListener("click", () => ($("#theme-menu").hidden ? openThemeMenu() : closeThemeMenu(true)));
  $("#theme").addEventListener("keydown", (e) => { if (e.key === "ArrowDown") { e.preventDefault(); openThemeMenu(); } });
  $("#theme-menu").addEventListener("click", (e) => {
    const b = e.target.closest("[role=menuitemradio]"); if (!b) return;
    fadeTheme(); setTheme(b.dataset.theme, true); closeThemeMenu(true);
  });
  $("#theme-menu").addEventListener("keydown", (e) => {
    const items = themeItems(), i = items.indexOf(document.activeElement);
    const go = (n) => { e.preventDefault(); items[(n + items.length) % items.length].focus(); };
    if (e.key === "ArrowDown") go(i + 1);
    else if (e.key === "ArrowUp") go(i - 1);
    else if (e.key === "Home") go(0);
    else if (e.key === "End") go(items.length - 1);
    else if (e.key === "Escape") { e.preventDefault(); closeThemeMenu(true); }
    else if (e.key === "Tab") closeThemeMenu(false);
  });
  document.addEventListener("click", (e) => { if (!e.target.closest(".theme-wrap")) closeThemeMenu(false); });
}
initTheme();
wireSearch();
