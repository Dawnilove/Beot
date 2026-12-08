"""B1 서버: 팀원별 사용량 보고(agent_usage) · /api/state의 usage 칸 · 보는 사람 · 정리. 서버 프로세스 없이 REST 경로까지 본다. 실행: python test_usage.py"""
import _path  # noqa: F401
import os
import tempfile
from datetime import datetime, timedelta

os.environ["ROOM_DB"] = os.path.join(tempfile.mkdtemp(), "room.db")  # server.py가 읽기 전에 정한다

from starlette.testclient import TestClient

from beot import server
from beot.room import RoomError
from _human import human

room = server.room
clock = [datetime(2026, 12, 2, 14, 20, 5)]
room.now = lambda: clock[0]
TODAY = clock[0].date()
D = lambda back=0: (TODAY - timedelta(days=back)).isoformat()  # noqa: E731

room.init("alice")
tok_b = room.admin_add("bob", "member")
tok_c = room.admin_add("carol", "member")
tok_oh = human(room, "alice", token=True)[1]
tok_bh = human(room, "bob", token=True)[1]
c =TestClient(server.Bearer(server.mcp.streamable_http_app()))
H = lambda t: {"Authorization": f"Bearer {t}"}  # noqa: E731
tok_a = c.post("/api/call/agent_token_create", headers=H(tok_oh), json={}).json()["token"]  # 리더 폴더의 에이전트 토큰


def check(name, ok):
    room._fail.clear()
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


def send(tok, **body):
    return c.post("/api/call/agent_usage", headers=H(tok), json=body)


def usage(tok):
    return c.get("/api/state", headers=H(tok)).json()["usage"]


def bad(**body):
    return send(tok_b, **body).status_code == 400


good = dict(period=D(5), mode="key", runs=12, usd=4.2)
r = send(tok_b, **good)
check("정상 값은 받는다", r.status_code == 200 and r.json() == {"ok": True})
check("period: 형식 · 날짜가 아닌 값 · 40일 밖 · 미래 · 글자 거부",
      all(bad(**{**good, "period": p}) for p in ("2026-13-40", "2026/12/01", D(41), (TODAY + timedelta(days=1)).isoformat(), "hello", 20261201, None, "2026-12-01 secret-token-abc")))
check("period: 40일 전 · 오늘은 받는다", not bad(**{**good, "period": D(40)}) and not bad(**{**good, "period": D(0)}))
check("mode: 낱말 3개 밖은 거부", all(bad(**{**good, "mode": m}) for m in ("API-KEY", "", None, 1, "key ")))
check("runs: 음수 · 큰 수 · 소수 · 글 · bool 거부", all(bad(**{**good, "runs": v}) for v in (-1, 100001, 1.5, "12", True, None, "ra_secret")))
check("runs: 0 · 100000은 받는다", not bad(**{**good, "runs": 0}) and not bad(**{**good, "runs": 100000}))
check("usd: key인데 음수 · 큰 수 · 글 · bool · null 거부", all(bad(**{**good, "usd": v}) for v in (-0.01, 100000.01, "4.2", True, None, 1e308)))
check("usd: key가 아니면 null만(수 · 글은 거부)", not bad(period=D(1), mode="sub", runs=3, usd=None) and bad(period=D(1), mode="sub", runs=3, usd=1.0)
      and bad(period=D(1), mode="other", runs=3, usd="x") and bad(period=D(1), mode="other", runs=3, usd=0))
check("모르는 칸(글)을 같이 보내면 거부", send(tok_b, **good, note="sk-abcdef").status_code in (400, 422, 500) and all("sk-abcdef" not in str(r) for r in usage(tok_oh)))

# 형식 밖 값이 행을 바꾸지 않았다 + 같은 (멤버, 기기)는 1행
send(tok_b, period=D(5), mode="key", runs=20, usd=4.239)
rows = [u for u in usage(tok_oh) if u["member"] == "bob"]
check("같은 (멤버, 기기)에 두 번 보내도 행 1개(덮어쓰기), usd는 소수 2자리", len(rows) == 1 and rows[0]["runs"] == 20 and rows[0]["usd"] == 4.24
      and rows[0]["device"] == "기본" and rows[0]["received"].startswith("2026-12-02T14:20:05"))
