"""파일 탭 지우기(1.1.5 실서버 보고): 서버는 지웠는데 목록 다시 읽기가 실패하면 "을 지웠다."가 그 오류를 덮고 옛 목록이 남았다.
화면 함수(loadFiles · fileDelete)를 파일에서 떼어 node로 돌린다(node가 없으면 건너뛴다). 실행: python test_file_delete_ui.py"""
import _path  # noqa: F401
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from _js import grab, ui_source

ROOT = Path(__file__).resolve().parent.parent


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


if not shutil.which("node"):
    print("SKIP node가 없어 화면 함수 시험을 건너뛴다")
    raise SystemExit(0)
app = ui_source()
js = "\n".join([grab(app, "loadFiles"), grab(app, "fileDelete"), grab(app, "sameName"), grab(app, "folderDelete"), r"""
let fileList = [{path: "a.md", size: 1}, {path: "b.md", size: 1}], fileSel = "a.md", fileOpen = new Set(), msgs = [], drawn = null, getFail = false, asked = null;
const $ = () => ({replaceChildren() {}});
const hasFiles = () => true, quiet = () => false, ask = async (title, fields) => { asked = fields.map((f) => f.label).join(" "); return {}; };
const fileMsg = (t, fail = false) => msgs.push([t, fail]);
const drawTree = () => { drawn = fileList.map((f) => f.path); };
let sent = null;
async function api(path, opts = {}) {
  if (opts.method === "DELETE") { sent = path; return {deleted: "a.md"}; }
  if (getFail) throw new Error("Failed to fetch");
  return {files: [{path: "b.md", size: 1}]};
}
(async () => {
  const out = {};
  await fileDelete({path: "a.md"}); out.ok = {drawn, last: msgs[msgs.length - 1]};
  fileList = [{path: "a.md", size: 1}, {path: "b.md", size: 1}]; drawn = null; msgs = []; getFail = true;
  await fileDelete({path: "a.md"}); out.getFail = {drawn, last: msgs[msgs.length - 1]};
  fileList = [{path: "a.md", size: 1}, {path: "문서함/garo/a.md", size: 1}]; msgs = []; getFail = false;
  await fileDelete({path: "a.md"}); out.twin = {asked, last: msgs[msgs.length - 1]};
  fileList = [{path: "old/a.md", size: 1}, {path: "old/s/b.md", size: 1}, {path: "older/c.md", size: 1}]; msgs = []; getFail = true;
  await folderDelete("old/"); out.folder = {asked, sent, drawn, last: msgs[msgs.length - 1]};
  out.same = sameName([{path: "x/a.md"}, {path: "a.md"}, {path: "y/b.md"}], "a.md");
  console.log(JSON.stringify(out));
})();
"""])
f = Path(tempfile.mkdtemp()) / "t.js"
f.write_text(js, encoding="utf-8")
o = json.loads(subprocess.run(["node", str(f)], capture_output=True, text=True, encoding="utf-8", check=True).stdout)
check("지우고 다시 읽으면 목록에서 빠지고 '파일을 지웠다.'", o["ok"]["drawn"] == ["b.md"] and o["ok"]["last"] == ["a.md 파일을 지웠다.", False])
check("다시 읽기가 실패해도 지운 파일은 목록에서 빠진다", o["getFail"]["drawn"] == ["b.md"])
check("다시 읽기의 실패 이유가 '파일을 지웠다.'에 덮이지 않는다", "Failed to fetch" in o["getFail"]["last"][0] and o["getFail"]["last"][1] is True)
check("같은 이름 찾기는 다른 폴더의 같은 이름만 돌려준다", o["same"] == ["x/a.md"])
check("같은 이름의 다른 파일이 있으면 확인 창이 그 경로를 보인다", "문서함/garo/a.md" in o["twin"]["asked"])
check("지운 뒤 문구가 남은 같은 이름 파일의 경로를 보인다", "문서함/garo/a.md" in o["twin"]["last"][0] and "지웠다" in o["twin"]["last"][0])
fo = o["folder"]
check("폴더 지우기 확인 창: 파일 수와 전체 경로, 비슷한 이름의 폴더는 빠진다", "2개" in fo["asked"] and "old/a.md" in fo["asked"] and "old/s/b.md" in fo["asked"] and "older/c.md" not in fo["asked"])
check("폴더 지우기는 dir= 로 보낸다", fo["sent"] == "/api/files?dir=old")
check("폴더를 지우면 그 아래만 목록에서 빠지고, 다시 읽기 실패도 보인다", fo["drawn"] == ["older/c.md"] and "old/" in fo["last"][0] and "Failed to fetch" in fo["last"][0] and fo["last"][1] is True)
print("ALL PASS")
