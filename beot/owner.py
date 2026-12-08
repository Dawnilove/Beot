"""벗 서버장 모드 (S2). 도메인 주인이 한 번 설치하고 리더 열쇠을 발급한다.

  beot owner setup --domain example.com [--expire-days 14] [--workers-subdomain 이름]
                                설치: Worker·Cron·입구 주소·경로를 Cloudflare에 올린다(다시 실행하면 갱신)
  beot owner invite 이름 [--max 2]   리더 열쇠 발급(화면에 한 번만 나온다)
  beot owner hosts / status        리더 목록 / Cron 마지막 실행과 결과
  beot owner unbind 이름           리더 계정 풀기(비밀번호를 잃었을 때)
  beot owner reset-admin-password  서버장 비밀번호를 새로 정한다(잃었을 때. 이 PC의 관리 토큰을 쓴다)
  beot owner remove 이름           폐기된 리더를 목록에서 지운다
  beot owner revoke 이름           리더 열쇠 폐기(새 프로젝트를 못 만든다. 열린 프로젝트는 close-rooms로 닫는다)
  beot owner close-rooms 이름      리더의 열린 프로젝트를 모두 닫는다(폐기된 리더의 프로젝트도)
  beot owner reserve-host --leader 이름 --host r-….도메인   닫힌 옛 프로젝트 주소를 그 리더가 다시 쓰게 허락한다(90일)
  beot owner teardown --yes       Worker·입구 주소·남은 프로젝트(터널·주소)를 모두 지운다

비밀값: Cloudflare API 토큰은 설치 때만 쓴다. 환경 변수 CLOUDFLARE_API_TOKEN 이나 숨김 입력으로 받고 어디에도 저장하지 않는다
        (Worker 비밀값으로만 올라간다). 서버장 관리 토큰(ADMIN_TOKEN)은 사용자 환경 변수 BEOT_ADMIN_TOKEN_<도메인>에만 둔다.
        설정 파일(~/Beot/owner/<도메인>.json)에는 비밀값이 없다.
"""
import argparse
import getpass
import json
import os
import re
import secrets
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import date
from pathlib import Path

from . import paths
from .start import persist_secret, read_secret, secret_name

CF = "https://api.cloudflare.com/client/v4"
UA = "beot-owner/1"  # Cloudflare는 Python 기본 User-Agent를 막는다(오류 1010)
WORKER = "beot-registry"
DOMAIN_RE = re.compile(r"(?=.{4,253}$)([a-z0-9]([a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}")
NAME_RE = re.compile(r"[A-Za-z0-9_-]{1,32}")
CRON = "17 3 * * *"  # 매일 03:17 UTC


def http(method, url, headers=None, data=None, timeout=60):
    """(상태, 응답). 응답은 JSON이면 객체, 아니면 글자. 시험이 이 함수를 바꿔 끼운다."""
    r = urllib.request.Request(url, data=data, method=method, headers={"User-Agent": UA, **(headers or {})})
    try:
        resp = urllib.request.urlopen(r, timeout=timeout)
        status, txt = resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        status, txt = e.code, e.read().decode("utf-8", "replace")
    except urllib.error.URLError as e:
        raise SystemExit(f"접속하지 못했다: {e.reason}")
    try:
        return status, json.loads(txt)
    except ValueError:
        return status, txt


def cf(token, method, path, body=None, raw=None, ctype="application/json", ok404=False):
    if not token.isascii():  # 안내문의 '새 토큰'을 그대로 넣은 경우 등. 헤더 인코딩 오류로 죽지 않게 한다
        raise SystemExit("Cloudflare 토큰에 영문·숫자가 아닌 글자가 있다. 토큰 값을 따옴표 안에 정확히 넣는다")
    data = raw if raw is not None else (None if body is None else json.dumps(body).encode())
    status, j = http(method, CF + path, {"Authorization": "Bearer " + token, "Content-Type": ctype}, data)
    if ok404 and status == 404:
        return None
    if not isinstance(j, dict) or not j.get("success"):
        errs = "; ".join(f"{e.get('code')}:{e.get('message')}" for e in (j.get("errors") or [])) if isinstance(j, dict) else str(j)[:120]
        hint = ""
        if status in (401, 403) or "Authentication error" in errs or "Invalid" in errs and "token" in errs.lower():
            hint = ("\n토큰이 만료됐거나 권한이 없다. Cloudflare에서 새 토큰을 만든다. 서버장 설정 화면은 토큰을 저장하지 않으므로, 명령줄(teardown 등)은 "
                    "환경 변수 CLOUDFLARE_API_TOKEN의 값을 쓴다. 새 값으로 바꾼다. PowerShell: [Environment]::SetEnvironmentVariable('CLOUDFLARE_API_TOKEN', '새 토큰 값', 'User')를 실행한 뒤 새 터미널을 연다")
        raise SystemExit(f"Cloudflare 오류 {method} {path}: {errs or status}{hint}")
    return j.get("result")


