// worker/index.js 로컬 시험(가짜 KV·가짜 Cloudflare API). 실행: node worker/test.mjs
import assert from "node:assert/strict";
import worker, { Registry, sweep, newCode, WORDS, CODE_RE, cleanAccounts } from "./index.js";

// 가짜 Durable Object 저장소(값은 문자열). 진짜는 한 객체가 요청을 차례로 처리한다.
class Storage {
  constructor() { this.m = new Map(); }
  async get(k) { return this.m.get(k); }
  async put(k, v) { this.m.set(k, v); }
  async delete(k) { this.m.delete(k); }
  async list({ prefix = "" } = {}) { return new Map([...this.m].filter(([k]) => k.startsWith(prefix))); }
}
// 가짜 Cloudflare API: 만들어진 자원을 기억하고 호출을 기록한다. failAt이면 그 호출에서 실패한다.
const cfState = { origins: [], tunnels: new Set(), dns: new Set(), calls: [], failAt: null, seq: 0 };
const onlineHosts = new Set();  // 켜져 있는 프로젝트 서버(리더 PC)
globalThis.fetch = async (url, init = {}) => {
  if (String(url).startsWith("https://r-")) {  // Worker가 프로젝트 서버가 켜져 있는지 묻는다
    assert.equal(new URL(url).pathname, "/ui"); assert.ok(init.signal, "시간 제한이 있다");
    return new Response("x", { status: onlineHosts.has(new URL(url).host) ? 200 : 530 });
  }
  const path = new URL(url).pathname.replace("/client/v4", ""), method = init.method;
  cfState.calls.push(`${method} ${path}`);
  assert.ok((init.headers.Authorization || "").startsWith("Bearer "), "Cloudflare 호출에 토큰이 있다");
  const ok = (result) => new Response(JSON.stringify({ success: true, result }));
  if (cfState.failAt && `${method} ${path}`.includes(cfState.failAt)) return new Response(JSON.stringify({ success: false, errors: [{ message: "boom" }] }), { status: 500 });
  let m;
  if (method === "POST" && /\/cfd_tunnel$/.test(path)) { const id = "t" + ++cfState.seq; cfState.tunnels.add(id); return ok({ id }); }
  if (method === "PUT" && /\/configurations$/.test(path)) { const b = JSON.parse(init.body); assert.equal(b.config.ingress.at(-1).service, "http_status:404"); cfState.origins.push(b.config.ingress[0].service); return ok({}); }
  if (method === "POST" && /\/dns_records$/.test(path)) { const b = JSON.parse(init.body); assert.equal(b.type, "CNAME"); assert.ok(b.proxied); const id = "d" + ++cfState.seq; cfState.dns.add(id); return ok({ id }); }
  if (method === "GET" && /\/token$/.test(path)) return ok("TUNNEL-TOKEN-" + path.split("/").at(-2));
  if (method === "DELETE" && (m = path.match(/\/dns_records\/(\w+)$/))) { cfState.dns.delete(m[1]); return ok({}); }
  if (method === "DELETE" && /\/connections$/.test(path)) return ok({});
  if (method === "DELETE" && (m = path.match(/\/cfd_tunnel\/(\w+)$/))) { cfState.tunnels.delete(m[1]); return ok({}); }
  throw new Error("예상 밖 호출 " + method + " " + path);
};

const base = { CF_API_TOKEN: "x", CF_ACCOUNT_ID: "A", CF_ZONE_ID: "Z", ADMIN_TOKEN: "admin-secret", DOMAIN: "example.com", EXPIRE_DAYS: "14", PBKDF2_ITER: "1000" };
const storage = new Storage(), reg = new Registry({ storage }, base);
const env = { ...base, REGISTRY: { idFromName: () => "main", get: () => ({ fetch: (req) => reg.fetch(req) }) } };
const kv = { m: storage.m };  // 아래 검사가 저장 내용을 직접 본다
const call = async (method, path, { token, body, ip } = {}) => {
  const r = await worker.fetch(new Request("https://example.com" + path, { method, headers: { ...(token ? { Authorization: "Bearer " + token } : {}), ...(ip ? { "cf-connecting-ip": ip } : {}), "content-type": "application/json" }, body: body ? JSON.stringify(body) : undefined }), env);
  return { status: r.status, body: r.headers.get("content-type")?.includes("json") ? await r.json() : await r.text() };
};
const check = (name, fn) => Promise.resolve(fn()).then(() => console.log("PASS", name));

await check("단어 목록은 128개, 중복 없음, 코드 형식", () => {
  assert.equal(WORDS.length, 128); assert.equal(new Set(WORDS).size, 128);
  for (let i = 0; i < 200; i++) assert.match(newCode(), CODE_RE);
});
await check("입구 화면(HTML)", async () => { const r = await call("GET", "/"); assert.equal(r.status, 200); assert.match(r.body, /프로젝트 코드/); });

// 서버장 권한
await check("서버장 토큰 없이 관리 호출은 401", async () => {
  assert.equal((await call("POST", "/api/admin/hosts", { body: { name: "kim" } })).status, 401);
  assert.equal((await call("POST", "/api/admin/hosts", { token: "wrong", body: { name: "kim" } })).status, 401);
});
let kim, lee, lee2;
await check("리더 토큰 발급: 이름 검사, 한도 기본 2, KV에는 해시만", async () => {
  assert.equal((await call("POST", "/api/admin/hosts", { token: "admin-secret", body: { name: "bad name" } })).status, 400);
  const r = await call("POST", "/api/admin/hosts", { token: "admin-secret", body: { name: "kim" } });
  assert.equal(r.status, 200); assert.equal(r.body.max_rooms, 2); kim = r.body.token; assert.match(kim, /^bh_[0-9a-f]{32}$/);
  assert.ok(![...kv.m.values()].some((v) => v.includes(kim)) && ![...kv.m.keys()].some((k) => k.includes(kim)), "토큰 원문이 KV에 없다");
  lee = (await call("POST", "/api/admin/hosts", { token: "admin-secret", body: { name: "lee", max_rooms: 1 } })).body.token;
});

