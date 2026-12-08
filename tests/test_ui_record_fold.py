"""1.3.1 기록 보기: 에이전트 줄이 없으면 에이전트 열을 접는다(ui/tasks.css). 실행: python tests\\test_ui_record_fold.py
(a) CSS에 접는 규칙이 있다. (b) 헤드리스 Chrome이 있으면 실제 열 수를 잰다(없으면 건너뜀)."""
import _path  # noqa: F401
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

CSS = Path(__file__).resolve().parent.parent / "ui" / "tasks.css"


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


css = CSS.read_text(encoding="utf-8")
check("접는 규칙이 있다", ":not(:has(.ev.agent))" in css)
check("접는 규칙은 소수 폭에서도 빠지지 않는 미디어 조건이다", "@media not all and (max-width:760px)" in css and "min-width:761px" not in css)

JS = r"""
const fs = require("fs"), path = require("path");
let p; try { p = require("puppeteer-core"); } catch (_) {
  try { p = require(path.join(require("child_process").execSync("npm root -g").toString().trim(), "puppeteer-core")); } catch (__) { console.log("SKIP"); process.exit(0); } }
const chrome = process.env.CHROME || ["C:/Program Files/Google/Chrome/Application/chrome.exe", "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"].find((x) => fs.existsSync(x));
if (!chrome) { console.log("SKIP"); process.exit(0); }
const css = fs.readFileSync(process.argv[2], "utf8");
const page = (rows) => `<style>${css}</style><div class="view" data-v="record"><div class="rec"><section>
<div class="lanes-head"><span>사람</span><span>시각</span><span>에이전트</span></div>
<ul class="lanes" id="home-act">${rows}</ul></section></div></div>`;
const human = '<li class="ev human"><div class="tm"><b>10:00</b></div><div class="card">a</div></li>';
const agent = '<li class="ev agent"><div class="tm"><b>10:01</b></div><div class="card">b</div></li>';
(async () => {
  const b = await p.launch({ executablePath: chrome, headless: true });
  const pg = await b.newPage(); await pg.setViewport({ width: 1280, height: 800 });
  const cols = async (rows) => { await pg.setContent(page(rows));
    return pg.evaluate(() => ({ ev: document.querySelector(".ev") ? getComputedStyle(document.querySelector(".ev")).gridTemplateColumns.split(" ").length : 0,
      head: getComputedStyle(document.querySelector(".lanes-head")).gridTemplateColumns.split(" ").length,
      last: getComputedStyle(document.querySelector(".lanes-head span:last-child")).display })); };
  const out = { both: await cols(human + agent), humanOnly: await cols(human) };
  out.empty = await cols('<li class="none">아직 활동이 없다.</li>');  // 빈 상태는 접지 않는다(머리글 3열 그대로)
  await pg.setViewport({ width: 500, height: 800 });
  await pg.setContent(page(human));
  out.narrowCols = await pg.evaluate(() => getComputedStyle(document.querySelector(".ev")).gridTemplateColumns);
  console.log(JSON.stringify(out)); await b.close();
})();
"""

if shutil.which("node"):
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as tmp:
        tmp.write(JS)
    f = Path(tmp.name)
    try:
        r = subprocess.run(["node", str(f), str(CSS)], capture_output=True, text=True, encoding="utf-8", timeout=60)
    finally:
        f.unlink(missing_ok=True)
    out = r.stdout.strip()
    if r.returncode != 0:
        raise SystemExit("FAIL 헤드리스 실행: " + r.stderr[-300:])
    if out == "SKIP":
        print("SKIP 헤드리스 열 수 시험(puppeteer-core 또는 Chrome 없음)")
    else:
        d = json.loads(out)
        check("에이전트 줄이 있으면 3열(줄 · 머리글)", d["both"]["ev"] == 3 and d["both"]["head"] == 3 and d["both"]["last"] != "none")
        check("에이전트 줄이 없으면 2열로 접힌다(줄 · 머리글, 에이전트 머리글 숨김)", d["humanOnly"]["ev"] == 2 and d["humanOnly"]["head"] == 2 and d["humanOnly"]["last"] == "none")
        check("활동이 0개인 빈 상태는 접지 않는다", d["empty"]["head"] == 3 and d["empty"]["last"] != "none")
        check("760px 이하 + 에이전트 0개: 기존 2칸(시각 52px · 카드) 그대로", d["narrowCols"].split(" ")[0] == "52px" and len(d["narrowCols"].split(" ")) == 2)
else:
    print("SKIP 헤드리스 열 수 시험(node 없음)")
print("DONE")
