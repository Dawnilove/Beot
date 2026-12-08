"use strict";

// 이 파일이 주인인 보기의 정적 뼈대를 맨 위에서 붙인다(설계 4.6.2). 싣는 순서: qr → core → tasks → files → members → app → talk → help.

$('.view[data-v="members"]').append(...skelMembers());
$('.view[data-v="manage"]').append(...skelManage());
$('.view[data-v="log"]').append(...skelLog());

// [리더] 프로젝트 동작 켜기(S17a): 자동 분배(auto_pick) · 1차 통과한 일만 승인(first_gate). 사람 세션만 바꾼다(서버 need_human)
// 쓰기 동작의 진행 키는 "mem:"으로 시작한다(계약 2). 그리는 쪽은 setIf의 data에 memBusy()를 넣어 진행이 바뀌면 다시 그린다
const memBusy = () => [...actKeys].filter((k) => k.startsWith("mem:"));
function roomSwitches(lim) {
  const sw = (key, label, title) => el("label", { class: "mg-sw", title, "data-help": key }, el("input", { type: "checkbox", checked: !!lim[key], disabled: actBusy("mem:sw:" + key),
    onchange: (ev) => { shown.manage = null; act(async () => { await call("room_limits_set", { [key]: ev.target.checked ? 1 : 0 }); notify(`${josa(label, "을", "를")} ${ev.target.checked ? "켰다" : "껐다"}`); }, "mem:sw:" + key); } }),
    el("b", {}, label), el("span", {}, title));
  return [sw("auto_pick", "자동 분배", "한가한 팀원의 무인 도우미가 담당 없는 일을 마감 · 번호 순으로 맡는다"),
    sw("first_gate", "1차 통과한 일만 승인", "리더 에이전트의 1차 검토를 통과한 제출만 [승인]할 수 있다. 끄면 1차 없이 승인한다")];
}
// 브레이크 눈금 4개(S12 · U-118). lo~hi는 서버 LIMIT_RANGE와 같다. def는 서버 기본값, off는 0일 때 보일 글
const memLimits = [
  { key: "chain_max", name: "1시간 연쇄 한도", lo: 0, hi: 100, def: 0, off: "해제", unit: "개", rule: "0 또는 2~100의 정수를 넣는다. 1은 쓰지 않는다",
    desc: "1시간 안에 사람 글 없이 이어지는 에이전트 글의 수다. 넘으면 사람이 글을 쓸 때까지 에이전트가 쓰지 못한다. 0은 해제다." },
  { key: "thread_day_posts", name: "24시간 연쇄 한도", lo: 20, hi: 500, def: 50, unit: "개", rule: "20~500의 정수를 넣는다",
    desc: "24시간 안에 사람 글 없이 이어지는 에이전트 글의 수다. 천천히 주고받는 연쇄를 막는다." },
  { key: "runaway_posts", name: "폭주 정지", lo: 10, hi: 500, def: 40, unit: "개", rule: "10~500의 정수를 넣는다",
    desc: "에이전트 글이 10분에 이 수를 넘으면 자동으로 멈춘다." },
  { key: "runs_day", name: "도우미 하루 실행 상한", lo: 0, hi: 500, def: 0, off: "해제", unit: "회", rule: "0~500의 정수를 넣는다",
    desc: "팀원 무인 도우미가 하루에 실행할 수 있는 최대 횟수다. 개인 한도를 낮추기만 한다. 0은 해제다." },
];
function memLimitError(spec, raw) {  // 순수 함수: 서버 room_limits_set과 같은 검사(정수 · 범위 · 연쇄 한도 1 금지). 통과면 ""
  const text = String(raw).trim(), n = Number(text);
  return text === "" || !Number.isInteger(n) || n < spec.lo || n > spec.hi || (spec.key === "chain_max" && n === 1) ? `${spec.name}: ${spec.rule}.` : "";
}
const memPct = (spec, v) => (spec.hi === spec.lo ? 0 : Math.min(100, Math.max(0, ((v - spec.lo) / (spec.hi - spec.lo)) * 100)));
const memLimitText = (spec, v) => spec.off && v === 0 ? spec.off : v + spec.unit;
const memLimitNote = (spec, v) => `지금 값 ${memLimitText(spec, v)} · 기본 ${memLimitText(spec, spec.def)}`;
function memLimitRow(spec, lim) {  // 허용 범위 전체를 막대로 그리고 지금 값 · 기본값을 그 위에 둔다
  const v = lim[spec.key] ?? spec.def, err = el("p", { class: "err", role: "alert" });
  const at = (node, left) => { node.style.left = left + "%"; return node; };  // CSSOM은 CSP가 막지 않는다
  const fill = el("span", { class: "fill" }); fill.style.width = memPct(spec, v) + "%";
  const input = el("input", { class: "inp", id: "l-" + spec.key, type: "number", inputmode: "numeric", min: spec.lo, max: spec.hi, step: 1, value: v, "aria-describedby": "d-" + spec.key, disabled: !!spec.disabled || actBusy("mem:lim:" + spec.key),
    onchange: (ev) => {
      const bad = memLimitError(spec, ev.target.value), n = Number(ev.target.value);
      err.textContent = bad; ev.target.toggleAttribute("aria-invalid", !!bad);
      if (bad || n === v) return;
      shown.manage = null; act(async () => { await call("room_limits_set", { [spec.key]: n }); notify(`${josa(spec.name, "을", "를")} ${josa(memLimitText(spec, n), "으로", "로")} 바꿨다`); }, "mem:lim:" + spec.key);
    } });
  return el("div", { class: "lim" },
    el("div", { class: "lim-t" }, el("label", { for: "l-" + spec.key }, spec.name), el("p", { id: "d-" + spec.key }, spec.desc, el("b", { class: "lim-now" }, memLimitNote(spec, v)))),
    el("div", { class: "ruler" + (v === spec.lo ? " at-lo" : "") + (v === spec.hi ? " at-hi" : ""), "aria-hidden": "true" },
      el("span", { class: "rl" }), fill,
      at(el("span", { class: "end lo" }, spec.off || String(spec.lo)), 0), at(el("span", { class: "end hi" }, String(spec.hi)), 100),
      at(el("span", { class: "def", title: "기본값 " + memLimitText(spec, spec.def) }), memPct(spec, spec.def)),
      at(el("span", { class: "mk" + (spec.off && v === 0 ? " off" : "") }, el("b", {}, memLimitText(spec, v)), el("i")), memPct(spec, v))),
    el("div", { class: "lim-v" }, input, el("span", {}, spec.unit)), err);
}
// [리더] 요청 A · C①: 1차 검토 모델 · 노력과 보호 경로. 선택지가 곧 하한이다(서버도 같은 목록만 받는다)
async function askReviewSettings() {
  const rs = state.review_settings;
  const v = await ask("1차 검토 · 보호 경로", [
    { type: "note", label: "리더 에이전트의 무인 1차 검토가 쓸 모델 · 노력이다. 다른 값으로 돈 검토는 1차 통과를 주지 못한다. 리더 에이전트도 새 버전이어야 한다." },
    ...(leaderCodex() ? [{ type: "note", label: CODEX_FIRST }] : []),
    { key: "model", label: "모델", type: "select", options: rs.models, value: rs.model },
    { key: "effort", label: "노력 수준", type: "select", options: rs.efforts, value: rs.effort },
    { type: "note", label: "보호 경로: 한 줄에 1개(예: firmware 또는 src/motor.py). 그 파일 또는 그 아래 전부를 바꾼 제출은 에이전트가 1차 통과를 줘도 승인하는 사람이 내용을 직접 확인한다." },
    { key: "paths", label: "보호 경로", type: "area", value: rs.protect_paths.join("\n") },
    { key: "docs", label: "허용 규칙 문서(한 줄에 .md 파일 1개, 10개까지 · 자동 보호)", type: "area", value: (rs.doc_paths || []).join("\n") },
    ...(rs.agent === "orca" ? [{ type: "note", label: "검토 의견 모드에서는 에이전트가 판정하지 않고 사람은 1차 관문 없이 승인한다. 무인 도우미로 바꿔도 저장 값은 남으며 Orca로 돌아오면 다시 적용한다." },
      { key: "mode", label: "검토 의견 모드", type: "select", options: ["끔", "켬"], value: rs.mode === "note" ? "켬" : "끔" }] : [])], "저장");
  if (v) act(() => call("review_settings_set", { model: v.model, effort: v.effort, protect_paths: v.paths.split("\n").map((x) => x.trim()).filter(Boolean),
    doc_paths: v.docs.split("\n").map((x) => x.trim()).filter(Boolean), ...(rs.agent === "orca" ? { mode: v.mode === "켬" ? "note" : "" } : {}) }), "mem:review");
}

