"""owner.py 시험(가짜 Cloudflare·가짜 Worker). 실행: python test_owner.py  (네트워크·실제 환경 변수를 쓰지 않는다)"""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)
import contextlib
import io
import json
import re
import tempfile
from pathlib import Path

from beot import owner

SECRET_CF = "cf-secret-" + "C" * 30
DOMAIN = "beot.space"
calls, env = [], {"CLOUDFLARE_API_TOKEN": SECRET_CF}
cloud = {"workers_subdomain": "beot", "zone_active": True, "dns": [{"id": "d1", "name": "www.beot.space"}], "routes": [], "worker": None, "tunnels": [],
         "uploads": [], "schedules": None, "sub_put": None}
worker_hosts = []


def j(result):
    return 200, {"success": True, "result": result}


def fake_http(method, url, headers=None, data=None, timeout=60):
    headers = headers or {}
    calls.append((method, url, headers, data))
    path = url.replace(owner.CF, "")
    if url.startswith(owner.CF):
        assert headers.get("Authorization") == "Bearer " + SECRET_CF
        if path == "/user/tokens/verify":
            return j({"status": "active"})
        if path.startswith("/zones?name="):
            return j([{"id": "Z1", "status": "active" if cloud["zone_active"] else "pending", "account": {"id": "A1"}}])
        if path == "/accounts/A1/workers/subdomain":
            if method == "PUT":
                cloud["workers_subdomain"] = json.loads(data)["subdomain"]; return j({})
            return (j({"subdomain": cloud["workers_subdomain"]}) if cloud["workers_subdomain"] else (404, {"success": False, "errors": []}))
        if path == f"/accounts/A1/workers/scripts/{owner.WORKER}" and method == "PUT":
            if cloud.get("class_exists") and b'"migrations"' in data:  # 설치 기록 없는 PC가 이미 있는 Worker에 다시 올릴 때
                return 400, {"success": False, "errors": [{"code": 10079, "message": "Actor migration tag precondition failed"}]}
            if cloud.get("worker_deleted") and b'"migrations"' not in data:  # Worker를 지웠는데 이 PC의 설치 기록은 남아 있을 때
                return 400, {"success": False, "errors": [{"code": 10061, "message": "Cannot create binding for class 'Registry' because it is not currently configured to implement Durable Objects"}]}
            cloud["uploads"].append(data.decode()); cloud["worker"] = True; return j({})
        if path.endswith("/schedules"):
            cloud["schedules"] = json.loads(data); return j({})
        if path.startswith("/zones/Z1/dns_records?name="):
            return j([r for r in cloud["dns"] if r["name"] == path.split("=")[1]])
        if path == "/zones/Z1/dns_records" and method == "POST":
            b = json.loads(data); assert b["proxied"]; cloud["dns"].append({"id": "d" + str(len(cloud["dns"]) + 1), "name": b["name"]}); return j({})
        if path == "/zones/Z1/dns_records" and method == "GET":
            return j(list(cloud["dns"]))
        if path.startswith("/zones/Z1/dns_records/") and method == "DELETE":
            cloud["dns"] = [r for r in cloud["dns"] if r["id"] != path.split("/")[-1]]; return j({})
        if path == "/zones/Z1/workers/routes" and method == "GET":
            return j(list(cloud["routes"]))
        if path == "/zones/Z1/workers/routes" and method == "POST":
            b = json.loads(data); cloud["routes"].append({"id": "r" + str(len(cloud["routes"]) + 1), **b}); return j({})
        if path.startswith("/zones/Z1/workers/routes/") and method == "DELETE":
            cloud["routes"] = [r for r in cloud["routes"] if r["id"] != path.split("/")[-1]]; return j({})
        if path == "/accounts/A1/cfd_tunnel?is_deleted=false":
            return j(list(cloud["tunnels"]))
        if "/cfd_tunnel/" in path and method == "DELETE":
            if not path.endswith("/connections"):
                cloud["tunnels"] = [t for t in cloud["tunnels"] if t["id"] != path.split("/")[-1]]
            return j({})
        if path.startswith(f"/accounts/A1/workers/scripts/{owner.WORKER}?force=true") and method == "DELETE":
            cloud["worker"] = None; return j({})
        raise AssertionError(f"예상 밖 Cloudflare 호출 {method} {path}")
    # 서버장 Worker
    if url == f"https://{DOMAIN}/":
        return 200, "<html>벗</html>"
    assert headers.get("Authorization", "").startswith("Bearer adm_"), "관리 호출에는 서버장 토큰이 있다"
    if url.endswith("/api/admin/hosts") and method == "POST":
        b = json.loads(data); worker_hosts.append({"name": b["name"], "max_rooms": b["max_rooms"], "rooms": 0, "revoked": False})
        return 200, {"name": b["name"], "max_rooms": b["max_rooms"], "token": "bh_" + "a" * 32}
    if url.endswith("/api/admin/hosts") and method == "GET":
        return 200, {"hosts": worker_hosts}
    if url.endswith("/api/admin/status"):
        return 200, {"sweep": {"at": 1793685346520, "closed": ["x"], "error": None}, "expire_days": 14}
    if url.endswith("/revoke"):
        return 200, {"revoked": 1, "open_rooms": 2 if "/hosts/stuck/" in url else 0}
    if url.endswith("/close-rooms"):
        return 200, {"closed": 2, "warnings": ["dns 못 지움"] if "/hosts/warn/" in url else []}
    if url.endswith("/unbind"):
        return 200, {"unbound": 1}
    if method == "DELETE" and "/api/admin/hosts/" in url:
        return 200, {"deleted": 1}
    if url.endswith("/reset-password"):
        assert json.loads(data)["password"] == "password-9"
        return 200, {"nick": "boss"}
    raise AssertionError("예상 밖 Worker 호출 " + url)


