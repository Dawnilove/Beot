"""닫힌 프로젝트를 다시 만들 때 옛 공개 주소를 다시 쓰는가(H3). 입구(Worker)는 가짜 worker_http로 대신한다. 실행: python tests\\test_reuse_host.py"""
import _path  # noqa: F401
import contextlib
import io
import json
import tempfile
from pathlib import Path

from beot import app, owner, start


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


OLD = "r-5466b661a6.beot.space"
calls, W = [], {"rev": 4, "sub_status": 200}


def fake_http(method, url, token=None, body=None):
    calls.append((method, url.split("beot.space", 1)[1], body))
    if url.endswith("/api/version"):
        return 200, {"latest": None, "rev": W["rev"]}
    if method == "POST" and url.endswith("/api/rooms"):
        if "sub" in body and W["rev"] >= 4:  # 옛 입구는 sub를 모르고 무시한다
            return (200, {"code": "amber-river-moss-124", "host": body["sub"] + ".beot.space", "tunnel_token": "TUN"}) if W["sub_status"] == 200 else (W["sub_status"], {"error": "이 주소를 다시 쓸 허락이 없다"})
        if W.get("rand_status", 200) != 200:
            return W["rand_status"], {"error": "가짜 무작위 실패"}
        return 200, {"code": "amber-river-moss-125", "host": "r-395122d45e.beot.space", "tunnel_token": "TUN"}
    return 200, {"closed": True, "warnings": []}


start.worker_http = fake_http
cfg = {"room": "Project_Nova", "owner": "alice", "git": "local", "server": "beot.space", "tunnel": True, "public_host": OLD, "room_code": "amber-river-moss-123"}
home = Path(tempfile.mkdtemp())
cfg_path = home / "Project_Nova" / start.CONFIG
cfg_path.parent.mkdir()
with contextlib.redirect_stdout(io.StringIO()):
    start.close_room(dict(cfg), "bh_x", cfg_path)
closed = json.loads(cfg_path.read_text(encoding="utf-8"))
check("닫을 때 옛 공개 주소를 last_public_host로 남기고 프로젝트 정보는 뺀다", closed["last_public_host"] == OLD and not {"public_host", "room_code", "tunnel"} & set(closed) and not start.validate(closed))


def create(c, want=None):
    calls.clear()
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        new, _tok = start.create_room(c, "bh_x", want)
    return new, out.getvalue()


new, out = create(closed)
check("다시 만들 때 옛 주소의 sub를 보내고 같은 주소가 된다", ("POST", "/api/rooms", {"name": "Project_Nova", "sub": "r-5466b661a6"}) in calls
      and new["public_host"] == OLD and "다시 썼다" in out)
W["sub_status"] = 403
new, out = create(closed)
check("입구가 거부하면 무작위 주소로 만들고 [토큰 등록]을 분명히 알린다", new["public_host"] == "r-395122d45e.beot.space"
      and calls[-1] == ("POST", "/api/rooms", {"name": "Project_Nova"}) and "다시 쓰지 못해" in out and "[토큰 등록]" in out and "허락이 없다" in out)
W["sub_status"] = 409
new, out = create(closed)
check("쓰이는 중(409)도 무작위 주소로 만들고 알린다", new["public_host"] == "r-395122d45e.beot.space" and "다시 쓰지 못해" in out)
for st in (502, 503, 429, 401):  # F4 · F7: 일시 오류 · 리더 토큰 오류면 무작위로 넘어가지 않고 멈춘다
    W["sub_status"] = st
    try:
        new, out = create(closed)
        ok, msg = False, out
    except SystemExit as e:
        ok, msg = True, str(e)
    check(f"F4 입구 {st}: 새 주소를 만들지 않고 이유와 함께 멈춘다(새 주소 안내 없음)", ok and len(calls) == 1 and "만들지 않았다" in msg
          and ("잠시 뒤 다시 켠다" in msg) == (st != 401) and "새 주소가 나왔다" not in msg)
W["sub_status"], W["rand_status"] = 403, 409
out = io.StringIO()
try:
    with contextlib.redirect_stdout(out):
        start.create_room(closed, "bh_x")
    ok = False
except SystemExit:
    ok = True
