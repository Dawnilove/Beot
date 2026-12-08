"""1.2.4 C2: 파일 탭 판 기록 · 되돌리기(설계 docs/설계/설계_1.2.4_B2_C2.md 2절). 실행: python tests\\test_c2_file_log_124.py
임시 폴더의 ROOM_GIT=local 프로젝트와 가짜 토큰만 쓴다. 화면 함수는 node로 돌린다(node가 없으면 그 부분만 건너뛴다)."""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

tmp = tempfile.mkdtemp()
os.environ.update(ROOM_DB=os.path.join(tmp, "data", "room.db"), ROOM_GIT="local", ROOM_PUBLIC_URL="http://127.0.0.1:9",
                  HOME=os.path.join(tmp, "home"), USERPROFILE=os.path.join(tmp, "home"))  # 진짜 ~/Beot를 건드리지 않는다
os.makedirs(os.environ["HOME"])
os.makedirs(os.path.join(tmp, "data"))

from starlette.testclient import TestClient

from _human import human
from beot import server
from beot.local_client import GIT_IDENT

ROOT = Path(__file__).resolve().parent.parent
server.git.ensure_base()
room = server.room
tok_o = room.init("alice")
O, sess_o = human(room, "alice", token=True)
tok_ra = room.agent_token_create(O)["token"]
tok_b = room.admin_add("bob", "member")
tok_b = tok_b["token"] if isinstance(tok_b, dict) else tok_b
B, sess_b = human(room, "bob", token=True)
c = TestClient(server.Bearer(server.mcp.streamable_http_app()))
H = lambda t: {"Authorization": f"Bearer {t}"}


def check(name, ok):
    room._fail.clear()
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


up = lambda tok, p, body: c.post("/api/files", params={"path": p}, headers=H(tok), content=body)
log = lambda tok, p: c.get("/api/files/log", params={"path": p}, headers=H(tok))
rev = lambda tok, p, sha: c.post("/api/files/revert", params={"path": p, "sha": sha}, headers=H(tok))
raw = lambda p: c.get("/api/files/raw", params={"path": p}, headers=H(sess_o)).content

check("올리기 2번", up(sess_o, "docs/a.md", b"one").status_code == 200 and up(sess_o, "docs/a.md", b"two").status_code == 200)
r = log(sess_o, "docs/a.md")
L = r.json()["log"]
check("판 목록 2줄(새것부터)", r.status_code == 200 and len(L) == 2 and L[0]["msg"] == "파일 올림: docs/a.md")
check("판 목록의 누가 · via는 Beot-By 줄에서 온다", all(x["by"] == "alice" and x["via"] == "session" for x in L))
check("팀원도 판 목록을 본다(목록 · 내려받기와 같다)", log(tok_b, "docs/a.md").status_code == 200)
old = L[1]["sha"]

check("리더 에이전트 토큰의 되돌리기는 사람 필요(403 need=human)", rev(tok_ra, "docs/a.md", old).json().get("need") == "human")
check("프로젝트 토큰의 되돌리기도 사람 필요", rev(tok_o, "docs/a.md", old).json().get("need") == "human")
check("팀원 토큰의 되돌리기도 사람 필요", rev(tok_b, "docs/a.md", old).json().get("need") == "human")
check("팀원 사람 세션이 문서함 밖을 되돌리면 권한 거부", rev(sess_b, "docs/a.md", old).status_code == 403)
check("거부된 되돌리기는 커밋을 만들지 않는다", len(log(sess_o, "docs/a.md").json()["log"]) == 2 and raw("docs/a.md") == b"two")
check(".. 경로는 거부", rev(sess_o, "../a.md", old).status_code == 400 and rev(sess_o, "docs/../a.md", old).status_code == 400)
check("잘못된 sha는 거부", rev(sess_o, "docs/a.md", "x" * 40).status_code == 400 and rev(sess_o, "docs/a.md", "--all").status_code == 400)
check("판 목록의 .. 경로도 거부", log(sess_o, "../x").status_code == 400)

r = rev(sess_o, "docs/a.md", old)
L2 = log(sess_o, "docs/a.md").json()["log"]
check("되돌리기가 새 커밋을 만든다", r.status_code == 200 and len(L2) == 3 and L2[0]["msg"].startswith("되돌림: docs/a.md (" + old[:7]))
check("옛 커밋 2개가 그대로 남는다", [x["sha"] for x in L2[1:]] == [x["sha"] for x in L])
check("내용은 고른 판과 같다", raw("docs/a.md") == b"one")
check("되돌린 사람이 판 목록에 보인다", L2[0]["by"] == "alice" and L2[0]["via"] == "session")
with room._db() as db:
    ev = db.execute("SELECT actor, via, data FROM events WHERE kind='file_revert'").fetchall()
check("사건 기록 file_revert", len(ev) == 1 and ev[0]["actor"] == "alice" and json.loads(ev[0]["data"])["sha"] == old[:12])

