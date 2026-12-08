"""프로젝트마다 로컬 포트(설계_방여러개 S1): 포트 읽기·배정·검사·프로젝트별 켜짐 판정. 실제 서버를 켜지 않는다. 실행: python tests\\test_ports.py"""
import _path  # noqa: F401
import json
import tempfile
from pathlib import Path

from beot import start


def check(name, ok):
    if not ok:
        raise SystemExit("FAIL " + name)
    print("PASS " + name)


def room(home, name, **extra):
    d = Path(home) / name
    d.mkdir(parents=True)
    (d / start.CONFIG).write_text(json.dumps({"room": name, "owner": "alice", "git": "local", **extra}), encoding="utf-8")
    return d


home = tempfile.mkdtemp()
real_busy = start.port_busy
busy = set()
start.port_busy = lambda port=start.PORT: port in busy

check("설정에 port가 없으면 8780(옛 프로젝트)", start.room_port({}) == 8780 and start.dir_port(Path(home) / "없음") == 8780)
a = room(home, "a")
check("옛 프로젝트(port 없음)는 8780으로 읽는다", start.dir_port(a) == 8780)
check("새 프로젝트는 쓰는 번호와 겹치지 않는 가장 작은 번호", start.alloc_port(home) == 8781)
room(home, "b", port=8781)
check("다음 새 프로젝트는 8782", start.alloc_port(home) == 8782)
check("자기 프로젝트는 세지 않는다(옛 프로젝트가 닫혔다 다시 만들어도 8780)", start.alloc_port(home, own="a") == 8780)
busy.add(8782)
check("지금 열려 있는 번호는 건너뛴다", start.alloc_port(home) == 8783)
busy.clear()

# 프로젝트별 켜짐: 같은 PC에서 두 프로젝트가 각자 포트로 켜져 있다
start._proc_name = lambda pid: "beot-cli.exe"
(a / start.PIDFILE).write_text("1")
b = Path(home) / "b"
(b / start.PIDFILE).write_text("2")
busy.add(8781)
check("프로젝트 a는 꺼져 있고(8780 닫힘) 프로젝트 b만 켜져 있다", not start.room_running(a) and start.room_running(b))
busy.add(8780)
check("두 프로젝트가 각자 포트로 함께 켜져 있다", start.room_running(a) and start.room_running(b))
busy.discard(8781)
check("b가 꺼지면 a는 그대로 켜져 있다", start.room_running(a) and not start.room_running(b))

check("켜려는 프로젝트의 포트: 설정이 있으면 그 프로젝트, 새 프로젝트(설정 없음)는 None", start.target_port(home, "b") == 8781 and start.target_port(home, "new") is None)
check("프로젝트가 여럿인데 고르지 않으면 None(프로젝트를 고르라고 안내받는다)", start.target_port(home, None) is None)
check("공개 주소가 없는 프로젝트의 주소는 그 프로젝트의 포트", start.public_url({"port": 8785}) == "http://127.0.0.1:8785" and start.public_url({}) == "http://127.0.0.1:8780")

ok = {"room": "r", "owner": "alice", "git": "local"}
check("검사: 8780~8799 정수만", not start.validate({**ok, "port": 8799}) and not start.validate(ok)
      and start.validate({**ok, "port": 8800}) and start.validate({**ok, "port": 80}) and start.validate({**ok, "port": "8781"}) and start.validate({**ok, "port": True}))

# 20개가 다 차면 안내하고 멈춘다
full = tempfile.mkdtemp()
for i, p in enumerate(range(8780, 8800)):
    room(full, f"r{i}", port=p)
try:
    start.alloc_port(full)
    raise SystemExit("FAIL 20개 초과는 막아야 한다")
except SystemExit as e:
    check("프로젝트 20개가 차면 안내하고 멈춘다", "20개" in str(e))

# 서버 명령에 그 프로젝트의 포트가 들어간다
steps = start.plan({**ok, "port": 8783}, {}, Path(home) / "b", init_needed=False)
check("프로젝트 서버는 그 프로젝트의 포트로 켠다", steps[-1][1][-2:] == ["--port", "8783"])
# 서버장 Worker: 옛 Worker(rev 2)에는 8780이 아닌 프로젝트를 만들지 않고, 새 Worker에는 port를 보낸다
calls = []


def fake_http(rev):
    def f(method, url, token=None, body=None):
        calls.append((method, url.split("/", 3)[3], body))
        if url.endswith("/api/version"):
            return 200, {"latest": None, "rev": rev}
        if method == "POST" and url.endswith("/api/rooms"):
            return 200, {"code": "amber-river-moss-123", "host": "r-0123456789.beot.space", "tunnel_token": "TUN"}
        if url.endswith("/tunnel-token"):
            return 200, {"tunnel_token": "TUN"}
        if method == "GET":
            return 200, {"host": "r-0123456789.beot.space"}
        return 200, {"ok": True}
    return f


real_http = start.worker_http
cfg = {**ok, "server": "beot.space"}
start.worker_http = fake_http(2)
for port in (None, 8782):
    calls.clear()
    c = {**cfg, **({"port": port} if port else {})}
    try:
        start.create_room(c, "bh_x")
        created = True
    except SystemExit as e:
        created = "입구 업데이트" in str(e)
    check(f"옛 Worker: 포트 {port or 8780}" + (" 프로젝트는 만든다(옛 방식 그대로)" if not port else " 프로젝트는 만들지 않고 서버 업데이트를 안내한다"), created is True and (bool(port) != any(m == "POST" for m, _, _ in calls)))
start.worker_http = fake_http(3)
calls.clear()
start.create_room({**cfg, "port": 8782}, "bh_x")
check("새 Worker: 프로젝트를 만들 때 port를 보낸다", ("POST", "api/rooms", {"name": "r", "port": 8782}) in calls)
calls.clear()
start.create_room(cfg, "bh_x")
check("포트 8780이면 port를 보내지 않는다(옛 요청과 같다)", ("POST", "api/rooms", {"name": "r"}) in calls)
calls.clear()
start.adopt_room({**cfg, "port": 8782}, "bh_x", "amber-river-moss-123")
check("웹에서 만든 프로젝트를 8782로 켜면 터널을 그 포트로 옮긴다", ("POST", "api/rooms/amber-river-moss-123/port", {"port": 8782}) in calls)
calls.clear()
start.adopt_room(cfg, "bh_x", "amber-river-moss-123")
check("8780이면 옮기지 않는다", not any(u.endswith("/port") for _, u, _ in calls))
start.worker_http = real_http
start.port_busy = real_busy
print("ALL PASS")
