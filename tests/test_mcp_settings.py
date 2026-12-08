"""설정 화면의 에이전트 MCP 연결·Notion MCP 동작 검사(가짜 프로젝트 서버·가짜 실행 파일). 실행: python tests\\test_mcp_settings.py"""
import _path  # noqa: F401
import http.server
import json
import subprocess
import tempfile
import threading
from pathlib import Path

from beot import app, join

TOKEN = "T0K3N" + "x" * 30


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


def fails(fn, *a, **kw):
    try:
        fn(*a, **kw)
    except SystemExit as e:
        return str(e)
    return ""


# 가짜 프로젝트 서버: /api/state 는 올바른 토큰일 때만 me 를 준다
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        ok = self.headers.get("Authorization") == "Bearer " + TOKEN and self.path == "/api/state"
        body = json.dumps({"me": {"name": "bob", "role": "member"}} if ok else {"error": "no"}).encode()
        self.send_response(200 if ok else 401)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


srv = http.server.HTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
ROOM = f"http://127.0.0.1:{srv.server_address[1]}"

# 들어온 프로젝트(팀원) 작업 폴더를 흉내 낸다: ~/Beot/<프로젝트>/.git/beot/{room.json,env.sh,env.ps1}
root = Path(tempfile.mkdtemp()) / "Beot"
dest = root / "proj"
(dest / ".git" / "info").mkdir(parents=True)
(dest / ".git" / "beot").mkdir()
(dest / ".git" / "beot" / "room.json").write_text(json.dumps({"room_url": ROOM, "name": "bob"}), encoding="utf-8")
(dest / ".git" / "beot" / "env.sh").write_text(f"export ROOM_TOKEN='{TOKEN}'\n", encoding="utf-8")
(dest / ".git" / "beot" / "env.ps1").write_text(f'$env:ROOM_TOKEN = "{TOKEN}"\n', encoding="utf-8")

# 1) 상태
st = {a["id"]: a for a in join.mcp_status(dest)}
check("상태: 일곱 에이전트가 나오고 설정 파일은 Codex(env.ps1)만 있다", list(st) == ["claude", "codex", "gemini", "cursor", "vscode", "agy", "pi"] and st["codex"]["configured"] and not st["claude"]["configured"] and not st["gemini"]["configured"])
check("상태: 앱이 바로 열 수 있는 것은 Claude·Codex·Gemini", [k for k, v in st.items() if v["openable"]] == ["claude", "codex", "gemini"])

# 2) 설정 쓰기
written, skipped = join.mcp_write(dest, "claude")
mcp = json.loads((dest / ".mcp.json").read_text(encoding="utf-8"))
check("Claude: .mcp.json 에 프로젝트 주소와 토큰을 쓰고 안내 파일도 만든다", mcp["mcpServers"]["beot"]["url"] == ROOM + "/mcp" and mcp["mcpServers"]["beot"]["headers"]["Authorization"] == "Bearer " + TOKEN
      and (dest / "CLAUDE.md").exists() and ".mcp.json" in written)
check("쓴 파일은 git 제외 목록에 들어간다(커밋되지 않는다)", ".mcp.json" in (dest / ".git" / "info" / "exclude").read_text(encoding="utf-8"))
w2, s2 = join.mcp_write(dest, "claude")
check("이미 있으면 덮어쓰지 않는다", w2 == [] and ".mcp.json" in s2)
join.mcp_write(dest, "gemini")
gem = json.loads((dest / ".gemini" / "settings.json").read_text(encoding="utf-8"))
# 채팅 붙여넣기용 문구: 이름은 beot-<폴더>, 프로젝트 토큰이 들어 있고, 앱 동작도 같은 문구를 준다
pt = join.chat_prompt(join.agent_inv(dest), "proj")  # 옛 폴더(저장소 없음): 프로젝트 주소와 프로젝트 토큰
check("채팅용 문구: 명령(beot-프로젝트 이름, 사용자 범위)과 토큰이 있고 다시 쓰지 말라는 안내가 있다", f"claude mcp add --scope user --transport http beot-proj {ROOM}/mcp" in pt and f'Bearer {TOKEN}"' in pt and "다시 쓰지 마" in pt)
check("채팅용 문구: 공통 연결 정보(서버 이름·주소·헤더)와 여러 에이전트 안내가 있고 Claude Code 단독 고정이 아니다",
      "서버 이름: beot-proj" in pt and f"주소: {ROOM}/mcp" in pt and f"Authorization: Bearer {TOKEN}" in pt
      and all(a in pt for a in ("Codex", "Antigravity", "Gemini CLI", "Cursor", "VS Code", "Pi"))
      and "Claude Code를 다시 열어야" not in pt and "에이전트를 다시 열어야" in pt)
