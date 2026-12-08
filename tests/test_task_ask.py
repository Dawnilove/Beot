"""일 단위 질문 검사. M3-2부터 task_ask는 없고 chat_post(task=번호, kind=ask)가 질문 수를 센다. 실행: python test_task_ask.py"""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)
from _human import human
import json
import os
import tempfile

from beot import agent
from beot import room as room_mod
from beot.room import Room, RoomError

room_mod.ASK_RATE_MAX = 100  # 분당 제한이 일당 제한 시험을 가리지 않게 한다
r = Room(os.path.join(tempfile.mkdtemp(), "r.db"))
r.init("alice")
o = human(r, "alice")  # 일 만들기·배정은 사람 전용
b = r.auth(r.admin_add("bob", "member"))
c = r.auth(r.admin_add("carol", "member"))
v = r.auth(r.admin_add("dave", "viewer"))


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


def fails(f, *a, **k):
    try:
        f(*a, **k)
    except RoomError:
        return True
    return False


def ask(who, task, text):
    return r.chat_post(who, text, task=task, kind="ask")


t1 = r.task_create(o, "API")["id"]
t2 = r.task_create(o, "화면", blocked_by=[t1])["id"]
r.task_assign(o, t1, "bob")
r.task_assign(o, t2, "carol")

ask(c, t2, "@bob 응답 형식이 뭐야?")
last = r.chat_read(c, task=t2)[-1]
check("일 스레드에 ask로 올라가고 @로 부른 사람이 mentions에 있다", last["kind"] == "ask" and last["task"] == t2 and last["mentions"] == ["bob"])
check("받는 사람(@)의 도우미가 깨어난다", agent.asks_me({"kind": "chat", "actor": "carol", "data": json.dumps({"msg_kind": "ask", "mentions": ["bob"], "task": t2})}, "bob")
      and not agent.asks_me({"kind": "chat", "actor": "carol", "data": json.dumps({"msg_kind": "note", "mentions": ["bob"]})}, "bob"))
check("관찰자는 질문할 수 없다", fails(ask, v, t2, "@bob x"))
check("질문 글에도 길이·없는 일 검사가 적용된다", fails(ask, c, t2, "x" * 2001) and fails(ask, c, 999, "@bob x"))
n = sum(1 for e in r.chat_read(c, task=t2) if e["actor"] == "carol" and e["kind"] == "ask")
while n < 10:
    if n % 5 == 0:
        r.chat_post(o, "사람 글", task=t2)  # 스레드 연쇄 브레이크(1시간 10개)가 일당 한도보다 먼저 걸리지 않게 끊는다
    ask(c, t2, f"@bob 질문 {n}")
    n += 1
r.chat_post(o, "사람 글", task=t2)
msg = ""
try:
    ask(c, t2, "@bob 열한 번째")
except RoomError as e:
    msg = str(e)
check("에이전트가 한 일에 올리는 질문은 10개까지(11번째 거부)", "질문은 10개까지" in msg)
check("다른 사람 · 다른 일은 따로 센다", ask(b, t2, "@carol 다른 사람은 가능")["posted"] and ask(c, t1, "@bob 다른 일은 가능")["posted"])
check("note는 세지 않는다", r.chat_post(c, "메모", task=t2)["posted"])
for i in range(11):  # 사람 세션의 글은 세지도 막지도 않는다
    ask(o, t2, f"@carol 사람 질문 {i}")
check("사람 세션의 @ 글은 11번째도 통과", ask(o, t2, "@carol 열두 번째")["posted"])
check("task_ask는 없다(M3-2)", not hasattr(r, "task_ask"))

# 팀원 지시문 새 판(설계 3.0): 얼린 V4 폴더는 새 판이 되고, 새 판에는 task_ask가 없고 발견 20 줄이 있다
from pathlib import Path
from beot import join
check("새 팀원 지시문: task_ask 없음, chat_post ask, 발견 20 줄", "task_ask" not in join.RULES and "kind=ask" in join.RULES
      and "`beot watch --once`를 다시 백그라운드로 켠다" in join.RULES and "task_ask" in join.RULES_V4)
d = Path(tempfile.mkdtemp())
(d / "CLAUDE.md").write_text(join.RULES_V4.format(name="bob"), encoding="utf-8")
(d / "AGENTS.md").write_text("내가 쓴 규칙\n", encoding="utf-8")
kept = join.refresh_rules(d, {"name": "bob"})
check("얼린 V4 폴더는 새 판으로, 고친 파일은 그대로", (d / "CLAUDE.md").read_text(encoding="utf-8") == join.RULES.format(name="bob")
      and kept == [str(d / "AGENTS.md")])
print("모두 통과")
