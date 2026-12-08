"""K18 A20: 긴급 회전 명령(`python -m beot server rotate <이름>`)의 동작을 고정한다(M2 발견 11의 미확인). 팀원 앱의 자동 갱신은 하지 않는다(사용자 결정 U6 ①).
실행: python test_rotate.py"""
import _path  # noqa: F401
import contextlib
import io
import os
import tempfile

os.environ["ROOM_DB"] = os.path.join(tempfile.mkdtemp(), "room.db")

from _human import human
from beot import server
from beot.room import RoomError

room = server.room
tok_o = room.init("alice")
O, sess_o = human(room, "alice", token=True)
tok_ra = room.agent_token_create(O)["token"]
tok_b = room.admin_add("bob", "member")
B, sess_b = human(room, "bob", token=True)
tok_sc = room.section_token_create(room.auth(tok_b), "docs")["token"]


def rotate(name):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        server.main(["rotate", name])
    line = out.getvalue().strip()
    assert line.startswith(f"{name} 새 프로젝트 토큰"), line
    return line.rsplit(" ", 1)[1]


def dead(tok):
    try:
        room.auth(tok)
    except RoomError:
        return True
    return False


room.invite_create("bob", {"x": 1}, 1)
room.reset_code_create(O, "bob")
new_b = rotate("bob")
with room._db() as db:
    assert not db.execute("SELECT 1 FROM invites WHERE name='bob'").fetchone(), "안 쓴 초대 코드도 끊는다"
    assert db.execute("SELECT reset_hash FROM members WHERE name='bob'").fetchone()[0] is None, "재설정 코드도 끊는다"
assert new_b != tok_b and room.auth(new_b)["name"] == "bob", "새 토큰은 바로 쓴다"
assert dead(tok_b) and dead(sess_b) and dead(tok_sc), "옛 프로젝트 토큰 · 로그인 세션 · 추가 폴더 토큰은 모두 끊긴다"
assert not dead(tok_o) and not dead(tok_ra) and not dead(sess_o), "다른 멤버의 토큰은 그대로다"
ev = [e for e in room.events_since(O, 0) if e["kind"] == "member_rotate"][-1]
assert ev["actor"] == "admin" and ev["via"] == "admin" and new_b not in str(ev["data"]), "기록은 남되 토큰 값은 남지 않는다"

new_o = rotate("alice")  # 리더 회전: 에이전트 토큰도 끊고, 모두가 보는 알림 글을 남긴다
assert dead(tok_o) and dead(tok_ra) and dead(sess_o) and room.auth(new_o)["name"] == "alice"
assert "프로젝트 토큰이 재발급됐다" in room.chat_read(room.auth(new_b))[-1]["text"]

with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
    try:
        server.main(["rotate", "nobody"])
        raise AssertionError("없는 멤버는 오류여야 한다")
    except (RoomError, SystemExit):
        pass
print("test_rotate OK")
