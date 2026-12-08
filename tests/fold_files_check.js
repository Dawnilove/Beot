// fillDiff의 바깥 "바뀐 파일 N개" details 접힘 규칙 확인. 실행: node tests/fold_files_check.js
const fs = require("fs"), assert = require("assert");
// 함수는 주인 파일(core · tasks · …)에 흩어져 있어서 싣는 순서(tests/_js.py UI_SCRIPTS)대로 이어 읽는다
const src = ["qr", "core", "tasks", "files", "members", "app", "talk", "help"].map((n) => fs.readFileSync(__dirname + `/../ui/${n}.js`, "utf8")).join("\n");
const pick = (a, b) => src.slice(src.indexOf(a), src.indexOf(b));
class N { constructor(t) { this.tag = t; this.attrs = {}; this.kids = []; this.on = {}; }
  addEventListener(k, f) { this.on[k] = f; }
  setAttribute(k, v) { this.attrs[k] = v; } append(...c) { this.kids.push(...c); } replaceChildren(...c) { this.kids = c; } }
class T extends N {}
const document = { createElement: (t) => new N(t), createTextNode: (s) => Object.assign(new T("#t"), { s }) };
const code = pick("const el =", "const STATE") + pick("function fillDiff", "function diffBox");
const fillDiff = new Function("document", "Node", "flag", code + "; return fillDiff;")(document, N, () => "");
const outer = (files, v = { open: {} }) => { const box = new N("div"); fillDiff(box, { s: "ok", d: { stats: { files: files.length, added: 0, removed: 0 }, files }, ...v });
  return box.kids.find((k) => k instanceof N && k.tag === "details"); };
const mk = (n, keep) => Array.from({ length: n }, (_, i) => ({ name: "f" + i, patch: "x", keep: keep && i === 0 }));
assert.strictEqual(outer(mk(0)), undefined);
for (const [n, keep, open] of [[1, 0, true], [3, 0, true], [4, 0, false], [10, 0, false], [10, 1, true]]) {
  const o = outer(mk(n, keep)); assert.strictEqual("open" in o.attrs, open, `n=${n} keep=${keep}`);
  assert.strictEqual(o.kids[0].kids[0].s, `바뀐 파일 ${n}개`); assert.strictEqual(o.kids.length, n + 1);
}
// 다시 그려도(5초 갱신) 사용자가 바꾼 접힘이 복원된다: 바깥을 펼친 뒤 / 파일 하나를 접은 뒤
const v = { open: {} }, fs10 = mk(10, 0);
let o = outer(fs10, v); assert.strictEqual("open" in o.attrs, false);
o.on.toggle({ currentTarget: { open: true } }); assert.strictEqual("open" in outer(fs10, v).attrs, true);
o = outer(mk(2, 0), v); o.kids[1].on.toggle({ currentTarget: { open: false } });
assert.strictEqual("open" in outer(mk(2, 0), v).kids[1].attrs, false);
// 파일 이름이 Object의 속성 이름(constructor · toString)이어도 저장한 접힘으로 보지 않는다
o = outer(["constructor", "toString", "a", "b"].map((name) => ({ name, patch: "x" })));
assert.deepStrictEqual(o.kids.slice(1).map((k) => "open" in k.attrs), [false, false, false, false]);
console.log("OK");
