"""도움말 모드(1.1.6, docs/설계/설계_도움말모드.md 6절). 실행: python test_help_mode.py"""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

os.environ["ROOM_DB"] = os.path.join(tempfile.mkdtemp(), "room.db")  # server.py가 import 때 이 DB를 연다. 현재 폴더에 room.db를 만들지 않는다

ROOT = Path(__file__).resolve().parent.parent
UI = ROOT / "ui"
GUIDES = ROOT / "docs" / "안내서"
HELP = json.loads((UI / "help.json").read_text(encoding="utf-8"))

# 1. 항목의 칸
for key, h in HELP.items():
    assert re.fullmatch(r"[a-z_]+", key), key
    assert all(isinstance(h.get(k), str) and h[k].strip() for k in ("title", "what", "when", "doc")), key
    assert isinstance(h.get("cmd"), list) and all(isinstance(c, str) and c for c in h["cmd"]), key
print(f"PASS help.json 항목 {len(HELP)}개의 칸")

# 2. 안내서 절 제목이 그대로 있다
heads = {p.name: {ln.lstrip("#").strip() for ln in p.read_text(encoding="utf-8").splitlines() if ln.startswith("#")} for p in GUIDES.glob("*.md")}
bad = [(k, h["doc"]) for k, h in HELP.items() if h["doc"].split("#", 1)[1] not in heads.get(h["doc"].split("#", 1)[0], set())]
assert not bad, bad
print("PASS 안내서 절 제목")

# 3. 화면의 data-help 키 = JSON의 키
used = set()
from _js import ui_source  # noqa: E402
for text in ((UI / "index.html").read_text(encoding="utf-8"), ui_source(), (UI / "app-shell.html").read_text(encoding="utf-8")):
    used |= set(re.findall(r'data-help="([a-z_]+)"', text)) | set(re.findall(r'dataset\.help="([a-z_]+)"', text)) | set(re.findall(r'"data-help": "([a-z_]+)"', text))  # 뼈대는 el() 인자 꼴
used |= {"auto_pick", "first_gate"}  # app.js roomSwitches가 키 이름 그대로 단다
assert used <= set(HELP), used - set(HELP)
assert set(HELP) <= used, set(HELP) - used
assert 'id="help-btn"' in (UI / "index.html").read_text(encoding="utf-8") and "data-help-toggle" in (UI / "app-shell.html").read_text(encoding="utf-8")
assert 'sw("auto_pick"' in ui_source() and '"data-help": key' in ui_source()
print(f"PASS 화면 표지 {len(used)}개 = help.json")

# 4. 프로젝트 서버가 세 파일을 내고, 앱 페이지에 세 파일이 들어간다
from beot import app, server  # noqa: E402

for p in ("/ui/help.js", "/ui/help.css", "/ui/help.json"):
    assert p in server.UI_FILES and p in server.PUBLIC, p
page = app.with_help((UI / "app-shell.html").read_text(encoding="utf-8"))
assert "<!--HELP-->" not in page and "window.BEOT_HELP=" in page and ".help-bar" in page and "data-help-toggle" in page
assert page.count("</script>") == (UI / "app-shell.html").read_text(encoding="utf-8").count("</script>") + 3  # help.json · help.js 2개 + 첫 테마 theme.js 1개(설계 6.2절)
print("PASS 프로젝트 서버 허용 목록 · 앱 페이지 삽입")

# 5. help.js 문법 · U-119 단축키 차단(.help-ui 안에서도 '/' · Ctrl+K 차단) · 낡은 서랍 주석 제거
help_src = (UI / "help.js").read_text(encoding="utf-8")
assert "서랍" not in help_src, "help.js에 없어진 서랍 주석이 남아 있다"
print("PASS help.js 낡은 서랍 주석 없음")

node = shutil.which("node")
if node:
    r = subprocess.run([node, "--check", str(UI / "help.js")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    print("PASS node --check help.js")
    # U-119: 도움말 모드에서 .help-ui 요소(닫기/끄기 단추)에 초점이 있어도 '/' · Ctrl+K가 프로젝트 단축키로 새지 않는다
    js = r"""
class Element {
  constructor(tag, cls = "") {
    this.tagName = tag.toUpperCase(); this.className = cls; this.attrs = {}; this.dataset = {}; this.kids = []; this.parent = null; this.hidden = false; this.isConnected = true;
    this.classList = { toggle() {} };
  }
  append(...ns) { for (const n of ns) { if (n && typeof n === "object") n.parent = this; this.kids.push(n); } }
  replaceChildren(...ns) { this.kids = []; this.append(...ns); }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return this.attrs[k] || null; }
  removeAttribute(k) { delete this.attrs[k]; }
  addEventListener(t, f) { (this._ev ||= {})[t] = f; }
  matches(s) { return s.split(",").some((p) => { p = p.trim(); if (p.startsWith(".")) return this.className.split(/\s+/).includes(p.slice(1)); if (p === "[data-help]") return "help" in this.dataset; return this.tagName.toLowerCase() === p.replace(/\[.*\]/, ""); }); }
  closest(s) { for (let c = this; c; c = c.parent) if (c.matches(s)) return c; return null; }
  querySelector(s) { for (const k of this.kids) { if (k instanceof Element) { if (k.matches(s)) return k; const r = k.querySelector(s); if (r) return r; } } return null; }
  querySelectorAll(s) { const a = []; const walk = (n) => { for (const k of n.kids) if (k instanceof Element) { if (k.matches(s)) a.push(k); walk(k); } }; walk(this); return a; }
  focus() {}
}
const listeners = {};
const toggleBtn = new Element("button");
const body = new Element("body");
global.Element = Element;
global.MutationObserver = class { observe() {} disconnect() {} };
global.document = {
  body,
  createElement: (t) => new Element(t),
  querySelectorAll: (s) => (s === "[data-help-toggle]" ? [toggleBtn] : []),
};
global.window = { BEOT_HELP: {}, addEventListener: (t, f) => { listeners[t] = f; } };
HELP_SRC
(async () => {
  await toggleBtn._ev.click();
  const helpOff = body.querySelector(".help-off");
  const fire = (target, key, extra = {}) => {
    let stopped = false, prevented = false;
    listeners.keydown({ target, key, ctrlKey: false, metaKey: false, altKey: false, ...extra, stopPropagation() { stopped = true; }, preventDefault() { prevented = true; } });
    return { stopped, prevented };
  };
  const rSlash = fire(helpOff, "/");
  const rCtrlK = fire(helpOff, "k", { ctrlKey: true });
  const rSpace = fire(helpOff, " ");
  const rEnter = fire(helpOff, "Enter");
  const inp = new Element("input");
  const rTyping = fire(inp, "/");
  console.log(JSON.stringify({ slash: rSlash.stopped, ctrlK: rCtrlK.stopped, space: rSpace.stopped, enter: rEnter.stopped, typing: rTyping.stopped }));
})();
""".replace("HELP_SRC", help_src)
    r2 = subprocess.run([node, "-e", js], capture_output=True, text=True, encoding="utf-8")
    assert r2.returncode == 0, r2.stderr
    got = json.loads(r2.stdout.strip())
    assert got == {"slash": True, "ctrlK": True, "space": False, "enter": False, "typing": False}, got
    print("PASS U-119 도움말 모드 .help-ui 위 '/' · Ctrl+K 차단(Space · Enter · 입력칸 유지)")
else:
    print("SKIP node 없음")
