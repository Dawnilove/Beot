"""서버장 설정 동작 시험. Cloudflare·Worker 응답은 가짜다. 실행: python tests\\test_ownersetup.py"""
import _path  # noqa: F401
import json
import os
import tempfile
import time
from urllib.parse import parse_qs, urlsplit

from beot import owner, ownersetup

SECRET = "cfut_" + "x" * 40
ADMIN = "adm_" + "a" * 32
os.environ.pop("CLOUDFLARE_API_TOKEN", None)
calls, state = [], {"tunnel_403": False, "subdomain": None, "register": (200, {"nick": "kim"})}


def fake_http(method, url, headers=None, data=None, timeout=60):
    calls.append((method, url, headers or {}, data))
    if url.startswith(owner.CF):
        path = url.replace(owner.CF, "")
        assert (headers or {}).get("Authorization") == "Bearer " + SECRET
        ok = lambda r: (200, {"success": True, "result": r})
        if path == "/user/tokens/verify":
            return ok({"status": "active", "expires_on": "2026-12-01T00:00:00Z"})
        if path.startswith("/zones?status=active"):
            return ok([{"name": "b.example.com"}, {"name": "a.example.com"}])
        if path.startswith("/zones?name="):
            return ok([{"id": "Z1", "status": "active", "account": {"id": "A1"}}])
        if "cfd_tunnel" in path:
            return (403, {"success": False, "errors": []}) if state["tunnel_403"] else ok([])
        if path == "/accounts/A1/workers/subdomain":
            return ok({"subdomain": state["subdomain"]}) if state["subdomain"] else (404, {"success": False, "errors": []})
        return ok([])
    if url.endswith("/api/account/register"):
        state["reg_body"] = json.loads(data)
        return state["register"]
    raise AssertionError("예상 밖 요청 " + url)


owner.http = fake_http
owner.admin_token = lambda domain, create=False: (ADMIN, False)


def check(name, ok):
    if not ok:
        raise SystemExit("FAIL " + name)
    print("PASS", name)


# 1) 토큰 만들기 주소: 권한 키·범위가 들어 있고 비밀값은 없다
u = urlsplit(owner.token_url())
q = parse_qs(u.query)
keys = [k["key"] for k in json.loads(q["permissionGroupKeys"][0])]
check("토큰 주소 — 권한 키 4개·edit·범위", u.path == "/profile/api-tokens" and set(keys) == set(owner.TOKEN_KEYS) and "workers_scripts" in keys and q["accountId"] == ["*"] and q["zoneId"] == ["all"]
      and all(k["type"] == "edit" for k in json.loads(q["permissionGroupKeys"][0])))

# 2) 토큰 확인: 형식 검사, 도메인 목록, 토큰은 메모리에만
c = ownersetup.Controller(tempfile.mkdtemp())
check("토큰 형식 오류", "형식" in c.call("verify", {"token": "짧다"})["error"] and c.tok is None)
r = c.call("verify", {"token": SECRET})
check("토큰 확인 — 도메인 목록(정렬)·만료일, 응답에 토큰 없음", r["zones"] == ["a.example.com", "b.example.com"] and r["expires"] == "2026-12-01" and SECRET not in json.dumps(r) and c.tok == SECRET)

# 3) 권한·workers.dev 확인
r = c.call("check", {"domain": "a.example.com"})
check("권한 확인 — 모두 있음, workers.dev 이름 필요", r == {"missing": [], "need_subdomain": True})
state["tunnel_403"], state["subdomain"] = True, "me"
r = c.call("check", {"domain": "a.example.com"})
check("권한 확인 — Tunnel 권한 없음을 짚고, workers.dev는 이미 있음", r == {"missing": ["Cloudflare Tunnel"], "need_subdomain": False})
check("도메인 형식 오류·토큰 없음", "형식" in c.call("check", {"domain": "x"})["error"] and "먼저" in ownersetup.Controller("h").call("check", {"domain": "a.example.com"})["error"])


# 4) 설치: 단계 진행, 성공·실패
def wait_done(ctl):
    for _ in range(200):
        p = ctl.call("progress", {})
        if p["done"]:
            return p
        time.sleep(0.02)
    raise SystemExit("FAIL 설치가 끝나지 않았다")