check("행의 꼴(설계 JSON): 칸 7개뿐", set(rows[0]) == {"member", "device", "period", "mode", "runs", "usd", "received"})

# 기기가 다르면 다른 행
tokd = room.device_token_create(human(room, "bob"), "laptop")["token"]
send(tokd, period=D(2), mode="sub", runs=8, usd=None)
rows = [u for u in usage(tok_oh) if u["member"] == "bob"]
check("다른 기기는 다른 행(구독 모드 usd null)", sorted(u["device"] for u in rows) == ["laptop", "기본"] and next(u for u in rows if u["device"] == "laptop")["usd"] is None)

# 보는 사람
send(tok_c, period=D(3), mode="key", runs=1, usd=0.5)
check("리더 사람 세션은 전원 값을 본다", {u["member"] for u in usage(tok_oh)} == {"bob", "carol"})
check("팀원(토큰 · 사람 세션)은 자기 행만 본다", {u["member"] for u in usage(tok_b)} == {"bob"} and {u["member"] for u in usage(tok_bh)} == {"bob"} and {u["member"] for u in usage(tok_c)} == {"carol"})
check("리더 폴더의 에이전트 토큰은 남의 값을 못 본다", usage(tok_a) == [])
check("리더 에이전트 토큰은 자기 이름으로 보낼 수 있고 자기 행만 본다", send(tok_a, period=D(1), mode="other", runs=2, usd=None).status_code == 200
      and {u["member"] for u in usage(tok_a)} == {"alice"} and {u["member"] for u in usage(tok_oh)} == {"alice", "bob", "carol"})

# 지난 주기
send(tok_c, period=D(31), mode="key", runs=1, usd=0.5)
check("31일 된 period는 아직 들어간다", any(u["member"] == "carol" for u in usage(tok_oh)))
clock[0] += timedelta(days=1)
check("31일을 넘긴 period는 usage 칸에서 빠진다", not any(u["member"] == "carol" for u in usage(tok_oh)) and any(u["member"] == "bob" for u in usage(tok_oh)))
clock[0] -= timedelta(days=1)

# 정리
room.admin_add("dave", "member")
tok_d = room.admin_add("erin", "member")
send(tok_d, period=D(1), mode="other", runs=1, usd=None)
check("보내기 전 erin 행이 있다", any(u["member"] == "erin" for u in usage(tok_oh)))
room.member_rename({"name": "erin", "role": "member", "via": "room"}, "erin2")
check("닉네임을 바꾸면 행이 따라간다", {u["member"] for u in usage(tok_oh) if u["member"].startswith("erin")} == {"erin2"})
room.device_token_revoke(human(room, "bob"), "laptop")
check("기기를 끊으면 그 기기 행만 지워진다", sorted(u["device"] for u in usage(tok_oh) if u["member"] == "bob") == ["기본"])
O = human(room, "alice")
with room._db() as db:
    db.execute("UPDATE members SET revoked=1 WHERE name IN ('carol','erin2')")  # 내보내기(토큰 폐기)만 흉내 낸다
check("내보낸 멤버의 행은 칸에서 빠진다", not any(u["member"] in ("carol", "erin2") for u in usage(tok_oh)))
room.member_delete(O, "erin2")
with room._db() as db:
    check("멤버를 지우면 usage 행이 지워진다", not db.execute("SELECT 1 FROM usage WHERE member='erin2'").fetchone())

# 서버 호출 이름
try:
    room.agent_usage({"name": "zed", "role": "viewer", "via": "room"}, D(1), "sub", 1)
    ok = False
except RoomError:
    ok = True
check("viewer는 보낼 수 없다", ok)
print("모두 통과")
