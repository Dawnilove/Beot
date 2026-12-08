"""1회용 로그인 표(설계 S17b-T T-5): 발급은 인증한 토큰만, 1번 · 60초, 발급한 토큰 그대로(사람 세션으로 승격하지 않는다). 실행: python test_login_ticket.py"""
import _path  # noqa: F401
import os
import tempfile
from urllib.parse import parse_qs

os.environ["ROOM_DB"] = os.path.join(tempfile.mkdtemp(), "room.db")  # server.py가 읽기 전에 정한다

from starlette.testclient import TestClient  # noqa: E402

from beot import server, server_auth  # noqa: E402
from _human import human  # noqa: E402

tok_o = server.room.init("alice")
tok_b = server.room.admin_add("bob", "member")
tok_bh = human(server.room, "bob", token=True)[1]
c = TestClient(server.Bearer(server.mcp.streamable_http_app()))
H = lambda t: {"Authorization": f"Bearer {t}"}  # noqa: E731


def new(tok):
    return c.post("/api/login/ticket_new", headers=H(tok), json={})


def use(t, q=""):
    r = c.get(f"/ui/k/{t}{q}", follow_redirects=False)
    loc = r.headers.get("location", "")
    return r.status_code, loc, {k: v[0] for k, v in parse_qs(loc.partition("#")[2]).items()}


assert new("nope").status_code == 401 and c.post("/api/login/ticket_new", json={}).status_code == 401, "토큰 없이는 표를 받지 못한다"
r = new(tok_b)
t = r.json()["ticket"]
assert r.status_code == 200 and t.startswith("lt_") and len(t) == 35 and r.headers["cache-control"] == "no-store"
st, loc, h = use(t, "?v=members&back=http%3A%2F%2F127.0.0.1%3A5555%2F")
assert st == 302 and loc.startswith("/ui#") and h == {"t": tok_b, "v": "members", "back": "http://127.0.0.1:5555/"}, (loc, h)
assert server.room.auth(h["t"])["via"] == "room", "프로젝트 토큰으로 받은 표는 프로젝트 토큰을 준다(사람 세션이 아니다)"
assert use(t)[1] == "/ui", "1번만 쓴다"
assert use("lt_" + "0" * 32)[1] == "/ui" and use("x")[1] == "/ui", "틀린 표는 로그인 화면"
t2 = new(tok_bh).json()["ticket"]
_s, _l, h2 = use(t2, "?back=https%3A%2F%2Fevil.example%2F&v=BAD")
assert h2 == {"t": tok_bh}, "사람 세션으로 받은 표는 그 세션. back · v는 믿는 꼴만"
t3 = new(tok_o).json()["ticket"]
server_auth._tickets[t3] = (server_auth._tickets[t3][0], 0)  # 60초가 지났다
assert use(t3)[1] == "/ui", "지난 표는 쓰지 못한다"
assert t3 not in server_auth._tickets
new(tok_o)
assert len(server_auth._tickets) == 1, "새로 받을 때 지난 표는 지운다"
print("OK test_login_ticket")