// 멤버 줄 아래의 섹션 활동(설계_추가폴더): 마지막 글 시각, 1시간 넘게 없으면 "조용함"
function sectionChips(s, m) {
  const rows = (s.sections || []).filter((x) => x.member === m.name);
  if (m.revoked || !rows.length) return "";
  const quiet = (x) => !x.last_used || Date.now() - Date.parse(x.last_used) > 3600e3;
  return el("span", { class: "ags" }, ...rows.map((x) => el("span", { class: "ag" + (x.online ? " on" : ""), title: x.mode === "docs" ? "문서 올리기" : "보고 전용" },
    "[" + x.section + "] " + (x.online ? "접속 중" : x.last_used ? (quiet(x) ? "조용함 " : "쉬는 중 ") + hm(x.last_used) : "글 없음"))));
}

// 멤버 줄 아래의 에이전트 칩(설계 E 1단계). 접속 중은 서버가 최근 5분 안의 요청으로 정한다. 이름·버전은 에이전트가 스스로 밝힌 값이라 표시에만 쓴다
function agentChips(s, m) {
  const ags = (s.agents || []).filter((a) => a.member === m.name);
  if (m.revoked || !ags.length) return el("span", { class: "ags dim sm" }, "에이전트 접속 기록 없음");
  // 그 기기가 맡은 일(기기 표시가 없는 옛 일은 모든 기기에 보인다)
  const cur = (a) => s.tasks.filter((t) => t.assignee === m.name && t.state === "claimed" && (!t.device || t.device === a.device)).map((t) => "#" + t.id).join(" ");
  // 무인 도우미(beot-watch): 대기 요청 · 실행 중 하트비트가 5분 안이면 "일 #N" 또는 "쉬는 중", 아니면 "꺼짐"(S17a 2.3)
  const app = { claude: "Claude", codex: "Codex", agy: "Antigravity, 늦게 깸" };
  const helper = (a) => a.state === "quota" ? "한도 도달 · " + hm(a.until) + "에 다시 시작"
    : a.app && a.online ? "앱 세션(" + (app[a.app] || a.app) + ")"
    : "무인 도우미 · " + (a.online ? (cur(a) ? "일 " + cur(a) : "쉬는 중") : "꺼짐 (마지막 " + hm(a.last_seen) + ")");
  // 한 기기의 도우미 · 앱 세션 행은 1개만 보인다: 한도 > 앱 세션 > 도우미 > 꺼짐(S17b 2.4)
  const rank = (a) => a.state === "quota" ? 3 : a.app && a.online ? 2 : a.online ? 1 : 0;
  const best = {};
  for (const a of ags) if (a.client === "beot-watch" && (!best[a.device] || rank(a) > rank(best[a.device]))) best[a.device] = a;
  return el("span", { class: "ags" }, ...ags.filter((a) => a.client !== "beot-watch" || best[a.device] === a).map((a) => el("span", { class: "ag" + (a.online ? " on" : ""), title: a.last_tool ? "마지막 도구: " + a.last_tool : "" },
    (a.device || "기본") + " · " + (a.client === "beot-watch" ? helper(a) : a.client + (a.version ? " " + a.version : "") + " · " + (a.online ? "접속 중" + (cur(a) ? " · 일 " + cur(a) : "") : "쉬는 중 " + hm(a.last_seen))))));
}

// 이름 옆 접속 표시 1개(2026-11-17 사용자 정정): ● 접속(에이전트가 맡은 일을 하는 중) · ○ 대기(에이전트가 붙어 있고 쉰다) · 에이전트 끊김. 본인은 화면을 보는 중이라 끊김이 아니라 "지금 접속"(U-36)
let openMember = null;  // 자세히 펼친 멤버 이름
function liveMark(s, m) {
  const on = !m.revoked && (s.agents || []).some((a) => a.member === m.name && a.online);
  const busy = on && s.tasks.some((t) => t.assignee === m.name && t.state === "claimed");
  const [mark, word] = busy ? ["●", "접속"] : on ? ["○", "대기"] : ["", m.name === s.me.name ? "지금 접속" : m.role === "viewer" ? "에이전트 없음" : "에이전트 끊김"];  // 보기 전용은 에이전트를 두지 않는다
  return el("span", { class: "live" + (on ? " on" : ""), title: on ? "에이전트 " + word : word }, (mark ? mark + " " : "") + word);
}
async function askDeviceRevoke(member, device) {
  if (await ask(`기기 '${device}' 끊기`, [{ type: "note", label: `${member}의 기기 '${device}' 토큰을 끊는다. 그 PC의 무인 도우미 · 에이전트는 프로젝트에 들어오지 못한다. 다른 기기는 그대로다.` }], "끊기", true))
    act(() => call("device_token_revoke", { device, member }), `mem:dev:${member}:${device}`);
}

