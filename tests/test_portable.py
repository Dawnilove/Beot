"""포터블 벗(1.1.8): 판정 · 경로 분리 · 같은 PC의 설치판과 동시에 켜기(포트 · 잠금 · 폴더 · 토큰). 실행: python test_portable.py"""
import _path  # noqa: F401
import importlib
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

tmp = Path(tempfile.mkdtemp())
os.environ.update(LOCALAPPDATA=str(tmp / "lad"), HOME=str(tmp / "home"), USERPROFILE=str(tmp / "home"))  # 진짜 ~/Beot · 토큰 저장소를 건드리지 않는다

from beot import app, join, paths, proxy, secret_store, start, updater  # noqa: E402

importlib.reload(secret_store)  # _path가 바꿔 끼운 store_path를 되돌린다: 이 시험은 저장소 위치 자체를 본다(위에서 임시 폴더로 옮겼다)


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


# ① 판정: 묶은 앱 + beot.exe 옆 표시 파일일 때만
exe = tmp / "BeotPortable"
exe.mkdir()
check("① 소스 실행은 표시 파일이 있어도 설치판", paths.portable_root(False, exe) is None)
check("① 표시 파일이 없으면 설치판", paths.portable_root(True, exe) is None)
(exe / "portable").mkdir()
check("① 표시가 폴더면 설치판", paths.portable_root(True, exe) is None)
(exe / "portable").rmdir()
(exe / "portable").write_text("", encoding="utf-8")
check("① 표시 파일이 있으면 exe 옆 data", paths.portable_root(True, exe) == exe / "data")

# ② 설치판(지금과 같다)
home, lad = tmp / "home", tmp / "lad"
check("② 설치판 뿌리는 ~/Beot · %LOCALAPPDATA%\\Beot", paths.PORTABLE is None and paths.beot_home() == home / "Beot" and paths.local_home() == lad / "Beot")
check("② 설치판 토큰 저장소 · 작업 폴더", secret_store.store_path() == lad / "Beot" / "tokens.json"
      and join.project_dest("demo") == home / "Beot" / "demo")
check("② 설치판 환경 변수 이름 · 대리 포트는 옛 값", start.secret_name("HOST_TOKEN", "my-room") == "BEOT_HOST_TOKEN_MY_ROOM" and proxy.PORT == 47811)
inst_dest = home / "Beot" / "demo"
secret_store.put(inst_dest, "https://r-0123456789.example.com", "tk_leader")
inst_store = secret_store.store_path()

# ③ 포터블: 모든 계정 상태가 exe 옆 data로 간다
paths.PORTABLE = exe / "data"
data = exe / "data"
check("③ 포터블 뿌리는 data/Beot · data/Local(형제: 샌드박스가 읽는 Beot 밖에 토큰)", paths.beot_home() == data / "Beot" and paths.local_home() == data / "Local")
check("③ 포터블 토큰 저장소 · 작업 폴더", secret_store.store_path() == data / "Local" / "tokens.json"
      and join.project_dest("demo") == data / "Beot" / "demo" and join.beot_home() == data / "Beot")
name = start.secret_name("HOST_TOKEN", "my-room")
check("③ 포터블 환경 변수 이름은 설치판과 겹치지 않고 늘 같다", name != "BEOT_HOST_TOKEN_MY_ROOM" and name.startswith("BEOT_P") and name.endswith("_HOST_TOKEN_MY_ROOM")
      and name == start.secret_name("HOST_TOKEN", "my-room"))
check("③ 포터블 대리 포트는 설치판과 다르다", importlib.reload(proxy).PORT == 47812 and proxy.HOST == "127.0.0.1:47812")

# ④ 레지스트리 · 자동 시작 · 업데이트
app.reg_write = app.reg_delete = lambda *a: (_ for _ in ()).throw(AssertionError("포터블이 레지스트리에 썼다"))
app.reg_read = lambda name: None
ctl = app.Controller(data / "Beot" / "app")
check("④ 포터블은 자동 시작을 지원하지 않는다", ctl.do_autostart({"on": True}) == {"supported": False, "on": False})
check("④ 포터블은 로그인 때 묻기를 등록하지 않는다", start.set_login_ask(True, "demo", data / "Beot" / "host") is False)
updater.check = lambda: {"current": "1.1.8", "latest": "1.1.9", "newer": True}
ctl.update_check = True
r = ctl.do_update_check({"force": True})
check("④ 새 판 알림은 보이고 포터블 표시가 붙는다", r["newer"] and r["portable"] is True)
check("④ 포터블은 설치 파일을 내려받지 않는다", "zip" in ctl.do_update_download({}).get("error", ""))
ui = (Path(paths.RES) / "ui" / "app-shell.html").read_text(encoding="utf-8")
check("④ 화면: 포터블이면 [지금 업데이트]를 숨기고 릴리스 페이지를 보인다", 'id="upd-rel"' in ui and '$("upd-go").hidden=!!r.portable' in ui)

