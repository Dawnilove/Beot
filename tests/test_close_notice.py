"""프로젝트를 닫는 모든 길의 확인 문구에 '다시 켜면 옛 주소를 다시 쓰려고 하고, 못 쓰면 [토큰 등록]'이 있고, 닫힌 프로젝트를 다시 켜면 앱이 리더에게 안내하는가. 실행: python tests\\test_close_notice.py"""
import _path  # noqa: F401
import tempfile
from pathlib import Path

from beot import app, start

ROOT = Path(__file__).resolve().parent.parent
WARN = "닫았다가 다시 켜면 옛 주소를 다시 쓰려고 한다(입구가 rev 4 이상이고 닫은 지 90일 안). 못 쓰면 새 주소가 나오고 팀원은 모두 [토큰 등록]으로 다시 잇는다(데이터는 그대로). 프로젝트 코드는 늘 새로 나온다(이미 들어온 팀원은 프로젝트 코드를 쓰지 않는다)"


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


shell = (ROOT / "ui" / "app-shell.html").read_text(encoding="utf-8")
from _js import ui_source  # noqa: E402
appjs = ui_source()
check("앱 목록의 [닫기] 확인 문구", any(WARN in line and "room_close" in line for line in shell.splitlines()))
check("프로젝트 화면의 [프로젝트 닫기] 확인 문구", WARN in appjs[appjs.index("async function askCloseRoom"):][:600])
check("start --close: 도움말과 닫은 뒤 문구", start.REOPEN_NOTE == WARN and "REOPEN_NOTE" in start.main.__code__.co_names
      and "REOPEN_NOTE" in start.close_room.__code__.co_names)
check("앱이 room_start의 note를 그 프로젝트 줄에 보인다", "else if(r.note)NOTE[name]={text:r.note}" in shell)

c = app.Controller(Path(tempfile.mkdtemp()) / "app")
c._cli = lambda *a, **k: {"ok": True, "log": "켰다"}
c._helpers = lambda: {}
for cfg, want in (({"server": "a.example.com"}, True), ({"server": "a.example.com", "room_code": "amber-river-moss-123"}, False), ({}, False)):
    c._room = lambda b, cfg=cfg: (b["name"], cfg)
    r = c.do_room_start({"name": "amber"})
    check(f"다시 켜기 안내: {sorted(cfg)} → {want}", (r.get("note") == start.NEW_ADDR_NOTE) is want and ("[토큰 등록]" in r.get("note", "")) is want)
c._cli = lambda *a, **k: {"error": "실패"}
c._room = lambda b: (b["name"], {"server": "a.example.com"})
check("켜기가 실패하면 안내하지 않는다", "note" not in c.do_room_start({"name": "amber"}))
print("OK")