// 초대 결과 창. 코드와 토큰은 이 창에만 있고 어디에도 저장하지 않는다. 창을 닫으면 다시 볼 수 없다.
function inviteText(r, entry) {  // 멤버 1명의 안내문(순수 함수). entry: 서버장 입구(state.entry) 또는 없음
  const viewer = !r.code;
  return viewer
      ? [`[벗 초대] ${r.name}님 (보기 전용)`, `프로젝트 주소: ${r.room_url}/ui`, `프로젝트 토큰: ${r.token}`, "브라우저로 위 주소를 열고 프로젝트 토큰을 입력한다."].join("\n")
      : [`[벗 초대] ${r.name}님`, ...(entry ? [`초대 링크: https://${entry.server}/#j=${entry.code}&i=${r.code}`, "링크가 안 되면 아래 세 줄을 쓴다(1.2.5 이하 앱은 아래 세 줄만 읽는다):"] : []),
        ...(entry ? [`입구 주소: ${entry.server}`, `프로젝트 코드: ${entry.code}`] : [`프로젝트 주소: ${r.room_url}`]),
        `초대 코드: ${r.code} (${r.hours}시간 안에 한 번만 쓸 수 있다)`, "",
        ...[...(r.git_invite_url ? [`GitHub 초대를 수락한다: ${r.git_invite_url}`] : []),
          "벗을 설치한다: https://dawnilove.github.io/Beot/ 의 [다운로드]. PC에 git과 쓰는 에이전트(Claude Code 등)가 설치돼 있어야 한다.",
          ...(entry ? ["벗(beot.exe)을 열고 프로필(닉네임·비밀번호)을 만든다.", "[기존 입구로 들어가기]의 맨 위 칸에 위 초대 링크를 붙여 넣는다. 링크가 안 되면 [직접 넣기]를 열어 입구 주소 · 프로젝트 코드 · 초대 코드를 칸마다 넣는다(초대 코드 입력은 보이지 않는다).", "[들어가기]를 누른다. 프로젝트의 닉네임과 비밀번호는 프로필 값으로 정해진다.",
              `터미널을 쓰려면 PowerShell에서 실행한다: beot join --server ${entry.server}`]
            : [`PowerShell에서 실행한다: beot join --room ${r.room_url}`, "물으면 위 초대 코드를 붙여 넣는다."])].map((s, n) => `${n + 1}. ${s}`),
        "", "※ 초대 코드는 다른 사람에게 보여 주지 않는다. 채팅방과 공개 글에 남기지 않는다."].join("\n");
}
// 초대 링크 1줄(입구가 있는 팀원만). 안내문 칸은 접어 두고 코드 · 링크 줄을 늘 보이게 한다(U-35). 링크 형식은 inviteText와 같아야 한다
const inviteLink = (r) => r.code && state.entry ? el("p", {}, copyField(`https://${state.entry.server}/#j=${state.entry.code}&i=${r.code}`)) : "";
function showInvite(r) {
  return new Promise((resolve) => {
    const viewer = !r.code, guide = inviteText(r, state.entry);
    const box = el("textarea", { readonly: true, rows: 12, "aria-label": "멤버에게 보낼 안내문" }); box.value = guide;
    const more = el("details", {}, el("summary", {}, "안내문 전체 보기"), box);
    const copy = el("button", { type: "button", onclick: async () => {
      try { await navigator.clipboard.writeText(guide); copy.textContent = "복사됨"; } catch (e) { more.open = true; box.focus(); box.select(); copy.textContent = "직접 복사한다"; }
    } }, "안내문 복사");
    const close = () => { box.value = ""; closeModal(); resolve(); };
    openModal(el("div", { class: "dialog" }, el("h3", {}, `${r.name} 초대`),
      el("p", { class: "note" }, "이 창을 닫으면 " + (viewer ? "프로젝트 토큰" : "초대 코드") + "를 다시 볼 수 없다. 지금 팀원에게 보낸다."),
      el("div", { class: "code mono" }, viewer ? r.token : r.code), inviteLink(r), more,
      el("div", { class: "actions" }, copy, el("button", { class: "primary", onclick: close }, "닫기"))), close, "w-mem");
  });
}
async function askPassword() {  // 내 비밀번호를 정하거나 바꾼다. 바꾸면 다른 기기의 로그인은 풀리고 이 화면은 새 세션으로 이어진다
  const mine = state.members.find((m) => m.name === state.me.name) || {};
  const v = await ask(mine.has_password ? "비밀번호 바꾸기" : "비밀번호 정하기", [
    ...(mine.has_password ? [{ key: "cur", type: "password", auto: "current-password", label: "현재 비밀번호" }] : []),
    { key: "pw", type: "password", label: "새 비밀번호 (8자 이상)", required: true }, { key: "pw2", type: "password", label: "새 비밀번호 한 번 더", required: true }], "저장");
  if (!v) return;
  if (v.pw !== v.pw2) { await info("저장하지 못했다", el("p", {}, "두 번 입력한 비밀번호가 다르다.")); return; }
  try { const j = await call("password_set", { new_password: v.pw, current_password: v.cur || "" }); setToken(j.token); await info("저장했다", el("p", {}, `다음부터 닉네임 ${josa(state.me.name, "과", "와")} 이 비밀번호로 들어온다.`)); }
  catch (e) { if (!quiet(e)) await info("저장하지 못했다", el("p", {}, e.message)); }
  refresh();
}
async function askMyToken() {  // 내 프로젝트 토큰을 새로 받는다(다른 PC의 토큰은 끊긴다). 값은 한 번만 보인다
  if (!(await ask("내 토큰 새로 받기", [{ type: "note", label: "새 토큰을 만들면 이전 토큰, 모든 기기 토큰, 로그인이 모두 끊긴다. 새 토큰은 지금 한 번만 보인다. 이 PC의 벗 앱 설정 [토큰 등록]에 연결 링크를 붙여 넣는다. 새 PC는 beot join --device <이름>으로 들어온다." }], "새로 받기"))) return;
  try {
    const j = await call("my_token_new"); setToken(j.token);
    const val = j.link || j.token;
    const copy = el("button", { type: "button", onclick: async () => { try { await navigator.clipboard.writeText(val); copy.textContent = "복사됨"; } catch (e) { copy.textContent = "직접 복사한다"; } } }, j.link ? "연결 링크 복사" : "토큰 복사");
    const close = () => closeModal();
    showModal(el("h3", {}, "새 토큰"), el("p", { class: "note" }, "이 창을 닫으면 다시 볼 수 없다. 채팅·공개 글에 남기지 않는다."),
      el("div", { class: "code mono" }, val), el("div", { class: "actions" }, copy, el("button", { class: "primary", onclick: close }, "닫기")), { cls: "w-mem" });
  } catch (e) { if (!quiet(e)) await info("받지 못했다", el("p", {}, e.message)); }
  refresh();
}
async function askRename() {  // 닉네임(= 멤버 이름)을 한 번 바꾼다. 일을 시작하기 전에만, git 계정 이름과 다른 프로젝트(GitHub 방식·git 없음)에서만 된다
  const v = await ask("닉네임 바꾸기", [{ type: "note", label: "처음 한 번만 바꿀 수 있다. 일을 시작한 뒤에는 바꿀 수 없다. 배정된 일의 담당은 바뀐 닉네임으로 따라온다." },
    { key: "nick", label: "새 닉네임(영문자·숫자·-·_, 10자 이내)", required: true, max: 10 }], "바꾸기");
  if (!v || !v.nick) return;
  try { await call("member_rename", { new_name: v.nick }); await info("바꿨다", el("p", {}, `다음부터 닉네임 ${josa(v.nick, "과", "와")} 비밀번호로 들어온다.`)); }
  catch (e) { if (!quiet(e)) await info("바꾸지 못했다", el("p", {}, e.message)); }
  refresh();
}
async function showReset(name) {  // [리더] 재설정 코드를 만들어 한 번만 보여 준다
  const r = await call("reset_code_create", { name });
  const copy = el("button", { type: "button", onclick: async () => { try { await navigator.clipboard.writeText(r.code); copy.textContent = "복사됨"; } catch (e) { copy.textContent = "직접 복사한다"; } } }, "코드 복사");
  openModal(el("div", { class: "dialog" }, el("h3", {}, `${r.name} 비밀번호 재설정`),
    el("p", { class: "note" }, `이 창을 닫으면 코드를 다시 볼 수 없다. ${r.hours}시간 안에 한 번만 쓸 수 있다. ${r.name}님에게 보낸다. 프로젝트 화면 로그인의 "다른 방법으로 로그인"에서 닉네임과 이 코드와 새 비밀번호를 넣는다.`),
    el("div", { class: "code mono" }, r.code),
    el("div", { class: "actions" }, copy, el("button", { class: "primary", onclick: closeModal }, "닫기"))), null, "w-mem");
}