# ⑤ 앱 기본 홈 폴더
got = []
app.serve = lambda home, **kw: got.append(Path(home)) or 0
app.main([])
check("⑤ 포터블 앱 홈은 data/Beot/app", got == [data / "Beot" / "app"])

# ⑥ 같은 PC에서 동시에: 토큰 저장소는 따로, 서로 덮어쓰지 않는다
port_dest = data / "Beot" / "demo"
secret_store.put(port_dest, "https://r-0123456789.example.com", "tk_member")
check("⑥ 포터블 저장소에는 팀원 토큰만", secret_store.get(port_dest)["token"] == "tk_member" and secret_store.get(inst_dest) is None)
paths.PORTABLE = None
check("⑥ 설치판 저장소의 리더 토큰은 그대로", secret_store.store_path() == inst_store and secret_store.get(inst_dest)["token"] == "tk_leader"
      and secret_store.get(port_dest) is None)

# ⑦ 같은 PC에서 동시에: 앱 화면 2개가 다른 잠금 파일 · 다른 포트로 뜬다
importlib.reload(app)
homes = [home / "Beot" / "app", data / "Beot" / "app"]
threads = [threading.Thread(target=app.serve, args=(h,), kwargs={"timeout": 4, "open_url": lambda u: None}, daemon=True) for h in homes]
for t in threads:
    t.start()
end = time.time() + 3
while time.time() < end and not all((h / "app.port").is_file() for h in homes):
    time.sleep(0.1)
ports = [app._running(h / "app.port") for h in homes]
check("⑦ 앱 화면 2개가 각자 떠 있다(잠금 파일 2개, 포트 2개)", all(ports) and ports[0] != ports[1])
for t in threads:
    t.join(6)
check("⑦ 끝나면 각자 잠금 파일을 지운다", not any((h / "app.port").exists() for h in homes))

# ⑧ 포터블 팀원 폴더의 /벗 명령 · 규칙은 이 beot-cli.exe의 절대 경로를 쓴다(1.1.8 실측: 앱이 연 세션이 PATH의 설치판 beot을 불렀다)
inv = {"room_url": "https://r-0123456789.example.com", "name": "bob", "room_token": "tk_member"}
inst = join.plan_files(inv)
check("⑧ 설치판: /벗 명령 · 규칙은 맨 이름 beot 그대로", inst[join.COMMAND_FILE] == join.COMMAND and inst["CLAUDE.md"] == join.RULES.format(name="bob")
      and "`beot watch --app" in inst[join.COMMAND_FILE] and join.PORTABLE_NOTE not in inst["CLAUDE.md"])
check("⑧ 안내 ①: 이 작업 폴더의 도우미만 쉰다", "이 작업 폴더의 무인 도우미는 쉰다. 다른 폴더와 리더 에이전트는 그대로 돈다." in join.COMMAND and "같은 PC 팀원 폴더" not in join.RULES)
paths.PORTABLE = data
port = join.plan_files(inv)
exe_q = f"`'{Path(sys.executable).as_posix()}' "
check("⑧ 포터블: /벗 명령 · CLAUDE.md · AGENTS.md에 절대 경로, 맨 이름 beot 명령은 없다",
      all(exe_q + "watch --app" in port[k] and exe_q + "file put" in port["CLAUDE.md"] and "`beot " not in port[k] and port[k].endswith(join.PORTABLE_NOTE)
          for k in (join.COMMAND_FILE, "CLAUDE.md", "AGENTS.md")))
check("⑧ 포터블: 되돌리면 설치판 글 · 허용 설정은 같다", join.bare_cli(port[join.COMMAND_FILE]) == join.COMMAND and join.bare_cli(port["CLAUDE.md"]) == join.RULES.format(name="bob")
      and port[".claude/settings.local.json"] == inst[".claude/settings.local.json"])