check("폴더 이름의 이상한 글자는 -로 바꾼다", join.cmd_name("내 프로젝트 1") == "beot-1" and join.cmd_name("a b!c") == "beot-a-b-c" and join.cmd_name("") == "beot-room")
ac = app.Controller(root / "app", beot_home=root)
check("앱 동작 mcp_prompt: 들어온 프로젝트의 토큰으로 같은 문구를 만든다(들어온 프로젝트가 아니면 거부)", ac.call("mcp_prompt", {"dest": str(dest)})["text"] == pt and "들어온 프로젝트가 아니다" in ac.call("mcp_prompt", {"dest": str(root)})["error"])
check("Gemini: httpUrl 과 헤더", gem["mcpServers"]["beot"]["httpUrl"] == ROOM + "/mcp" and (dest / "GEMINI.md").exists())
join.mcp_write(dest, "vscode")
join.mcp_write(dest, "cursor")
join.mcp_write(dest, "agy")
join.mcp_write(dest, "pi")
check("VS Code·Cursor 설정 파일", "servers" in json.loads((dest / ".vscode" / "mcp.json").read_text(encoding="utf-8")) and (dest / ".cursor" / "mcp.json").exists())
check("모르는 에이전트는 거부", "알 수 없는" in fails(join.mcp_write, dest, "evil"))
st = {a["id"]: a for a in join.mcp_status(dest)}
check("쓴 뒤 상태가 바뀐다", st["claude"]["configured"] and st["gemini"]["configured"] and st["vscode"]["configured"] and st["cursor"]["configured"] and st["agy"]["configured"] and st["pi"]["configured"])

# 3) 연결 확인
r = join.mcp_check(dest)
check("연결 확인: 맞는 토큰이면 이름·역할", r["name"] == "bob" and r["role"] == "member")
(dest / ".git" / "beot" / "env.sh").write_text("export ROOM_TOKEN='WRONGTOKEN12345'\n", encoding="utf-8")
check("연결 확인: 틀린 토큰이면 이유를 알린다", fails(join.mcp_check, dest) != "")
(dest / ".git" / "beot" / "env.sh").write_text(f"export ROOM_TOKEN='{TOKEN}'\n", encoding="utf-8")