def worker_call(domain, admin, method, path, body=None):
    status, j = http(method, f"https://{domain}{path}", {"Authorization": "Bearer " + admin, "Content-Type": "application/json"},
                     None if body is None else json.dumps(body).encode())
    if status != 200:
        raise SystemExit(f"입구 오류 {status}: {j.get('error') if isinstance(j, dict) else str(j)[:100]}")
    return j


def cfg_file(home, domain):
    return Path(home) / f"{domain}.json"


def load_cfg(home, domain):
    f = cfg_file(home, domain)
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def save_cfg(home, domain, cfg):
    f = cfg_file(home, domain)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")


TOKEN_WARN_DAYS = 7  # 만료 이 날수 전부터 알린다


def token_notice(cfg, today=None):
    """Cloudflare API 토큰 만료 안내 글. 만료일을 모르거나 아직 멀면 None. 서버장이 새 토큰으로 setup을 다시 한다."""
    try:
        exp = date.fromisoformat(cfg.get("cf_token_expires") or "")
    except ValueError:
        return None
    left = (exp - (today or date.today())).days
    if left > TOKEN_WARN_DAYS:
        return None
    how = "새 Cloudflare API 토큰을 만든 뒤 `beot owner setup`을 다시 실행한다"
    if left < 0:
        return f"주의: Cloudflare API 토큰이 {exp}에 만료됐다. Worker 배포와 owner 명령이 멈춘다. {how}"
    return f"알림: Cloudflare API 토큰이 {exp}에 만료된다({left}일 남음). 만료 전에 {how}"


def pick_domain(home, domain):
    if domain:
        if not DOMAIN_RE.fullmatch(domain):
            raise SystemExit("도메인 형식이 올바르지 않다(예: example.com, https://를 붙이지 않는다)")
        return domain
    found = sorted(p.stem for p in Path(home).glob("*.json"))
    if len(found) == 1:
        return found[0]
    raise SystemExit("--domain <도메인>을 지정한다" + (": " + ", ".join(found) if found else ""))


def cf_token():
    t = os.environ.get("CLOUDFLARE_API_TOKEN") or read_secret("CLOUDFLARE_API_TOKEN")
    return t or getpass.getpass("Cloudflare API 토큰(입력이 보이지 않는다. 저장하지 않는다): ").strip()


def admin_token(domain, create=False):
    name = secret_name("ADMIN_TOKEN", domain)
    t = read_secret(name)
    if t or not create:
        if not t:
            raise SystemExit(f"서버장 관리 토큰이 없다. 이 PC에서 setup을 먼저 실행한다(환경 변수 {name})")
        return t, False
    t = "adm_" + secrets.token_hex(16)
    if not persist_secret(name, t):
        print(f"주의: 이 OS에서는 관리 토큰을 저장하지 못했다. 환경 변수 {name}를 직접 정한다. 값: {t}")
    return t, True


def bundled_worker_rev():
    """이 앱에 묶인 Worker 코드의 번호(worker/index.js 의 WORKER_REV). 못 읽으면 0."""
    try:
        m = re.search(r"^const WORKER_REV = (\d+);", open(paths.data_file("worker", "index.js"), encoding="utf-8").read(), re.M)
    except OSError:
        return 0
    return int(m.group(1)) if m else 0


