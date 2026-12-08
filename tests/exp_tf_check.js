// 1.2.4 B3 · B5 화면 확인: 주소 검증(safeUrl)과 "실험 기능" 카드(접힘 · 켜짐 표시). 실행: node tests/exp_tf_check.js
const fs = require("fs"), assert = require("assert");
const html = fs.readFileSync(__dirname + "/../ui/app-shell.html", "utf8");
// 함수는 주인 파일(core · tasks · …)에 흩어져 있어서 싣는 순서(tests/_js.py UI_SCRIPTS)대로 이어 읽는다
const js = ["qr", "core", "tasks", "files", "members", "app", "talk", "help"].map((n) => fs.readFileSync(__dirname + `/../ui/${n}.js`, "utf8")).join("\n");

// B3: javascript: · data: 는 링크가 아니다
const a = js.indexOf("function safeUrl"), b = js.indexOf("function fillDiff");
assert.ok(a > 0 && b > a, "safeUrl을 못 찾았다");
const safeUrl = new Function("location", js.slice(a, b) + "; return safeUrl;")({ href: "http://127.0.0.1:8765/" });
for (const u of ["https://github.com/o/r/compare/a...b", "http://x.example/p", "/relative/path", "HTTPS://X.EXAMPLE"]) assert.ok(safeUrl(u), u);
for (const u of ["javascript:alert(1)", "JavaScript:alert(1)", " javascript:alert(1)", "java\nscript:alert(1)", "data:text/html,<b>", "vbscript:x", "file:///c:/x", "blob:http://x/1"]) assert.ok(!safeUrl(u), u);
assert.ok(js.includes("safeUrl(d.url) ?"), "fillDiff가 safeUrl로 거른다");

// B5: 실험 기능 카드 = 접힌 details, 안에 TF 상자가 들어갈 자리가 있고, 상자는 그 자리로만 보낸다
const card = html.slice(html.indexOf('id="c-exp"'), html.indexOf('data-help="app_token"'));
assert.ok(/<details data-fold="c-exp">/.test(card) && !/<details[^>]*\bopen\b/.test(card), "기본 접힘");
assert.ok(card.includes("<b>실험 기능</b>") && card.indexOf('id="exp-on"') < card.indexOf("</summary>"), "제목 안에 켜짐 표시 자리");
assert.ok(card.indexOf('id="exp-body"') > card.indexOf("</summary>"), "상자 자리는 카드 안");
const calls = html.match(/orcaTfBox\(r\.name,OR\.bots\|\|\[\],[^)]*\)\)?/g) || [];
assert.ok(calls.length === 2 && calls.every((c) => c.includes('$("exp-body")')), "TF 상자는 실험 기능 카드로만 보낸다: " + calls);

// 켜짐 표시: 켜진 TF가 하나라도 있으면 제목에 "켜짐"
const c = html.indexOf("var TFON={}"), d = html.indexOf("async function orcaTfBox");
const node = { textContent: "" };
const { tfFlag, reset } = new Function("$", html.slice(c, d) + "; return {tfFlag, reset: () => { TFON = {}; }};")(() => node);
tfFlag("a", false); assert.strictEqual(node.textContent, "");
tfFlag("b", true); assert.ok(node.textContent.includes("켜짐"));
tfFlag("b", false); assert.strictEqual(node.textContent, "");
tfFlag("a", true); tfFlag("b", true); tfFlag("a", false); assert.ok(node.textContent.includes("켜짐"), "다른 프로젝트가 켜져 있으면 유지");
reset(); tfFlag(); assert.strictEqual(node.textContent, "", "다시 그릴 때 지운다");
assert.ok(html.includes("tfFlag(name,result.tfs.some(function(t){return t.on}))"), "목록을 읽을 때마다 켜짐을 갱신한다");
console.log("OK");
