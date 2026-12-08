"""서버 브레이크 검사(설계 G5-2 시험 ①~⑭): 스레드 연쇄 한도 · 일시 정지 강제 · 폭주 감지 · 프로젝트 설정. 실행: python test_brakes.py"""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)
import json
import os
import sqlite3
import tempfile
from datetime import datetime, timedelta

tmp = tempfile.mkdtemp()
os.environ["ROOM_DB"] = os.path.join(tmp, "room.db")

from starlette.testclient import TestClient

from _human import human
from beot import server
from beot.room import HUMAN_ONLY_MSG, Room, RoomError

room = server.room
clock = [datetime.now()]
room.now = lambda: clock[0]


def later(minutes):  # 앞 단계의 글을 1시간(연쇄) · 10분(폭주) 창 밖으로 민다
    clock[0] += timedelta(minutes=minutes)


def check(name, ok):
    room._fail.clear()
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


def fails(fn, *a, **kw):
    try:
        fn(*a, **kw)
    except RoomError as e:
        return str(e)
    return None


def events(kind, who=None):
    return [{**e, "data": json.loads(e["data"])} for e in room.events_since(who or HO, 0, 1000) if e["kind"] == kind]


tok_o = room.init("alice")
tok_b = room.admin_add("bob", "member")
O, B = room.auth(tok_o), room.auth(tok_b)  # via=room(비세션)
HO, sess_o = human(room, "alice", token=True)
HB = human(room, "bob")
RA = room.auth(room.agent_token_create(HO)["token"])  # via=agent (리더 에이전트: 연쇄 · 24시간 한도 면제)
RB = B  # 팀원 에이전트(via=room 멤버 토큰): 한도를 받는다
tid = room.task_create(HO, "일", "")["id"]
room.channel_create(HO, "ch")

# ⓪ 기본값 chain_max=0 = 해제(2026-11-23 사용자 결정): 사람 글 없이 에이전트 글이 11개여도 막히지 않는다. 24시간 한도 · 폭주 한도는 그대로다
room.room_limits_set(HO, thread_day_posts=500)  # 24시간 한도는 이 검사 밖이라 높여 둔다
check("⓪ 기본 chain_max는 0이다", room.room_limits_get(B)["chain_max"] == 0)
for i in range(11):
    room.chat_post(B if i % 2 else RA, f"z{i}", channel="ch")
check("⓪ 기본값이면 비세션 글이 연속 11개여도 막히지 않는다", fails(room.chat_post, B, "12번째", channel="ch") is None
      and room.thread_chain(B, channel="ch")["blocked"] is False and not events("chain_limit"))
later(61)
room.room_limits_set(HO, thread_day_posts=50, chain_max=10)  # 아래 ①~는 연쇄 한도를 10으로 켠 채 본다

# ① 비세션 글 10개 뒤 11번째 거부, 사람 세션 글 1개 뒤 다시 허용
for i in range(5):
    room.chat_post(RA, f"a{i}", task=tid)  # 리더 에이전트 글도 센다. 10번째는 한도를 받는 B가 쓴다(사건은 그 글에서 남는다)
    room.chat_post(B, f"b{i}", task=tid)
err = fails(room.chat_post, B, "11번째", task=tid)
check("① 비세션 글 10개 뒤 11번째는 거부된다", err and "사람" in err and "decide" in err)
check("① note · ask · answer 모두 거부된다", fails(room.chat_post, O, "?", task=tid, kind="ask"))
room.chat_post(HB, "사람 글", task=tid)
check("① 사람 세션 글 1개 뒤 다시 쓸 수 있다", fails(room.chat_post, B, "다시", task=tid) is None)

# ② decide는 한도 뒤에도 통과한다
later(61)
for i in range(10):
    room.chat_post(B, f"c{i}", channel="ch")
check("② 한도 뒤에도 decide는 통과한다", fails(room.chat_post, B, "@alice 정해 주세요\n1) 가\n2) 나", channel="ch", kind="decide") is None
      and fails(room.chat_post, B, "note", channel="ch"))
