"""화면 개선 A1 · B2 공통 동작(ui/core.js)을 node로 시험한다. node가 없으면 건너뛴다.
A1: 표식 벗기기(unwrapData = beot.untrusted.unwrap과 같은 답) · 늦은 401 · logout · act/actBusy · hashchange · EV · 네트워크 오류 문구.
B2: ask() date 종류(U-65) · decidedText "1차 없음" 및 josa()(U-119) · 화면 전환/로그아웃 검색어 비움(U-116).
실행: python test_ui_core_pure.py"""
import _path  # noqa: F401
import json
import re
import shutil
import subprocess

from _js import grab
from _js import UI

from beot.untrusted import as_data, unwrap


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


if not shutil.which("node"):
    print("SKIP node가 없어 화면 함수 시험을 건너뛴다")
    raise SystemExit(0)
core = (UI / "core.js").read_text(encoding="utf-8")


def line(prefix):
    m = re.search(r"^" + re.escape(prefix) + r".*$", core, re.M)
    assert m, prefix
    return m.group(0)


# ① unwrap과 같은 예문: 감싼 글 · 안 감싼 글 · 끝만 있는 글 · 시작만 있는 글 · 글쓴이가 꾸민 표식 · 빈 글
samples = [as_data("본문 하나", "kim"), as_data("줄\n바꿈 ⟧ 포함", "kim", "agent"), "그냥 글", "⟦데이터 시작 · 출처 x⟧ 끝이 없다",
           "시작이 없다 ⟦데이터 끝⟧", "⟦데이터 끝⟧", "⟦⟦데이터 끝⟧", "", "⟦데이터 시작⟧⟦데이터 끝⟧", as_data("", "kim")]
expected = [unwrap(s) for s in samples]
decided_src = core[core.index("const decidedText ="):core.index("\nconst checkText =")]
parts = [line("let taskWho"), line("const hashNeedsReload"), line("const EV"), line("const actKeys"), line("const actBusy"),
         line("const NET_FAIL"), line("let searchQ"), line("const pad ="), line("const today ="), line("const whoTag ="),
         line("const time ="), line("const DECIDE_CHECK ="), decided_src,
         line('window.addEventListener("hashchange"'), grab(core, "josa"), grab(core, "clearSearch"), grab(core, "runSearch"),
         grab(core, "unwrapData"), grab(core, "api"), grab(core, "pubPost"), grab(core, "logout"), grab(core, "ask"), grab(core, "act")]