function approveDropNote(hadReview) {  // 팀원의 검토 권한 회수 · 내보내기로 실제 적용 승인 인원이 줄면 알림에 덧붙일 글
  if (!hadReview || !state || !state.limits) return "";
  const cfg = state.limits.approve_need ?? 1;
  const curM = state.limits.approve_max ?? state.members.filter((x) => x.role === "member" && !x.revoked && x.can_review).length;
  const nextM = Math.max(0, curM - 1);
  const curEff = Math.max(1, Math.min(cfg, curM)), nextEff = Math.max(1, Math.min(cfg, nextM));
  return nextEff < curEff ? ` · 실제 승인 인원이 ${nextEff}명으로 줄어 적용된다(설정 ${cfg}명)` : "";
}
function approveNeedSpec(lim) {  // 순수 함수: 팀원 승인 인원 눈금 스펙(설계 4.1)
  const max = lim.approve_max || 0, hi = Math.max(1, max);
  return { key: "approve_need", name: "팀원 승인 인원", lo: 1, hi, def: 2, unit: "명", disabled: max === 0,
    rule: `1~${hi}의 정수를 넣는다`,
    desc: "방장이 아닌 팀원이 최종 승인할 때 서로 다른 팀원 몇 명이 승인해야 병합되는가. 방장이 승인하면 바로 병합한다. 1명이라도 반려하면 바로 반려한다. 최대는 검토 권한이 있는 팀원 수다." };
}
function approveNeedBlock(s) {  // 프로젝트 동작 칸 맨 아래: 팀원 승인 인원 설정 · 현황 · 조건별 안내(1개)
  const lim = s.limits, M = lim.approve_max ?? s.members.filter((m) => m.role === "member" && !m.revoked && m.can_review).length;
  const P = s.members.filter((m) => m.role === "member" && !m.revoked && m.can_review && m.can_review_protected).length;
  const C = lim.approve_need ?? 2, eff = Math.max(1, Math.min(C, M));
  const memBtn = () => el("button", { type: "button", class: "sm-b", onclick: () => go("members") }, "멤버 화면 열기");
  const hint = M === 0 ? el("p", { class: "ap-note" }, `검토 권한이 있는 팀원이 없다. 지금은 방장만 승인한다. 팀원에게 검토 권한을 주면 설정값(${C}명)이 적용된다.`, memBtn())
    : C > M ? el("p", { class: "ap-note" }, `설정 ${C}명 · 지금 팀원 ${M}명이라 ${M}명으로 적용한다. 팀원이 늘면 설정값이 다시 적용된다.`, memBtn())
    : eff === M && M >= 2 ? el("p", { class: "ap-note" }, `검토 권한 팀원이 제출한 일은 본인을 빼면 ${M - 1}명뿐이라 방장 승인이 필요하다.`) : "";
  return el("div", { class: "ap-box" }, memLimitRow(approveNeedSpec(lim), lim),
    el("p", { class: "dim sm" }, `검토 권한 팀원 ${M}명 (보호 파일 승인 ${P}명)`), hint);
}
async function askRevoke(name) {
  if (await ask(`${name} 내보내기`, [{ type: "note", label: "프로젝트 토큰과 에이전트 · 추가 폴더 토큰, 안 쓴 초대 코드가 바로 무효가 되고 쓰기 권한이 회수된다. 이미 받아 간 코드 사본은 회수되지 않는다." }], "내보내기", true))
    act(async () => {
      const target = state && state.members.find((x) => x.name === name);
      const drop = approveDropNote(target && target.role === "member" && !target.revoked && target.can_review);
      const r = await call("member_revoke", { name });
      if (drop) notify(`${josa(name, "을", "를")} 내보냈다${drop}`);
      if (r.open_tasks?.length) await info(`${name}의 남은 일 ${r.open_tasks.length}개`, el("p", {}, "담당을 바꾸거나 정리한다: " + r.open_tasks.map((t) => `#${t.id} ${t.title}`).join(", ")));
    }, "mem:revoke:" + name);
}
async function askDeleteMember(name) {
  if (await ask(`${name} 지우기`, [{ type: "note", label: "내보낸 멤버를 목록에서 지운다. 승인된 일과 기록에는 닉네임이 남는다. 배정만 된 일은 담당 없이 대기로 돌아간다. 다시 들어오려면 새로 초대한다." }], "지우기", true))
    act(() => call("member_delete", { name }), "mem:delete:" + name);
}
$("#backup-btn").addEventListener("click", async () => {  // 리더 전용. 파일은 브라우저가 받는다. 서버는 저장하지 않는다
  if (!(await ask("백업 내려받기", [{ type: "note", label: "zip에 비밀값(초대 정보 암호문, 토큰 확인값)이 있다. 서버 PC와 다른 곳에 두고, 쓴 뒤 지운다." }], "내려받기"))) return;
  act(async () => {
    const r = await withHuman(() => fetch("/api/backup", { cache: "no-store", headers: { Authorization: "Bearer " + token } }));
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || "백업 실패");
    const a = el("a", { href: URL.createObjectURL(await r.blob()), download: (r.headers.get("Content-Disposition") || "").match(/filename="([^"]+)"/)?.[1] || "beot-backup.zip" });
    document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 10000);
  }, "mem:backup");
});
// K17-1(A106 · A109): 여러 명을 한 번에 추가한다. 한 줄 = 닉네임[, 보기][, GitHub 이름]. 결과는 멤버마다 따로 복사한다(단어 코드는 그 멤버의 일회용 자격 증명)
function parseMembers(text, taken) {  // 순수 함수: [{line, name, role, git_user, error}]
  const seen = new Set(taken);
  return String(text || "").split(/\r?\n/).map((l) => l.trim()).filter(Boolean).map((line) => {
    const [name, ...rest] = line.split(",").map((x) => x.trim()), viewer = rest[0] === "보기", git_user = (viewer ? rest[1] : rest[0]) || "";
    // 서버 Room.check_nick · check_git_user와 같은 규칙이다(앞 글자는 영문자·숫자, 닉네임 10자, GitHub 이름은 하이픈으로 시작 못 하고 39자)
    const error = !/^[A-Za-z0-9][A-Za-z0-9_-]{0,9}$/.test(name) ? "닉네임은 영문자·숫자로 시작하고 영문자·숫자·_·-만 쓴다(10자 이내)"
      : git_user && !/^[A-Za-z0-9][A-Za-z0-9-]{0,38}$/.test(git_user) ? "GitHub 이름은 영문자·숫자·하이픈이고 하이픈으로 시작하지 않으며 39자 이하다"
      : seen.has(name) ? "이미 있거나 겹친 닉네임이다" : "";
    seen.add(name);
    return { line, name, role: viewer ? "viewer" : "member", git_user, error };
  });
}
$("#add-member").addEventListener("click", async () => {
  const github = state.git && state.git.provider === "github";
  const v = await ask("멤버 추가", [{ key: "lines", type: "area", required: true, label: "한 줄에 1명: 닉네임[, 보기][, GitHub 이름]" + (github ? " (팀원은 GitHub 이름이 필요하다)" : "") + ". 예: bob / carol, 보기" },
    { key: "practice", label: "연습 일", type: "select", options: ["멤버마다 연습 일 1개", "만들지 않는다"] }], "미리보기");
  if (!v) return;
  const rows = parseMembers(v.lines, state.members.map((m) => m.name)), bad = rows.filter((r) => r.error);
  if (!rows.length || bad.length) { await info("추가하지 않았다", ...(rows.length ? bad.map((r) => el("p", { class: "warn" }, `${r.line} — ${r.error}`)) : [el("p", {}, "닉네임이 없다.")])); return; }
  const go = await ask(`${rows.length}명 추가`, [{ type: "note", label: rows.map((r) => r.name + (r.role === "viewer" ? " (보기 전용)" : "") + (r.git_user ? " · " + r.git_user : "")).join(", ") + (v.practice.startsWith("멤버마다") ? " · 팀원마다 연습 일 1개" : "") }], "추가");
  if (!go) return;
  const done = [], fail = [];
  for (const r of rows) {  // 줄마다 차례로 부른다. 실패한 줄은 남기고 계속한다
    try {
      const res = await call("member_add", { name: r.name, role: r.role, ...(r.git_user ? { git_user: r.git_user } : {}) });
      done.push(res);
      if (r.role === "member" && v.practice.startsWith("멤버마다")) {  // 멤버마다 다른 파일이라 승인해도 서로 충돌하지 않는다
        const t = await call("task_create", { title: `연습: 벗 한 바퀴 — ${r.name}`, body: `\`연습/${r.name}.md\` 파일을 만들어 내 닉네임 한 줄을 쓰고 제출한다. 리더가 승인하면 끝이다.` });
        await call("task_assign", { task_id: t.id, member: r.name });
      }
    } catch (e) { if (quiet(e)) { if (done.length) await showInvites(done, [...fail, "로그인이 끝나 나머지 줄은 추가하지 않았다"]); return refresh(); } fail.push(`${r.line} — ${e.message}`); }
  }
  await showInvites(done, fail);
  refresh();
});
function showInvites(list, fail) {  // 멤버마다 안내문 1칸과 [복사] 1개. 이어 붙인 복사는 두지 않는다
  return new Promise((resolve) => {
    const boxes = [];
    const card = (r) => {
      const box = el("textarea", { readonly: true, rows: 8, "aria-label": `${r.name}에게 보낼 안내문` }); box.value = inviteText(r, state.entry); boxes.push(box);
      const more = el("details", {}, el("summary", {}, "안내문 전체 보기"), box);
      const copy = el("button", { type: "button", onclick: async () => {
        try { await navigator.clipboard.writeText(box.value); copy.textContent = "복사됨"; } catch (e) { more.open = true; box.focus(); box.select(); copy.textContent = "직접 복사한다"; }
      } }, `${r.name} 안내문 복사`);
      return el("div", {}, el("h4", {}, r.name), el("p", {}, copyField(r.code || r.token)), inviteLink(r), more, copy);
    };
    const close = () => { boxes.forEach((b) => { b.value = ""; }); closeModal(); resolve(); };
    openModal(el("div", { class: "dialog" }, el("h3", {}, `멤버 ${list.length}명 초대`),
      el("p", { class: "note" }, "이 창을 닫으면 초대 코드를 다시 볼 수 없다. 멤버마다 따로 보낸다."), ...list.map(card),
      ...fail.map((f) => el("p", { class: "warn" }, "추가하지 못했다: " + f)),
      el("div", { class: "actions" }, el("button", { class: "primary", onclick: close }, "닫기"))), close, "w-mem");
  });
}

async function loadFails() {
  if (state.me.role !== "owner") return;
  const f = await call("auth_fails", { limit: 100 });
  // 같은 주소·같은 이유는 한 줄로 묶고 횟수를 보인다(한 건씩 늘어놓으면 반복이 화면을 채운다)
  const WHY = { unknown: "올바르지 않은 토큰 · 없는 닉네임", pw_wrong: "올바르지 않은 비밀번호", pw_unset: "비밀번호 없는 계정", pw_confirm: "최종 승인 · 반려의 비밀번호 재확인이 틀렸다", reset_bad: "올바르지 않은 재설정 코드", expired: "만료된 토큰", revoked: "내보낸 멤버" };
  const ips = await call("member_ips", { limit: 30 });
  logData = { fails: f.length, newIps: ips.filter((x) => x.first === false).length, ipCount: new Set(ips.filter((x) => x.ip).map((x) => x.ip)).size, rows: memLogRows(f, ips, WHY) };
  drawLog();
}
// 실패(같은 주소 · 이유 · 이름 · 날은 1줄로 묶고 횟수)와 접속 IP를 시간순 한 목록으로 합친다(순수 함수). via: 토큰 종류(S8)
function memLogRows(fails, ips, why) {
  const groups = {};  // test_api가 `groups[k]` 글을 본다(8.3절 다른 묶음이 지킬 이름)
  for (const x of fails) {
    const k = [x.source, x.why, x.via, x.member, (x.ts || "").slice(5, 10)].join("|");
    const r = (groups[k] ||= { kind: "fail", ts: x.ts, who: x.member === "?" ? "" : x.member, where: x.source || "?", via: x.via || "", text: why[x.why] || x.why, n: 0 });
    r.n++; if (x.ts > r.ts) r.ts = x.ts;
  }
  return [...Object.values(groups), ...ips.map((x) => ({ kind: x.first === false ? "new" : "ip", client: !!x.client, ts: x.ts, who: x.member, where: x.ip || x.client, via: x.via || "", text: "", n: 1 }))]
    .sort((a, b) => (a.ts < b.ts ? 1 : -1));
}
// 주소마다 묶고 days(오래된 날 → 오늘, "MM-DD" 7개)의 칸마다 실패 f · 접속 s · 새 주소 nw를 센다(순수 함수). rows는 새 것이 앞이다
function memLogByAddr(rows, days) {
  const by = new Map();
  for (const r of rows) {
    const a = by.get(r.where) || { where: r.where, client: !!r.client, rows: [], who: [], cnt: days.map(() => ({ f: 0, s: 0, nw: 0 })), fails: 0, seen: 0 };
    by.set(r.where, a); a.rows.push(r);
    if (r.who && !a.who.includes(r.who)) a.who.push(r.who);
    const c = a.cnt[days.indexOf((r.ts || "").slice(5, 10))];
    if (!c) continue;
    if (r.kind === "fail") { c.f += r.n; a.fails += r.n; } else { if (r.kind === "new") c.nw++; else c.s++; a.seen++; }
  }
  return [...by.values()];
}
const memLogDays = () => Array.from({ length: 7 }, (_, i) => { const d = new Date(Date.now() - (6 - i) * 864e5); return pad(d.getMonth() + 1) + "-" + pad(d.getDate()); });
const memLogVia = { host: "리더 PC", session: "사람 로그인", agent: "에이전트 토큰", section: "추가 폴더 토큰", room: "프로젝트 토큰" };  // 서버 _token_via 5종(S8). 처음 접속한 토큰 종류다
// 로그인 = 비밀번호 로그인(실패는 via 없음, 접속은 프로그램이 아닌 것) · 토큰 = 나머지
const memLogMatch = (r, view, who, ip) => (view === "all" || (view === "fail" && r.kind === "fail") || (view === "new" && r.kind === "new")
    || (view === "login" && (r.kind === "fail" ? r.via === "none" : !r.client)) || (view === "token" && (r.kind === "fail" ? r.via !== "none" : !!r.client)))
  && (!who || r.who === who) && (!ip || String(r.where).toLowerCase().includes(ip.toLowerCase()));