err = fails(room.chat_post, RB, "@alice 또 정해 주세요", channel="ch", kind="decide")
check("② 한도 뒤 decide는 연쇄에 1개만 받는다(검토 1-B: decide 핑퐁을 끊는다)", err and "이미 decide" in err)

# ③ chain_limit 사건이 한 연쇄에 정확히 1개(10번째 글에서)
lim = [e for e in events("chain_limit") if e["data"]["thread"] == {"channel": "ch"}]
check("③ chain_limit 사건이 정확히 1개다", len(lim) == 1 and lim[0]["data"]["n"] == 10 and lim[0]["via"] == "system")
check("③ 일 스레드의 연쇄에도 1개다", len([e for e in events("chain_limit") if e["data"]["thread"] == {"task": tid}]) == 1)

# ④ system 글은 세기를 끊지 않는다 · ⑤ 서로 다른 스레드는 섞이지 않는다 · ⑬ thread_chain
later(61)
for i in range(9):
    room.chat_post(B, f"d{i}")
SYS = {"name": "system", "role": "owner", "via": "system"}
room.chat_post(SYS, "시스템 알림")
check("④ system 글은 연쇄를 끊지도 늘리지도 않는다", room.thread_chain(B) == {"count": 9, "chain_max": 10, "day_count": 9, "thread_day_posts": 50, "blocked": False})
room.chat_post(B, "10번째")
check("④ system 글 뒤에도 10번째에서 막힌다", fails(room.chat_post, B, "11") and room.thread_chain(B, channel="전체")["blocked"])
check("⑤ 다른 스레드(일 · 채널 · DM)는 막히지 않는다", fails(room.chat_post, B, "x", task=tid) is None
      and fails(room.chat_post, B, "x", channel="dm:alice:bob") is None and room.thread_chain(B, task=tid)["count"] == 1)
check("⑬ thread_chain: 남의 DM은 읽지 못한다", fails(room.thread_chain, RA, channel="dm:bob:carol"))

# ⑥ 정지된 멤버: 비세션 글 거부(decide 포함), 사람 세션 글 통과
later(61)
room.agent_pause(HO, "bob", True)
check("⑥ 정지된 멤버의 via=room 글은 거부된다", "멈췄다" in (fails(room.chat_post, B, "x") or "")
      and fails(room.chat_post, B, "@alice ?", kind="decide") and fails(room.chat_post, B, "@alice ?", task=tid, kind="ask"))
check("⑥ 정지된 멤버의 사람 세션 글은 통과한다", fails(room.chat_post, HB, "사람") is None)
room.agent_pause(HO, "bob", False)
check("⑥ 풀면 다시 쓸 수 있다", fails(room.chat_post, B, "x") is None)

# ⑧ room_limits_set: 사람 세션만, 범위 검사, limits_set 사건
for label, a in {"프로젝트 토큰": O, "에이전트 토큰": RA, "팀원 사람 세션": HB}.items():
    check(f"⑧ {label}은 room_limits_set을 못 한다", fails(room.room_limits_set, a, chain_max=5))
check("⑧ 프로젝트 토큰은 사람 전용 문장으로 거부된다", fails(room.room_limits_set, O, chain_max=5) == HUMAN_ONLY_MSG)
for bad in ({"thread_day_posts": 19}, {"thread_day_posts": 501}, {"chain_max": 1}, {"chain_max": -1}, {"chain_max": 101}, {"runs_day": -1}, {"runaway_posts": 9}, {"runaway_posts": True}, {"chain_max": "5"}, {"auto_pick": True}, {"auto_pick": 2}):
    check(f"⑧ 범위 밖 {bad}는 거부된다", fails(room.room_limits_set, HO, **bad))
