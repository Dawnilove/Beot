// 벗 서버장 Worker (S1, 입구 화면 T). 프로젝트 코드 → 리더 PC 주소 목록, 프로젝트 만들기·닫기·만료.
// 모든 작업은 리더 PC에서 일어난다. 이 Worker는 주소 목록과 터널 발급만 한다. 프로젝트 비밀번호는 저장하지 않는다.
//
// 바인딩: REGISTRY(Durable Object, 모든 상태), 비밀값 CF_API_TOKEN·ADMIN_TOKEN, 변수 CF_ACCOUNT_ID·CF_ZONE_ID·DOMAIN(예: example.com),
//         선택 EXPIRE_DAYS(기본 14), ORIGIN(기본 http://127.0.0.1:<프로젝트의 포트, 기본 8780>), CF_API_BASE(시험용)
// 저장:   host:<토큰 해시> = {name, max, created, rooms:[코드]},  room:<코드> = {addr, tunnel, dns, host(리더 해시), created, last_seen}
// 왜 Durable Object인가: KV는 쓴 직후에도 옛 값이 읽힐 수 있다(S1 실측: 프로젝트 수 한도가 지켜지지 않았다). 한 개의 객체가 모든 요청을 차례로 처리해 한도와 만료가 정확하다.

const WORDS = ("amber apple arrow aspen atlas bamboo beach berry birch blade bloom bolt brave bridge brook cabin candy cedar chalk charm cherry cliff cloud clover coast comet coral cosmos crane creek crown dawn delta denim dove dream drift eagle ember fern field flame flint forest fox frost garden ginger glade globe grain grove harbor hazel heron honey iris island ivory jade jelly kite lake lantern leaf lemon lilac lotus maple marble meadow mint mist moon moss nectar noble oak ocean olive opal orchid otter panda pearl pebble pine plum pond quartz quiet rain raven reef ridge river robin rose sage sand shell silver sky snow spark spring star stone storm sun swan thistle tide tiger topaz tulip valley velvet violet willow wind winter wolf zephyr yarrow zinnia ash basil").split(" ");
// 128개여야 한다(난수 % 128이 치우치지 않는다). test.mjs가 검사한다.
const enc = new TextEncoder();
const CODE_RE = /^[a-z]+-[a-z]+-[a-z]+-[0-9]{3}$/;