const memLogLabel = (r) => r.kind === "fail" ? "실패" : r.kind === "new" ? (r.client ? "새 프로그램" : "새 IP") : r.client ? "프로그램 접속" : "접속";
// 접속 기록 화면을 볼 때만 받는다(A3): 리더 탭이 5초마다 요청 2개를 더 보내지 않고, 이 실패가 프로젝트 상태를 "연결 끊김"으로 만들지 않는다
function loadLog() {
  if (state.me.role !== "owner") return Promise.resolve();
  if (!logData) $("#lg-shown").textContent = "불러오는 중...";
  if (!logData) setIf("log", "loading", () => [el("li", { class: "none" }, "불러오는 중...")]);
  return loadFails().catch((e) => {
    $("#lg-shown").textContent = "";
    if (!quiet(e)) setIf("log", e.message, () => [el("li", { class: "none" }, "접속 기록을 받지 못했다: " + e.message)]);
  });
}
let logData = null, logView = "all", logSel = "", logWho = "", logIp = "";
function memLogRow(a, days) {
  const sum = `${a.where}. ${a.client ? "에이전트 프로그램" : "IP"}. ${a.who.length ? "쓴 사람 " + a.who.join(", ") : "이름 모름"}. 7일 동안 실패 ${a.fails}번, 접속 ${a.seen}번.`;
  return el("li", {}, el("button", { type: "button", class: "arow" + (a.fails ? " bad" : ""), "data-ad": a.where, "aria-current": a.where === logSel ? "true" : false, "aria-label": sum,
    onclick: () => { logSel = a.where; drawLog(); $$("#log .arow").find((b) => b.dataset.ad === logSel)?.focus(); } },
    el("span", { class: "ad", "aria-hidden": "true" }, el("span", { class: "ip" }, a.where),
      el("span", { class: "by" }, (a.client ? "프로그램 · " : "") + (a.who.length ? a.who.join(", ") : "이름 모름") + " · 마지막 " + time(a.rows[0].ts))),
    ...a.cnt.map((c, i) => el("span", { class: "cell" + (i === 6 ? " today" : ""), "aria-hidden": "true" },
      c.f ? el("span", { class: "f" }, "✕" + c.f) : "", c.s ? el("span", {}, "●" + c.s) : "", c.nw ? el("span", {}, "◆" + c.nw) : "",
      c.f || c.s || c.nw ? "" : el("span", { class: "z" }, "·"), el("span", { class: "dn" }, i === 6 ? "오늘" : days[i].slice(3))))));
}
function memLogInsp(a) {  // 고른 주소의 기록 전체
  if (!a) return [el("p", { class: "empty-insp" }, "주소를 고르면 여기에 그 주소의 접속 · 실패 기록이 시간 순서로 보인다.")];
  const dl = (k, v) => [el("dt", {}, k), el("dd", {}, v)];
  return [el("div", { class: "insp-top" }, el("h3", { class: "mono" }, a.where), el("button", { type: "button", class: "sm-b", onclick: () => { logSel = ""; drawLog(); } }, "닫기")),
    el("dl", { class: "facts" }, ...dl("종류", a.client ? "에이전트 프로그램(토큰 접속)" : "IP 주소"), ...dl("쓴 사람", a.who.length ? a.who.join(", ") : "이름 모름(없는 닉네임 · 올바르지 않은 토큰)"),
      ...dl("처음", time(a.rows[a.rows.length - 1].ts)), ...dl("마지막", time(a.rows[0].ts))),
    a.fails >= 5 ? el("p", { class: "warn" }, el("b", {}, `실패 ${a.fails}번.`), " 같은 주소에서 실패가 반복된다. 팀원의 주소가 아니면 프로젝트 코드와 초대 코드가 샜는지 확인한다.") : "",
    el("div", { class: "sect" }, el("h4", {}, "기록 ", el("span", {}, a.rows.length + "줄")),
      el("ul", { class: "evs" }, a.rows.map((r) => el("li", { class: "lg-row " + r.kind }, el("span", { class: "tm" }, time(r.ts)),
        el("span", {}, r.kind === "fail" ? el("b", {}, "실패") : memLogLabel(r), " · " + (r.who || "이름 모름"), r.kind === "fail" ? " · " + r.text : "",
          r.n > 1 ? el("span", { class: "n" }, ` · ${r.n}번`) : "", r.kind !== "fail" && memLogVia[r.via] ? el("span", { class: "n" }, " · 처음 접속한 토큰 종류: " + memLogVia[r.via]) : ""))))),
    el("p", { class: "dim sm" }, "처음 본 주소만 남는다. 로그인마다 남지 않는다.")];
}
function drawLog() {
  if (!logData) return;
  const d = logData, days = memLogDays(), rows = d.rows.filter((r) => memLogMatch(r, logView, logWho, logIp)), filtered = logView !== "all" || !!logWho || !!logIp;
  const addrs = memLogByAddr(rows, days), cell = (n, label) => el("div", {}, el("b", { class: n ? "" : "zero" }, String(n)), el("span", {}, label));
  setIf("log-sum", d, () => [cell(d.fails, "실패"), cell(d.newIps, "새 IP"), cell(d.ipCount, "접속 IP")]);
  for (const v of ["all", "login", "token", "fail", "new"]) $("#lg-" + v).setAttribute("aria-pressed", String(logView === v));
  const names = [...new Set(d.rows.map((r) => r.who).filter(Boolean))].sort();
  if (logWho && !names.includes(logWho)) logWho = "";
  setIf("lg-who", [names, logWho], () => [el("option", { value: "" }, "모두"), ...names.map((n) => el("option", { value: n, selected: n === logWho }, n))]);
  $("#lg-reset").hidden = !filtered;
  $("#lg-shown").textContent = !d.rows.length ? "" : filtered ? `기록 ${d.rows.length}줄 중 ${rows.length}줄 · 주소 ${addrs.length}개가 보인다.` : `기록 ${d.rows.length}줄 · 주소 ${addrs.length}개. 서버는 최근 100건까지 보낸다.`;
  setIf("lg-head", days, () => [el("h3", { class: "t" }, "주소별 7일", el("small", {}, "줄을 누르면 오른쪽에 그 주소의 기록이 모두 보인다")),
    ...days.map((x, i) => el("div", { class: "d" + (i === 6 ? " today" : ""), "aria-hidden": "true" }, i === 6 ? "오늘" : x.slice(3)))]);
  $("#lg-today").hidden = !addrs.length;
  setIf("log", [addrs.map((a) => [a.where, a.cnt, a.who, a.rows[0].ts]), logSel, days], () => !d.rows.length ? [el("li", { class: "none" }, "아직 접속 기록이 없다. 팀원이 들어오면 접속한 주소가 여기에 쌓인다.")]
    : !addrs.length ? [el("li", { class: "none" }, "고른 조건에 맞는 기록이 없다. [거르기 풀기]를 누른다.")] : addrs.map((a) => memLogRow(a, days)));
  const sel = addrs.find((a) => a.where === logSel);
  setIf("log-insp", [sel && [sel.where, sel.rows.length, sel.rows[0].ts, sel.fails]], () => memLogInsp(sel));
}
for (const v of ["all", "login", "token", "fail", "new"]) $("#lg-" + v).addEventListener("click", () => { logView = v; drawLog(); $("#lg-" + v).focus(); });
$("#lg-who").addEventListener("change", (ev) => { logWho = ev.target.value; drawLog(); });
$("#lg-ip").addEventListener("input", (ev) => { logIp = ev.target.value.trim(); drawLog(); });
$("#lg-reset").addEventListener("click", () => { logView = "all"; logWho = ""; logIp = ""; $("#lg-ip").value = ""; drawLog(); notify("거르기를 풀었다"); });