n0 = len(events("limits_set"))
check("⑧ 사람 세션은 바꾼다", room.room_limits_set(HO, chain_max=3, runs_day=4, runaway_posts=10) == {"chain_max": 3, "runs_day": 4, "runaway_posts": 10, "thread_day_posts": 50, "auto_pick": 1, "first_gate": 1, "approve_need": 2})
ls = events("limits_set")[n0:]
check("⑧ 바뀐 값마다 limits_set 사건(old · new · via)", len(ls) == 3 and all(e["via"] == "session" for e in ls)
      and {(e["data"]["key"], e["data"]["old"], e["data"]["new"]) for e in ls} == {("chain_max", 10, 3), ("runs_day", 0, 4), ("runaway_posts", 40, 10)})
room.room_limits_set(HO, chain_max=3)
check("⑧ 같은 값은 사건을 남기지 않는다", len(events("limits_set")) == n0 + 3)
later(61)
for i in range(3):
    room.chat_post(B, f"e{i}")
check("⑧ 바꾼 chain_max(3)가 바로 적용된다", fails(room.chat_post, B, "4번째"))

# ⑦ 폭주: 10분에 runaway_posts(10)개면 자동 정지, 정지가 커밋으로 남고 사건이 1개
later(61)
room.room_limits_set(HO, chain_max=100)
for i in range(10):
    room.chat_post(B, f"f{i}", channel="ch" if i % 2 else None)
err = fails(room.chat_post, B, "11번째", task=tid)
check("⑦ 폭주면 글이 거부되고 멤버가 정지로 남는다", err and "폭주" in err and room.agent_paused("bob"))
ar = events("agent_runaway")
check("⑦ agent_runaway 사건이 1개다", len(ar) == 1 and ar[0]["data"] == {"member": "bob", "n": 10} and ar[0]["via"] == "system")
check("⑦ 정지 뒤에는 정지 거부라 사건이 늘지 않는다", "멈췄다" in fails(room.chat_post, B, "x") and len(events("agent_runaway")) == 1)
check("⑦ 다른 멤버(리더 에이전트)는 막히지 않는다", fails(room.chat_post, RA, "x") is None)
check("⑦ 풀기는 사람 전용이다", fails(room.agent_pause, RA, "bob", False) == HUMAN_ONLY_MSG)
later(61)
room.room_limits_set(HO, runaway_posts=500, thread_day_posts=500)  # 하루 상한이 먼저 걸리지 않게 한다
room.chat_post(SYS, "알림", task=tid)
room.agent_pause(HO, "bob", False)  # ⑦에서 멈춘 bob을 푼다
for i in range(99):
    room.chat_post(RB, f"g{i}", task=tid)
check("④ chain_max=100: system 글이 LIMIT 100 칸을 차지하지 않아 100번째에서 막힌다",
      room.thread_chain(RB, task=tid)["count"] == 99 and fails(room.chat_post, RB, "100", task=tid) is None and fails(room.chat_post, RB, "101", task=tid))
room.room_limits_set(HO, runaway_posts=10, thread_day_posts=50)

# ⑭ 두 사건은 리더와 팀원 모두의 events_since에 보인다
check("⑭ 팀원도 agent_runaway · chain_limit을 본다", events("agent_runaway", B) and events("chain_limit", B))
room.agent_pause(HO, "bob", False)

# ⑨ answer에 reply_to_actor
later(61)
room.chat_post(RA, "질문?", kind="ask")
ask = room.chat_read(B)[-1]["seq"]
room.chat_post(B, "답", kind="answer", reply_to=ask)
ans = [e for e in events("chat") if e["data"].get("reply_to") == ask][-1]
check("⑨ answer에 reply_to_actor가 있다", ans["data"]["reply_to_actor"] == "alice")

