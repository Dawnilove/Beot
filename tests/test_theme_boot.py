"""ui/theme.js(첫 그림 전 테마 붙이기, 설계 6.2)를 node로 돌려 저장값 · OS 설정 6가지 경우를 본다. 실행: python test_theme_boot.py"""
import _path  # noqa: F401
import json
import shutil
import subprocess
from pathlib import Path

THEME_JS = Path(__file__).resolve().parent.parent / "ui" / "theme.js"

RUNNER = r"""
const vm = require("vm"), fs = require("fs");
const [file, spec] = [process.argv[1], JSON.parse(process.argv[2])];
const sets = [], doc = { documentElement: { dataset: {} } };
const store = spec.store || {};
const ctx = { document: doc };
if (spec.storage === "throws") Object.defineProperty(ctx, "localStorage", { get() { throw new Error("blocked"); } });
else if (spec.storage !== "none") ctx.localStorage = { getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => { sets.push([k, v]); }, removeItem() {} };
if (spec.media === "throws") ctx.matchMedia = () => { throw new Error("no"); };
else if (spec.media !== "none") ctx.matchMedia = (q) => ({ matches: q.includes("dark") && spec.dark === true });
vm.runInNewContext(fs.readFileSync(file, "utf8"), ctx);
console.log(JSON.stringify({ theme: doc.documentElement.dataset.theme, sets }));
"""

if not shutil.which("node"):
    print("SKIP node가 없어 시험을 건너뛴다")
    raise SystemExit(0)

CASES = [
    ("저장값 없음 + OS 밝게 → 먹", {"store": {}, "dark": False}, "mun-meok", False),
    ("저장값 없음 + OS 어둡게 → 벼루 · 저장 안 함", {"store": {}, "dark": True}, "mun-byeoru", False),
    ("v5 벼루 + OS 밝게 → 벼루(OS 무관)", {"store": {"beot-theme-v5": "mun-byeoru"}, "dark": False}, "mun-byeoru", False),
    ("v5 한지 + OS 어둡게 → 한지(OS 무관)", {"store": {"beot-theme-v5": "mun-hanji"}, "dark": True}, "mun-hanji", False),
    ("이상한 값 + OS 어둡게 → OS 규칙(벼루)", {"store": {"beot-theme-v5": "evil\"><x"}, "dark": True}, "mun-byeoru", False),
    ("이상한 값 + OS 밝게 → OS 규칙(먹)", {"store": {"beot-theme-v5": "dark"}, "dark": False}, "mun-meok", False),
    ("v4 값만 있음 + OS 밝게 → OS 규칙(먹)", {"store": {"beot-theme-v4": "mun-dark"}, "dark": False}, "mun-meok", False),
    ("v4 값만 있음 + OS 어둡게 → OS 규칙(벼루) · v5로 옮기지 않음", {"store": {"beot-theme-v4": "mun-light"}, "dark": True}, "mun-byeoru", False),
    ("localStorage 예외 → 먹", {"storage": "throws", "dark": True}, "mun-meok", False),
    ("localStorage 없음 + OS 어둡게 → 먹(설계 6.2의 4)", {"storage": "none", "dark": True}, "mun-meok", False),
    ("matchMedia 예외 + 저장값 없음 → 먹", {"store": {}, "media": "throws"}, "mun-meok", False),
    ("matchMedia 없음 + 저장값 없음 → 먹", {"store": {}, "media": "none"}, "mun-meok", False),
    ("matchMedia 예외여도 저장값(한지)은 쓴다", {"store": {"beot-theme-v5": "mun-hanji"}, "media": "throws"}, "mun-hanji", False),
]

for name, spec, want, saved in CASES:
    r = subprocess.run(["node", "-e", RUNNER, str(THEME_JS), json.dumps(spec)], capture_output=True, text=True, encoding="utf-8")
    if r.returncode:
        raise SystemExit(f"FAIL {name}: {r.stderr[:300]}")
    got = json.loads(r.stdout)
    if got["theme"] != want or bool(got["sets"]) != saved:
        raise SystemExit(f"FAIL {name}: {got}")
    print("PASS", name)