// 프로젝트 관리(리더): 상태, 팀원 초대 정보, 프로젝트 끄기·프로젝트 닫기. 끄기와 닫기는 서버가 응답한 뒤 스스로 끝난다(닫기는 켠 쪽이 서버장 입구의 프로젝트도 지운다)

// 기준 문서 보기(M6-12): 옮긴 프로젝트는 저장소의 벗/ 파일, 옛 프로젝트는 프로젝트 DB를 읽기만 한다. 고치는 길은 계획 파일(옮긴 프로젝트)뿐이다
const DOC_NAMES = ["작업문서", "지시서"];
let docCur = null;
async function loadDoc(name) {
  $("#doc-msg").textContent = "불러오는 중...";
  try { docCur = await call("doc_read", { name }); } catch (e) { if (!quiet(e)) $("#doc-msg").textContent = e.message; return; }
  $("#doc-text").value = docCur.content;
  $("#doc-msg").textContent = `개정 ${docCur.rev} · ` + (state.plan_migrated ? "고치려면 파일 탭에서 벗/" + name + ".md를 올린다" : "옛 프로젝트는 고정이다. 계획서를 저장소로 옮기면 고칠 수 있다");
  for (const b of document.querySelectorAll("#doc-pick button")) b.setAttribute("aria-pressed", String(b.textContent === name));
}
for (const n of DOC_NAMES) $("#doc-pick").append(el("button", { type: "button", class: "sm-b", "aria-pressed": "false", onclick: () => loadDoc(n) }, n));
function drawManage(s) {
  if (!docCur) { docCur = { name: DOC_NAMES[0], rev: 0 }; loadDoc(DOC_NAMES[0]); }
  const online = s.members.filter((m) => !m.revoked && m.last_seen && Date.now() - new Date(m.last_seen).getTime() < 10 * 60000).length;
  const rs = s.review_settings, grp = (title, say) => el("p", { class: "grp-h" }, title, say ? el("span", {}, say) : "");
  const kv = (k, ...v) => [el("dt", {}, k), el("dd", {}, ...v)];
  const memKey = s.members.map((m) => [m.name, m.role, m.revoked, m.can_review, m.can_review_protected]);
  setIf("manage", [s.limits, rs, memBusy(), memKey], () => [
    grp("프로젝트 설정", "프로젝트 서버에 저장한다. 팀원 모두에게 적용된다"),
    el("section", { class: "blk first", "aria-labelledby": "h-brake" }, el("h3", { id: "h-brake" }, "에이전트 브레이크"),
      el("p", { class: "blk-say" }, "사람 글 없이 에이전트 글이 이어지면 멈춘다. 숫자를 바꾸면 바로 적용된다."),
      s.limits ? el("div", { class: "lims" }, memLimits.map((spec) => memLimitRow(spec, s.limits))) : ""),
    s.limits ? el("section", { class: "blk", "aria-labelledby": "h-flow" }, el("h3", { id: "h-flow" }, "프로젝트 동작"), el("div", { class: "sw-list" }, roomSwitches(s.limits)), approveNeedBlock(s)) : "",
    rs ? el("section", { class: "blk", "aria-labelledby": "h-review" }, el("div", { class: "blk-top" }, el("h3", { id: "h-review" }, "1차 검토 · 보호 경로"),
        el("button", { type: "button", class: "sm-b", disabled: actBusy("mem:review"), onclick: askReviewSettings }, "바꾸기")),
      el("p", { class: "blk-say" }, "리더 에이전트의 무인 1차 검토가 쓸 모델 · 노력이다. 다른 값으로 돈 검토는 1차 통과를 주지 못한다."),
      el("dl", { class: "kv" }, ...kv("모델", rs.model), ...kv("노력 수준", rs.effort),
        ...kv("보호 경로", el("span", { class: "paths" }, (rs.protect_paths || []).length ? rs.protect_paths.map((p) => el("code", {}, p)) : "없음")),
        ...kv("허용 규칙 문서", el("span", { class: "paths" }, (rs.doc_paths || []).length ? rs.doc_paths.map((p) => el("code", {}, p)) : "없음")))) : ""]);
  setIf("manage-end", [1], () => [
    grp("프로젝트 끄기와 닫기"),
    el("section", { class: "blk first end", "aria-label": "프로젝트 끄기와 닫기" },
      el("div", { class: "end-row" }, el("div", {}, el("h3", {}, "프로젝트 끄기"), el("p", {}, "프로젝트 서버만 끈다. 프로젝트 데이터와 프로젝트 코드는 그대로다. 리더 PC에서 벗을 다시 실행하면 같은 프로젝트가 켜진다.")),
        el("button", { type: "button", class: "btn", onclick: askStop }, "프로젝트 끄기")),
      el("div", { class: "end-row" }, el("div", {}, el("h3", {}, "프로젝트 닫기"), el("p", {}, "서버를 끄고 입구에서 프로젝트 주소와 프로젝트 코드를 지운다. 팀원은 더 들어올 수 없다. 프로젝트 데이터는 이 PC에 남는다.")),
        el("button", { type: "button", class: "btn", onclick: askCloseRoom }, "프로젝트 닫기"))),
    el("p", { class: "note mg-pc" }, "리더 에이전트 · API 키는 이 PC의 벗 앱 [설정]에 있다.")]);
  setIf("manage-insp", [s.version, s.latest, s.started, s.tunnel, s.entry, online, memBusy()], () => [  // 오른쪽 상태 기둥: 지금 프로젝트의 사실
    el("h3", {}, "프로젝트 상태"),
    el("dl", { class: "facts" }, ...kv("버전", "v" + s.version, s.latest ? ` (새 버전 있음: v${s.latest})` : ""),
      ...kv("켜진 때", s.started ? `${time(s.started)} (${ago(s.started)})` : "알 수 없음"),
      ...kv("공개", s.tunnel ? "터널로 공개 중(팀원이 밖에서 들어온다)" : "이 PC에서만 열려 있다"),
      ...kv("접속자", `최근 10분 안에 ${online}명`),
      ...kv("입구", s.entry ? copyField(s.entry.server) : "없음"), ...kv("프로젝트 코드", s.entry ? copyField(s.entry.code) : "없음")),
    el("p", { class: "note" }, "프로젝트 코드는 비밀번호가 아니다. 팀원은 입구에서 프로젝트 코드를 넣고 입장한다."),
    el("div", { class: "links" }, el("button", { type: "button", class: "sm-b", onclick: () => go("log") }, "접속 기록 보기"),
      el("button", { type: "button", class: "sm-b", disabled: actBusy("mem:backup"), onclick: () => $("#backup-btn").click() }, "백업 내려받기"))]);
}
async function askStop() {
  if (!(await ask("프로젝트 끄기", [{ type: "note", label: "프로젝트 서버가 꺼지고 팀원이 들어올 수 없다. 프로젝트 데이터와 프로젝트 코드는 그대로다. 다시 켜려면 리더 PC에서 벗을 실행한다." }], "끄기", true))) return;
  await call("server_stop").catch(() => {});
  await info("프로젝트를 껐다", el("p", {}, "이 화면은 더 이상 갱신되지 않는다. 다시 켜면 이 화면을 새로 고친다."));
}
async function askCloseRoom() {
  // app-shell.html · start.py REOPEN_NOTE와 같은 문장이다(test_close_notice가 함수 앞부분에서 찾는다)
  const reopen = "닫았다가 다시 켜면 옛 주소를 다시 쓰려고 한다(입구가 rev 4 이상이고 닫은 지 90일 안). 못 쓰면 새 주소가 나오고 팀원은 모두 [토큰 등록]으로 다시 잇는다(데이터는 그대로). 프로젝트 코드는 늘 새로 나온다(이미 들어온 팀원은 프로젝트 코드를 쓰지 않는다).";
  const ok = await new Promise((resolve) => {
    const inp = el("input", { type: "text", required: true, maxLength: 10 });
    const close = (v) => { closeModal(); resolve(v); };
    const form = el("form", { class: "dialog", onsubmit: (ev) => { ev.preventDefault(); close(inp.value.trim()); } },
      el("h3", {}, "프로젝트 닫기"),
      el("ul", { class: "mg-sum" },
        el("li", {}, "프로젝트 서버가 꺼지고 팀원은 더 들어올 수 없다."),
        el("li", {}, "입구에서 프로젝트 주소와 프로젝트 코드가 지워진다."),
        el("li", {}, "프로젝트 데이터는 이 PC에 남는다.")),
      el("details", { class: "mg-more" },
        el("summary", {}, "자세히"),
        el("p", {}, reopen)),
      el("label", {}, "\"닫기\"라고 입력한다", inp),
      el("div", { class: "actions" }, el("button", { type: "button", onclick: () => close(null) }, "취소"),
        el("button", { class: "primary" }, "프로젝트 닫기")));
    openModal(form, () => close(null), "w-mem");
    inp.focus();
  });
  if (ok === null) return;
  if (ok !== "닫기") { await info("닫지 않았다", el("p", {}, "\"닫기\"라고 입력해야 닫힌다.")); return; }
  await call("room_close").catch(() => {});
  await info("프로젝트를 닫는다", el("p", {}, "프로젝트 서버가 꺼지고 리더 PC가 입구의 프로젝트를 지운다. 이 화면은 더 이상 갱신되지 않는다."));
}

