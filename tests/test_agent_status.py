"""도우미 한도 상태 agent_status · 앱 세션 행(S17b 4.7 · 2.4) 검사. 실행: python test_agent_status.py"""
import _path  # noqa: F401
import os
import tempfile
from datetime import datetime, timedelta, timezone

from beot import room as roommod

clock = [datetime(2026, 11, 17, 12, 0, 0)]
room = roommod.Room(os.path.join(tempfile.mkdtemp(), "room.db"), now=lambda: clock[0])


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


def bad(fn, *a, **k):
    try:
        fn(*a, **k)
    except roommod.RoomError as e:
        return str(e)
    return None


room.init("alice")
B = room.auth(room.admin_add("bob", "member"))
V = room.auth(room.admin_add("vic", "viewer"))
room.agent_touch("bob", "beot-join/1", client="beot-watch")
room.agent_touch("bob", "beot-join/1 app-claude", client="beot-watch")
local = clock[0].astimezone()
row = lambda app=None: next(a for a in room.agent_list(B) if a["member"] == "bob" and a["app"] == app)  # noqa: E731
notes = lambda: [e for e in room.events_since(B, 0) if e["kind"] == "chat" and "구독 한도" in str(e["data"])]  # noqa: E731

check("UA 끝 app-claude → app", row("claude")["app"] == "claude" and row()["app"] is None)
check("처음은 ok", row()["state"] == "ok" and row()["until"] is None)

until = (local + timedelta(hours=3)).isoformat()
room.agent_status(B, "quota", until)
check("quota + until이 agent_list에 보인다", row()["state"] == "quota" and row()["until"])
check("앱 세션 행은 바뀌지 않는다", row("claude")["state"] == "ok")
check("처음 quota만 알림 1개", len(notes()) == 1)
room.agent_status(B, "quota", (local + timedelta(hours=4)).isoformat())
check("이미 quota면 알림을 더 쓰지 않는다", len(notes()) == 1)

kst = (clock[0].astimezone(timezone(timedelta(hours=9))) + timedelta(hours=2)).isoformat()
room.agent_status(B, "quota", kst)
utc = datetime.fromisoformat(row()["until"])
check("+09:00 시각을 UTC로 저장해도 같은 순간", utc.utcoffset() == timedelta(0) and utc == datetime.fromisoformat(kst))

check("24시간 넘는 until 거부", bad(room.agent_status, B, "quota", (local + timedelta(hours=25)).isoformat()) == roommod.UNTIL_MSG)
check("시간대 없는 until 거부", bad(room.agent_status, B, "quota", (clock[0] + timedelta(hours=1)).isoformat()) == roommod.UNTIL_MSG)
check("지난 until 거부", bad(room.agent_status, B, "quota", (local - timedelta(minutes=1)).isoformat()) == roommod.UNTIL_MSG)
check("모르는 state 거부", bad(room.agent_status, B, "sleep") is not None)
check("viewer 거부", bad(room.agent_status, V, "ok") is not None)

clock[0] += timedelta(hours=3)
check("until이 지나면 ok", row()["state"] == "ok" and row()["until"] is None)
room.agent_status(B, "quota", (clock[0].astimezone() + timedelta(hours=1)).isoformat())
check("풀린 뒤 다시 quota면 알림 1개 더", len(notes()) == 2)
room.agent_status(B, "ok")
check("ok로 되돌리면 until이 없다", row()["state"] == "ok")

clock[0] += timedelta(minutes=10)
room.agent_touch("bob", "beot-join/1 app-claude", client="beot-watch", tool="x")
clock[0] += timedelta(minutes=20)
check("앱 행은 35분 안이면 online", row("claude")["online"] is True)
check("도우미 행은 5분이 지나면 꺼짐", row()["online"] is False)
clock[0] += timedelta(minutes=16)
check("앱 행도 35분이 지나면 꺼짐", row("claude")["online"] is False)
# 리더 도우미의 종류: UA 끝 helper-<종류>. 화면은 켜진 리더 도우미가 codex일 때만 1차 검토 안내를 보인다
room.agent_touch("alice", "beot-join/1 helper-codex", client="beot-watch")
check("UA 끝 helper-codex → helper", [a["helper"] for a in room.agent_list(B) if a["member"] == "alice"] == ["codex"] and row()["helper"] is None)
from _js import ui_source  # noqa: E402
js = ui_source()
check("화면: 1차 검토 · 보호 경로 칸과 승인 칸에 Codex 안내(리더 도우미가 Codex일 때만)",
      'a.helper === "codex"' in js and "...(leaderCodex() ? [{ type: \"note\", label: CODEX_FIRST }]" in js
      and '(r.first ? r.first.model === "Codex" : leaderCodex()) ? el(' in js  # 1차 통과가 있으면 그 기록만 본다(Claude 통과에 Codex 안내를 붙이지 않는다)
      and "Codex 리더 에이전트의 1차 검토는 모델 · 노력이 고정되지 않은 약한 검토다" in js)
print("모두 통과")