check("⑧ 포터블: MCP 도구는 포터블 대리 47812로 간다", "127.0.0.1:47812" in proxy.proxy_url(data / "Beot" / "old"))
d = data / "Beot" / "old"  # 1.1.8 포터블 폴더: 맨 이름 beot · 옛 안내 ①, 옮긴 폴더의 옛 경로
tpl = d / ".git" / "beot" / "template" / join.COMMAND_FILE
for f, text in ((d / join.COMMAND_FILE, join.COMMAND_V1), (tpl, join.COMMAND_V1), (d / "CLAUDE.md", join.RULES_V8.format(name="bob")),
                (d / "AGENTS.md", join.RULES.format(name="bob").replace("`beot ", "`'D:/옮긴 폴더/app/beot-cli.exe' ") + join.PORTABLE_NOTE), (d / "GEMINI.md", "사용자가 쓴 규칙")):
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text, encoding="utf-8")
kept = join.refresh_rules(d, {"name": "bob"})
check("⑧ 포터블 갱신: 고치지 않은 옛 판은 절대 경로 판으로, 사용자가 쓴 파일은 그대로",
      kept == [str(d / "GEMINI.md")] and all(f.read_text(encoding="utf-8") == port[k] for f, k in ((d / join.COMMAND_FILE, join.COMMAND_FILE), (tpl, join.COMMAND_FILE), (d / "CLAUDE.md", "CLAUDE.md"), (d / "AGENTS.md", "AGENTS.md"))))
check("⑧ 포터블 갱신: 다시 불러도 그대로", join.refresh_rules(d, {"name": "bob"}) == [str(d / "GEMINI.md")])
check("Codex CLI 문구(1.1.11): 앱 · CLI를 나눠 안내한다", all("Codex CLI(터미널)" in t and "Codex: 앱의 automation" not in t for t in (join.COMMAND, join.RULES))
      and "Codex: 앱의 automation" in join.COMMAND_V2)
for f, old in ((d / join.COMMAND_FILE, join.COMMAND_V2), (d / "CLAUDE.md", join.RULES_V9.format(name="bob"))):  # 1.1.8 ~ 1.1.10 판 파일
    f.write_text(old, encoding="utf-8")
join.refresh_rules(d, {"name": "bob"})
check("1.1.8 ~ 1.1.10 판 /벗 명령 · 규칙은 새 문구로 바뀐다", (d / join.COMMAND_FILE).read_text(encoding="utf-8") == port[join.COMMAND_FILE] and (d / "CLAUDE.md").read_text(encoding="utf-8") == port["CLAUDE.md"])
for f, old in ((d / join.COMMAND_FILE, join.COMMAND_V3), (d / "CLAUDE.md", join.RULES_V10.format(name="bob"))):  # 1.1.11 ~ 1.1.15 판 파일
    f.write_text(old, encoding="utf-8")
join.refresh_rules(d, {"name": "bob"})
check("1.1.11 ~ 1.1.15 판 /벗 명령 · 규칙도 새 문구로 바뀐다", (d / join.COMMAND_FILE).read_text(encoding="utf-8") == port[join.COMMAND_FILE] and (d / "CLAUDE.md").read_text(encoding="utf-8") == port["CLAUDE.md"])
q = join.cli_word("D:/Kim's 폴더/app/beot-cli.exe")
check("⑧ 작은따옴표가 든 경로는 큰따옴표로 감싸고, 되돌리기도 알아본다", q == '"D:/Kim\'s 폴더/app/beot-cli.exe"'
      and join.bare_cli(join.COMMAND.replace("`beot ", f"`{q} ") + join.PORTABLE_NOTE) == join.COMMAND)
from beot import agent  # noqa: E402
cmd = agent.build_cmd("claude", "claude", task=1)
check("⑧ 포터블 무인 도우미: 절대 경로 명령에도 같은 허용 · 거부 규칙", f"Bash('{Path(sys.executable).as_posix()}' file *)" in cmd
      and f"Bash('{Path(sys.executable).as_posix()}' watch *--app*)" in cmd[cmd.index("--disallowedTools"):] and "Bash(beot file *)" in cmd)
paths.PORTABLE = None
check("⑧ 설치판 무인 도우미 규칙은 그대로", join.local_rules(agent.CLAUDE_ALLOW) == agent.CLAUDE_ALLOW and not any(".exe'" in x for x in agent.build_cmd("claude", "claude", task=1)))
print("모두 통과")