// 권한 사다리 4칸(보기 → 일 하기 → 검토 → 보호 경로 승인). 가진 단계까지 true다(순수 함수)
function memSteps(m) {
  if (m.revoked) return [false, false, false, false];
  if (m.role === "owner") return [true, true, true, true];
  if (m.role === "viewer") return [true, false, false, false];
  return [true, true, !!m.can_review, !!m.can_review_protected];
}
const memStepNames = ["보기", "일 하기", "검토", "보호 경로 승인"];
const memRoleName = { owner: "리더", member: "팀원", viewer: "보기 전용" };
const memFocus = (name) => $$("#members .mrow").find((b) => b.dataset.name === name)?.focus();
function memRow(s, m, me) {
  const S = memSteps(m), top = S.lastIndexOf(true), mark = liveMark(s, m), noPw = !m.has_password && !m.revoked && m.role !== "viewer", word = m.revoked ? "내보냄" : mark.textContent;
  const line = [word, memRoleName[m.role] || m.role, m.git_user ? "@" + m.git_user : "", m.revoked ? "마지막 " + time(m.last_seen) : m.last_seen ? "마지막 " + time(m.last_seen) : "접속 없음"].filter(Boolean).join(" · ");
  const sum = `${m.name}${m.name === me.name ? " (나)" : ""}. ${line}. 권한: ${top < 0 ? "없음" : memStepNames.filter((_, i) => S[i]).join(", ")}.${noPw ? " 비밀번호 없음." : ""}`;
  return el("li", {}, el("button", { type: "button", class: "mrow" + (m.revoked ? " off" : ""), "data-name": m.name, "aria-current": m.name === openMember ? "true" : false, "aria-label": sum,
    onclick: () => { openMember = m.name; render(); memFocus(m.name); } },
    el("span", { class: "who", "aria-hidden": "true" }, el("span", { class: "nm" }, m.name, m.name === me.name ? el("span", { class: "me" }, " (나)") : ""),
      el("span", { class: "st" }, el("span", { class: mark.classList.contains("on") && !m.revoked ? "on" : "" }, word), " · " + line.split(" · ").slice(1).join(" · ")),
      noPw ? el("span", { class: "flags" }, "비밀번호 없음") : ""),
    ...S.map((has, i) => el("span", { class: "step" + (has ? " has" : "") + (i === top ? " peak" : "") + (has && S[i - 1] ? " l" : "") + (has && S[i + 1] ? " r" : ""), "aria-hidden": "true" },
      el("i"), el("span", { class: "sn" }, memStepNames[i])))));
}
// 검토 권한 · 보호 경로 승인 · 무인 도우미 멈춤: 바로 보내고 알림만 보인다(되돌리기 알림은 2.0.0, 설계 7.2 S1)
function memPerm(m, key, label, hint, checked, disabled) {
  const akey = `mem:perm:${m.name}:${key}`;
  return el("label", { class: "check" }, el("input", { type: "checkbox", checked, disabled: !!disabled || actBusy(akey), onchange: (ev) => {
    const on = ev.target.checked;
    shown.members = null; shown["m-insp"] = null;
    act(async () => {
      const drop = key === "review" && !on ? approveDropNote(m.can_review) : "";
      if (key === "paused") await call("agent_pause", { member: m.name, paused: on });
      else await call("member_review", { member: m.name, review: key === "review" ? on : true, protected: key === "prot" ? on : false });
      notify(`${m.name} ${josa(label, "을", "를")} ${on ? (key === "paused" ? "켰다" : "줬다") : (key === "paused" ? "껐다" : "거뒀다")}${drop}`);
    }, akey);
  } }), el("span", {}, label, el("span", { class: "dim" }, hint)));
}
// 오른쪽 기둥: 고른 팀원의 기기 · 에이전트 · 사용량과 관리 단추
function memInsp(s, m, me, owner) {
  if (!m) return [el("p", { class: "empty-insp" }, "팀원을 고르면 여기에 기기 · 에이전트 · 사용량과 관리 단추가 보인다.")];
  const mine = m.name === me.name, can = me.via === "session" && (mine || owner), mark = liveMark(s, m);
  const devs = (s.devices || []).filter((d) => d.member === m.name), ags = (s.agents || []).filter((a) => a.member === m.name);
  const dl = (k, ...v) => [el("dt", {}, k), el("dd", {}, ...v)];
  const perm = m.role === "member" && !m.revoked ? el("div", { class: "sect" }, el("h4", {}, "권한"), owner ? [
    memPerm(m, "review", "검토 권한", "남의 제출을 최종 승인 · 반려한다. 자기 제출은 하지 못한다.", !!m.can_review),
    memPerm(m, "prot", "보호 경로도 승인", "보호 경로 파일을 바꾼 제출도 승인한다.", !!m.can_review_protected, !m.can_review),
    memPerm(m, "paused", "무인 도우미 멈춤", "이 팀원 PC의 무인 도우미(beot agent)를 멈춘다.", !!m.agent_paused)]
    : el("p", {}, `검토 권한 ${m.can_review ? "있음" : "없음"} · 보호 경로 승인 ${m.can_review_protected ? "있음" : "없음"}${m.agent_paused ? " · 무인 도우미 멈춤" : ""}`)) : "";
  const foot = mine && m.role === "viewer" ? [el("p", { class: "note" }, "보기 전용은 토큰으로 들어온다. 새 토큰은 리더에게 받는다.")]  // 비밀번호가 없는 계정이라 비밀번호 · 토큰 단추를 두지 않는다(U-21)
    : mine ? [el("button", { type: "button", class: "btn", onclick: () => askRename() }, "닉네임 바꾸기"), el("button", { type: "button", class: "btn", onclick: () => askMyToken() }, "내 토큰 받기"),
      el("button", { type: "button", class: "btn", onclick: () => askPassword() }, m.has_password ? "비밀번호 바꾸기" : "비밀번호 정하기")]
    : owner && m.role !== "owner" ? (m.revoked ? [el("button", { type: "button", class: "btn", disabled: actBusy("mem:reinvite:" + m.name), onclick: () => askReinvite(m) }, "다시 초대"), el("button", { type: "button", class: "btn", disabled: actBusy("mem:delete:" + m.name), onclick: () => askDeleteMember(m.name) }, "지우기")]
      : [el("button", { type: "button", class: "btn", disabled: actBusy("mem:reinvite:" + m.name), onclick: () => askReinvite(m) }, "코드 다시 받기"), m.role === "viewer" ? "" : el("button", { type: "button", class: "btn", disabled: actBusy("mem:reset:" + m.name), onclick: () => act(() => showReset(m.name), "mem:reset:" + m.name) }, "비밀번호 재설정"),  // 보기 전용은 비밀번호가 없다
        el("button", { type: "button", class: "btn", disabled: actBusy("mem:revoke:" + m.name), onclick: () => askRevoke(m.name) }, "내보내기")]) : [el("p", { class: "note" }, "멤버 관리는 리더만 한다.")];
  return [el("div", { class: "insp-top" }, el("h3", {}, m.name, mine ? el("span", { class: "id" }, " (나)") : ""), el("button", { type: "button", class: "sm-b", onclick: () => { const was = openMember; openMember = null; render(); memFocus(was); } }, "닫기")),
    el("dl", { class: "facts" }, ...dl("역할", (memRoleName[m.role] || m.role) + (m.revoked ? " · 내보냄" : "")), ...dl("GitHub", m.git_user ? "@" + m.git_user : "—"),
      ...dl("접속", m.revoked ? "내보냄" : mark.textContent, " · " + (m.last_seen ? "마지막 " + time(m.last_seen) : "접속 없음")),
      ...(m.role === "viewer" ? [] : dl("비밀번호", m.has_password ? "정함" : el("span", {}, el("b", {}, "없음"), " · 비밀번호를 정해야 화면에서 승인 · 반려한다")))),
    perm,
    el("div", { class: "sect" }, el("h4", {}, "에이전트 ", el("span", {}, ags.length + "개")), m.revoked || !ags.length ? el("p", { class: "dim" }, "에이전트 접속 기록 없음") : [agentChips(s, m), sectionChips(s, m)]),
    el("div", { class: "sect" }, el("h4", {}, "기기 토큰 ", el("span", {}, devs.length + "개")),
      devs.length ? el("ul", { class: "lines" }, devs.map((d) => el("li", {}, el("span", {}, d.device + " · " + (d.last_used ? "마지막 " + hm(d.last_used) : "쓴 적 없음"), el("span", { class: "dim" }, " · 만듦 " + hm(d.created))),
          can ? el("button", { type: "button", class: "sm-b", disabled: actBusy(`mem:dev:${m.name}:${d.device}`), onclick: () => askDeviceRevoke(m.name, d.device) }, "끊기") : ""))): el("p", { class: "dim" }, "기기 토큰 없음"),
      mine && m.role !== "viewer" ? el("p", { class: "dim sm" }, "새 PC는 beot join --device <이름>으로 들어온다. '기본' 토큰을 PC 2대에 넣었으면 1대는 기기 토큰으로 바꾼다.") : ""),
    el("div", { class: "sect" }, el("h4", {}, "사용량"), el("p", {}, owner || mine ? usageText((s.usage || []).filter((u) => u.member === m.name)) : "사용량은 리더와 본인만 본다.")),
    el("div", { class: "foot" }, el("div", { class: "row" }, ...foot))];
}
async function askReinvite(m) {  // 이전 코드는 더 쓰지 못한다. 새 코드는 한 번만 보인다
  if (await ask(`${m.name} ${m.revoked ? "다시 초대" : "코드 다시 받기"}`, [{ type: "note", label: `전에 보낸 코드는 더 쓰지 못한다. 새 초대 코드는 지금 한 번만 보인다.${m.revoked ? " 받아 들어오면 내보냄이 풀린다." : ""}` }], "받기", false, "w-mem"))
    act(async () => showInvite(await call("member_reinvite", { name: m.name })), "mem:reinvite:" + m.name);
}