// 프로젝트 만들기
let room1, room2;
await check("리더 토큰 없이·틀린 토큰으로 프로젝트 만들기는 401", async () => {
  assert.equal((await call("POST", "/api/rooms")).status, 401);
  assert.equal((await call("POST", "/api/rooms", { token: "bh_" + "0".repeat(32) })).status, 401);
  assert.equal((await call("POST", "/api/rooms", { token: "admin-secret" })).status, 401, "서버장 토큰은 리더 토큰이 아니다");
});
await check("프로젝트 만들기: 터널·설정·DNS 순서, 코드·주소·터널 토큰 반환", async () => {
  cfState.calls.length = 0;
  const r = await call("POST", "/api/rooms", { token: kim });
  assert.equal(r.status, 200); room1 = r.body;
  assert.match(room1.code, CODE_RE); assert.match(room1.host, /^r-[0-9a-f]{10}.example.com$/); assert.match(room1.tunnel_token, /^TUNNEL-TOKEN-/);
  assert.deepEqual(cfState.calls.map((c) => c.split(" ")[0] + " " + c.split("/").at(-1)), ["POST cfd_tunnel", "PUT configurations", "POST dns_records", "GET token"]);
  assert.ok(!room1.host.includes(room1.code), "주소는 프로젝트 코드에서 만들지 않는다");
});
await check("두 번째 프로젝트는 되고 세 번째는 한도(409)", async () => {
  room2 = (await call("POST", "/api/rooms", { token: kim })).body; assert.ok(room2.code && room2.code !== room1.code);
  assert.equal((await call("POST", "/api/rooms", { token: kim })).status, 409);
});
await check("다른 리더의 한도는 따로(lee는 1개)", async () => {
  assert.equal((await call("POST", "/api/rooms", { token: lee })).status, 200);
  assert.equal((await call("POST", "/api/rooms", { token: lee })).status, 409);
});
await check("Cloudflare 실패 시 만든 것을 되돌리고 502, 한도를 쓰지 않는다", async () => {
  const before = [cfState.tunnels.size, cfState.dns.size];
  cfState.failAt = "POST /zones/Z/dns_records";
  await call("DELETE", `/api/rooms/${room2.code}`, { token: kim });  // 자리를 하나 비운다
  const r = await call("POST", "/api/rooms", { token: kim });
  cfState.failAt = null;
  assert.equal(r.status, 502);
  assert.deepEqual([cfState.tunnels.size, cfState.dns.size], [before[0] - 1, before[1] - 1], "실패한 시도의 터널도 지워졌다(프로젝트 닫기 1개만큼만 줄었다)");
  assert.equal((await call("POST", "/api/rooms", { token: kim })).status, 200, "실패가 한도를 쓰지 않았다");
});

// 조회
await check("코드 조회: 맞으면 주소, 틀리면 404, 형식 오류도 404, 대소문자 무시", async () => {
  const r = await call("GET", `/api/rooms/${room1.code}`); assert.equal(r.status, 200); assert.equal(r.body.host, room1.host); assert.equal(r.body.url, `https://${room1.host}/ui`);
  assert.equal((await call("GET", `/api/rooms/${room1.code.toUpperCase()}`)).status, 200);
  assert.equal((await call("GET", "/api/rooms/nope-nope-nope-000")).status, 404);
  assert.equal((await call("GET", "/api/rooms/x")).status, 404);
  assert.ok(!JSON.stringify(r.body).includes("tunnel"), "조회 응답에 터널 정보가 없다");
});

// 생존 알림과 닫기
await check("생존 알림은 자기 프로젝트만, 다른 리더는 404", async () => {
  const room = JSON.parse(kv.m.get("room:" + room1.code)); room.last_seen = 1; kv.m.set("room:" + room1.code, JSON.stringify(room));
  assert.equal((await call("POST", `/api/rooms/${room1.code}/alive`, { token: lee })).status, 404);
  assert.equal((await call("POST", `/api/rooms/${room1.code}/alive`, { token: kim })).status, 200);
  assert.ok(JSON.parse(kv.m.get("room:" + room1.code)).last_seen > 1e12);
});
await check("터널 토큰 다시 받기: 자기 프로젝트만", async () => {
  const r = await call("GET", `/api/rooms/${room1.code}/tunnel-token`, { token: kim });
  assert.equal(r.status, 200, JSON.stringify(r.body)); assert.match(r.body.tunnel_token, /^TUNNEL-TOKEN-/);
  assert.equal((await call("GET", `/api/rooms/${room1.code}/tunnel-token`, { token: lee })).status, 404);
  assert.equal((await call("GET", `/api/rooms/${room1.code}/tunnel-token`)).status, 401);
});
await check("프로젝트 닫기: 터널·DNS·KV 삭제, 목록에서 빠지고 조회는 404, 다른 리더는 못 닫는다", async () => {
  assert.equal((await call("DELETE", `/api/rooms/${room1.code}`, { token: lee })).status, 404);
  const t = cfState.tunnels.size, d = cfState.dns.size;
  const r = await call("DELETE", `/api/rooms/${room1.code}`, { token: kim }); assert.equal(r.status, 200);
  assert.equal(cfState.tunnels.size, t - 1); assert.equal(cfState.dns.size, d - 1);
  assert.equal((await call("GET", `/api/rooms/${room1.code}`)).status, 404);
  assert.equal((await call("GET", "/api/admin/hosts", { token: "admin-secret" })).body.hosts.find((h) => h.name === "kim").rooms, 1);
});