check("F7 거부(403) 뒤 무작위 만들기도 실패하면 '새 주소가 나왔다'를 보이지 않는다", ok and "새 주소가 나왔다" not in out.getvalue())
W["rand_status"] = 200
W["sub_status"], W["rev"] = 200, 3
new, out = create(closed)
check("옛 입구(rev 3)는 sub를 무시한다: 그 무작위 주소를 쓰고(두 번 만들지 않는다) 안내", len(calls) == 1 and new["public_host"] == "r-395122d45e.beot.space" and "옛 버전" in out)
W["rev"] = 4
new, out = create({**closed, "last_public_host": None}, want="r-0123456789.beot.space")
check("--reuse-host(want)가 있으면 그 주소를 보낸다", new["public_host"] == "r-0123456789.beot.space")
new, out = create({k: v for k, v in closed.items() if k != "last_public_host"})
check("옛 주소가 없으면 지금처럼(sub 없이)",calls == [("POST", "/api/rooms", {"name": "Project_Nova"})] and out == "")
start.read_secret = lambda n: "bh_x"  # 리더 열쇠가 있는 것처럼(값은 가짜)
for args in (["--reuse-host", "r-5466b661a6.other.space"], ["--reuse-host", "bad"], ["--reuse-host", OLD, "--code", "amber-river-moss-123"]):
    try:
        start.main(["--home", str(home), "--room", "Project_Nova", "--dry-run", *args])
        ok = False
    except SystemExit as e:
        ok = "--reuse-host는" in str(e)
    check(f"start --reuse-host 거부: {' '.join(args[1:])}", ok)
check("주소 꼴 검사: r-<16진수 10자>.<이 입구>만",start.reuse_sub(OLD, "beot.space") == "r-5466b661a6"
      and not any(start.reuse_sub(h, "beot.space") for h in ("r-5466b661a6.other.space", "r-5466B661A6.beot.space", "r-546.beot.space", "x.r-5466b661a6.beot.space", "", None)))

# 앱: 다시 켠 결과에 맞는 안내
c = app.Controller(home / "app")
c.host_home = home
c._helpers = lambda: {}
for now, want in ((OLD, start.REUSED_NOTE), ("r-395122d45e.beot.space", "다시 쓰지 못해")):
    c._cli = lambda *a, now=now, **k: (cfg_path.write_text(json.dumps({**closed, "public_host": now}), encoding="utf-8"), {"ok": True, "log": "켰다"})[1]
    c._room = lambda b: (b["name"], closed)
    check(f"앱 안내: 다시 켠 주소 {now[:12]} → {want[:12]}", want in c.do_room_start({"name": "Project_Nova"})["note"])
c._cli = lambda *a, **k: {"error": "입구 일시 오류(502: x). 잠시 뒤 다시 켠다. 옛 주소 …를 다시 쓰지 못했고 새 주소는 만들지 않았다"}
r = c.do_room_start({"name": "Project_Nova"})
check("앱 [켜기]: 입구 일시 오류면 오류만 보이고 '새 주소' 안내가 없다", "잠시 뒤" in r.get("error", "") and "note" not in r)

# 서버장 명령: reserve-host
sent = []
owner.pick_domain = lambda h, d: "beot.space"
owner.admin_token = lambda d, create=False: ("ADMIN-FAKE", False)
owner.token_notice = lambda c: None
owner.worker_call = lambda d, adm, m, p, b=None: (sent.append((m, p, b)), {"ok": True})[1]
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    owner.main(["--home", str(home / "owner"), "reserve-host", "--leader", "alice", "--host", OLD])
check("reserve-host: 관리 경로에 리더 · sub를 보내고 관리 토큰은 출력하지 않는다", sent == [("POST", "/api/admin/reserve-sub", {"leader": "alice", "sub": "r-5466b661a6"})]
      and "ADMIN-FAKE" not in buf.getvalue() and "--reuse-host" in buf.getvalue())
for bad in (["--leader", "alice", "--host", "r-5466b661a6.other.space"], ["--leader", "bad name", "--host", OLD]):
    try:
        owner.main(["--home", str(home / "owner"), "reserve-host", *bad])
        ok = False
    except SystemExit as e:
        ok = "꼴이다" in str(e)
    check(f"reserve-host 거부: {bad[1]} {bad[3]}", ok and len(sent) == 1)
owner.worker_call = lambda d, adm, m, p, b=None: (sent.append((m, p, b)), {"ok": True, "replaced": "bob"})[1]
err = io.StringIO()
with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
    owner.main(["--home", str(home / "owner"), "reserve-host", "--leader", "alice", "--host", OLD, "--force"])
check("reserve-host --force: force를 보내고 앞 리더를 경고한다", sent[-1] == ("POST", "/api/admin/reserve-sub", {"leader": "alice", "sub": "r-5466b661a6", "force": True})
      and "경고" in err.getvalue() and "bob" in err.getvalue())
print("OK")