# 4) 에이전트 열기(가짜 실행 파일·가짜 Popen)
popen_calls = []
real_popen, real_which = subprocess.Popen, join.shutil.which
join.subprocess.Popen = lambda cmd, **kw: popen_calls.append((cmd, kw))
join.shutil.which = lambda name: "C:\\fake\\" + name + ".exe" if name in ("claude", "codex") else None
try:
    r = join.mcp_open(dest, "claude")
    cmd, kw = popen_calls[-1]
    line = cmd[-1]
    check("열기(Claude): 새 터미널 창, 토큰은 환경 변수로(점 소싱 없음, 실행 정책 무관), 시작 문장을 준다, 토큰은 명령줄에 없다",
          r == {"opened": "claude"} and cmd[0] == "powershell.exe" and "-NoExit" in cmd and kw["creationflags"] == 0x10 and kw["cwd"] == str(dest.resolve())
          and kw["env"]["ROOM_TOKEN"] == TOKEN and "env.ps1" not in line
          and "claude.exe" in line and "작업 세션을 시작한다" in line and TOKEN not in " ".join(cmd))
    join.mcp_open(dest, "codex")
    check("열기(Codex): 프로젝트 MCP 옵션이 붙고 ROOM_TOKEN 환경 변수가 찬다(D2)", "mcp_servers.beot.url=" in popen_calls[-1][0][-1] and TOKEN not in " ".join(popen_calls[-1][0])
          and popen_calls[-1][1]["env"]["ROOM_TOKEN"] == TOKEN)
    (dest / ".git" / "beot" / "env.sh").write_text("export ROOM_TOKEN=''\n", encoding="utf-8")
    check("열기: 토큰이 비면 열지 않고 이유를 알린다(D2)", "설정이 깨졌다" in fails(join.mcp_open, dest, "codex") and len(popen_calls) == 2)
    (dest / ".git" / "beot" / "env.sh").write_text(f"export ROOM_TOKEN='{TOKEN}'\n", encoding="utf-8")
    check("열기: 실행 파일이 없으면 이유를 알린다", "실행 파일을 찾지 못했다" in fails(join.mcp_open, dest, "gemini"))
    check("열기: 앱이 열 수 없는 에이전트는 거부", "바로 열 수 없는" in fails(join.mcp_open, dest, "cursor") and "바로 열 수 없는" in fails(join.mcp_open, dest, "rm"))
finally:
    join.subprocess.Popen, join.shutil.which = real_popen, real_which

# 5) Notion MCP
runs = []
real_run = join.subprocess.run


class R:
    def __init__(self, rc, out="", err=""):
        self.returncode, self.stdout, self.stderr = rc, out, err


outcome = [R(0, "Added HTTP MCP server notion")]
join.shutil.which = lambda name: "C:\\fake\\claude.exe" if name == "claude" else None
join.subprocess.run = lambda cmd, **kw: runs.append(cmd) or outcome[0]
try:
    r = join.notion_add_claude()
    check("Notion: 정해진 인수로만 추가한다(비밀값 없음)", runs[-1] == ["C:\\fake\\claude.exe", "mcp", "add", "--scope", "user", "--transport", "http", "notion", "https://mcp.notion.com/mcp"] and r["already"] is False)
    outcome[0] = R(1, "", "MCP server notion already exists in user config")
    check("Notion: 이미 있으면 이미 추가됨으로 알린다", join.notion_add_claude()["already"] is True)
    outcome[0] = R(1, "", "boom")
    check("Notion: 다른 실패는 이유를 알린다", "추가하지 못했다" in fails(join.notion_add_claude))
    join.shutil.which = lambda name: None
    check("Notion: claude 가 없으면 이유와 대안을 알린다", "claude 실행 파일을 찾지 못했다" in fails(join.notion_add_claude))
finally:
    join.subprocess.run, join.shutil.which = real_run, real_which

# 6) 앱 동작(Controller): 들어온 프로젝트 목록에 있는 작업 폴더만 다룬다
c = app.Controller(root / "app")
s = c.call("mcp_status", {})
check("앱: 들어온 프로젝트와 에이전트 상태, Notion 주소", [p["name"] for p in s["projects"]] == ["proj"] and len(s["projects"][0]["agents"]) == 7 and s["notion_url"] == "https://mcp.notion.com/mcp")
check("앱: 연결 확인", c.call("mcp_check", {"dest": str(dest)})["name"] == "bob")
check("앱: 들어온 프로젝트가 아닌 폴더는 거부(쓰기·확인·열기·폴더)", all("들어온 프로젝트가 아니다" in c.call(a, {"dest": str(root / "other"), "agent": "claude"}).get("error", "") for a in ("mcp_write", "mcp_check", "mcp_open", "mcp_folder")))
check("앱: 설정 쓰기가 앱 동작으로도 된다", c.call("mcp_write", {"dest": str(dest), "agent": "codex"})["written"] is not None and c.call("mcp_write", {"dest": str(dest), "agent": "evil"}).get("error"))
srv.shutdown()
print("ALL PASS")