// 만료(Cron)
await check("만료: 14일 넘게 알림 없는 프로젝트만 닫는다(Cron이 부르는 sweep)", async () => {
  const kimRooms = JSON.parse(kv.m.get([...kv.m.keys()].find((k) => k.startsWith("host:") && JSON.parse(kv.m.get(k)).name === "kim"))).rooms;
  const code = kimRooms[0]; const room = JSON.parse(kv.m.get("room:" + code));
  const now = room.last_seen + 13 * 864e5;
  assert.deepEqual(await sweep(reg.env, now), [], "13일은 남긴다");
  const t = cfState.tunnels.size;
  const closed = await sweep(reg.env, room.last_seen + 15 * 864e5);
  assert.ok(closed.includes(code)); assert.ok(cfState.tunnels.size < t); assert.equal(kv.m.has("room:" + code), false);
  await worker.scheduled({}, env);
  const st = (await call("GET", "/api/admin/status", { token: "admin-secret" })).body;
  assert.ok(st.sweep && st.sweep.error === null && Array.isArray(st.sweep.closed), "Cron 실행 결과가 status에 남는다");
});
await check("리더 화면: 내 프로젝트 목록(코드, 주소, 켜짐 여부, 만료까지 남은 날), 토큰 없이는 401", async () => {
  assert.equal((await call("GET", "/api/rooms")).status, 401);
  const before = (await call("GET", "/api/rooms", { token: kim })).body;
  assert.equal(before.name, "kim"); assert.equal(before.max_rooms, 2);
  const made = (await call("POST", "/api/rooms", { token: kim, body: { web: true } })).body;
  assert.ok(made.code && made.host && !("tunnel_token" in made), "웹에서 만들면 터널 토큰을 돌려주지 않는다");
  onlineHosts.add(made.host);
  const j = (await call("GET", "/api/rooms", { token: kim })).body;
  const mine = j.rooms.find((r) => r.code === made.code), other = j.rooms.find((r) => r.code !== made.code);
  assert.ok(mine.online && mine.url === `https://${made.host}/ui` && mine.expires_in_days === 14, JSON.stringify(mine));
  assert.ok(!other || other.online === false, "꺼진 프로젝트는 false");
  assert.ok(!JSON.stringify(j).includes("TUNNEL-TOKEN") && !JSON.stringify(j).includes('"tunnel"'), "목록에 터널 정보가 없다");
  assert.equal((await call("GET", "/api/rooms", { token: lee })).body.rooms.every((r) => r.code !== made.code), true, "다른 리더의 프로젝트는 안 보인다");
  const t = (await call("GET", `/api/rooms/${made.code}/tunnel-token`, { token: kim })).body;
  assert.match(t.tunnel_token, /^TUNNEL-TOKEN-/, "웹에서 만든 프로젝트도 리더 PC가 터널 토큰을 받는다");
});
await check("리더 확인(/owner): 자기 프로젝트면 200, 아니면 404, 토큰 없이는 401", async () => {
  const mine = (await call("GET", "/api/rooms", { token: kim })).body.rooms[0];
  assert.equal((await call("GET", `/api/rooms/${mine.code}/owner`, { token: kim })).status, 200);
  assert.equal((await call("GET", `/api/rooms/${mine.code}/owner`, { token: lee })).status, 404);
  assert.equal((await call("GET", `/api/rooms/${mine.code}/owner`)).status, 401);
});
await check("프로젝트 이름: 만들 때·생존 알림 때 받은 이름이 목록에 보이고, 형식이 틀린 이름은 무시한다", async () => {
  const made = (await call("POST", "/api/rooms", { token: lee2 = (await call("POST", "/api/admin/hosts", { token: "admin-secret", body: { name: "park" } })).body.token, body: { name: "team-a" } })).body;
  let r = (await call("GET", "/api/rooms", { token: lee2 })).body.rooms.find((x) => x.code === made.code);
  assert.equal(r.name, "team-a");
  assert.equal((await call("POST", `/api/rooms/${made.code}/alive`, { token: lee2, body: { name: "team-b" } })).status, 200);
  assert.equal((await call("POST", `/api/rooms/${made.code}/alive`, { token: lee2, body: { name: "<script>" } })).status, 200);
  r = (await call("GET", "/api/rooms", { token: lee2 })).body.rooms.find((x) => x.code === made.code);
  assert.equal(r.name, "team-b", "형식이 틀린 이름은 무시한다");
});
await check("입구 화면은 프로젝트 코드 입력만 있다(리더·서버장 화면은 앱으로 옮겼다)", async () => {
  const h = (await call("GET", "/")).body;
  assert.match(h, /id="tf"/); assert.match(h, /프로젝트 코드/); assert.match(h, /앱\(beot.exe\)/);
  for (const gone of ['id="t-host"', 'id="t-adm"', 'id="alf"', 'id="lf"', "리더 열쇠 만들기", "sessionStorage"]) assert.ok(!h.includes(gone), gone + " 는 입구에 없다");
});
await check("리더 폐기 뒤 프로젝트 만들기는 401", async () => {
  assert.equal((await call("POST", "/api/admin/hosts/lee/revoke", { token: "admin-secret" })).body.revoked, 1);
  assert.equal((await call("POST", "/api/rooms", { token: lee })).status, 401);
});
await check("내부 경로(/__sweep)는 밖에서 부를 수 없다", async () => {
  assert.equal((await call("GET", "/__sweep")).status, 404);
  const r = await worker.fetch(new Request("https://example.com/__sweep", { headers: { "x-beot-internal": "1" } }), env); assert.equal(r.status, 404);
  assert.equal((await call("GET", "/api/admin/status")).status, 401, "status는 서버장만");
});
// ---- A4: 리더 계정(닉네임·비밀번호) ----
let sessK, sessK2, lim;
const mkAcct = (nick, password, key, ip = "1.1.1.1") => call("POST", "/api/account/register", { body: { nick, password, key }, ip });
const login = (nick, password, ip = "2.2.2.2") => call("POST", "/api/account/login", { body: { nick, password }, ip });
await check("계정 만들기: 입력 검사, 틀린 리더 열쇠는 401", async () => {
  lim = (await call("POST", "/api/admin/hosts", { token: "admin-secret", body: { name: "lim" } })).body.token;
  assert.equal((await mkAcct("k", "password-1", kim)).status, 400, "닉네임 너무 짧다");
  assert.equal((await mkAcct("elevenchars", "password-1", kim)).status, 400, "새 닉네임은 10자 이내");
  assert.equal((await mkAcct("kim-nick", "short", kim)).status, 400);
  assert.equal((await mkAcct("kim-nick", "kim-nick", kim)).status, 400, "비밀번호가 닉네임과 같다");
  assert.equal((await mkAcct("kim-nick", "password-1", "bh_" + "0".repeat(32))).status, 401);
  assert.equal((await mkAcct("kim-nick", "password-1", "nope")).status, 401);
});
await check("계정 만들기: 리더 열쇠를 한 번 묶고 세션을 받는다. 저장소에 평문이 없다", async () => {
  const r = await mkAcct("Kim-Nick", "password-1", kim);
  assert.equal(r.status, 200); assert.match(r.body.token, /^ws_[0-9a-f]{32}$/); assert.equal(r.body.name, "kim"); sessK = r.body.token;
  const all = JSON.stringify([...kv.m]);
  assert.ok(!all.includes("password-1") && !all.includes(sessK), "비밀번호·세션 원문이 저장소에 없다");
  assert.match(JSON.parse(kv.m.get("acct:kim-nick")).pw, /^pbkdf2\$1000\$[0-9a-f]{32}\$[0-9a-f]{64}$/);
  assert.equal((await mkAcct("other", "password-1", kim)).status, 409, "같은 열쇠로 두 번째 계정은 안 된다");
  assert.equal((await mkAcct("kim-nick", "password-1", lim)).status, 409, "닉네임 중복(대소문자 무시)");
});
await check("로그인: 틀린 비밀번호와 없는 닉네임은 같은 문장(401)", async () => {
  const a = await login("kim-nick", "wrong-pass-1"), b = await login("ghost", "password-1");
  assert.equal(a.status, 401); assert.deepEqual(a.body, b.body); assert.equal(a.body.error, "닉네임 또는 비밀번호가 올바르지 않다");
  const ok = await login("KIM-nick", "password-1"); assert.equal(ok.status, 200); sessK2 = ok.body.token; assert.notEqual(sessK2, sessK);
});
await check("세션은 리더 열쇠와 같은 리더 API에 쓰이고 프로젝트 서버의 /owner 확인도 통과한다", async () => {
  let l = await call("GET", "/api/rooms", { token: sessK2 });
  if (!l.body.rooms.length) { assert.equal((await call("POST", "/api/rooms", { token: sessK2, body: { web: true } })).status, 200, "세션으로 프로젝트도 만든다"); l = await call("GET", "/api/rooms", { token: sessK2 }); }
  assert.equal(l.status, 200); assert.equal(l.body.name, "kim"); const code = l.body.rooms[0].code;
  assert.equal((await call("GET", `/api/rooms/${code}/owner`, { token: sessK2 })).status, 200);
  assert.equal((await call("GET", `/api/rooms/${code}/owner`, { token: kim })).status, 200, "열쇠도 그대로 된다");
  assert.equal((await call("GET", `/api/rooms/${code}/owner`, { token: lim })).status, 404, "다른 리더의 열쇠는 이 프로젝트의 리더가 아니다");
  assert.equal((await call("GET", "/api/rooms", { token: "ws_" + "0".repeat(32) })).status, 401);
});
await check("비밀번호 바꾸기: 현재 비밀번호가 필요하고 다른 세션이 끝난다", async () => {
  assert.equal((await call("POST", "/api/account/password", { token: sessK2, body: { current_password: "nope-nope-1", new_password: "password-2" } })).status, 400);
  assert.equal((await call("POST", "/api/account/password", { token: sessK2, body: { current_password: "password-1", new_password: "short" } })).status, 400);
  const r = await call("POST", "/api/account/password", { token: sessK2, body: { current_password: "password-1", new_password: "password-2" } });
  assert.equal(r.status, 200); assert.equal((await call("GET", "/api/rooms", { token: sessK })).status, 401); assert.equal((await call("GET", "/api/rooms", { token: sessK2 })).status, 401);
  sessK = r.body.token; assert.equal((await call("GET", "/api/rooms", { token: sessK })).status, 200);
  assert.equal((await login("kim-nick", "password-1")).status, 401); assert.equal((await login("kim-nick", "password-2")).status, 200);
});
await check("로그아웃하면 세션이 끝난다", async () => {
  const s = (await login("kim-nick", "password-2")).body.token;
  assert.equal((await call("POST", "/api/account/logout", { token: s })).status, 200); assert.equal((await call("GET", "/api/rooms", { token: s })).status, 401);
  assert.equal((await call("POST", "/api/account/logout")).status, 401);
});
await check("잠금: 같은 닉네임 10번 틀리면 맞는 비밀번호도 막힌다(주소가 달라도), 10분 뒤 풀린다", async () => {
  let n = 0;  // 앞선 검사의 틀린 시도도 세므로 10번 안에 잠긴다
  for (; n < 12; n++) { const r = await login("kim-nick", "bad-pass-" + n, "9.9.9." + n); if (r.status === 429) break; assert.equal(r.status, 401); }
  assert.ok(n >= 5 && n <= 10, "잠긴 시도 번호 " + n);
  assert.equal((await login("kim-nick", "password-2", "8.8.8.8")).status, 429);
  for (const [k, v] of [...kv.m]) if (k.startsWith("lock:")) kv.m.set(k, JSON.stringify(JSON.parse(v).map((t) => t - 11 * 60 * 1000)));  // 시계를 11분 돌린 것과 같다
  assert.equal((await login("kim-nick", "password-2", "8.8.8.8")).status, 200);
});
await check("잠금은 없는 닉네임도 똑같다(존재 짐작 방지): 같은 횟수에 같은 응답으로 잠긴다", async () => {
  const rewind = () => { for (const [k, v] of [...kv.m]) if (k.startsWith("lock:")) kv.m.set(k, JSON.stringify(JSON.parse(v).map((t) => t - 11 * 60 * 1000))); };
  const lockOut = async (nick, tag) => {  // 주소를 매번 바꿔서 주소 잠금을 피하고 닉네임 잠금만 본다
    const seen = [];
    for (let i = 0; i < 12; i++) { const r = await login(nick, "wrong-pass-" + i, `4.4.${tag}.${i}`); seen.push([r.status, JSON.stringify(r.body)]); }
    return seen;
  };
  rewind();
  const real = await lockOut("kim-nick", 1), ghost = await lockOut("ghost-nick", 2);
  assert.deepEqual(ghost, real, "존재하는 닉네임과 없는 닉네임의 상태·문구가 시도마다 같다");
  assert.equal(ghost.findIndex((s) => s[0] === 429), 10, "10번 틀리면 11번째부터 잠긴다");
  assert.equal((await login("ghost-nick", "password-2", "4.4.9.9")).status, 429);
  assert.equal((await login("Ghost-Nick", "x", "4.4.9.8")).status, 429, "대소문자는 가리지 않는다");
  assert.equal((await login("x".repeat(600), "x", "4.4.9.7")).status, 401, "형식이 틀린 이름은 잠금 키를 만들지 않고 그냥 실패한다");
  assert.ok(![...kv.m.keys()].some((k) => k.length > 100), "긴 이름이 저장소 키가 되지 않는다");
  rewind();
});
await check("주소 잠금: 같은 주소에서 리더 열쇠를 10번 틀리면 계정 만들기가 막힌다", async () => {
  for (let i = 0; i < 10; i++) assert.equal((await mkAcct("x-" + i + "-nick", "password-1", "bh_" + "1".repeat(32), "7.7.7.7")).status, 401);
  assert.equal((await mkAcct("fine-nick", "password-1", lim, "7.7.7.7")).status, 429);
});
await check("서버장이 계정을 풀면 세션이 끝나고 같은 열쇠로 다시 만들 수 있다", async () => {
  assert.equal((await call("POST", "/api/admin/hosts/kim/unbind", { token: "wrong" })).status, 401);
  assert.equal((await call("POST", "/api/admin/hosts/kim/unbind", { token: "admin-secret" })).body.unbound, 1);
  assert.equal((await call("GET", "/api/rooms", { token: sessK })).status, 401); assert.equal((await login("kim-nick", "password-2", "6.6.6.6")).status, 401);
  assert.equal((await mkAcct("kim-again", "password-3", kim, "6.6.6.6")).status, 200);
});
await check("폐기된 리더는 로그인해도 403, 세션도 리더 API를 못 쓴다", async () => {
  const hh = (await call("POST", "/api/admin/hosts", { token: "admin-secret", body: { name: "park" } })).body.token;
  const s = (await mkAcct("park-nick", "password-1", hh, "5.5.5.5")).body.token;
  assert.equal((await call("GET", "/api/rooms", { token: s })).status, 200);
  await call("POST", "/api/admin/hosts/park/revoke", { token: "admin-secret" });
  assert.equal((await call("GET", "/api/rooms", { token: s })).status, 401);
  assert.equal((await login("park-nick", "password-1", "5.5.5.5")).status, 403);
});
await check("정리: 만료된 세션과 오래된 잠금 기록을 지운다", async () => {
  const left = () => [...kv.m.keys()].filter((k) => k.startsWith("sess:") || k.startsWith("lock:")).length;
  assert.ok(left() > 0);
  assert.ok((await cleanAccounts(reg.env, Date.now() + 40 * 864e5)) > 0); assert.equal(left(), 0);
});
// ---- A5: 서버장 계정(관리 토큰을 한 번 묶는다). 서버장 계정은 리더 권한도 가진다(서버장 = 리더) ----
let admS;
const dropAdmin = () => {  // 시험용: 서버장 계정과 자기 리더 기록을 저장소에서 바로 지운다(서버에는 이런 경로가 없다)
  const n = JSON.parse(kv.m.get("meta:admin") || "null"); if (!n) return;
  const a = JSON.parse(kv.m.get("acct:" + n)); kv.m.delete("acct:" + n); kv.m.delete("meta:admin"); if (a.host) kv.m.delete(a.host);
};
await check("서버장 계정: 관리 토큰으로 한 번 만들고 하나뿐이다, 틀린 토큰은 401", async () => {
  assert.equal((await mkAcct("owner-nick", "password-1", "wrong-admin", "4.4.4.4")).status, 401);
  const r = await mkAcct("owner-nick", "password-1", "admin-secret", "4.4.4.4");
  assert.equal(r.status, 200); assert.equal(r.body.kind, "admin"); assert.match(r.body.token, /^ws_/); admS = r.body.token;
  assert.equal((await mkAcct("owner-two", "password-1", "admin-secret", "4.4.4.4")).status, 409);
  assert.ok(![...kv.m.values()].some((v) => v.includes("admin-secret")), "관리 토큰 원문이 저장소에 없다");
  assert.equal((await login("owner-nick", "password-1", "4.4.4.5")).body.kind, "admin");
});
await check("서버장 세션은 서버장 API(리더 초대·목록·폐기·계정 풀기)와 리더 API를 둘 다 쓴다", async () => {
  const mk = await call("POST", "/api/admin/hosts", { token: admS, body: { name: "newhost", max_rooms: 1 } });
  assert.equal(mk.status, 200); assert.match(mk.body.token, /^bh_/);
  const l = await call("GET", "/api/admin/hosts", { token: admS });
  assert.equal(l.status, 200); assert.ok(l.body.hosts.some((h) => h.name === "newhost" && h.account === false));
  assert.equal((await call("GET", "/api/admin/status", { token: admS })).status, 200);
  const mine = await call("GET", "/api/rooms", { token: admS });
  assert.equal(mine.status, 200, "서버장 세션은 리더 프로젝트 목록도 쓴다(서버장 = 리더)"); assert.equal(mine.body.name, "owner-nick");
  assert.ok(l.body.hosts.some((h) => h.name === "owner-nick" && h.self === true), "서버장 자신의 리더 기록이 목록에 보인다");
  assert.equal((await call("POST", "/api/admin/hosts/owner-nick/revoke", { token: admS })).body.revoked, 0, "서버장은 자신을 폐기하지 못한다");
  assert.equal((await call("DELETE", "/api/admin/hosts/owner-nick", { token: admS })).status, 404, "자신의 리더 기록은 지우지 못한다");
  assert.equal((await call("POST", "/api/admin/hosts/newhost/revoke", { token: admS })).body.revoked, 1);
});
await check("리더 세션과 리더 열쇠는 서버장 API를 못 쓴다", async () => {
  const hs = (await mkAcct("lim-nick", "password-1", lim, "4.4.4.6")).body.token;
  assert.equal((await call("GET", "/api/admin/hosts", { token: hs })).status, 401); assert.equal((await call("GET", "/api/admin/hosts", { token: lim })).status, 401);
});
await check("서버장 세션으로 프로젝트를 만들고 닫는다(서버장 = 리더)", async () => {
  const mk = await call("POST", "/api/rooms", { token: admS, body: {} });
  assert.equal(mk.status, 200); assert.match(mk.body.code, CODE_RE);
  assert.equal((await call("GET", "/api/rooms", { token: admS })).body.rooms.length, 1);
  assert.equal((await call("DELETE", "/api/rooms/" + mk.body.code, { token: admS })).status, 200);
});
await check("옛 서버장 계정(리더 기록 없음)은 로그인할 때 리더 권한이 붙는다", async () => {
  const a = JSON.parse(kv.m.get("acct:owner-nick")); kv.m.delete(a.host); a.host = null; kv.m.set("acct:owner-nick", JSON.stringify(a));
  const r = await login("owner-nick", "password-1", "4.4.4.8");
  assert.equal(r.status, 200); assert.equal(r.body.kind, "admin");
  assert.equal((await call("GET", "/api/rooms", { token: r.body.token })).status, 200);
  admS = r.body.token;
});
await check("서버장 비밀번호 바꾸기, 비밀번호 다시 정하기(관리 토큰만) 뒤 세션이 끝난다", async () => {
  const r = await call("POST", "/api/account/password", { token: admS, body: { current_password: "password-1", new_password: "password-2" } });
  assert.equal(r.status, 200); assert.equal(r.body.kind, "admin"); assert.equal((await call("GET", "/api/admin/hosts", { token: admS })).status, 401); admS = r.body.token;
  assert.equal((await call("GET", "/api/admin/hosts", { token: admS })).status, 200);
  const rp = (token, password) => call("POST", "/api/admin/reset-password", { token, body: { password } });
  assert.equal((await rp("wrong", "password-3")).status, 401);
  assert.equal((await rp(admS, "password-3")).status, 403, "서버장 세션으로는 못 쓴다(관리 토큰만)");
  assert.equal((await rp("admin-secret", "short")).status, 400);
  assert.equal((await rp("admin-secret", "owner-nick")).status, 400, "닉네임과 같은 비밀번호는 안 된다");
  assert.equal((await rp("admin-secret", "password-3")).body.nick, "owner-nick");
  assert.equal((await call("GET", "/api/admin/hosts", { token: admS })).status, 401);
  assert.equal((await login("owner-nick", "password-2", "4.4.4.7")).status, 401, "옛 비밀번호는 안 된다");
  assert.equal((await login("owner-nick", "password-3", "4.4.4.7")).status, 200);
  assert.equal((await mkAcct("owner-two", "password-1", "admin-secret", "4.4.4.9")).status, 409, "서버장 계정은 여전히 하나다");
});
await check("프로젝트 서버가 쓰는 세션은 쓰는 동안 만료가 밀린다(30일의 절반이 남으면 새로 30일)", async () => {
  const tk = (await login("owner-nick", "password-3", "4.4.4.10")).body.token;
  const ks = [...kv.m.keys()].filter((x) => x.startsWith("sess:") && JSON.parse(kv.m.get(x)).nick === "owner-nick");
  for (const k of ks) { const s = JSON.parse(kv.m.get(k)); s.expires = Date.now() + 10 * 864e5; kv.m.set(k, JSON.stringify(s)); }
  assert.equal((await call("GET", "/api/rooms", { token: tk })).status, 200);
  assert.equal(ks.filter((k) => JSON.parse(kv.m.get(k)).expires > Date.now() + 29 * 864e5).length, 1, "쓴 세션만 만료가 밀렸다");
});
await check("리더 지우기: 폐기 뒤에만, 열린 프로젝트가 없을 때만, 서버장만 — 계정·세션도 지운다", async () => {
  const hk = (await call("POST", "/api/admin/hosts", { token: "admin-secret", body: { name: "gone" } })).body.token;
  const gs = (await mkAcct("gone-nick", "password-1", hk, "3.3.3.3")).body.token;
  assert.equal((await call("DELETE", "/api/admin/hosts/gone", { token: gs })).status, 401, "리더 세션은 못 쓴다");
  assert.equal((await call("DELETE", "/api/admin/hosts/gone", { token: "admin-secret" })).status, 409, "폐기 전에는 못 지운다");
  await call("POST", "/api/admin/hosts/gone/revoke", { token: "admin-secret" });
  assert.equal((await call("DELETE", "/api/admin/hosts/nobody", { token: "admin-secret" })).status, 404);
  assert.equal((await call("DELETE", "/api/admin/hosts/gone", { token: "admin-secret" })).body.deleted, 1);
  assert.ok(![...kv.m.keys()].some((k) => k === "acct:gone-nick"), "계정도 지운다");
  assert.ok(!(await call("GET", "/api/admin/hosts", { token: "admin-secret" })).body.hosts.some((h) => h.name === "gone"));
  assert.equal((await login("gone-nick", "password-1", "3.3.3.4")).status, 401);
});
await check("#12 서버장이 폐기된 리더의 프로젝트를 닫는다: revoke는 열린 프로젝트 수를 알리고, close-rooms 뒤에 지울 수 있다", async () => {
  const hk = (await call("POST", "/api/admin/hosts", { token: "admin-secret", body: { name: "stuck" } })).body.token;
  const mk = await call("POST", "/api/rooms", { token: hk, body: {} });
  assert.equal(mk.status, 200);
  const rv = await call("POST", "/api/admin/hosts/stuck/revoke", { token: "admin-secret" });
  assert.deepEqual([rv.body.revoked, rv.body.open_rooms], [1, 1]);
  assert.equal((await call("DELETE", "/api/rooms/" + mk.body.code, { token: hk })).status, 401, "폐기된 리더는 프로젝트를 닫지 못한다(원래 동작)");
  const del = await call("DELETE", "/api/admin/hosts/stuck", { token: "admin-secret" });
  assert.equal(del.status, 409); assert.match(del.body.error, /close-rooms/);
  assert.equal((await call("POST", "/api/admin/hosts/stuck/close-rooms", { token: "bad" })).status, 401);
  assert.equal((await call("POST", "/api/admin/hosts/nobody/close-rooms", { token: "admin-secret" })).status, 404);
  const cl = await call("POST", "/api/admin/hosts/stuck/close-rooms", { token: "admin-secret" });
  assert.equal(cl.body.closed, 1);
  assert.ok(!kv.m.has("room:" + mk.body.code), "프로젝트 기록이 지워진다");
  assert.equal((await call("POST", "/api/admin/hosts/stuck/close-rooms", { token: "admin-secret" })).body.closed, 0);
  assert.equal((await call("DELETE", "/api/admin/hosts/stuck", { token: "admin-secret" })).body.deleted, 1);
});
await check("#7 서버장 계정이 없을 때 같은 닉네임으로 다시 만들 수 있고, 리더와 같은 닉네임은 이유를 알려 준다", async () => {
  const hk = (await call("POST", "/api/admin/hosts", { token: "admin-secret", body: { name: "nick1" } })).body.token;
  assert.equal((await mkAcct("sharednick", "password-1", hk, "5.5.5.1")).status, 200);
  dropAdmin();
  assert.equal((await mkAcct("again-adm", "password-1", "admin-secret", "5.5.5.2")).status, 200);
  dropAdmin();
  assert.equal((await mkAcct("again-adm", "password-1", "admin-secret", "5.5.5.3")).status, 200, "같은 닉네임으로 다시");
  dropAdmin();
  const r = await mkAcct("sharednick", "password-1", "admin-secret", "5.5.5.4");
  assert.equal(r.status, 409); assert.match(r.body.error, /서버장과 리더는 닉네임을 같이 쓰지 못한다/);
  const hk2 = (await call("POST", "/api/admin/hosts", { token: "admin-secret", body: { name: "nick2" } })).body.token;
  assert.match((await mkAcct("sharednick", "password-1", hk2, "5.5.5.5")).body.error, /같이 쓰지 못한다/);
  dropAdmin();
});
await check("최신 버전 알림: 공개 경로, 설정이 없으면 null", async () => {
  assert.deepEqual((await call("GET", "/api/version")).body, { latest: null, rev: 6 });
  const r = await new Registry({ storage }, { ...base, LATEST_VERSION: "0.2.0" }).fetch(new Request("https://example.com/api/version"));
  assert.deepEqual(await r.json(), { latest: "0.2.0", rev: 6 });
});
await check("첫 화면(rev 6): #j= 초대 링크 안내와 주소 지우기(replaceState)가 페이지에 있다", async () => {
  const r = await new Registry({ storage }, base).fetch(new Request("https://example.com/"));
  const html = await r.text();
  assert.ok(html.includes("location.hash"));
  assert.ok(html.includes("초대 링크 칸에 붙여 넣는다"));
  assert.ok(html.includes("history.replaceState"));
});
await check("프로젝트마다 포트(rev 3): 만들 때 port, 기본 8780, 범위 밖 400, 나중에 바꾸기", async () => {
  const park2 = (await call("POST", "/api/admin/hosts", { token: "admin-secret", body: { name: "choi", max: 5 } })).body.token;
  cfState.origins.length = 0;
  const a = (await call("POST", "/api/rooms", { token: park2 })).body;
  const b = (await call("POST", "/api/rooms", { token: park2, body: { port: 8783 } })).body;
  assert.deepEqual(cfState.origins, ["http://127.0.0.1:8780", "http://127.0.0.1:8783"], "port가 없으면 8780");
  for (const bad of [8779, 8800, "8781", 8781.5, null]) assert.equal((await call("POST", "/api/rooms", { token: park2, body: { port: bad } })).status, 400, String(bad));
  assert.equal(cfState.origins.length, 2, "잘못된 포트는 터널을 만들지 않는다");
  assert.equal((await call("POST", `/api/rooms/${a.code}/port`, { token: park2, body: { port: 8785 } })).status, 200);
  assert.equal(cfState.origins.at(-1), "http://127.0.0.1:8785");
  assert.equal((await call("POST", `/api/rooms/${a.code}/port`, { token: park2, body: { port: 80 } })).status, 400);
  assert.equal((await call("POST", `/api/rooms/${a.code}/port`, { token: kim, body: { port: 8785 } })).status, 404, "남의 프로젝트는 바꾸지 못한다");
  assert.equal((await call("POST", `/api/rooms/${b.code}/port`, { body: { port: 8785 } })).status, 401);
});
await check("닫힌 주소 다시 쓰기(rev 4): 같은 리더 · 서버장 허락만, 쓰이는 중 거부, sub 없으면 무작위", async () => {
  const yoon = (await call("POST", "/api/admin/hosts", { token: "admin-secret", body: { name: "yoon", max_rooms: 5 } })).body.token;
  const han = (await call("POST", "/api/admin/hosts", { token: "admin-secret", body: { name: "han", max_rooms: 5 } })).body.token;
  const rooms = () => [...kv.m.keys()].filter((k) => k.startsWith("room:")).length;
  const n0 = rooms();
  // (a) 기록 없는 sub 거부(터널을 만들지 않는다), 꼴이 틀리면 400
  assert.equal((await call("POST", "/api/rooms", { token: yoon, body: { sub: "r-abcdef0123" } })).status, 403);
  for (const bad of ["r-ABCDEF0123", "r-abc", "x-abcdef0123", 5]) assert.equal((await call("POST", "/api/rooms", { token: yoon, body: { sub: bad } })).status, 400, String(bad));
  assert.equal(rooms(), n0);
  // (f) sub 없는 옛 요청은 지금처럼 무작위
  const a = (await call("POST", "/api/rooms", { token: yoon })).body, sub = a.host.split(".")[0];
  assert.match(sub, /^r-[0-9a-f]{10}$/);
  assert.equal((await call("DELETE", `/api/rooms/${a.code}`, { token: yoon })).status, 200);
  assert.equal(JSON.parse(kv.m.get("freed:" + sub)).host.length, 64, "닫을 때 닫힌 주소 → 리더 기록을 남긴다");
  // (c) 다른 리더의 닫힌 주소 거부
  assert.equal((await call("POST", "/api/rooms", { token: han, body: { sub } })).status, 403);
  // (b) 같은 리더의 닫힌 주소 허락: 같은 주소 · 새 코드, 기록은 쓰인다
  const b = (await call("POST", "/api/rooms", { token: yoon, body: { sub } })).body;
  assert.equal(b.host, `${sub}.example.com`); assert.notEqual(b.code, a.code); assert.ok(!kv.m.has("freed:" + sub));
  // (e) 쓰이는 중인 주소 거부(서버장 허락도)
  assert.equal((await call("POST", "/api/admin/reserve-sub", { token: "admin-secret", body: { leader: "han", sub } })).status, 409);
  const yh = [...kv.m.keys()].find((k) => k.startsWith("host:") && JSON.parse(kv.m.get(k)).name === "yoon").slice(5);
  kv.m.set("freed:" + sub, JSON.stringify({ host: yh, until: Date.now() + 1e9 }));
  assert.equal((await call("POST", "/api/rooms", { token: yoon, body: { sub } })).status, 409, "기록이 있어도 쓰이는 중이면 거부");
  kv.m.delete("freed:" + sub);
  // (d) 서버장 허락 뒤 허락: 기록이 없던 옛 주소
  const old = "r-5466b661a6";
  assert.equal((await call("POST", "/api/rooms", { token: han, body: { sub: old } })).status, 403);
  assert.equal((await call("POST", "/api/admin/reserve-sub", { body: { leader: "han", sub: old } })).status, 401, "관리 토큰이 없으면 401");
  assert.equal((await call("POST", "/api/admin/reserve-sub", { token: "admin-secret", body: { leader: "nobody", sub: old } })).status, 404);
  assert.equal((await call("POST", "/api/admin/reserve-sub", { token: "admin-secret", body: { leader: "han", sub: "bad" } })).status, 400);
  assert.equal((await call("POST", "/api/admin/reserve-sub", { token: "admin-secret", body: { leader: "han", sub: old } })).status, 200);
  assert.equal((await call("POST", "/api/rooms", { token: yoon, body: { sub: old } })).status, 403, "허락받은 리더만");
  cfState.failAt = "POST /zones/Z/dns_records";
  assert.equal((await call("POST", "/api/rooms", { token: han, body: { sub: old } })).status, 502);
  cfState.failAt = null;
  assert.ok(kv.m.has("freed:" + old), "Cloudflare 실패면 허락 기록을 되돌린다");
  assert.equal((await call("POST", "/api/rooms", { token: han, body: { sub: old } })).body.host, `${old}.example.com`);
  // (g) 다른 리더의 닫힌 주소 기록은 force 없이 덮어쓰지 않는다(F5)
  const c = (await call("POST", "/api/rooms", { token: yoon })).body, ysub = c.host.split(".")[0];
  assert.equal((await call("DELETE", `/api/rooms/${c.code}`, { token: yoon })).status, 200);
  const deny = await call("POST", "/api/admin/reserve-sub", { token: "admin-secret", body: { leader: "han", sub: ysub } });
  assert.equal(deny.status, 409, "다른 리더의 기록이 있으면 거부"); assert.equal(deny.body.leader, "yoon");
  assert.equal(JSON.parse(kv.m.get("freed:" + ysub)).host, yh, "거부면 기록 그대로");
  assert.equal((await call("POST", "/api/admin/reserve-sub", { token: "admin-secret", body: { leader: "yoon", sub: ysub } })).status, 200, "같은 리더는 그대로 허락");
  const forced = await call("POST", "/api/admin/reserve-sub", { token: "admin-secret", body: { leader: "han", sub: ysub, force: true } });
  assert.equal(forced.status, 200); assert.equal(forced.body.replaced, "yoon", "force면 앞 리더를 알린다");
  assert.notEqual(JSON.parse(kv.m.get("freed:" + ysub)).host, yh);
  // 만료된 기록은 정리되고 쓰지 못한다
  kv.m.set("freed:r-0000000001", JSON.stringify({ host: yh, until: Date.now() - 1 }));
  assert.equal((await call("POST", "/api/rooms", { token: yoon, body: { sub: "r-0000000001" } })).status, 403);
  await cleanAccounts(reg.env); assert.ok(!kv.m.has("freed:r-0000000001"));
});
await check("없는 경로는 404", async () => { assert.equal((await call("GET", "/nope")).status, 404); });
console.log("OK: worker 검사 통과");