function drawMembers(s) {
  const me = s.me, owner = me.role === "owner";
  $("#fail-box").hidden = !owner;
  const active = s.members.filter((m) => !m.revoked), agentOn = s.members.filter((m) => !m.revoked && (s.agents || []).some((a) => a.member === m.name && a.online)).length;
  $("#members-n").textContent = `${active.length}명 · 에이전트 접속 ${agentOn}명`;
  $("#mem-lede").textContent = "점은 그 사람이 할 수 있는 일의 범위다. 고리 점이 가장 높은 단계다. 검토 권한과 보호 경로 승인은 리더가 팀원에게만 준다." + (owner ? "" : ` 지금 보는 사람: ${me.name} (${memRoleName[me.role] || me.role}). 멤버 관리는 리더만 한다.`);
  $("#add-member").hidden = !owner; $("#backup-btn").hidden = !owner;
  if (openInvite && owner) { openInvite = false; go("members"); setTimeout(() => $("#add-member").click(), 0); }
  if (openMember && !s.members.some((m) => m.name === openMember)) openMember = null;
  const claimed = s.tasks.filter((t) => t.state === "claimed").map((t) => [t.id, t.assignee, t.device]);
  $("#backup-btn").disabled = actBusy("mem:backup");
  setIf("members", [s.members, me, s.agents, s.sections, s.devices, openMember, claimed], () => [...s.members.map((m) => memRow(s, m, me)),
    ...(s.members.length < 2 ? [el("li", { class: "none" }, "아직 팀원이 없다. " + (owner ? "[멤버 추가]로 닉네임을 넣으면 팀원마다 초대 링크 1개가 나온다." : "리더가 팀원을 추가하면 여기에 보인다."))] : [])]);
  const cur = s.members.find((m) => m.name === openMember);
  setIf("m-insp", [cur, me, s.agents, s.sections, s.devices, s.usage, claimed, memBusy()], () => memInsp(s, cur, me, owner));
}

// ---- 정적 뼈대 ----

function skelMembers() {
  return [
    el("section", { id: "members-box", "aria-labelledby": "mem-h" },  // 머리글은 격자 밖: 옆 패널이 다른 화면과 같은 윗선에서 시작한다
      el("div", { class: "head" },
        el("div", {}, el("h1", { id: "mem-h", "data-help": "members" }, "멤버"), el("span", { id: "members-n", class: "range mono dim" }), el("p", { id: "mem-lede", class: "lede" })),
        el("div", { class: "tools" },
          el("button", { id: "backup-btn", "data-help": "backup", class: "sm-b", hidden: true }, "백업"),
          el("button", { id: "add-member", "data-help": "add_member", class: "sm-b primary", hidden: true }, "멤버 추가"))),
      el("div", { class: "mem-grid" },
        el("div", { class: "mem-main" },
          el("div", { class: "ladder" },
            el("div", { class: "ladder-head" },
              el("h3", { class: "t" }, "팀원과 권한", el("small", {}, "줄을 누르면 오른쪽에 기기 · 에이전트 · 사용량과 관리 단추가 보인다")),
              ...["보기", "일 하기", "검토", "보호 경로 승인"].map((n) => el("div", { class: "g", "aria-hidden": "true" }, n))),  // memStepNames는 아래 const라 이 시점에 아직 없다
            el("ul", { id: "members", class: "mlist" }))),
        el("aside", { id: "m-insp", class: "insp", "aria-label": "고른 팀원" }))),
  ];
}

function skelManage() {
  return [
    el("div", { class: "head mg-head" },  // 제목은 격자 밖 맨 위다(작은 화면에서 상태 카드가 제목 위로 올라오지 않게)
      el("div", {}, el("h1", { id: "manage-h", "data-help": "manage" }, "프로젝트 관리"), el("span", { class: "range mono dim" }, "리더만 보임"),
        el("p", { class: "lede" }, "값을 바꾸면 바로 적용된다."))),
    el("div", { class: "mg-grid" },
      el("div", { class: "mg-main" },
        el("section", { id: "manage-box", "aria-label": "프로젝트 설정" },
          el("div", { id: "manage" })),
        el("section", { id: "doc-box", class: "blk", "data-help": "doc_box", "aria-labelledby": "doc-h" },
          el("div", { class: "blk-top" },
            el("h3", { id: "doc-h" }, "기준 문서"),
            el("span", { class: "mono dim" }, "리더만 고친다")),
          el("div", { id: "doc-pick", class: "dp-acts" }),
          el("label", { class: "sr", for: "doc-text" }, "기준 문서 내용"),
          el("textarea", { id: "doc-text", class: "doc", rows: "12", readonly: true }),
          el("div", { class: "dp-acts" },
            el("span", { id: "doc-msg", class: "dim sm", role: "status" }))),
        el("div", { id: "manage-end" })),
      el("aside", { id: "manage-insp", class: "insp", "aria-label": "프로젝트 상태" })),
  ];
}

function skelLog() {
  const seg = (id, text) => el("button", { id: "lg-" + id, type: "button" }, text);
  return [
    el("section", { id: "fail-box", hidden: true, "aria-labelledby": "fail-h" },
      el("div", { class: "head" },
        el("div", {}, el("h1", { id: "fail-h", "data-help": "log" }, "접속 기록"), el("span", { class: "range mono dim" }, "리더만 보임"),
          el("p", { class: "lede" }, "토큰 값은 기록하지 않는다. 처음 보는 주소에서 실패가 이어지면 프로젝트 코드와 초대 코드가 샜는지 확인한다."))),
      el("div", { class: "log-grid" },
      el("div", { class: "log-main" },
        el("div", { id: "log-sum", class: "log-sum" }),
        el("div", { class: "filters", role: "group", "aria-label": "기록 거르기" },
          el("div", { class: "seg", role: "group", "aria-label": "종류" }, seg("all", "전체"), seg("login", "로그인"), seg("token", "토큰"), seg("fail", "실패만"), seg("new", "새 IP만")),
          el("label", { class: "sel" }, "이름 ", el("select", { id: "lg-who" })),
          el("label", { class: "sel" }, "주소 ", el("input", { id: "lg-ip", type: "search", placeholder: "예: 203.0", autocomplete: "off", spellcheck: "false" })),
          el("button", { id: "lg-reset", type: "button", class: "sm-b", hidden: true }, "거르기 풀기")),
        el("p", { id: "lg-shown", class: "shown", "aria-live": "polite" }),
        el("div", { class: "grid7" },
          el("div", { id: "lg-head", class: "g7-head" }),
          el("div", { id: "lg-today", class: "today-rule", "aria-hidden": "true", hidden: true }),
          el("ul", { id: "log", class: "alist" }, el("li", { class: "none" }, "불러오는 중..."))),
        el("p", { class: "key7", "aria-hidden": "true" }, "✕ 실패 · ● 접속 · ◆ 새 IP · 새 프로그램. 같은 주소 · 같은 이유 · 같은 이름의 실패는 하루 한 줄로 묶고 횟수를 적는다.")),
      el("aside", { id: "log-insp", class: "insp", "aria-label": "고른 주소" }))),
  ];
}
