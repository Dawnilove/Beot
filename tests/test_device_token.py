"""S17a 묶음 10 (h): 기기별 토큰(rd_). 서버 프로세스 없이 시험한다. 실행: python test_device_token.py"""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)
import os
import sqlite3
import tempfile

from beot.room import DEVICE_MAX, Room, RoomError
from _human import human

tmp = tempfile.mkdtemp()


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


def err(fn, *a, **k):
    try:
        fn(*a, **k)
    except RoomError as e:
        return str(e)
    return None


room = Room(os.path.join(tmp, "room.db"))
tok_o = room.init("alice")
tok_b = room.admin_add("bob", "member")
O, B = room.auth(tok_o), room.auth(tok_b)
HO, HB = human(room, "alice"), human(room, "bob")

check("옛 프로젝트 토큰은 '기본' 기기다", B["device"] == "기본" and B["via"] == "room")
check("만들기는 사람 세션만", "사람" in (err(room.device_token_create, B, "pc2") or ""))
check("기기 이름 형식 · 예약 이름 거부", err(room.device_token_create, HB, "a b") and err(room.device_token_create, HB, "기본") and err(room.device_token_create, HB, "x" * 25))

t1 = room.device_token_create(HB, "노트북")["token"]
t2 = room.device_token_create(HB, "pc2")["token"]
A1 = room.auth(t1)
check("rd_ 행위자는 via=room, 기기 이름을 가진다", t1.startswith("rd_") and A1["via"] == "room" and A1["device"] == "노트북" and A1["name"] == "bob")

t1b = room.device_token_create(HB, "노트북")["token"]
check("같은 이름은 그 기기만 교체", err(room.auth, t1) and room.auth(t1b)["device"] == "노트북" and room.auth(t2)["device"] == "pc2")

room.device_token_revoke(HB, "pc2")
check("끊으면 그 기기만 401, 다른 기기 · 기본은 그대로", err(room.auth, t2) and room.auth(t1b) and room.auth(tok_b))
check("기본은 끊지 못한다", err(room.device_token_revoke, HB, "기본"))
check("남의 기기는 리더만 끊는다", err(room.device_token_revoke, HB, "노트북", member="alice"))
room.device_token_create(HB, "pc3")
room.device_token_revoke(HO, "pc3", member="bob")
check("리더는 남의 기기를 끊는다 · 목록은 본인(리더는 모두)",
      [d["device"] for d in room.device_list(B)] == ["노트북"] and {d["member"] for d in room.device_list(O)} == {"bob"}
      and room.device_list(room.auth(room.device_token_create(HO, "o1")["token"]))[0]["member"] == "alice")

for i in range(DEVICE_MAX - 1):
    room.device_token_create(HB, f"d{i}")
check(f"기기는 {DEVICE_MAX}개까지", "까지" in (err(room.device_token_create, HB, "넘침") or "") and room.device_token_create(HB, "d0"))

# 같은 UA 두 기기가 agent_list에 2행
room.agent_touch("bob", "claude-cli/1.0", client="beot-watch", device="노트북")
room.agent_touch("bob", "claude-cli/1.0", client="beot-watch", device="기본")
rows = [a for a in room.agent_list(O) if a["member"] == "bob"]
check("같은 UA 두 기기가 agent_list에 2행", sorted(a["device"] for a in rows) == ["기본", "노트북"])

new = room.rotate("bob", by=HB)
check("rotate가 모든 기기를 끊는다", err(room.auth, t1b) and room.device_list(O) == [d for d in room.device_list(O) if d["member"] == "alice"] and room.auth(new))

# 옛 DB(agent_seen 열쇠가 (멤버, UA))를 열면 기기 '기본'으로 옮겨진다
old = os.path.join(tmp, "old.db")
con = sqlite3.connect(old)
con.execute("CREATE TABLE agent_seen(member TEXT NOT NULL, ua TEXT NOT NULL, client TEXT, version TEXT, first_seen TEXT NOT NULL, last_seen TEXT NOT NULL, last_tool TEXT, PRIMARY KEY(member, ua))")
con.execute("INSERT INTO agent_seen VALUES('bob','x/1',NULL,NULL,'2026-01-01','2026-01-01',NULL)")
con.commit()
con.close()
r2 = Room(old)
con = sqlite3.connect(old)
check("옛 agent_seen이 기기 '기본'으로 옮겨진다", con.execute("SELECT member, device, ua FROM agent_seen").fetchall() == [("bob", "기본", "x/1")]
      and not con.execute("SELECT 1 FROM sqlite_master WHERE name='agent_seen_old'").fetchone())
con.close()

# 묶음 11: local git 방식은 기기마다 git 토큰을 따로 만든다(멤버 토큰 · 다른 기기는 그대로)
from beot.local_client import Local
lg = Local(os.path.join(tmp, "git"), os.path.join(tmp, "git.json"))
g0 = lg.ensure_member("bob")
g1, g2 = lg.device_token("bob", "노트북"), lg.device_token("bob", "pc2")
check("기기 git 토큰은 멤버 토큰과 따로 통과한다", lg.verify_token("bob", g0) and lg.verify_token("bob", g1) and lg.verify_token("bob", g2)
      and not lg.verify_token("alice", g1) and not lg.verify_token("bob", "x"))
lg.device_drop("bob", "pc2")
check("기기를 끊으면 그 git 토큰만 끊긴다", lg.verify_token("bob", g0) and lg.verify_token("bob", g1) and not lg.verify_token("bob", g2))
lg.remove_member("bob")
check("멤버를 지우면 기기 git 토큰도 끊긴다", not lg.verify_token("bob", g0) and not lg.verify_token("bob", g1))
print("모두 통과")
