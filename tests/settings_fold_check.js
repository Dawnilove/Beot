// 설정 카드 접힘 복원(app-shell.html) 확인: 저장 값이 객체가 아니거나 깨져도 던지지 않고 boot()까지 간다. 실행: node tests/settings_fold_check.js
const fs = require("fs"), assert = require("assert");
const src = fs.readFileSync(__dirname + "/../ui/app-shell.html", "utf8");
const a = src.indexOf("// 설정 카드의 접힘 상태"), b = src.indexOf("boot();", a);
assert.ok(a > 0 && b > a, "접힘 복원 코드를 못 찾았다");
const code = src.slice(a, b);
const run = (stored, qsa) => {
  const cards = ["acct", "c-apikey"].map((k) => ({ dataset: { fold: k }, open: k === "acct", addEventListener() {} }));
  const localStorage = { getItem: () => stored, setItem() {} };
  const document = { querySelectorAll: qsa || (() => cards) };
  new Function("document", "localStorage", code)(document, localStorage);  // 던지면 시험이 실패한다(= 화면의 boot()가 안 돈다)
  return Object.fromEntries(cards.map((c) => [c.dataset.fold, c.open]));
};
const dflt = { acct: true, "c-apikey": false };
for (const s of ["5", '"s"', "true", "null", "[]", "{bad", null]) assert.deepStrictEqual(run(s), dflt, `저장 값 ${s}`);
assert.deepStrictEqual(run('{"acct":false}'), { acct: false, "c-apikey": false });
assert.deepStrictEqual(run('{"c-apikey":true}'), { acct: true, "c-apikey": true });
run("{}", () => { throw new Error("dom"); });  // 함수 안 어디서 던져도 밖으로 새지 않는다
console.log("OK");