def multipart(meta, js):
    bd = uuid.uuid4().hex
    body = (f'--{bd}\r\nContent-Disposition: form-data; name="metadata"\r\nContent-Type: application/json\r\n\r\n{json.dumps(meta)}\r\n'
            f'--{bd}\r\nContent-Disposition: form-data; name="index.js"; filename="index.js"\r\nContent-Type: application/javascript+module\r\n\r\n{js}\r\n--{bd}--\r\n')
    return body.encode("utf-8"), f"multipart/form-data; boundary={bd}"


TOKEN_KEYS = ("workers_scripts", "argotunnel", "dns", "workers_routes")  # 토큰 만들기 주소에 미리 고를 권한. argotunnel(Cloudflare Tunnel)은 문서에 없는 키라 못 맞추면 Cloudflare가 조용히 뺀다 → 붙여넣은 뒤 check_permissions가 다시 잡는다


def token_url():
    """권한이 미리 골라진 Cloudflare 토큰 만들기 주소(사용자 토큰 템플릿). 값은 담지 않는다."""
    from urllib.parse import quote
    keys = quote(json.dumps([{"key": k, "type": "edit"} for k in TOKEN_KEYS], separators=(",", ":")), safe="")
    return f"https://dash.cloudflare.com/profile/api-tokens?permissionGroupKeys={keys}&accountId=%2A&zoneId=all&name=Beot"


def list_zones(tok):
    """이 토큰으로 보이는 Active 도메인 이름 목록."""
    return sorted(z["name"] for z in cf(tok, "GET", "/zones?status=active&per_page=50") or [])


def check_permissions(tok, domain):
    """설치에 필요한 권한 4개를 읽기 요청으로 확인한다. (없는 권한 이름 목록, 계정에 workers.dev 주소가 없는지). 도메인이 Active가 아니면 SystemExit."""
    zones = cf(tok, "GET", f"/zones?name={domain}")
    if not zones or zones[0].get("status") != "active":
        raise SystemExit(f"{domain}은 이 Cloudflare 계정에서 Active 상태가 아니다. 도메인을 먼저 추가한다")
    zone, account = zones[0]["id"], zones[0]["account"]["id"]
    probes = (("Workers Scripts", f"/accounts/{account}/workers/scripts"), ("Cloudflare Tunnel", f"/accounts/{account}/cfd_tunnel?per_page=1&is_deleted=false"),
              ("DNS", f"/zones/{zone}/dns_records?per_page=1"), ("Workers Routes", f"/zones/{zone}/workers/routes"))
    missing = [name for name, path in probes if http("GET", CF + path, {"Authorization": "Bearer " + tok})[0] in (401, 403)]
    sub = cf(tok, "GET", f"/accounts/{account}/workers/subdomain", ok404=True)
    return missing, not (sub or {}).get("subdomain")


ACCT_RE = re.compile(r"[A-Za-z0-9_-]{2,10}")  # worker의 NICK_NEW_RE와 같다


def register_admin(domain, nick, password):
    """서버장 계정을 입구에 만든다. 이 PC의 서버장 관리 토큰으로 /api/account/register를 부른다. 서버장 계정은 리더 권한도 가진다."""
    if not ACCT_RE.fullmatch(nick):
        raise SystemExit("닉네임은 영문자·숫자·-·_ 2~10자")
    if not 8 <= len(password) <= 128 or password.lower() == nick.lower():
        raise SystemExit("비밀번호는 8자 이상 128자 이하이고 닉네임과 달라야 한다")
    key, _ = admin_token(domain)
    status, j = http("POST", f"https://{domain}/api/account/register", {"Content-Type": "application/json"}, json.dumps({"nick": nick, "password": password, "key": key}).encode())
    if status != 200:
        raise SystemExit(j.get("error", f"서버장 계정을 만들지 못했다({status})") if isinstance(j, dict) else f"서버장 계정을 만들지 못했다({status})")


def reset_admin_password(domain, password):
    """서버장 비밀번호를 새로 정한다(잃었을 때). 이 PC의 서버장 관리 토큰으로 부른다. 서버장 닉네임을 돌려준다."""
    if not 8 <= len(password) <= 128:
        raise SystemExit("비밀번호는 8자 이상 128자 이하")
    admin, _ = admin_token(domain)
    return worker_call(domain, admin, "POST", "/api/admin/reset-password", {"password": password})["nick"]