g = server.git  # 승인되지 않은 가지의 커밋은 main 기록에 없어서 되돌리지 못한다
g._git("update-ref", "refs/heads/member/bob/x", g._git(*GIT_IDENT, "commit-tree", g._git("rev-parse", "refs/heads/main^{tree}").stdout.strip(), "-m", "x").stdout.strip())
side = g._git("rev-parse", "refs/heads/member/bob/x").stdout.strip()
check("main 밖 커밋으로는 되돌리지 않는다", rev(sess_o, "docs/a.md", side).status_code == 400 and raw("docs/a.md") == b"one")

check("팀원 사람 세션은 자기 문서함 파일을 되돌린다", up(sess_b, "문서함/bob/n.txt", b"v1").status_code == 200 and up(sess_b, "문서함/bob/n.txt", b"v2").status_code == 200)
Lb = log(sess_b, "문서함/bob/n.txt").json()["log"]
check("  ㄴ 되돌림 성공 · 내용 v1", rev(sess_b, "문서함/bob/n.txt", Lb[1]["sha"]).status_code == 200 and c.get("/api/files/raw", params={"path": "문서함/bob/n.txt"}, headers=H(sess_b)).content == b"v1")
check("팀원 토큰 올리기는 판 목록에 에이전트 via로 남는다", up(tok_b, "문서함/bob/m.txt", b"x").status_code == 200 and log(sess_b, "문서함/bob/m.txt").json()["log"][0]["via"] == "room")

if not shutil.which("node"):
    print("SKIP node가 없어 화면 함수 시험을 건너뛴다")
    raise SystemExit(0)
from _js import grab, ui_source  # noqa: E402
app = ui_source()
js = "\n".join([app[app.index("const whoTag"):app.index("\n", app.index("const whoTag"))], grab(app, "fileHistory"), grab(app, "fileRevert"), r"""
const time = (ts) => (ts || "").slice(5, 16).replace("T", " ");
const el = (tag, attrs, ...kids) => ({ tag, attrs, kids: kids.flat() });
const quiet = () => false, canDelete = (p) => p.startsWith("ok/");
let fileSel = "ok/a.md", sent = null, msgs = [];
const LOG = [{ sha: "b".repeat(40), ts: "2026-11-30T10:00:00", msg: "되돌림", by: "alice", via: "session" },
             { sha: "a".repeat(40), ts: "2026-11-29T10:00:00", msg: "파일 올림: ok/a.md", by: "bob", via: "agent" },
             { sha: "c".repeat(40), ts: "2026-11-28T10:00:00", msg: "옛 커밋", by: "", via: "" }];
async function api(path, opts = {}) { if (opts.method === "POST") { sent = path; return {}; } return { log: LOG }; }
const ask = async () => ({}), fileMsg = (t, f) => msgs.push([t, !!f]), loadFiles = async () => "", showFile = async () => {};
let fileList = [{ path: "ok/a.md", size: 1 }];
const text = (n) => typeof n === "string" ? n : (n.kids || []).map(text).join("");
(async () => {
  const box = { replaceChildren(...k) { this.kids = k; } };
  await fileHistory({ path: "ok/a.md" }, box);
  const rows = box.kids.slice(1), out = { rows: rows.map(text), btns: rows.map((r) => r.kids.filter((k) => k && k.tag === "button").length) };
  await rows[1].kids.find((k) => k && k.tag === "button").attrs.onclick();
  out.sent = sent; out.msg = msgs[msgs.length - 1];
  fileSel = "no/a.md"; await fileHistory({ path: "no/a.md" }, box); fileSel = "no/a.md";
  out.noBtns = box.kids.slice(1).map((r) => r.kids.filter((k) => k && k.tag === "button").length);
  console.log(JSON.stringify(out));
})();
"""])
f = Path(tempfile.mkdtemp()) / "t.js"
f.write_text(js, encoding="utf-8")
o = json.loads(subprocess.run(["node", str(f)], capture_output=True, text=True, encoding="utf-8", check=True).stdout)
check("화면: 판 줄에 짧은 해시 · 누가 · 사람/에이전트 · 메시지", o["rows"][0].startswith("bbbbbbb 11-30 10:00 alice(사람) · 되돌림")
      and "bob(에이전트) · 파일 올림" in o["rows"][1] and "알 수 없음 · 옛 커밋" in o["rows"][2])
check("화면: 지금 판(맨 위)에는 되돌리기 단추가 없다", o["btns"] == [0, 1, 1])
check("화면: 되돌리기는 path · sha를 보낸다", o["sent"] == "/api/files/revert?path=ok%2Fa.md&sha=" + "a" * 40 and not o["msg"][1])
check("화면: 되돌리기 권한이 없으면 단추가 없다", o["noBtns"] == [0, 0, 0])