const json = (obj, status = 200) => new Response(JSON.stringify(obj), {
  status, headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" } });
const hex = (bytes) => [...bytes].map((x) => x.toString(16).padStart(2, "0")).join("");
async function sha256(s) { return hex(new Uint8Array(await crypto.subtle.digest("SHA-256", enc.encode(s)))); }
function randHex(n) { return hex(crypto.getRandomValues(new Uint8Array(n))); }
function newCode() {
  const r = crypto.getRandomValues(new Uint32Array(4));
  return `${WORDS[r[0] % 128]}-${WORDS[r[1] % 128]}-${WORDS[r[2] % 128]}-${String(r[3] % 1000).padStart(3, "0")}`;
}
const roomName = (b) => (typeof b.name === "string" && /^[A-Za-z0-9_-]{1,32}$/.test(b.name) ? b.name : null);  // 리더 PC의 프로젝트 이름(목록 표시용)
const bearer = (req) => (req.headers.get("authorization") || "").replace(/^Bearer\s+/i, "").trim();
const getJson = async (env, key) => { const v = await env.KV.get(key); return v ? JSON.parse(v) : null; };
const putJson = (env, key, val) => env.KV.put(key, JSON.stringify(val));

// ---- Cloudflare API ----
async function cf(env, method, path, body) {
  const r = await fetch((env.CF_API_BASE || "https://api.cloudflare.com/client/v4") + path, {
    method, headers: { Authorization: "Bearer " + env.CF_API_TOKEN, "content-type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body) });
  const j = await r.json().catch(() => ({}));
  if (!j.success) throw new Error(`cf ${method} ${path}: ${(j.errors || []).map((e) => e.message).join("; ") || r.status}`);
  return j.result;
}

// 만든 것(dns, tunnel)을 거꾸로 지운다. 하나가 실패해도 나머지를 계속 지운다.
async function destroy(env, made) {
  const A = env.CF_ACCOUNT_ID, Z = env.CF_ZONE_ID, errs = [];
  const step = async (fn) => { try { await fn(); } catch (e) { errs.push(String(e.message || e)); } };
  if (made.dns) await step(() => cf(env, "DELETE", `/zones/${Z}/dns_records/${made.dns}`));
  if (made.tunnel) {
    await step(() => cf(env, "DELETE", `/accounts/${A}/cfd_tunnel/${made.tunnel}/connections`));
    await step(() => cf(env, "DELETE", `/accounts/${A}/cfd_tunnel/${made.tunnel}`));
  }
  return errs;
}

const PORT_MIN = 8780, PORT_MAX = 8799;  // 프로젝트마다 쓰는 로컬 포트(설계_방여러개). 벗 앱의 start.PORT~PORT_MAX와 같다
const validPort = (v) => Number.isInteger(v) && v >= PORT_MIN && v <= PORT_MAX;
const originOf = (env, port) => env.ORIGIN || `http://127.0.0.1:${port || PORT_MIN}`;

// 닫힌 주소의 다시 쓰기(긴급 수정 H3): freed:<sub> = {host(리더 해시), until}. 같은 리더만 그 주소로 다시 만든다.
// 남의 옛 주소를 가져가면 그 프로젝트 팀원의 토큰이 새 주인에게 간다. 90일: 팀원 PC의 작업 폴더가 옛 주소를 들고 있는 동안(만료 14일의 여러 배)
const SUB_RE = /^r-[0-9a-f]{10}$/, FREED_MS = 90 * 864e5;
const subOf = (addr) => String(addr || "").split(".")[0];
async function subInUse(env, sub) {
  for (const k of (await env.KV.list({ prefix: "room:" })).keys) { const r = await getJson(env, k.name); if (r && subOf(r.addr) === sub) return true; }
  return false;
}

async function createTunnelRoom(env, port, want) {
  const A = env.CF_ACCOUNT_ID, Z = env.CF_ZONE_ID;
  const sub = want || "r-" + randHex(5), host = `${sub}.${env.DOMAIN}`, made = {};
  try {
    const t = await cf(env, "POST", `/accounts/${A}/cfd_tunnel`, { name: "beot-" + sub, config_src: "cloudflare" });
    made.tunnel = t.id;
    await cf(env, "PUT", `/accounts/${A}/cfd_tunnel/${t.id}/configurations`, {
      config: { ingress: [{ hostname: host, service: originOf(env, port) }, { service: "http_status:404" }] } });
    const d = await cf(env, "POST", `/zones/${Z}/dns_records`, { type: "CNAME", name: sub, content: `${t.id}.cfargotunnel.com`, proxied: true });
    made.dns = d.id;
    const token = await cf(env, "GET", `/accounts/${A}/cfd_tunnel/${t.id}/token`);
    return { sub, host, made, token };
  } catch (e) {
    await destroy(env, made);  // 중간에 실패하면 만든 것을 되돌린다
    throw e;
  }
}

// ---- 프로젝트 닫기(사용자 요청과 만료가 같이 쓴다) ----
async function closeRoom(env, code, room) {
  const errs = room ? await destroy(env, { dns: room.dns, tunnel: room.tunnel }) : [];
  await env.KV.delete("room:" + code);
  if (room && room.host && SUB_RE.test(subOf(room.addr))) await putJson(env, "freed:" + subOf(room.addr), { host: room.host, until: Date.now() + FREED_MS });
  if (room && room.host) {
    const h = await getJson(env, "host:" + room.host);
    if (h) { h.rooms = (h.rooms || []).filter((c) => c !== code); await putJson(env, "host:" + room.host, h); }
  }
  return errs;
}

// 기간(EXPIRE_DAYS) 넘게 생존 알림이 없는 프로젝트를 닫는다. Cron이 하루 1번 부른다.
async function sweep(env, now = Date.now()) {
  const limit = Number(env.EXPIRE_DAYS || 14) * 864e5, closed = [];
  let cursor;
  do {
    const l = await env.KV.list({ prefix: "room:", cursor });
    for (const k of l.keys) {
      const code = k.name.slice(5), room = await getJson(env, k.name);
      if (!room || now - room.last_seen > limit) { await closeRoom(env, code, room); closed.push(code); }
    }
    cursor = l.list_complete ? undefined : l.cursor;
  } while (cursor);
  return closed;
}

// 프로젝트 서버가 응답하는지(리더 PC가 켜져 있는지). 터널이 끊겨 있으면 Cloudflare가 오류(530 등)를 준다.
async function isOnline(addr) {
  try { return (await fetch(`https://${addr}/ui`, { signal: AbortSignal.timeout(3000) })).ok; } catch (e) { return false; }
}


// ---- 리더 계정(닉네임·비밀번호, A4): 리더 열쇠(bh_)를 한 번 묶어 두면 이후 닉네임·비밀번호로 들어온다 ----
// 저장: acct:<닉네임 소문자> = {nick, pw, host(host: 키의 해시), created},  sess:<토큰 해시> = {nick, host, expires},  lock:<ip|nick:이름> = [실패 시각들]
// 리더 열쇠 자체는 그대로 쓸 수 있다. 세션(ws_…)은 리더 열쇠와 같은 리더 API에 쓰이고, 프로젝트 서버의 /owner 확인도 통과한다.
const NICK_RE = /^[A-Za-z0-9_-]{2,32}$/, NICK_NEW_RE = /^[A-Za-z0-9_-]{2,10}$/;  // 새 계정의 닉네임은 10자 이내(이미 있는 계정은 그대로)
const SESSION_MS = 30 * 864e5, LOCK_MS = 10 * 60 * 1000, LOCK_IP = 10, LOCK_NICK = 10;  // PBKDF2 반복은 Workers 한도가 100,000이다
const unhex = (s) => new Uint8Array(s.match(/../g).map((x) => parseInt(x, 16)));
const same = (a, b) => { if (a.length !== b.length) return false; let d = 0; for (let i = 0; i < a.length; i++) d |= a.charCodeAt(i) ^ b.charCodeAt(i); return d === 0; };
async function pbkdf2(pw, salt, iter) {
  const k = await crypto.subtle.importKey("raw", enc.encode(pw), "PBKDF2", false, ["deriveBits"]);
  return hex(new Uint8Array(await crypto.subtle.deriveBits({ name: "PBKDF2", hash: "SHA-256", salt, iterations: iter }, k, 256)));
}
async function pwHash(env, pw) {
  const salt = crypto.getRandomValues(new Uint8Array(16)), iter = Number(env.PBKDF2_ITER || 100000);
  return `pbkdf2$${iter}$${hex(salt)}$${await pbkdf2(pw, salt, iter)}`;
}
async function pwOk(pw, stored) {
  const [kind, iter, salt, want] = String(stored).split("$");
  return kind === "pbkdf2" && same(await pbkdf2(pw, unhex(salt), Number(iter)), want);
}
let dummyPw = null;  // 없는 닉네임도 같은 시간이 걸리게 한다
const nowLocks = async (env, key) => ((await getJson(env, "lock:" + key)) || []).filter((t) => Date.now() - t < LOCK_MS);
const isLocked = async (env, key, max) => (await nowLocks(env, key)).length >= max;
async function noteFail(env, key) { const v = await nowLocks(env, key); v.push(Date.now()); await putJson(env, "lock:" + key, v); }
const clientIp = (req) => req.headers.get("cf-connecting-ip") || "?";
async function newSession(env, acct) {
  const t = "ws_" + randHex(16);
  await putJson(env, "sess:" + (await sha256(t)), { nick: acct.nick, host: acct.host, admin: acct.admin === true, expires: Date.now() + SESSION_MS });
  return t;
}
// 서버장 계정은 리더 권한도 가진다(서버장 = 리더). 자기 리더 기록(self)을 한 번 만든다. 옛 서버장 계정은 로그인할 때 이전된다
async function ensureSelfHost(env, acct) {
  if (acct.host && await getJson(env, acct.host)) return;
  const key = "host:" + (await sha256("self_" + randHex(16)));
  await putJson(env, key, { name: acct.nick, max: Number(env.ADMIN_MAX_ROOMS || 5), created: Date.now(), rooms: [], account: acct.nick.toLowerCase(), self: true });
  acct.host = key; await putJson(env, "acct:" + acct.nick.toLowerCase(), acct);
}
async function dropSessions(env, nick) {
  const l = await env.KV.list({ prefix: "sess:" });
  for (const k of l.keys) { const s = await getJson(env, k.name); if (s && s.nick.toLowerCase() === nick.toLowerCase()) await env.KV.delete(k.name); }  // 닉네임은 대소문자를 가리지 않는다
}
const goodPw = (pw) => typeof pw === "string" && pw.length >= 8 && pw.length <= 128;

async function account(req, env, m, p) {
  const b = m === "POST" ? await req.json().catch(() => ({})) : {}, ip = clientIp(req), tooMany = { error: "로그인 실패가 너무 많다. 10분 뒤에 다시 시도한다" };
  const reply = async (acct, rec) => json({ token: await newSession(env, acct), nick: acct.nick, name: rec ? rec.name : acct.nick, kind: acct.admin ? "admin" : "host" });
  if (m === "POST" && p === "/api/account/register") {  // 리더 열쇠로 계정을 한 번 만든다
    if (await isLocked(env, "ip:" + ip, LOCK_IP)) return json(tooMany, 429);
    const nick = typeof b.nick === "string" ? b.nick.trim() : "";
    if (!NICK_NEW_RE.test(nick)) return json({ error: "닉네임은 영문자·숫자·-·_ 2~10자" }, 400);
    if (!goodPw(b.password)) return json({ error: "비밀번호는 8자 이상 128자 이하" }, 400);
    if (b.password.toLowerCase() === nick.toLowerCase()) return json({ error: "비밀번호가 닉네임과 같다" }, 400);
    const key = typeof b.key === "string" ? b.key.trim() : "", hostKey = /^bh_[0-9a-f]{32}$/.test(key) ? "host:" + (await sha256(key)) : null;
    const pw = await pwHash(env, b.password);  // 해시는 저장소를 읽고 쓰기 전에 끝낸다
    if (!hostKey && key && env.ADMIN_TOKEN && same(await sha256(key), await sha256(env.ADMIN_TOKEN))) {  // 서버장 관리 토큰: 서버장 계정은 하나
      if (await getJson(env, "meta:admin")) return json({ error: "이 서버에는 이미 첫 계정이 있다. 그 계정으로 로그인한다." }, 409);
      if (await getJson(env, "acct:" + nick.toLowerCase())) return json({ error: "이미 있는 닉네임이다. 서버장과 리더는 닉네임을 같이 쓰지 못한다. 다른 닉네임을 쓴다" }, 409);
      const acct = { nick, pw, host: null, admin: true, created: Date.now() };
      await putJson(env, "acct:" + nick.toLowerCase(), acct); await putJson(env, "meta:admin", nick.toLowerCase());
      await ensureSelfHost(env, acct);
      return reply(acct, null);
    }
    const rec = hostKey ? await getJson(env, hostKey) : null;
    if (!rec || rec.revoked) { await noteFail(env, "ip:" + ip); return json({ error: "리더 열쇠 또는 서버장 관리 토큰이 올바르지 않다" }, 401); }
    if (rec.account) return json({ error: "이 리더 열쇠로 만든 계정이 이미 있다. 로그인한다. 비밀번호를 잃었으면 서버장에게 계정 풀기를 요청한다" }, 409);
    if (await getJson(env, "acct:" + nick.toLowerCase())) return json({ error: "이미 있는 닉네임이다. 서버장과 리더는 닉네임을 같이 쓰지 못한다. 다른 닉네임을 쓴다" }, 409);
    const acct = { nick, pw, host: hostKey, created: Date.now() };
    await putJson(env, "acct:" + nick.toLowerCase(), acct);
    rec.account = nick.toLowerCase(); await putJson(env, hostKey, rec);
    return reply(acct, rec);
  }
  if (m === "POST" && p === "/api/account/login") {
    const nick = typeof b.nick === "string" ? b.nick.trim().toLowerCase() : "", bad = { error: "닉네임 또는 비밀번호가 올바르지 않다" };
    // 닉네임 잠금은 계정이 있든 없든 똑같이 센다. 없는 이름만 안 잠기면 "잠기지 않는 이름 = 계정 없음"으로 존재를 짐작할 수 있다.
    // 형식이 틀린 이름은 계정일 수 없으니 건너뛴다(저장소 키가 길어지지 않게)
    const nk = NICK_RE.test(nick) ? nick : null;
    if (await isLocked(env, "ip:" + ip, LOCK_IP) || (nk && await isLocked(env, "nick:" + nk, LOCK_NICK))) return json(tooMany, 429);
    const acct = nk ? await getJson(env, "acct:" + nk) : null;
    dummyPw ||= await pwHash(env, "dummy-" + randHex(8));
    const ok = typeof b.password === "string" && b.password.length <= 128 && await pwOk(b.password, acct ? acct.pw : dummyPw);
    if (!acct || !ok) { await noteFail(env, "ip:" + ip); if (nk) await noteFail(env, "nick:" + nk); return json(bad, 401); }
    if (acct.admin) await ensureSelfHost(env, acct);
    const rec = await getJson(env, acct.host);
    if (!rec || rec.revoked) return json({ error: "이 리더는 폐기됐다. 서버장에게 문의한다" }, 403);
    return reply(acct, rec);
  }
  const t = bearer(req), sess = t.startsWith("ws_") ? await getJson(env, "sess:" + (await sha256(t))) : null;
  if (!sess || sess.expires < Date.now()) return json({ error: "권한 없음" }, 401);
  if (m === "POST" && p === "/api/account/logout") { await env.KV.delete("sess:" + (await sha256(t))); return json({ ok: true }); }
  if (m === "POST" && p === "/api/account/password") {  // 바꾸면 다른 기기의 로그인이 풀리고 새 세션을 돌려준다
    const acct = await getJson(env, "acct:" + sess.nick.toLowerCase());
    if (await isLocked(env, "nick:" + sess.nick.toLowerCase(), LOCK_NICK)) return json(tooMany, 429);
    if (!goodPw(b.new_password) || b.new_password.toLowerCase() === sess.nick.toLowerCase()) return json({ error: "새 비밀번호는 8자 이상 128자 이하이고 닉네임과 달라야 한다" }, 400);
    if (!acct || typeof b.current_password !== "string" || !(await pwOk(b.current_password, acct.pw))) { await noteFail(env, "nick:" + sess.nick.toLowerCase()); return json({ error: "현재 비밀번호가 올바르지 않다" }, 400); }
    acct.pw = await pwHash(env, b.new_password); await putJson(env, "acct:" + sess.nick.toLowerCase(), acct);
    await dropSessions(env, sess.nick);
    return reply(acct, acct.host ? (await getJson(env, acct.host)) || {} : null);
  }
  return json({ error: "없는 경로" }, 404);
}

// 만료된 세션과 오래된 잠금 기록을 지운다(Cron이 만료 정리와 같이 부른다)
async function cleanAccounts(env, now = Date.now()) {
  let n = 0;
  for (const k of (await env.KV.list({ prefix: "sess:" })).keys) { const s = await getJson(env, k.name); if (!s || s.expires < now) { await env.KV.delete(k.name); n++; } }
  for (const k of (await env.KV.list({ prefix: "lock:" })).keys) { const v = (await getJson(env, k.name)) || []; if (!v.some((t) => now - t < LOCK_MS)) { await env.KV.delete(k.name); n++; } }
  for (const k of (await env.KV.list({ prefix: "freed:" })).keys) { const f = await getJson(env, k.name); if (!f || f.until < now) { await env.KV.delete(k.name); n++; } }
  return n;
}

async function authHost(env, req) {
  const t = bearer(req);
  if (!t) return null;
  if (t.startsWith("ws_")) {  // 계정 세션: 묶인 리더 열쇠와 같은 권한
    const sk = "sess:" + (await sha256(t)), sess = await getJson(env, sk), rec = sess && sess.host && sess.expires > Date.now() ? await getJson(env, sess.host) : null;
    if (rec && !rec.revoked && sess.expires - Date.now() < SESSION_MS / 2) { sess.expires = Date.now() + SESSION_MS; await putJson(env, sk, sess); }  // 프로젝트 서버가 리더 토큰으로 쓰는 세션은 쓰는 동안 만료가 밀린다
    return rec && !rec.revoked ? { hash: sess.host.slice(5), rec } : null;
  }
  const h = await sha256(t), rec = await getJson(env, "host:" + h);
  return rec && !rec.revoked ? { hash: h, rec } : null;
}
async function isAdmin(env, req) {
  const t = bearer(req);
  if (t.startsWith("ws_")) { const sess = await getJson(env, "sess:" + (await sha256(t))); return !!sess && sess.admin === true && sess.expires > Date.now(); }  // 서버장 계정 세션
  return !!t && !!env.ADMIN_TOKEN && (await sha256(t)) === (await sha256(env.ADMIN_TOKEN));
}

// 입구 화면: 팀원이 프로젝트 코드로 프로젝트 화면을 찾는다. 리더·서버장의 일(계정·프로젝트 만들기·초대)은 앱(beot.exe)에서 한다.
const LANDING = `<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>벗</title>
<style>
:root{--fg:#0A0A0A;--sub:#525252;--dim:#737373;--line:#E5E5E5;--soft:#F5F5F5;--edge:#D4D4D4;--r:4px}
*{box-sizing:border-box}body{margin:0;background:#FFF;color:var(--fg);font:14px/1.5 system-ui,"Malgun Gothic","Noto Sans KR",sans-serif}
main{max-width:440px;margin:0 auto;padding:10vh 16px 48px;display:grid;gap:12px}
.brand{font:11px ui-monospace,Consolas,monospace;color:var(--dim);letter-spacing:.08em}h1{font-size:28px;margin:0;letter-spacing:-.02em}
p{margin:0}.hint{color:var(--sub);font-size:13px}.err{font-weight:600;font-size:13px;min-height:1em}
input{width:100%;min-height:44px;padding:10px 14px;background:var(--soft);border:1px solid var(--line);border-radius:var(--r);font:14px ui-monospace,Consolas,monospace}
button{min-height:44px;width:100%;border-radius:var(--r);font-weight:600;cursor:pointer;border:1px solid var(--fg);background:var(--fg);color:#FFF}
.note{font-size:12px;color:var(--sub);border-left:2px solid var(--fg);padding-left:10px}.mono{font-family:ui-monospace,Consolas,monospace}
</style></head><body>
<main>
<span class="brand">BEOT</span><h1>벗</h1>
<form id="tf" style="display:grid;gap:12px">
<p class="hint">리더에게 받은 프로젝트 코드를 입력한다. 입장하면 프로젝트 화면으로 이동한다.</p>
<input id="tc" placeholder="프로젝트 코드 (예: amber-river-moss-123)" autocomplete="off" aria-label="프로젝트 코드">
<button>입장</button><p class="err" id="te" role="alert"></p>
<p class="note">팀원은 처음 한 번 PC에서 <span class="mono">beot join --server <span class="dom">입구 주소</span></span>를 실행한다(join.py 파일을 받았다면 <span class="mono">python join.py --server <span class="dom">입구 주소</span></span>). 프로젝트 화면을 다시 열 때는 <span class="mono">beot join --open</span>을 실행하면 로그인까지 된다. 이 칸은 프로젝트 주소만 찾아 준다(로그인은 하지 않는다).</p>
<p class="note">리더와 서버장은 앱(beot.exe)에서 로그인해 프로젝트를 만들고 관리한다.</p>
<p class="note" id="ji" hidden>이 링크는 벗 앱의 초대 링크 칸에 붙여 넣는다.</p>
</form>
</main>
<script>
if(/[#&]j=/.test(location.hash)){document.getElementById("ji").hidden=false;history.replaceState(null,"",location.pathname+location.search)}  // 초대 코드는 주소의 # 뒤에만 있어 서버로 가지 않는다. 안내 뒤 주소에서 지운다
document.querySelectorAll(".dom").forEach(function(e){e.textContent=location.host});
document.getElementById("tf").onsubmit=async function(e){e.preventDefault();var te=document.getElementById("te");te.textContent="";var c=document.getElementById("tc").value.trim().toLowerCase();var r=await fetch("/api/rooms/"+encodeURIComponent(c));if(r.ok){location.href=(await r.json()).url}else te.textContent="프로젝트를 찾지 못했다. 코드를 확인한다. 리더 PC가 꺼져 있거나 프로젝트가 닫혔을 수 있다."};
</script></body></html>`;

// Worker 코드를 고쳐 서버장이 다시 배포해야 할 때마다 1씩 올린다. 앱이 자기 번들의 값과 서버의 값을 비교해 [서버 업데이트]를 알린다
const WORKER_REV = 6;  // 6: 첫 화면이 주소의 #j=(초대 링크)를 읽으면 앱의 초대 링크 칸 안내를 보이고 주소에서 지운다. 5: reserve-sub가 다른 리더의 닫힌 주소 기록을 force 없이 덮어쓰지 않는다.3: 프로젝트마다 로컬 포트(POST /api/rooms의 port, POST /api/rooms/<코드>/port). 4: 닫힌 주소 다시 쓰기(POST /api/rooms의 sub, POST /api/admin/reserve-sub)

async function handle(req, env) {
    const u = new URL(req.url), p = u.pathname, m = req.method;
    if (m === "GET" && p === "/") return new Response(LANDING, { headers: { "content-type": "text/html; charset=utf-8" } });

    if (m === "GET" && p === "/api/version") return json({ latest: env.LATEST_VERSION || null, rev: WORKER_REV });  // 프로젝트 서버가 새 버전 알림에 쓴다(공개, 비밀 없음)

    // 팀원: 프로젝트 코드로 주소 찾기(공개). 비밀번호 확인은 리더 서버가 한다.
    let mm = p.match(/^\/api\/rooms\/([^/]+)$/);
    if (m === "GET" && mm) {
      const code = decodeURIComponent(mm[1]).toLowerCase();
      const room = CODE_RE.test(code) ? await getJson(env, "room:" + code) : null;
      return room ? json({ host: room.addr, url: `https://${room.addr}/ui` }) : json({ error: "프로젝트를 찾지 못했다" }, 404);
    }

    if (p.startsWith("/api/account/")) return account(req, env, m, p);

    // 서버장(ADMIN_TOKEN): 리더 열쇠 발급·폐기·목록
    if (p.startsWith("/api/admin/")) {
      if (!(await isAdmin(env, req))) return json({ error: "권한 없음" }, 401);
      if (m === "POST" && p === "/api/admin/hosts") {
        const b = await req.json().catch(() => ({}));
        if (!/^[A-Za-z0-9_-]{1,32}$/.test(b.name || "")) return json({ error: "이름은 영문자·숫자·-·_ 32자까지" }, 400);
        const max = Number.isInteger(b.max_rooms) && b.max_rooms >= 1 && b.max_rooms <= 20 ? b.max_rooms : 2;
        const token = "bh_" + randHex(16);
        await putJson(env, "host:" + (await sha256(token)), { name: b.name, max, created: Date.now(), rooms: [] });
        return json({ name: b.name, max_rooms: max, token });  // 토큰은 이 응답에서만 보인다(KV에는 해시만 있다)
      }
      if (m === "GET" && p === "/api/admin/status") return json({ sweep: await getJson(env, "meta:sweep"), expire_days: Number(env.EXPIRE_DAYS || 14) });
      if (m === "GET" && p === "/api/admin/hosts") {
        const l = await env.KV.list({ prefix: "host:" }), out = [];
        for (const k of l.keys) { const r = await getJson(env, k.name); out.push({ id: k.name.slice(5, 13), name: r.name, max_rooms: r.max, rooms: (r.rooms || []).length, revoked: !!r.revoked, account: !!r.account, self: !!r.self }); }
        return json({ hosts: out });
      }
      if (m === "POST" && p === "/api/admin/reset-password") {  // 서버장 비밀번호를 잃었을 때: 서버장 PC의 관리 토큰으로만 새로 정한다(세션은 못 쓴다)
        if (bearer(req).startsWith("ws_")) return json({ error: "관리 토큰으로만 쓴다" }, 403);
        const b = await req.json().catch(() => ({})), nick = await getJson(env, "meta:admin"), acct = nick ? await getJson(env, "acct:" + nick) : null;
        if (!acct) return json({ error: "서버장 계정이 없다. 새로 만든다" }, 404);
        if (!goodPw(b.password) || b.password.toLowerCase() === acct.nick.toLowerCase()) return json({ error: "새 비밀번호는 8자 이상 128자 이하이고 닉네임과 달라야 한다" }, 400);
        acct.pw = await pwHash(env, b.password); await putJson(env, "acct:" + nick, acct); await dropSessions(env, acct.nick);
        return json({ nick: acct.nick });
      }
      if (m === "POST" && p === "/api/admin/reserve-sub") {  // 기록 없는 옛 주소를 그 리더에게 다시 쓰게 허락한다(관리 토큰으로만)
        if (bearer(req).startsWith("ws_")) return json({ error: "관리 토큰으로만 쓴다" }, 403);
        const b = await req.json().catch(() => ({}));
        if (typeof b.sub !== "string" || !SUB_RE.test(b.sub)) return json({ error: "주소는 r-<16진수 10자> 꼴이다" }, 400);
        const l = await env.KV.list({ prefix: "host:" }), hit = [];
        for (const k of l.keys) { const r = await getJson(env, k.name); if (r && r.name === b.leader && !r.revoked) hit.push(k.name.slice(5)); }
        if (hit.length !== 1) return json({ error: hit.length ? "같은 이름의 리더가 여럿이다" : "없는 리더다" }, hit.length ? 409 : 404);
        if (await subInUse(env, b.sub)) return json({ error: "이 주소는 쓰이는 중이다" }, 409);
        const prev = await getJson(env, "freed:" + b.sub), prevName = prev && prev.host !== hit[0] && prev.until >= Date.now() ? ((await getJson(env, "host:" + prev.host)) || {}).name || "(지워진 리더)" : null;
        if (prevName && b.force !== true) return json({ error: `이 주소는 다른 리더(${prevName})가 닫은 주소다. 넘기려면 force`, leader: prevName }, 409);  // 남의 옛 주소로 그 팀원 PC의 토큰이 가지 않게
        const until = Date.now() + FREED_MS;
        await putJson(env, "freed:" + b.sub, { host: hit[0], until, by: "admin" });
        return json({ ok: true, sub: b.sub, until, ...(prevName ? { replaced: prevName } : {}) });
      }
      mm = p.match(/^\/api\/admin\/hosts\/([A-Za-z0-9_-]{1,32})$/);
      if (m === "DELETE" && mm) {  // 폐기된 리더를 목록에서 지운다(계정·세션도). 열린 프로젝트가 있거나 폐기 전이면 거부한다
        const l = await env.KV.list({ prefix: "host:" }), hit = [];
        for (const k of l.keys) { const r = await getJson(env, k.name); if (r.name === mm[1] && !r.self) hit.push([k.name, r]); }  // 서버장 자신의 리더 기록은 지우지 못한다
        if (!hit.length) return json({ error: "없는 리더다" }, 404);
        if (hit.some(([, r]) => !r.revoked)) return json({ error: "먼저 폐기한다" }, 409);
        if (hit.some(([, r]) => (r.rooms || []).length)) return json({ error: "열린 프로젝트가 있다. 먼저 `beot.exe owner close-rooms 이름`으로 프로젝트를 닫는다" }, 409);
        for (const [k, r] of hit) { if (r.account) { await env.KV.delete("acct:" + r.account); await dropSessions(env, r.account); } await env.KV.delete(k); }
        return json({ deleted: hit.length });
      }
      mm = p.match(/^\/api\/admin\/hosts\/([A-Za-z0-9_-]{1,32})\/unbind$/);  // 리더가 비밀번호를 잃었을 때: 계정을 풀어 같은 열쇠로 다시 만들게 한다
      if (m === "POST" && mm) {
        const l = await env.KV.list({ prefix: "host:" });
        let n = 0;
        for (const k of l.keys) {
          const r = await getJson(env, k.name);
          if (r.name === mm[1] && r.account && !r.self) { await env.KV.delete("acct:" + r.account); await dropSessions(env, r.account); delete r.account; await putJson(env, k.name, r); n++; }
        }
        return json({ unbound: n });
      }
      mm = p.match(/^\/api\/admin\/hosts\/([A-Za-z0-9_-]{1,32})\/revoke$/);
      if (m === "POST" && mm) {
        const l = await env.KV.list({ prefix: "host:" });
        let n = 0, open = 0;
        for (const k of l.keys) { const r = await getJson(env, k.name); if (r.name === mm[1] && !r.self) { open += (r.rooms || []).length; if (!r.revoked) { r.revoked = true; await putJson(env, k.name, r); n++; } } }
        return json({ revoked: n, open_rooms: open });  // 폐기한 리더는 자기 프로젝트를 닫지 못한다. 열린 프로젝트가 있으면 서버장이 close-rooms로 닫는다
      }
      mm = p.match(/^\/api\/admin\/hosts\/([A-Za-z0-9_-]{1,32})\/close-rooms$/);  // 서버장이 리더의 열린 프로젝트를 모두 닫는다(폐기된 리더 포함)
      if (m === "POST" && mm) {
        const l = await env.KV.list({ prefix: "host:" });
        let closed = 0, found = false;
        const warnings = [];
        for (const k of l.keys) {
          const r = await getJson(env, k.name);
          if (r.name !== mm[1]) continue;
          found = true;
          for (const code of [...(r.rooms || [])]) { warnings.push(...await closeRoom(env, code, await getJson(env, "room:" + code))); closed++; }
        }
        if (!found) return json({ error: "없는 리더다" }, 404);
        return json({ closed, warnings });
      }
      return json({ error: "없는 경로" }, 404);
    }

    // 리더(리더 열쇠): 프로젝트 만들기·생존 알림·닫기
    if (p.startsWith("/api/rooms")) {
      const host = await authHost(env, req);
      if (!host) return json({ error: "권한 없음" }, 401);
      if (m === "GET" && p === "/api/rooms") {  // 리더 화면: 내 프로젝트 목록과 켜짐 여부
        const days = Number(env.EXPIRE_DAYS || 14), now = Date.now(), rooms = [];
        for (const code of host.rec.rooms || []) { const r = await getJson(env, "room:" + code); if (r) rooms.push({ code, r }); }
        const online = await Promise.all(rooms.map(({ r }) => isOnline(r.addr)));
        return json({ name: host.rec.name, max_rooms: host.rec.max, rooms: rooms.map(({ code, r }, i) => ({
          code, name: r.name || null, url: `https://${r.addr}/ui`, online: online[i], created: r.created, last_seen: r.last_seen,
          expires_in_days: Math.max(0, Math.ceil((r.last_seen + days * 864e5 - now) / 864e5)) })) });
      }
      if (m === "POST" && p === "/api/rooms") {
        const b = await req.json().catch(() => ({})), web = b.web === true;  // 웹 화면에서 만들면 터널 토큰을 돌려주지 않는다(리더 PC가 따로 받는다)
        if (b.port !== undefined && !validPort(b.port)) return json({ error: `포트는 ${PORT_MIN}~${PORT_MAX} 사이 정수다` }, 400);
        if ((host.rec.rooms || []).length >= host.rec.max) return json({ error: `동시에 열 수 있는 프로젝트는 ${host.rec.max}개다` }, 409);
        let freed = null;
        if (b.sub !== undefined) {  // 닫힌 옛 주소로 다시 만든다: 같은 리더의 기록(닫을 때 · 서버장 허락)이 있을 때만
          if (typeof b.sub !== "string" || !SUB_RE.test(b.sub)) return json({ error: "주소는 r-<16진수 10자> 꼴이다" }, 400);
          freed = await getJson(env, "freed:" + b.sub);
          if (!freed || freed.host !== host.hash || freed.until < Date.now()) return json({ error: "이 주소를 다시 쓸 허락이 없다" }, 403);
          if (await subInUse(env, b.sub)) return json({ error: "이 주소는 쓰이는 중이다" }, 409);
          await env.KV.delete("freed:" + b.sub);  // 기록을 먼저 쓴다: Cloudflare 호출 동안 같은 주소의 다른 요청이 통과하지 못한다. 실패하면 되돌린다
        }
        let code;
        do { code = newCode(); } while (await env.KV.get("room:" + code));
        host.rec.rooms = [...(host.rec.rooms || []), code]; await putJson(env, "host:" + host.hash, host.rec);  // 자리를 먼저 잡는다
        let made;
        try { made = await createTunnelRoom(env, b.port, freed ? b.sub : undefined); } catch (e) {
          const h = await getJson(env, "host:" + host.hash); h.rooms = h.rooms.filter((c) => c !== code); await putJson(env, "host:" + host.hash, h);
          if (freed) await putJson(env, "freed:" + b.sub, freed);
          return json({ error: "프로젝트를 만들지 못했다", detail: String(e.message || e) }, 502);
        }
        await putJson(env, "room:" + code, { addr: made.host, host: host.hash, tunnel: made.made.tunnel, dns: made.made.dns, created: Date.now(), last_seen: Date.now(), name: roomName(b) });
        return json({ code, host: made.host, ...(web ? {} : { tunnel_token: made.token }), expire_days: Number(env.EXPIRE_DAYS || 14) });
      }
      mm = p.match(/^\/api\/rooms\/([^/]+)(\/alive|\/tunnel-token|\/owner|\/port)?$/);
      if (mm) {
        const code = decodeURIComponent(mm[1]).toLowerCase(), room = CODE_RE.test(code) ? await getJson(env, "room:" + code) : null;
        if (!room || room.host !== host.hash) return json({ error: "내 프로젝트가 아니다" }, 404);
        if (m === "GET" && mm[2] === "/owner") return json({ ok: true, name: host.rec.name });  // 프로젝트 서버가 "이 토큰이 이 프로젝트의 리더인가"를 묻는다
        if (m === "GET" && mm[2] === "/tunnel-token") {  // 리더 PC를 다시 설치했거나 토큰을 잃었을 때
          try { return json({ tunnel_token: await cf(env, "GET", `/accounts/${env.CF_ACCOUNT_ID}/cfd_tunnel/${room.tunnel}/token`) }); } catch (e) { return json({ error: "터널 토큰을 받지 못했다" }, 502); }
        }
        if (m === "POST" && mm[2] === "/port") {  // 웹에서 만든 프로젝트(포트 8780으로 만들어졌다)를 이 PC의 다른 포트에 연결한다
          const b = await req.json().catch(() => ({}));
          if (!validPort(b.port)) return json({ error: `포트는 ${PORT_MIN}~${PORT_MAX} 사이 정수다` }, 400);
          try {
            await cf(env, "PUT", `/accounts/${env.CF_ACCOUNT_ID}/cfd_tunnel/${room.tunnel}/configurations`, {
              config: { ingress: [{ hostname: room.addr, service: originOf(env, b.port) }, { service: "http_status:404" }] } });
          } catch (e) { return json({ error: "터널 연결 대상을 바꾸지 못했다" }, 502); }
          return json({ ok: true, port: b.port });
        }
        if (m === "POST" && mm[2] === "/alive") {
          const name = roomName(await req.json().catch(() => ({})));
          room.last_seen = Date.now(); if (name) room.name = name;
          await putJson(env, "room:" + code, room); return json({ ok: true });
        }
        if (m === "DELETE" && !mm[2]) { const errs = await closeRoom(env, code, room); return json({ closed: true, warnings: errs }); }
      }
    }
    return json({ error: "없는 경로" }, 404);
}

// 만료 정리를 돌리고 결과를 남긴다(관리 화면의 status). 실패해도 이유를 남긴다.
async function runSweep(env) {
  const meta = { at: Date.now(), closed: [], error: null };
  try { meta.closed = await sweep(env); await cleanAccounts(env); } catch (e) { meta.error = String(e.message || e); }
  await putJson(env, "meta:sweep", meta);
  return meta;
}

// 모든 상태를 가진 한 개의 객체. Durable Object 저장소를 KV처럼 쓰는 얇은 어댑터를 끼운다.
export class Registry {
  constructor(state, env) {
    const st = state.storage;
    this.env = { ...env, KV: {
      get: async (k) => { const v = await st.get(k); return v === undefined ? null : v; },
      put: (k, v) => st.put(k, v), delete: (k) => st.delete(k),
      list: async ({ prefix = "" } = {}) => ({ keys: [...(await st.list({ prefix })).keys()].map((name) => ({ name })), list_complete: true }),
    } };
  }
  async fetch(req) {
    const p = new URL(req.url).pathname;
    if (p === "/__sweep" && req.headers.get("x-beot-internal") === "1") return json(await runSweep(this.env));
    return handle(req, this.env);
  }
}

const registry = (env) => env.REGISTRY.get(env.REGISTRY.idFromName("main"));

export default {
  async fetch(req, env) {
    if (new URL(req.url).pathname.startsWith("/__")) return json({ error: "없는 경로" }, 404);  // 내부 경로는 밖에서 부르지 못한다
    return registry(env).fetch(req);
  },
  async scheduled(_ev, env) {
    await registry(env).fetch(new Request("https://registry/__sweep", { headers: { "x-beot-internal": "1" } }));
  },
};

export { sweep, newCode, WORDS, CODE_RE, cleanAccounts };