STEPS = ("토큰 검증", "도메인 확인", "workers.dev 주소", "Worker 올리기", "Cron·입구 주소·경로", "입구 응답 확인")  # 설정 화면의 진행 표시


def setup(home, domain, expire_days, workers_subdomain, tok=None, report=None):
    """tok가 없으면 환경 변수·숨김 입력으로 받는다(터미널). 설정 화면은 tok를 직접 넘긴다. report(단계 이름)은 단계가 시작될 때 불린다."""
    rep = report or (lambda step: None)
    tok = tok or cf_token()
    rep(STEPS[0])
    verified = cf(tok, "GET", "/user/tokens/verify")
    rep(STEPS[1])
    zones = cf(tok, "GET", f"/zones?name={domain}")
    if not zones or zones[0].get("status") != "active":
        raise SystemExit(f"{domain}은 이 Cloudflare 계정에서 Active 상태가 아니다. 도메인을 먼저 추가한다")
    zone, account = zones[0]["id"], zones[0]["account"]["id"]
    rep(STEPS[2])
    sub = cf(tok, "GET", f"/accounts/{account}/workers/subdomain", ok404=True)
    if not (sub or {}).get("subdomain"):  # Cron은 workers.dev 주소가 있어야 설정된다
        if not workers_subdomain:
            raise SystemExit("Cloudflare 계정에 workers.dev 주소가 없다. --workers-subdomain <이름>을 붙여 다시 실행한다(Cron에 필요)")
        cf(tok, "PUT", f"/accounts/{account}/workers/subdomain", {"subdomain": workers_subdomain})
        print(f"workers.dev 주소를 만들었다: {workers_subdomain}.workers.dev")
    admin, new_admin = admin_token(domain, create=True)
    cfg = load_cfg(home, domain)
    try:
        latest = open(paths.data_file("VERSION"), encoding="utf-8").read().strip()
    except OSError:
        latest = ""
    meta = {"main_module": "index.js", "compatibility_date": "2025-01-01", "bindings": [
        {"type": "durable_object_namespace", "name": "REGISTRY", "class_name": "Registry"},
        {"type": "secret_text", "name": "CF_API_TOKEN", "text": tok}, {"type": "secret_text", "name": "ADMIN_TOKEN", "text": admin},
        {"type": "plain_text", "name": "CF_ACCOUNT_ID", "text": account}, {"type": "plain_text", "name": "CF_ZONE_ID", "text": zone},
        {"type": "plain_text", "name": "DOMAIN", "text": domain}, {"type": "plain_text", "name": "EXPIRE_DAYS", "text": f"{expire_days:g}"},
        {"type": "plain_text", "name": "LATEST_VERSION", "text": latest}]}  # 프로젝트 서버가 읽고 새 버전 알림을 띄운다
    if not cfg.get("migrated"):  # Durable Object 클래스는 처음 한 번만 만든다
        meta["migrations"] = {"new_tag": "v1", "new_sqlite_classes": ["Registry"]}
    js = open(paths.data_file("worker", "index.js"), encoding="utf-8").read()
    rep(STEPS[3])
    put = f"/accounts/{account}/workers/scripts/{WORKER}"
    raw, ctype = multipart(meta, js)
    try:
        cf(tok, "PUT", put, raw=raw, ctype=ctype)
    except SystemExit as e:
        if "migrations" in meta and "10079" in str(e):
            del meta["migrations"]  # 이 PC의 설치 기록이 없어도 Cloudflare의 Worker에는 클래스가 이미 있다(10079). 클래스를 다시 만들지 않고 올린다
        elif "migrations" not in meta and "10061" in str(e):
            meta["migrations"] = {"new_tag": "v1", "new_sqlite_classes": ["Registry"]}  # 이 PC에는 설치 기록이 있는데 Worker를 지웠다(10061). 클래스를 다시 만든다
        else:
            raise
        raw, ctype = multipart(meta, js)
        cf(tok, "PUT", put, raw=raw, ctype=ctype)
    rep(STEPS[4])
    cf(tok, "PUT", f"/accounts/{account}/workers/scripts/{WORKER}/schedules", [{"cron": CRON}])
    if not cf(tok, "GET", f"/zones/{zone}/dns_records?name={domain}"):  # 입구 주소. 접속은 Worker가 받으므로 이 주소는 자리표시자다
        cf(tok, "POST", f"/zones/{zone}/dns_records", {"type": "A", "name": domain, "content": "192.0.2.1", "proxied": True})
    pattern = f"{domain}/*"
    routes = [r for r in cf(tok, "GET", f"/zones/{zone}/workers/routes") if r["pattern"] == pattern]
    if not routes:
        cf(tok, "POST", f"/zones/{zone}/workers/routes", {"pattern": pattern, "script": WORKER})
    elif routes[0].get("script") != WORKER:
        cf(tok, "PUT", f"/zones/{zone}/workers/routes/{routes[0]['id']}", {"pattern": pattern, "script": WORKER})
    save_cfg(home, domain, {"domain": domain, "account": account, "zone": zone, "worker": WORKER, "migrated": True, "expire_days": expire_days,
                                  "cf_token_expires": str((verified or {}).get("expires_on") or "")[:10] or None})  # 토큰 값은 저장하지 않는다. 만료일만 남겨 알림에 쓴다
    rep(STEPS[5])
    ok = False
    for _ in range(12):  # 새 경로가 퍼지는 동안 기다린다
        try:
            status, _ = http("GET", f"https://{domain}/")
        except SystemExit:  # 새 주소가 이름 풀이에 퍼지기 전에는 접속 자체가 안 된다
            status = None
        if status == 200:
            ok = True
            break
        time.sleep(5)
    print(f"설치 {'완료' if ok else '했으나 입구 응답을 아직 확인하지 못했다(잠시 뒤 다시 본다)'}: https://{domain}/  (프로젝트 만료 {expire_days}일, Cron 매일 03:17 UTC)")
    print("서버장 관리 토큰을 새로 만들어 이 PC의 환경 변수에 저장했다" if new_admin else "서버장 관리 토큰은 이 PC에 이미 있다(그대로 사용)")
    return 0


