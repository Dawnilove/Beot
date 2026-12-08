"""M0a-1 토큰 종류 기록 검사. 실행: python test_token_kind.py"""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)
import os
import sqlite3
import tempfile

from beot.room import Room

path = os.path.join(tempfile.mkdtemp(), "room.db")
room = Room(path)
tok_o = room.init("alice")
room.admin_set_password("alice", "human-test-pw")
sess = room.login("alice", "human-test-pw")["token"]
agent = room.agent_token_create(room.auth(sess))["token"]
section = room.section_token_create(room.auth(sess), "docs")["token"]
BH = "bh_" + "0" * 32
room.host_check = lambda t: True  # 리더 열쇠를 서버장 확인 없이 들인다(시험용)


def last_via():
    with sqlite3.connect(path) as db:
        return db.execute("SELECT via FROM events ORDER BY seq DESC LIMIT 1").fetchone()[0]


for tok, via in ((sess, "session"), (tok_o, "room"), (agent, "agent"), (section, "section"), (BH, "host")):
    actor = room.auth(tok)
    assert actor["via"] == via, (via, actor)
    room.chat_post(actor, f"{via} 글")
    assert last_via() == via, f"{via}의 글은 via={via}로 기록된다"

room.admin_add("bob", "member")
assert last_via() == "admin", "관리 명령은 admin으로 기록된다"

try:
    with room._db() as db:
        room._log(db, "admin", "x")
    raise SystemExit("문자열 행위자에 via가 없으면 거부해야 한다")
except ValueError:
    pass

with sqlite3.connect(path) as db:
    assert db.execute("SELECT COUNT(*) FROM events WHERE via IS NULL").fetchone()[0] == 0, "via가 빈 줄이 없다"
assert all("via" in e for e in room.events_since(room.auth(sess), 0)), "events_since가 via를 준다"

# 옛 DB: events에 via 칸이 없어도 열면 생긴다
old = os.path.join(tempfile.mkdtemp(), "old.db")
with sqlite3.connect(old) as db:
    db.execute("CREATE TABLE events(seq INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, actor TEXT, kind TEXT, data TEXT)")
Room(old)
with sqlite3.connect(old) as db:
    assert "via" in {r[1] for r in db.execute("PRAGMA table_info(events)")}, "옛 DB에 via 칸을 더한다"

# 중심 흐름(M0a-16): 초대 코드 + 첫 비밀번호 → 사람 세션 → 그 세션의 글은 via=session, 첫 비밀번호 기록은 via=none
code = room.invite_create("bob", {"room_token": "x"})
bob = room.auth(room.invite_redeem(code, "1.1.1.1", password="bob-first-1")["session"])
with sqlite3.connect(path) as db:
    assert db.execute("SELECT via FROM events WHERE kind='password_set' ORDER BY seq DESC LIMIT 1").fetchone()[0] == "none"
room.chat_post(bob, "입장했다")
assert bob["via"] == "session" and last_via() == "session", "입장 직후의 사람 세션은 session으로 기록된다"

print("OK: 토큰 종류 기록 검사 통과")