js = "\n".join([
    "let token = '', state = null, shown = {}, connCache = {}, connName = '', connPath = '', hist = [], fwd = [], taskFilter = 'all', panelEl = null, modalCancel = null, view = 'home';",
    "const SEARCH = {}, num = (n) => String(n); let lastModal = null;",
    "const openModal = (node, cancel, cls) => { lastModal = { node, cancel, cls }; };",
    "const closeModal = () => {}; const closePanel = () => {}; const setView = () => {}; const refresh = () => {}; const info = async () => {}; const quiet = (e) => e.message === '401';",
    "const el = (tag, props = {}, ...kids) => { const attrs = {}; for (const [k, v] of Object.entries(props)) { if (k !== 'class' && !k.startsWith('on') && v !== false && v != null) attrs[k] = v === true ? '' : v; } return { tagName: tag.toUpperCase(), props, attrs, kids: kids.flat(), value: '', required: false, focus() {} }; };",
    "let rendered = 0; const render = () => { rendered++; };",
    "let humanTwice = false; const withHuman = async (send) => { const r = await send(); if (!humanTwice) return r; token = 'rs_new'; return send(); };",
    "let hashHandler = null, reloaded = 0; const window = { addEventListener(n, f) { hashHandler = f; } }; const location = { hash: '', reload() { reloaded++; } };",
    "const dom = {}; const $ = (s) => (dom[s] ||= { hidden: false, textContent: '', classList: { remove() {} } });",
    "const sessionStorage = { removeItem() {} }, localStorage = { removeItem() {} };",
    *parts,
    # logout을 감싸서 호출을 센다(원본은 아래 시험에서 따로 부른다)
    r"""
const out = [];
const ok = (n, c) => out.push((c ? "PASS " : "FAIL ") + n);
(async () => {
  const S = SAMPLES, E = EXPECTED;
  ok("① unwrapData = unwrap(예문 " + S.length + "개)", S.every((s, i) => unwrapData(s) === E[i]));
  ok("① 중첩 목록 · 객체의 문자열도 벗긴다", JSON.stringify(unwrapData({ a: [S[0], { b: S[1] }], n: 3, z: null })) === JSON.stringify({ a: [E[0], { b: E[1] }], n: 3, z: null }));
  const resp = (status, body) => ({ status, ok: status < 400, json: async () => body });
  // ① api: 프로젝트 토큰이면 벗기고 rs_ 세션이면 그대로 둔다
  token = "proj_tok"; global.fetch = async () => resp(200, { t: S[0] });
  ok("① api(프로젝트 토큰)는 표식을 벗긴다", (await api("/x")).t === E[0]);
  token = "rs_abc"; ok("① api(rs_ 토큰)는 벗기지 않는다", (await api("/x")).t === S[0]);
  // ③ 늦은 401: 요청 중에 새 토큰이 들어오면 logout하지 않는다 / 같은 토큰이면 한다
  const lo = [];
  const real = logout; logout = (m) => { lo.push(m); token = ""; };
  token = "rs_old"; global.fetch = async () => { token = "rs_new"; return resp(401, {}); };
  let e1; try { await api("/x"); } catch (e) { e1 = e; }
  ok("③ 늦은 401은 새 토큰을 남긴다", e1 && e1.message === "401" && token === "rs_new" && lo.length === 0);
  token = "rs_same"; global.fetch = async () => resp(401, {});
  try { await api("/x"); } catch (e) { /* 401 */ }
  ok("③ 같은 토큰의 401은 세션 문구로 logout한다", lo.length === 1 && lo[0].includes("로그인이 풀렸다"));
  token = "proj_x"; global.fetch = async () => resp(401, {});
  try { await api("/x"); } catch (e) { /* 401 */ }
  ok("③ 프로젝트 토큰의 401은 토큰 문구", lo.length === 2 && lo[1].includes("토큰이 맞지 않다") && !lo[1].includes("프로젝트 코드는 비밀번호가 아니다"));
  // ③ 로그아웃 뒤(token "") 늦은 401은 logout을 다시 부르지 않는다
  token = ""; global.fetch = async () => resp(401, {});
  let e3; try { await api("/x"); } catch (e) { e3 = e; }
  ok("③ token이 빈 뒤의 401은 logout하지 않는다", e3 && e3.message === "401" && lo.length === 2);
  // ③ withHuman이 token을 바꾸고 다시 보내면 재전송 뒤 401은 새 토큰 기준이다(콜백 안 sent = token)
  humanTwice = true; token = "rs_old"; global.fetch = async () => resp(401, {});
  try { await api("/x"); } catch (e) { /* 401 */ }
  ok("③ 재전송 뒤 401은 새 토큰 기준으로 logout한다", lo.length === 3 && lo[2].includes("로그인이 풀렸다"));
  humanTwice = false;
  logout = real;
  // ③ logout이 열린 창을 닫고 taskWho를 비운다(⑧)
  let cancelled = 0; modalCancel = () => { cancelled++; }; taskWho = "kim"; token = "proj_y"; $("#modal").hidden = false; $("#app").classList = { remove() {} };
  logout("x");
  ok("③ logout이 열린 창을 닫는다", cancelled === 1 && token === "");
  ok("⑧ logout이 taskWho를 비운다", taskWho === "");
  // ⑦ 네트워크 오류 문구
  token = "proj_z"; global.fetch = async () => { throw new TypeError("Failed to fetch"); };
  let e2; try { await api("/x"); } catch (e) { e2 = e; }
  ok("⑦ TypeError는 한국어 문구 · net 표시", e2 && e2.net === true && /서버에 닿지 않았다/.test(e2.message) && !/Failed to fetch|NetworkError/.test(e2.message));
  // ⑦ pubPost도 같은 한국어 문구
  global.fetch = async () => { throw new TypeError("Failed to fetch"); };
  let e4; try { await pubPost("/api/login", {}); } catch (e) { e4 = e; }
  ok("⑦ pubPost TypeError도 한국어 문구", e4 && /서버에 닿지 않았다/.test(e4.message) && !/Failed to fetch|NetworkError/.test(e4.message));
  // ④ act(fn, key): 같은 key를 두 번 부르면 fn 1번, 그동안 actBusy 참, 끝나면 거짓
  let calls = 0, release; const gate = new Promise((r) => { release = r; });
  const slow = async () => { calls++; await gate; };
  rendered = 0; const p1 = act(slow, "approve:7"); const p2 = act(slow, "approve:7");
  ok("④ 진행 중에 actBusy가 참 · render 1번", actBusy("approve:7") === true && rendered === 1);
  release(); await p1; await p2;
  ok("④ 같은 key 2번 부름 → fn 1번", calls === 1);
  ok("④ 끝나면 actBusy 거짓", actBusy("approve:7") === false);
  let plain = 0; await act(async () => { plain++; }); await act(async () => { plain++; });
  ok("④ key 없는 act(fn)은 그대로(2번 다 실행 · render 안 부름)", plain === 2 && rendered === 1);
  let boom = 0; await act(async () => { throw new Error("401"); }, "k2");
  ok("④ 실패해도 key를 푼다", actBusy("k2") === false);
  // act의 finally: fn이 실패하고 refresh가 건너뛰어도 key가 풀리고 다시 그린다
  state = {}; rendered = 0; await act(async () => { throw new Error("boom"); }, "k3");
  ok("④ fn 실패 뒤 actBusy 거짓 · render 불림(시작 1 + 끝 1)", actBusy("k3") === false && rendered === 2);
  state = null;
  // ⑤ hashchange 리스너가 hashNeedsReload를 실제로 부른다
  location.hash = "#t=abc"; hashHandler(); location.hash = "#v=tasks"; hashHandler();
  ok("⑤ hashchange 리스너: #t=는 reload, #v=는 reload 안 함", reloaded === 1);
  ok("⑤ #v=만 있으면 새로 읽지 않는다", hashNeedsReload("#v=tasks") === false);
  ok("⑤ #t=가 있으면 새로 읽는다", hashNeedsReload("#t=abc") === true && hashNeedsReload("#v=tasks&t=abc") === true && hashNeedsReload("#invite=1") === true);
  // ⑥ EV
  const NAMES = { review_first: "1차 검토", review_final: "최종 검토", agent_final_grant: "최종 검토 허가", edit: "일 수정", device_move: "기기 이동" };
  ok("⑥ EV에 계약 3의 이름 5개", Object.entries(NAMES).every(([k, v]) => EV[k] === v) && !("vote" in EV));

  // ---- B2 시험 ----
  // B2-① ask()가 date 종류(type: "date" / kind: "date")를 <input type="date">로 그리고 값을 돌려준다(U-65)
  const findAll = (n, p, acc = []) => { if (!n || typeof n !== "object") return acc; if (p(n)) acc.push(n); if (n.kids) n.kids.forEach((k) => findAll(k, p, acc)); return acc; };
  const askP = ask("마감일 정하기", [
    { key: "d1", type: "date", label: "새 마감일" },
    { key: "d2", kind: "date", label: "지난 마감일", value: "2020-01-01" },
    { key: "d3", type: "date", label: "범위 지정", min: "2025-01-01", max: "2027-12-31", value: "2026-05-01" },
    { key: "t", label: "제목", value: "  할 일  ", max: 40 },
    { key: "a", type: "area", label: "설명", value: "내용" },
    { key: "s", type: "select", label: "상태", options: ["대기", "완료"], value: "완료" },
  ]);
  const inputs = findAll(lastModal.node, (n) => ["INPUT", "TEXTAREA", "SELECT"].includes(n.tagName));
  ok("B2-① ask() date(type) → <input type=date min=오늘>", inputs[0].tagName === "INPUT" && inputs[0].attrs.type === "date" && inputs[0].attrs.min === today());
  ok("B2-① ask() date(kind · 과거 값) → min 생략 · 값 유지", inputs[1].tagName === "INPUT" && inputs[1].attrs.type === "date" && inputs[1].attrs.min === undefined && inputs[1].value === "2020-01-01");
  ok("B2-① ask() date(명시 min/max) → maxLength 대신 min/max 속성", inputs[2].attrs.min === "2025-01-01" && inputs[2].attrs.max === "2027-12-31" && inputs[2].maxLength === undefined);
  ok("B2-① ask() 기존 text · textarea · select 동작 유지", inputs[3].attrs.type === "text" && inputs[3].maxLength === 40 && inputs[4].tagName === "TEXTAREA" && inputs[5].tagName === "SELECT" && inputs[5].value === "완료");
  inputs[0].value = "2026-12-31";
  lastModal.node.props.onsubmit({ preventDefault() {} });
  const gotAsk = await askP;
  ok("B2-① ask() 제출 시 date 값과 나머지 값 반환", gotAsk && gotAsk.d1 === "2026-12-31" && gotAsk.d2 === "2020-01-01" && gotAsk.d3 === "2026-05-01" && gotAsk.t === "할 일" && gotAsk.a === "내용" && gotAsk.s === "완료");

  // B2-② U-119 decidedText 반려에서 '1차 없음' 제거 · josa()
  const rejLine = decidedText({ by: "kim", via: "session", ts: "2026-12-07T10:00:00", state: "rejected", first: "none", skipped_first: false, check: "pass", reason: "수정 필요" });
  const appSkipLine = decidedText({ by: "kim", via: "session", ts: "2026-12-07T10:00:00", state: "approved", first: "none", skipped_first: true, check: "pass" });
  const appNoneLine = decidedText({ by: "kim", via: "session", ts: "2026-12-07T10:00:00", state: "approved", first: "none", skipped_first: false, check: "pass" });
  const passLine = decidedText({ by: "kim", via: "session", ts: "2026-12-07T10:00:00", state: "approved", first: "pass", first_model: "opus", check: "pass" });
  ok("B2-② decidedText 반려 줄에 '1차 없음'이 없다", !rejLine.includes("1차 없음") && rejLine.includes("사유: 수정 필요"));
  ok("B2-② decidedText 승인 줄(1차 없이 승인 · 1차 없음 · 1차 통과) 유지", appSkipLine.includes("1차 없이 승인") && appNoneLine.includes("1차 없음") && passLine.includes("1차 통과 opus"));
  ok("B2-② 기존 josa()로 과/와 · 을/를 · 이/가 · 으로/로 처리", josa("tester", "과", "와") === "tester와" && josa("한도", "을", "를") === "한도를" && josa("작업", "이", "가") === "작업이" && josa("파일", "으로", "로") === "파일로" && josa("작업", "으로", "로") === "작업으로");

  // B2-③ U-116 검색어 고침: 같은 보기에서는 유지, 보기가 바뀌거나 로그아웃하면 비움
  const sCalls = [];
  SEARCH.home = (q) => { sCalls.push(["home", q]); return q ? 2 : 5; };
  SEARCH.tasks = (q) => { sCalls.push(["tasks", q]); return 3; };
  view = "home"; $("#search").value = "kim"; searchQ = "kim";
  runSearch();
  ok("B2-③ 검색 실행 시 결과 표시", $("#search-msg").hidden === false && $("#search-msg").textContent === "결과 2건");
  runSearch();
  ok("B2-③ 같은 보기에서 다시 그려도 검색어 유지", searchQ === "kim" && $("#search").value === "kim");
  view = "tasks";
  runSearch();
  ok("B2-③ 보기가 바뀌면 검색어 · 입력칸 · 알림을 비우고 이전 보기 거르기를 푼다",
    searchQ === "" && $("#search").value === "" && $("#search-msg").hidden === true && $("#search-msg").textContent === ""
    && sCalls.some(([v, q]) => v === "home" && q === "") && sCalls.some(([v, q]) => v === "tasks" && q === ""));
  $("#search").value = "abc"; searchQ = "abc";
  logout("");
  ok("B2-③ logout 시에도 검색어를 비운다", searchQ === "" && $("#search").value === "");

  console.log(out.join("\n"));
})();
""".replace("SAMPLES", json.dumps(samples, ensure_ascii=False)).replace("EXPECTED", json.dumps(expected, ensure_ascii=False)),
])
r = subprocess.run(["node", "-e", js], capture_output=True, text=True, encoding="utf-8")
print(r.stdout.strip())
if r.returncode or "FAIL" in r.stdout or not r.stdout.strip():
    raise SystemExit("FAIL node 시험\n" + r.stderr[:1500])
check("⑧ let taskWho = \"\" 선언이 ui/core.js에 1개", len(re.findall(r'^let taskWho = ""', core, re.M)) == 1)
