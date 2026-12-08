"""1.2.4 묶음 B 입력 검증: B1 비밀값 이름 충돌 · B2 비문자열 action/tf_action. 실행: python tests\\test_input_124.py"""
import _path  # noqa: F401
import http.client
import json
import tempfile
import threading
import time
from pathlib import Path

from beot import app, join, orca_auto, start


def check(name, ok):
    assert ok, name
    print("ok -", name)


# B1: team-a 와 team_a 는 같은 환경 변수 이름이 된다 → 뒤에 만드는 쪽을 거부한다(비밀값을 덮어쓰지 않게)
class Run:
    returncode, stdout, stderr = 0, "켰다", ""


saved = {}
app.subprocess.run = lambda cmd, **kw: Run
app.start.persist_secret = lambda n, v: saved.__setitem__(n, v) or True
app.start.port_busy = lambda port=8780: False
app.start.room_running = lambda d: False
hh = Path(tempfile.mkdtemp())
c = app.Controller(Path(tempfile.mkdtemp()), host_home=hh)
c.domain, c.token, c.nick = "a.example.com", "ws_" + "a" * 32, "kim"
c._first_migrate = lambda name, confirm: None
check("첫 team-a는 만든다", c.do_room_new({"name": "team-a", "git": "local"}).get("ok"))
r = c.do_room_new({"name": "team_a", "git": "local"})
check("team_a는 비밀값 이름이 같아 거부 · 문구에 team-a", "team-a" in r.get("error", "") and not (hh / "team_a").exists())
check("거부해도 기존 비밀값은 그대로", saved == {} or all(v == c.token for v in saved.values()))
check("이름이 다르면 만든다", c.do_room_new({"name": "team-b", "git": "local"}).get("ok"))
check("secret_name 규칙은 그대로", start.secret_name("HOST_TOKEN", "team-a") == start.secret_name("HOST_TOKEN", "team_a"))

# B2: action이 문자열이 아니면 400 + 오류 JSON(연결이 끊기면 안 된다)
urls = []
home2 = Path(tempfile.mkdtemp()) / "app"
threading.Thread(target=app.serve, args=(home2, 30, urls.append), daemon=True).start()
for _ in range(50):
    if urls:
        break
    time.sleep(0.1)
port = int(urls[0].rsplit(":", 1)[1].rstrip("/"))


def req(body):
    h = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    h.request("POST", "/api", json.dumps(body))
    r = h.getresponse()
    return r.status, r.read().decode("utf-8")


g = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
g.request("GET", "/")
nonce = g.getresponse().read().decode("utf-8").split('NONCE="', 1)[1].split('"', 1)[0]
for bad in (5, [1], {"a": 1}, None, True):
    st, text = req({"action": bad, "nonce": nonce})
    check(f"action={bad!r} → 400 + error", st == 400 and "error" in json.loads(text))
check("정상 action은 그대로", req({"action": "state", "nonce": nonce})[0] == 200)
req({"action": "close", "nonce": nonce})

# B2b: tf_action 비문자열도 오류로 끝난다(깨지지 않는다)
root = Path(tempfile.mkdtemp())
(root / "host" / "trial").mkdir(parents=True)
(root / "host" / "trial" / "beot.config.json").write_text("{}", encoding="utf-8")
dest = root / "trial-owner"
(dest / ".git" / "beot").mkdir(parents=True)
(dest / ".git" / "beot" / "room.json").write_text("{}", encoding="utf-8")
t = app.Controller(root / "app", beot_home=root)
t._room_up = lambda b: ("trial", {})
t._helper_on = lambda dest: False
join.which = lambda exe: exe
orca_auto.invoke = lambda *a, **k: {}
t.orca_tf_enabled = True
for bad in (5, [1], {"a": 1}, None):
    r = t.call("orca_tf_set", {"name": "trial", "tf": "review", "tf_action": bad})
    check(f"tf_action={bad!r} → 오류 문구", "알 수 없는 동작" in r.get("error", ""))
print("OK")