# ⑩ /api/events/wait의 limits · ⑫ /api/state의 limits · 화면 API
c = TestClient(server.Bearer(server.mcp.streamable_http_app()))
H = lambda t: {"Authorization": f"Bearer {t}"}
w = c.get("/api/events/wait", headers=H(tok_b), params={"seq": 10 ** 9, "timeout": 0}).json()
check("⑩ /api/events/wait에 limits.runs_day가 있다", w["limits"] == {"runs_day": 4, "auto_pick": 1} and w["paused"] is False)
s = c.get("/api/state", headers=H(tok_b)).json()
check("⑫ /api/state에 limits가 있다", s["limits"] == {"chain_max": 100, "runs_day": 4, "runaway_posts": 10, "thread_day_posts": 50, "auto_pick": 1, "first_gate": 1, "approve_need": 2, "approve_max": 0})
r = c.post("/api/call/room_limits_set", headers=H(tok_o), json={"chain_max": 5})
check("⑧ 화면 API: 프로젝트 토큰은 403 need=human", r.status_code == 403 and r.json().get("need") == "human")
r = c.post("/api/call/room_limits_set", headers=H(sess_o), json={"chain_max": 5})
check("⑧ 화면 API: 사람 세션은 통과", r.status_code == 200 and r.json()["chain_max"] == 5)
check("⑬ 화면 API: thread_chain", c.post("/api/call/thread_chain", headers=H(tok_b), json={"task": tid}).json()["chain_max"] == 5)
import asyncio
tools = {t.name for t in asyncio.run(server.mcp.list_tools())}
check("room_limits_* · thread_chain은 MCP 도구가 아니다", not tools & {"room_limits_set", "room_limits_get", "thread_chain"})

# 하루 상한(검토 1-A): 7분마다 주고받는 연쇄는 1시간 한도를 피하지만 24시간 50개에서 막힌다
later(24 * 60)
room.room_limits_set(HO, chain_max=10, runaway_posts=40)
for i in range(50):
    room.chat_post(B if i % 2 else RA, f"h{i}", task=tid)  # 50번째는 한도를 받는 B가 쓴다
    later(7)
err = fails(room.chat_post, B, "51번째", task=tid)
check("하루 상한: 7분 간격 연쇄가 1시간 한도(10)는 피하고 24시간 50개에서 거부된다",
      room.thread_chain(B, task=tid)["count"] < 10 and err and "24시간에 50개" in err)
dl = [e for e in events("thread_day_limit") if e["data"]["thread"] == {"task": tid}]
check("하루 상한: thread_day_limit 사건이 1개다", len(dl) == 1 and dl[0]["data"]["n"] == 50 and dl[0]["via"] == "system")
check("하루 상한: decide는 1개 통과한다", fails(room.chat_post, B, "@alice 정해 주세요", task=tid, kind="decide") is None
      and fails(room.chat_post, RB, "@alice 정해 주세요", task=tid, kind="decide"))
room.chat_post(HB, "사람 글", task=tid)
check("하루 상한: 사람 세션 글 1개로 풀린다", fails(room.chat_post, B, "다시", task=tid) is None)
check("0으로 다시 해제한다: 저장되고 연쇄 한도 대신 24시간 한도만 남는다", room.room_limits_set(HO, chain_max=0)["chain_max"] == 0
      and room.thread_chain(B, task=tid)["blocked"] is False)

# 리더 에이전트(owner + via agent)는 연쇄 · 24시간 한도를 받지 않는다(2026-11-23 사용자 결정). 팀원 에이전트는 그대로, 폭주 정지는 둘 다 받는다
later(61)
room.room_limits_set(HO, chain_max=0, thread_day_posts=50, runaway_posts=500)
t2 = room.task_create(HO, "리더 에이전트 일", "")["id"]
for i in range(60):
    room.chat_post(RA, f"r{i}", task=t2)
check("리더 에이전트: 같은 스레드에 연속 60개여도 24시간 한도로 막히지 않는다", fails(room.chat_post, RA, "61", task=t2) is None
      and room.thread_chain(RA, task=t2)["blocked"] is False and room.thread_chain(RA, task=t2)["day_count"] >= 50)
check("팀원 에이전트: 같은 스레드는 24시간 한도로 막힌다(유지)", room.thread_chain(B, task=t2)["blocked"] is True
      and "24시간" in (fails(room.chat_post, B, "x", task=t2) or ""))
