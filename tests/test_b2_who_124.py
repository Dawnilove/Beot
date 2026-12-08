"""1.2.4 B2: 일 기록 · 제출 카드의 사람 · 에이전트 표시(설계 docs/설계/설계_1.2.4_B2_C2.md 1절). 실행: python tests\\test_b2_who_124.py
서버: review_list가 마지막 제출의 via(submitted_via)를 준다. 화면: whoTag 1곳이 판정한다(node가 없으면 화면 시험만 건너뛴다)."""
import _path  # noqa: F401
from _human import human  # noqa: E402
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from beot.room import Room

ROOT = Path(__file__).resolve().parent.parent


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


room = Room(os.path.join(tempfile.mkdtemp(), "room.db"))
room.init("alice")
O = human(room, "alice")
tok = room.admin_add("bob", "member")
B = room.auth(tok["token"] if isinstance(tok, dict) and "token" in tok else tok)
room.plan_sync("# 시험\n- [a] 구현 | 담당: bob\n- [b] 문서 | 담당: bob\n", "c1", "upload")
t = {x["title"]: x["id"] for x in room.task_list(O)}
room.task_claim(B, t["구현"])
room.task_submit(B, t["구현"], "member/bob/a", "토큰으로 제출")
BH = human(room, "bob")
room.task_claim(BH, t["문서"])
room.task_submit(BH, t["문서"], "member/bob/b", "사람 화면에서 제출")
rv = {x["id"]: x for x in room.review_list(O)}
check("토큰 제출의 submitted_via는 토큰 종류", rv[t["구현"]]["submitted_via"] == B["via"] and B["via"] != "session")
check("사람 세션 제출의 submitted_via는 session", rv[t["문서"]]["submitted_via"] == "session")
th = room.task_thread(O, t["문서"])
check("일 기록 행마다 via가 있다", all("via" in e for e in th) and th[-1]["via"] == "session")

if not shutil.which("node"):
    print("SKIP node가 없어 화면 함수 시험을 건너뛴다")
    raise SystemExit(0)
from _js import ui_source  # noqa: E402
app = ui_source()
pick = lambda a, b: app[app.index(a):app.index(b, app.index(a))]
js = pick("const EV =", "const time =") + r"""  // EV · evName · whoTag · evLine
const time = (ts) => (ts || "").slice(5, 16).replace("T", " ");
const out = {};
for (const v of ["session", "agent", "room", "host", "system", "admin", undefined, "new_kind"]) out[String(v)] = whoTag(v);
out.ev = evLine({ ts: "2026-11-30T10:00", actor: "bob", via: "agent", kind: "task_submit", data: {} });
out.evOld = evLine({ ts: "2026-11-30T10:00", actor: "system", kind: "task_create", data: {} });
console.log(JSON.stringify(out));
"""
f = Path(tempfile.mkdtemp()) / "t.js"
f.write_text(js, encoding="utf-8")
o = json.loads(subprocess.run(["node", str(f)], capture_output=True, text=True, encoding="utf-8", check=True).stdout)
check("사람 세션은 (사람)", o["session"] == "(사람)")
check("사람 계정의 토큰 3종은 (에이전트)", o["agent"] == o["room"] == o["host"] == "(에이전트)")
check("내부 행위자 · 옛 기록 · 모르는 종류는 붙이지 않는다", o["system"] == o["admin"] == o["undefined"] == o["new_kind"] == "")
check("일 기록 사건 줄에 붙는다", o["ev"] == "11-30 10:00 bob(에이전트) · 제출" and o["evOld"] == "11-30 10:00 system · 만듦")
check("판정 규칙은 화면 1곳뿐이다", app.count('"session" ? "(사람)"') == 1 and "(사람 화면)" not in app)