def teardown(home, domain):
    tok = cf_token()
    cfg = load_cfg(home, domain)
    if not cfg:
        raise SystemExit("설치 기록이 없다")
    account, zone = cfg["account"], cfg["zone"]
    for r in cf(tok, "GET", f"/zones/{zone}/workers/routes"):
        if r["pattern"] == f"{domain}/*":
            cf(tok, "DELETE", f"/zones/{zone}/workers/routes/{r['id']}")
    for rec in cf(tok, "GET", f"/zones/{zone}/dns_records"):  # 입구 주소와 프로젝트 주소(r-…)
        if rec["name"] == domain or re.fullmatch(rf"r-[0-9a-f]{{10}}\.{re.escape(domain)}", rec["name"]):
            cf(tok, "DELETE", f"/zones/{zone}/dns_records/{rec['id']}")
    for t in cf(tok, "GET", f"/accounts/{account}/cfd_tunnel?is_deleted=false"):
        if re.fullmatch(r"beot-r-[0-9a-f]{10}", t["name"]):
            cf(tok, "DELETE", f"/accounts/{account}/cfd_tunnel/{t['id']}/connections")
            cf(tok, "DELETE", f"/accounts/{account}/cfd_tunnel/{t['id']}")
    cf(tok, "DELETE", f"/accounts/{account}/workers/scripts/{WORKER}?force=true", ok404=True)
    cfg_file(home, domain).unlink(missing_ok=True)
    print("지웠다: 경로, 입구·프로젝트 주소, 프로젝트 터널, Worker(저장된 프로젝트 목록 포함). 이 PC의 관리 토큰 환경 변수는 남아 있다")
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="beot owner", description="서버장 명령. 입구(도메인)를 설치하고 리더를 관리한다. 지우는 명령(teardown, remove)은 되돌릴 수 없다.")
    p.add_argument("--home", default=str(paths.beot_home() / "owner"))
    p.add_argument("--domain")
    sub = p.add_subparsers(dest="cmd", required=True, metavar="명령")
    s = sub.add_parser("setup", help="입구를 설치하거나 갱신한다(Worker·Cron·주소·경로). 다시 실행하면 갱신이다", description="입구를 설치하거나 갱신한다. 화면에서 하려면 beot app을 쓴다.")
    s.add_argument("--expire-days", type=float, default=14)
    s.add_argument("--workers-subdomain")
    s = sub.add_parser("invite", help="리더 토큰을 만든다(화면에 한 번만 나온다)")
    s.add_argument("name")
    s.add_argument("--max", type=int, default=2)
    sub.add_parser("hosts", help="리더 목록과 프로젝트 수를 보여 준다")
    sub.add_parser("status", help="만료 점검(Cron) 마지막 실행과 결과를 보여 준다")
    s = sub.add_parser("revoke", help="리더 토큰을 폐기한다. 새 프로젝트를 못 만들고, 열린 프로젝트는 그 리더가 닫지 못한다(close-rooms로 서버장이 닫는다)")
    s.add_argument("name")
    s = sub.add_parser("close-rooms", help="리더의 열린 프로젝트를 모두 닫는다(터널·주소를 지운다. 폐기된 리더의 프로젝트도 닫는다). 리더 PC의 프로젝트 데이터는 남는다")
    s.add_argument("name")
    s = sub.add_parser("unbind", help="리더 계정을 초기화한다(비밀번호를 잃었을 때). 리더는 같은 리더 토큰으로 계정을 다시 만든다")
    s.add_argument("name")
    s = sub.add_parser("remove", help="[지움] 폐기된 리더를 목록에서 지운다. 먼저 revoke, 열린 프로젝트가 있으면 close-rooms가 필요하다. 되돌릴 수 없다")
    s.add_argument("name")
    s = sub.add_parser("reserve-host", help="닫힌 옛 프로젝트 주소를 그 리더가 다시 쓰게 허락한다(90일). 리더는 start --reuse-host로 그 주소로 다시 만든다")
    s.add_argument("--leader", required=True, help="리더 이름(hosts 목록의 이름)")
    s.add_argument("--host", required=True, help="옛 공개 주소(r-xxxxxxxxxx.<입구>)")
    s.add_argument("--force", action="store_true", help="[위험] 다른 리더가 닫은 주소도 넘긴다. 그 리더의 팀원 PC가 이 주소로 토큰을 보내므로 주인이 맞는지 확인한 뒤에만 쓴다")
    sub.add_parser("reset-admin-password",help="서버장 비밀번호를 새로 정한다(잃었을 때). 이 PC의 관리 토큰을 쓴다. 새 비밀번호는 숨김 입력으로 받는다")
    s = sub.add_parser("teardown", help="[지움] 입구·Worker·열린 프로젝트 전부를 지운다. 되돌릴 수 없다. --yes가 있어야 실행한다", description="Worker, 입구 주소, 열려 있는 모든 프로젝트의 터널과 주소를 지운다. 되돌릴 수 없다.")
    s.add_argument("--yes", action="store_true", help="지워도 된다고 확인한다")
    for act in sub._choices_actions:  # 명령 목록의 한 줄 설명을 그 명령의 --help 에도 보인다
        if not sub.choices[act.dest].description:
            sub.choices[act.dest].description = act.help
    a = p.parse_args(argv)
    domain = pick_domain(a.home, a.domain)
    if a.cmd == "setup":
        if not 0 < a.expire_days <= 365:
            raise SystemExit("--expire-days는 0보다 크고 365 이하")
        if a.workers_subdomain and not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", a.workers_subdomain):
            raise SystemExit("--workers-subdomain 형식이 올바르지 않다")
        return setup(a.home, domain, a.expire_days, a.workers_subdomain)
    if a.cmd == "teardown":
        if not a.yes:
            raise SystemExit("Worker, 입구 주소, 열린 프로젝트 전부를 지운다. 확인하려면 --yes를 붙인다")
        return teardown(a.home, domain)
    if note := token_notice(load_cfg(a.home, domain)):
        print(note, file=sys.stderr)
    admin, _ = admin_token(domain)
    if a.cmd == "invite":
        if not NAME_RE.fullmatch(a.name) or not 1 <= a.max <= 20:
            raise SystemExit("이름은 영문자·숫자·-·_ 32자까지, --max는 1~20")
        r = worker_call(domain, admin, "POST", "/api/admin/hosts", {"name": a.name, "max_rooms": a.max})
        print(f"리더 {r['name']} (동시 프로젝트 {r['max_rooms']}개)\n입구 주소: https://{domain}\n리더 토큰(다시 볼 수 없다): {r['token']}")
    elif a.cmd == "hosts":
        for h in worker_call(domain, admin, "GET", "/api/admin/hosts")["hosts"]:
            print(f"{h['name']:<16} 프로젝트 {h['rooms']}/{h['max_rooms']}" + ("  (폐기됨)" if h["revoked"] else ""))
    elif a.cmd == "status":
        r = worker_call(domain, admin, "GET", "/api/admin/status")
        sw = r.get("sweep")
        print(f"프로젝트 만료 기간 {r['expire_days']:g}일. " + ("Cron이 아직 돌지 않았다" if not sw else
              f"Cron 마지막 실행 {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(sw['at'] / 1000))}, 닫은 프로젝트 {len(sw['closed'])}개" + (f", 오류: {sw['error']}" if sw["error"] else "")))
    elif a.cmd == "remove":
        print(f"지움: {worker_call(domain, admin, 'DELETE', f'/api/admin/hosts/{a.name}')['deleted']}개")
    elif a.cmd == "close-rooms":
        r = worker_call(domain, admin, "POST", f"/api/admin/hosts/{a.name}/close-rooms")
        print(f"프로젝트 {r['closed']}개를 닫았다(터널·주소를 지웠다)." + (f" 경고: {'; '.join(r['warnings'])}" if r["warnings"] else "") + f" 이제 {paths.cli('owner', 'remove', a.name)}로 지울 수 있다")
    elif a.cmd == "reserve-host":
        sub_ = a.host.strip().lower().removesuffix("." + domain)
        if not NAME_RE.fullmatch(a.leader) or not re.fullmatch(r"r-[0-9a-f]{10}", sub_):
            raise SystemExit(f"--leader는 리더 이름, --host는 r-<16진수 10자>.{domain} 꼴이다")
        r = worker_call(domain, admin, "POST", "/api/admin/reserve-sub", {"leader": a.leader, "sub": sub_, **({"force": True} if a.force else {})})
        if r.get("replaced"):
            print(f"경고: 이 주소는 리더 {r['replaced']}가 닫은 주소였다. 그 리더의 다시 쓰기 기록을 지웠다", file=sys.stderr)
        print(f"허락했다: {sub_}.{domain} → 리더 {a.leader} (90일). 리더는 프로젝트를 닫은 뒤 start --room <이름> --reuse-host {sub_}.{domain}로 다시 켠다")
    elif a.cmd == "reset-admin-password":
        pw = getpass.getpass("새 서버장 비밀번호(8자 이상): ")
        if pw != getpass.getpass("한 번 더: "):
            raise SystemExit("두 비밀번호가 다르다")
        print(f"서버장 {reset_admin_password(domain, pw)}의 비밀번호를 바꿨다. 다른 PC에서는 로그아웃됐다")
    elif a.cmd == "unbind":
        print(f"계정 초기화: {worker_call(domain, admin, 'POST', f'/api/admin/hosts/{a.name}/unbind')['unbound']}명. 리더는 같은 리더 토큰으로 입구에서 계정을 다시 만든다")
    elif a.cmd == "revoke":
        r = worker_call(domain, admin, "POST", f"/api/admin/hosts/{a.name}/revoke")
        print(f"폐기: {r['revoked']}명")
        if r.get("open_rooms"):
            print(f"주의: 열린 프로젝트가 {r['open_rooms']}개 남아 있다. 폐기된 리더는 프로젝트를 닫지 못한다. {paths.cli('owner', 'close-rooms', a.name)}로 닫는다")
    return 0


if __name__ == "__main__":
    sys.exit(main())