later(11)  # 앞 글이 폭주 창(10분) 밖으로 나간다
room.room_limits_set(HO, chain_max=0, thread_day_posts=20, runaway_posts=500)
t_decide = room.task_create(HO, "결정 중복 검사", "")["id"]
room.chat_post(HO, "사람 글", task=t_decide)
room.chat_post(B, "@alice 정해 주세요", task=t_decide, kind="decide", peer="none")
for i in range(21):
    room.chat_post(RA, f"면제 글 {i}", task=t_decide)
err = fails(room.chat_post, B, "@alice 다시 정해 주세요", task=t_decide, kind="decide", peer="none")
check("면제 글이 조회 한도보다 많아도 이미 올린 decide를 다시 받지 않는다", err and "이미 decide" in err)
room.chat_post(HO, "사람이 다시 글을 쓴다", task=t_decide)
check("사람 글 뒤에는 decide를 다시 받는다", fails(room.chat_post, B, "@alice 새 결정", task=t_decide, kind="decide", peer="none") is None)
room.room_limits_set(HO, thread_day_posts=50)
later(11)
room.room_limits_set(HO, runaway_posts=10)
t3 = room.task_create(HO, "폭주 일", "")["id"]
for i in range(10):
    room.chat_post(RA, f"p{i}", task=t3)
check("리더 에이전트도 폭주 정지는 받는다", "폭주" in (fails(room.chat_post, RA, "11", task=t3) or "") and room.agent_paused("alice"))
room.agent_pause(HO, "alice", False)
room.room_limits_set(HO, runaway_posts=40)

# 프로젝트 전체 킬 스위치(A06): 사람 세션만, 모든 멤버를 멈추고 푼다
later(61)
for label, a in {"프로젝트 토큰": O, "에이전트 토큰": RA}.items():
    check(f"킬 스위치: {label}은 못 한다", fails(room.room_pause_all, a, True) == HUMAN_ONLY_MSG)
check("킬 스위치: 팀원 사람 세션은 못 한다", fails(room.room_pause_all, HB, True))
check("킬 스위치: paused는 bool이어야 한다", fails(room.room_pause_all, HO, "yes"))
check("킬 스위치: 사람 세션이 모두 멈춘다", room.room_pause_all(HO, True) == {"paused": True, "members": 2}
      and room.agent_paused("alice") and room.agent_paused("bob"))
check("킬 스위치: 모든 비세션 글이 거부되고 사람 세션 글은 통과한다",
      fails(room.chat_post, B, "x") and fails(room.chat_post, RA, "x") and fails(room.chat_post, HB, "사람") is None)
pa = events("room_pause_all")
check("킬 스위치: 사건 1개(via=session)", len(pa) == 1 and pa[0]["data"] == {"paused": True, "members": 2} and pa[0]["via"] == "session")
room.room_pause_all(HO, False)
check("킬 스위치: 풀면 다시 쓸 수 있다", fails(room.chat_post, B, "x") is None and fails(room.chat_post, RA, "x") is None)
check("킬 스위치: 화면 API에 있고 MCP 도구가 아니다", "room_pause_all" in server.API and "room_pause_all" not in tools)

# ⑪ 옛 프로젝트 DB(room_settings 없음)에서 켜도 동작한다
old = os.path.join(tmp, "old.db")
Room(old).init("zed")
with sqlite3.connect(old) as db:
    db.execute("DROP TABLE room_settings")
r2 = Room(old)
check("⑪ 옛 프로젝트 DB에서 켜면 기본값이다", r2.room_limits_get({"name": "zed", "role": "owner", "via": "room"}) == {"chain_max": 0, "runs_day": 0, "runaway_posts": 40, "thread_day_posts": 50, "auto_pick": 1, "first_gate": 1, "approve_need": 1, "approve_max": 0}
      and r2.wait_state("zed") == {"paused": False, "limits": {"runs_day": 0, "auto_pick": 1}})
print("모두 통과")