saved = {}
import os
os.environ.pop("CLOUDFLARE_API_TOKEN", None)  # 이 PC에 진짜 토큰이 있어도 시험은 가짜 토큰만 쓴다
real_http = owner.http
owner.http = fake_http
owner.read_secret = lambda n: saved.get(n) or env.get(n)
owner.persist_secret = lambda n, v: saved.setdefault(n, v) is not None
owner.time.sleep = lambda s: None
home = tempfile.mkdtemp()


def run(*argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            rc = owner.main(["--home", home, *argv])
        except SystemExit as e:
            return str(e.code), buf.getvalue()
    return rc, buf.getvalue()


def check(name, ok):
    if not ok:
        raise SystemExit("FAIL " + name)
    print("PASS", name)


# 도메인·옵션 검사
check("도메인 형식 오류", "형식" in run("--domain", "https://beot.space", "setup")[0])
check("만료 일수 범위", "expire-days" in run("--domain", DOMAIN, "setup", "--expire-days", "0")[0])
check("teardown은 --yes 없이는 거부", "--yes" in run("--domain", DOMAIN, "teardown")[0])
check("설치 전에는 invite가 관리 토큰 없음으로 거부", "서버장 관리 토큰이 없다" in run("--domain", DOMAIN, "invite", "kim")[0])

# 설치 1회차
cloud["workers_subdomain"] = None
check("workers.dev 주소가 없으면 안내하고 멈춘다(아무것도 올리지 않았다)", "--workers-subdomain" in run("--domain", DOMAIN, "setup")[0] and cloud["worker"] is None)
cloud["zone_active"] = False
check("도메인이 Active가 아니면 거부", "Active" in run("--domain", DOMAIN, "setup", "--workers-subdomain", "beot")[0])
cloud["zone_active"] = True
rc, out = run("--domain", DOMAIN, "setup", "--workers-subdomain", "beot")
check("설치 완료(workers.dev 주소 생성)", rc == 0 and "설치 완료" in out and cloud["workers_subdomain"] == "beot")
up = cloud["uploads"][0]
meta = json.loads(re.search(r'name="metadata"\r\nContent-Type: application/json\r\n\r\n(.*?)\r\n--', up, re.S).group(1))
b = {x["name"]: x for x in meta["bindings"]}
check("Worker 바인딩: Durable Object, 비밀값 2개, 변수, 첫 설치만 migrations",
      b["REGISTRY"]["type"] == "durable_object_namespace" and b["CF_API_TOKEN"]["type"] == "secret_text" and b["ADMIN_TOKEN"]["type"] == "secret_text"
      and b["DOMAIN"]["text"] == DOMAIN and b["CF_ZONE_ID"]["text"] == "Z1" and b["EXPIRE_DAYS"]["text"] == "14" and b["LATEST_VERSION"]["text"] == open("VERSION", encoding="utf-8").read().strip()
      and meta["migrations"] == {"new_tag": "v1", "new_sqlite_classes": ["Registry"]})
check("Worker 소스가 올라갔다", "export class Registry" in up)
check("Cron 하루 1번", cloud["schedules"] == [{"cron": owner.CRON}])
check("입구 주소(프록시 A)와 경로가 만들어졌다", any(r["name"] == DOMAIN for r in cloud["dns"]) and cloud["routes"][0]["pattern"] == f"{DOMAIN}/*")
name = "BEOT_ADMIN_TOKEN_BEOT_SPACE"
adm = saved.get(name)
check("관리 토큰은 환경 변수 저장 함수로만 저장됐다", adm and adm.startswith("adm_") and name in saved)
cfg_text = (Path(home) / f"{DOMAIN}.json").read_text(encoding="utf-8")
check("설정 파일에 비밀값이 없다", SECRET_CF not in cfg_text and adm not in cfg_text and json.loads(cfg_text)["migrated"] is True)
check("출력에 Cloudflare·관리 토큰이 없다", SECRET_CF not in out and adm not in out)
# 진짜 http 함수는 모든 호출에 사용자 지정 User-Agent를 붙인다(Cloudflare가 Python 기본 값을 막는다)
import http.server, threading
seen = []
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        seen.append(self.headers.get("User-Agent")); self.send_response(200); self.end_headers(); self.wfile.write(b'{"ok": true}')
    def log_message(self, *a): pass
srv = http.server.HTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
real_status, real_body = real_http("GET", f"http://127.0.0.1:{srv.server_address[1]}/"); srv.shutdown()
check("진짜 http 함수: User-Agent가 beot-owner, JSON 해석", seen == [owner.UA] and real_body == {"ok": True} and "python" not in seen[0].lower())

# 설치 2회차(갱신)
n_dns, n_routes = len(cloud["dns"]), len(cloud["routes"])
rc, out = run("--domain", DOMAIN, "setup", "--expire-days", "7")
meta2 = json.loads(re.search(r'name="metadata"\r\nContent-Type: application/json\r\n\r\n(.*?)\r\n--', cloud["uploads"][1], re.S).group(1))
check("갱신: migrations 없음, 만료 7일, 입구 주소·경로를 중복해서 만들지 않는다, 관리 토큰 재사용",
      "migrations" not in meta2 and {x["name"]: x for x in meta2["bindings"]}["EXPIRE_DAYS"]["text"] == "7" and len(cloud["dns"]) == n_dns
      and len(cloud["routes"]) == n_routes and saved[name] == adm and "이미 있다" in out)
# 설치 기록이 지워진 PC에서 이미 있는 Worker에 다시 설치(10079)
(Path(home) / f"{DOMAIN}.json").unlink()
cloud["class_exists"] = True
n_up = len(cloud["uploads"])
rc, out = run("--domain", DOMAIN, "setup")
check("설치 기록 없이 기존 Worker에 설치: 10079면 migrations 없이 다시 올린다", rc == 0 and "설치 완료" in out and len(cloud["uploads"]) == n_up + 1
      and '"migrations"' not in cloud["uploads"][-1])
cloud["class_exists"] = False
# Worker를 지운 뒤(설치 기록은 남아 있다) 다시 설치(10061)
cloud["worker_deleted"] = True
n_up = len(cloud["uploads"])
rc, out = run("--domain", DOMAIN, "setup")
check("Worker를 지운 뒤 재설치: 10061이면 migrations를 더해 다시 올린다", rc == 0 and "설치 완료" in out and len(cloud["uploads"]) == n_up + 1 and '"migrations"' in cloud["uploads"][-1])
cloud["worker_deleted"] = False

# 리더 관리
rc, out = run("--domain", DOMAIN, "invite", "kim", "--max", "3")
check("invite: 토큰이 한 번 출력, 한도 전달", rc == 0 and "bh_" + "a" * 32 in out and worker_hosts[0]["max_rooms"] == 3)
check("invite 이름·한도 검사", "이름은" in run("--domain", DOMAIN, "invite", "bad name")[0] and "--max" in run("--domain", DOMAIN, "invite", "x", "--max", "99")[0])
rc, out = run("hosts"); check("hosts(도메인은 설정 파일 하나라 생략 가능)", "kim" in out and "0/3" in out)
rc, out = run("status"); check("status: Cron 마지막 실행과 닫은 프로젝트", "닫은 프로젝트 1개" in out and "14일" in out)
rc, out = run("revoke", "kim"); check("revoke", "1명" in out)
rc, out = run("unbind", "kim"); check("unbind: 리더 계정을 푼다", rc == 0 and "1명" in out and "다시 만든다" in out)
import getpass; _gp = getpass.getpass; getpass.getpass = lambda prompt="": "password-9"
rc, out = run("reset-admin-password"); getpass.getpass = _gp
check("reset-admin-password: 숨김 입력으로 새 비밀번호를 받아 서버장 비밀번호를 바꾼다", rc == 0 and "boss" in out and "password-9" not in out)
rc, out = run("revoke", "stuck"); check("revoke: 열린 프로젝트가 있으면 close-rooms를 안내한다(#12)", rc == 0 and "열린 프로젝트가 2개" in out and "owner close-rooms stuck" in out and "<" not in out)
rc, out = run("revoke", "kim"); check("revoke: 열린 프로젝트가 없으면 경고가 없다", "주의" not in out)
rc, out = run("close-rooms", "stuck"); check("close-rooms: 닫은 수와 다음 할 일(remove)", rc == 0 and "프로젝트 2개를 닫았다" in out and "owner remove stuck" in out and "경고" not in out)
rc, out = run("close-rooms", "warn"); check("close-rooms: Cloudflare 경고도 보인다", "경고: dns 못 지움" in out)
import io as _io, contextlib as _cl
def _help(*a):
    b = _io.StringIO()
    with _cl.redirect_stdout(b):
        try: owner.main(list(a))
        except SystemExit: pass
    return b.getvalue()
h = _help("--help"); check("owner --help: 모든 명령에 설명, 지우는 명령에 [지움] 표시(#8)", all(w in h for w in ("setup", "invite", "hosts", "status", "revoke", "close-rooms", "unbind", "remove", "reset-admin-password", "teardown")) and h.count("[지움]") == 2 and "되돌릴 수 없다" in h)
check("owner teardown --help에 경고, reset-admin-password --help에 설명", "되돌릴 수 없다" in _help("teardown", "--help") and "비밀번호를 새로 정한다" in _help("reset-admin-password", "--help"))
# #11 인증 오류(만료·옛 환경 변수 값)에는 해결 방법을 붙인다
real_h = owner.http
owner.http = lambda m, u, headers=None, data=None, timeout=60: (400, {"success": False, "errors": [{"code": 10000, "message": "Authentication error"}]})
try:
    owner.cf("t", "GET", "/zones/Z1/workers/routes"); check("cf 인증 오류", False)
except SystemExit as e:
    check("cf 인증 오류: 해결 방법(새 토큰, 환경 변수 CLOUDFLARE_API_TOKEN)을 알려 준다(#11)", "Authentication error" in str(e) and "새 토큰" in str(e) and "CLOUDFLARE_API_TOKEN" in str(e))
owner.http = lambda m, u, headers=None, data=None, timeout=60: (400, {"success": False, "errors": [{"code": 1004, "message": "other"}]})
try:
    owner.cf("t", "GET", "/x")
except SystemExit as e:
    check("다른 Cloudflare 오류에는 토큰 안내를 붙이지 않는다", "새 토큰" not in str(e))
owner.http = real_h
rc, out = run("remove", "kim"); check("remove: 폐기된 리더를 지운다", rc == 0 and "1개" in out)

# 철거
cloud["tunnels"] = [{"id": "t1", "name": "beot-r-0123456789"}, {"id": "t2", "name": "other-tunnel"}]
cloud["dns"].append({"id": "d9", "name": "r-0123456789.beot.space"})
rc, out = run("teardown", "--yes")
check("teardown: 경로·입구·프로젝트 주소·프로젝트 터널·Worker 삭제, 남의 자원(www, other-tunnel)은 그대로, 설정 파일 삭제",
      cloud["routes"] == [] and [r["name"] for r in cloud["dns"]] == ["www.beot.space"] and [t["name"] for t in cloud["tunnels"]] == ["other-tunnel"]
      and cloud["worker"] is None and not (Path(home) / f"{DOMAIN}.json").exists())
from datetime import date
tn = lambda exp, today: owner.token_notice({"cf_token_expires": exp}, date.fromisoformat(today))
check("토큰 만료 알림: 7일 전부터, 만료 뒤에는 경고, 만료일을 모르면 조용",
      tn("2026-11-10", "2026-11-02") is None and "7일 남음" in tn("2026-11-10", "2026-11-03") and "0일 남음" in tn("2026-11-10", "2026-11-10")
      and "만료됐다" in tn("2026-11-10", "2026-11-11") and tn(None, "2026-11-10") is None and tn("abc", "2026-11-10") is None)
print("OK: owner 검사 통과")