def fake_setup_ok(home, domain, days, sub, tok=None, report=None):
    assert tok == SECRET and domain == "a.example.com" and days == 7 and sub == "mine"
    for s in owner.STEPS:
        report(s)
    print("설치 완료: https://a.example.com/")
    return 0


real_setup = owner.setup
owner.setup = fake_setup_ok
check("설치 입력 검사", "올바르지" in c.call("setup", {"domain": "a.example.com", "expire_days": 0})["error"] and "형식" in c.call("setup", {"domain": "a.example.com", "expire_days": 7, "subdomain": "BAD NAME"})["error"])
check("설치 시작", c.call("setup", {"domain": "a.example.com", "expire_days": 7, "subdomain": "mine"}) == {"ok": True})
p = wait_done(c)
check("설치 성공 — 모든 단계 ok, 오류 없음, 안내 글", [s["status"] for s in p["steps"]] == ["ok"] * len(owner.STEPS) and p["error"] is None and "설치 완료" in p["log"] and c.domain == "a.example.com")


def fake_setup_fail(home, domain, days, sub, tok=None, report=None):
    report(owner.STEPS[0]); report(owner.STEPS[3])
    raise SystemExit("Cloudflare 오류 PUT /x: 10000:권한 없음")


owner.setup = fake_setup_fail
c.call("setup", {"domain": "a.example.com", "expire_days": 14})
p = wait_done(c)
st = [s["status"] for s in p["steps"]]
check("설치 실패 — 실패한 단계 표시, 앞 단계는 ok, 뒤는 대기, 이유 전달", st == ["ok", "ok", "ok", "err", "wait", "wait"] and "권한 없음" in p["error"])
# 서버 업데이트: 만료 일수를 안 보내면 이 서버에 저장된 값을 쓰고, 저장된 값이 없으면 14일이다
seen = []


def fake_setup_days(home, domain, days, sub, tok=None, report=None):
    seen.append(days)
    for s in owner.STEPS:
        report(s)
    return 0


owner.setup = fake_setup_days
owner.save_cfg(c.home, "a.example.com", {"domain": "a.example.com", "expire_days": 5})
c.call("setup", {"domain": "a.example.com"}); wait_done(c)
owner.save_cfg(c.home, "b.example.com", {"domain": "b.example.com"})
c.call("setup", {"domain": "b.example.com"}); wait_done(c)
check("서버 업데이트 — 만료 일수 기본값(저장값 5, 없으면 14)", seen == [5.0, 14.0])
c.domain = "a.example.com"  # 아래 시험이 이 도메인을 쓴다
owner.setup = real_setup

# 5) 서버장 계정
check("계정 입력 검사(닉네임)", "닉네임" in c.call("account", {"nick": "a", "password": "longenough1"})["error"])
check("계정 입력 검사(비밀번호 짧음)", "비밀번호" in c.call("account", {"nick": "kim", "password": "short"})["error"])
check("계정 입력 검사(닉네임과 같음)", "비밀번호" in c.call("account", {"nick": "kimkimkim", "password": "KIMKIMKIM"})["error"])
r = c.call("account", {"nick": "kim", "password": "longenough1"})
check("계정 만들기 — 관리 토큰을 key로 입구에 보낸다, 응답에 비밀값 없음", r == {"ok": True, "entry": "https://a.example.com"} and state["reg_body"] == {"nick": "kim", "password": "longenough1", "key": ADMIN})
state["register"] = (409, {"error": "이 서버에는 이미 첫 계정이 있다. 그 계정으로 로그인한다."})
check("계정 — 입구 오류 글을 그대로 보인다", "첫 계정이 있다" in c.call("account", {"nick": "kim", "password": "longenough1"})["error"])
check("설치 전에는 계정·비밀번호 다시 정하기 거부", "먼저" in ownersetup.Controller("h").call("account", {"nick": "kim", "password": "longenough1"})["error"] and "먼저" in ownersetup.Controller("h").call("reset", {"password": "longenough1"})["error"])

check("알 수 없는 동작", "알 수" in c.call("_x", {})["error"] and "알 수" in c.call("nope", {})["error"])
print("OK: 서버장 설정 검사 통과")
