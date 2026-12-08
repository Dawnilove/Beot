"""외부 프로그램 연결(연결 규약 beot.view/1). 벗 방 서버가 방장이 등록한 연결의 GET 응답을 중계한다.
벗은 연결된 프로그램의 경로 틀과 필드를 모른다. 아는 것은 규약 이름(schema)뿐이다."""
import http.client
import ipaddress
import json
import re
import threading

SCHEMA = "beot.view/1"
TIMEOUT = 5  # 초. 소켓 제한 시간(접속·읽기마다). 시험이 바꾼다
MAX_BYTES = 2 * 1024 * 1024
MIN_TOKEN = 16
NAME_RE = re.compile(r"[a-z0-9]{1,16}")
PATH_RE = re.compile(r"[A-Za-z0-9_-]{1,120}(?:/[A-Za-z0-9_-]{1,120})*")
URL_RE = re.compile(r"http://(\d{1,3}(?:\.\d{1,3}){3}):(\d{1,5})(/.*)?")
TAILNET = ipaddress.ip_network("100.64.0.0/10")
NOT_FOUND = "없는 페이지"
FAILED = "연결 자료를 받지 못했다"
_slots = threading.BoundedSemaphore(4)  # 방 전체 동시 수. 기본 실행기에 git 작업의 스레드를 남긴다


def check_path(path):
    """요청 경로 규칙: 마디([A-Za-z0-9_-] 1–120자)를 /로 이은 것, 전체 200자 이하."""
    return isinstance(path, str) and len(path) <= 200 and PATH_RE.fullmatch(path) is not None


def _url_problem(url):
    m = URL_RE.fullmatch(url) if isinstance(url, str) else None
    if not m:
        return "접속 주소는 http://<IP>:<포트>[/경로] 모양이어야 한다(쿼리·조각·사용자 정보 없음)"
    try:
        ip = ipaddress.IPv4Address(m.group(1))
    except ValueError:
        return "접속 주소의 IP가 틀렸다"
    if str(ip) != "127.0.0.1" and ip not in TAILNET:
        return "접속 주소의 IP는 127.0.0.1 또는 100.64.0.0/10 안이어야 한다"
    if not 1 <= int(m.group(2)) <= 65535:
        return "접속 주소의 포트는 1–65535다"
    path = (m.group(3) or "").rstrip("/")
    if path and not check_path(path[1:]):
        return "접속 주소의 경로가 요청 경로 규칙에 맞지 않는다"
    return None


def normalize(name, cfg, token):
    """연결 1개를 검사하고 정리한다. (정리한 {title, url, start} 또는 None, 거부 이유 목록)."""
    if not isinstance(name, str) or not NAME_RE.fullmatch(name):
        return None, [f"연결 이름 {str(name)[:20]!r}: 영문 소문자·숫자 1–16자여야 한다"]
    if not isinstance(cfg, dict):
        return None, [f"연결 {name}: 설정이 객체가 아니다"]
    why = []
    url, start, title = cfg.get("url"), cfg.get("start"), cfg.get("title") or name
    if (p := _url_problem(url)):
        why.append(p)
    if not check_path(start):
        why.append("시작 경로가 요청 경로 규칙에 맞지 않는다")
    if not isinstance(title, str) or not 1 <= len(title) <= 40:
        why.append("제목은 1–40자여야 한다")
    if not isinstance(token, str) or len(token) < MIN_TOKEN:
        why.append(f"연결 토큰이 없거나 {MIN_TOKEN}자보다 짧다")
    if why:
        return None, [f"연결 {name}: {w}" for w in why]
    return {"title": title, "url": url.rstrip("/"), "start": start}, []


def load(raw):
    """ROOM_CONNECTIONS의 글 -> (켜진 연결 {이름: {title, url, start, token}}, 거부 이유 목록)."""
    if not raw:
        return {}, []
    try:
        data = json.loads(raw)
    except ValueError:
        return {}, ["ROOM_CONNECTIONS가 JSON이 아니다"]
    if not isinstance(data, dict):
        return {}, ["ROOM_CONNECTIONS가 객체가 아니다"]
    conns, why = {}, []
    for name, cfg in data.items():
        c, w = normalize(name, cfg, cfg.get("token") if isinstance(cfg, dict) else None)
        why += w
        if c:
            conns[name] = {**c, "token": cfg["token"]}
    return conns, why


def try_acquire():
    return _slots.acquire(blocking=False)


def error_body(msg):
    return json.dumps({"error": msg}, ensure_ascii=False).encode()


def _reject(_):
    raise ValueError("NaN·Infinity")


def _check_page(body):
    """200 본문이 규약 페이지인지 본다. 맞으면 None, 아니면 로그 글."""
    try:
        page = json.loads(body.decode("utf-8"), parse_constant=_reject)
    except (UnicodeDecodeError, ValueError) as e:
        return f"JSON이 아니다: {e}"
    schema = page.get("schema") if isinstance(page, dict) else None
    if schema == SCHEMA:
        return None
    if schema is None:
        return "schema가 없다(전체 토큰일 수 있다)"
    return f"schema {str(schema)[:40]!r}는 {SCHEMA}가 아니다"


def _fetch(conn, path):
    """(상태 코드, 본문) 또는 예외. 본문은 MAX_BYTES + 1까지만 읽는다."""
    host, _, rest = conn["url"][len("http://"):].partition("/")
    ip, port = host.split(":")
    c = http.client.HTTPConnection(ip, int(port), timeout=TIMEOUT)  # http.client: 프록시를 쓰지 않고 리디렉션을 따르지 않는다
    try:
        c.request("GET", ("/" + rest if rest else "") + "/" + path, headers={"Authorization": "Bearer " + conn["token"]})
        r = c.getresponse()
        return r.status, r.read(MAX_BYTES + 1)
    finally:
        c.close()


def relay(conn, path):
    """연결에 GET을 보내고 (상태 코드, 본문 바이트, 로그 글 또는 None)을 돌려준다. try_acquire로 얻은 자리를 놓는다."""
    try:
        status, body, log = _relay(conn, path)
    finally:
        _slots.release()
    return status, body, log and log.replace(conn["token"], "<숨김>")  # 연결된 프로그램이 오류 글에 토큰을 되돌려 줘도 남기지 않는다


def _relay(conn, path):
    try:
        status, body = _fetch(conn, path)
    except (OSError, http.client.HTTPException) as e:
        return _log_err(f"접속 실패: {type(e).__name__}: {e}")
    if len(body) > MAX_BYTES:
        return _log_err(f"응답이 {MAX_BYTES}바이트를 넘는다(상태 {status})")
    if status == 200:
        if conn["token"].encode() in body:
            return _log_err("200 본문에 연결 토큰이 들어 있다")
        why = _check_page(body)
        return (200, body, None) if why is None else _log_err(why)
    text = body[:200].decode("utf-8", "replace")
    if status == 404:
        return 404, error_body(NOT_FOUND), f"404: {text}"[:200]
    if status in (401, 403):
        return _log_err(f"연결 토큰·범위·접속 주소 중 하나가 맞지 않는다(상태 {status}: {text})")
    return _log_err(f"상태 {status}: {text}")


def _log_err(log):
    return 502, error_body(FAILED), log[:200]
