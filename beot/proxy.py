"""토큰 대리 (`beot proxy`, 설계 S17b-T). 에이전트의 프로젝트 MCP 요청에 프로젝트 토큰을 붙여 프로젝트 서버로 넘긴다.
에이전트 설정에는 이 대리 주소와 대리 열쇠(bp_…, 이 PC의 루프백에서만 쓸모 있다)만 둔다. 프로젝트 토큰 · 프로젝트 주소는 secret_store에서만 읽는다."""
import hashlib
import hmac
import http.client
import http.server
import json
import os
import re
import secrets
import socket
import time
import urllib.parse

from . import paths, secret_store

# 고정: 연결 파일에 박힌다. 바뀌면 모든 작업 폴더의 파일이 낡는다. 포터블은 설치판의 대리(다른 토큰 저장소)와 겹치지 않게 다음 포트를 쓴다
# shortcut: 포터블 2개를 한 PC에서 동시에 켜면 47812를 다툰다, 그런 요청이 오면 data 경로로 포트를 고른다
PORT = 47812 if paths.PORTABLE else 47811
HOST = f"127.0.0.1:{PORT}"
PATH_RE = re.compile(r"/r/([0-9a-f]{16})/mcp")
PASS_HEADERS = ("Content-Type", "Accept", "Mcp-Session-Id", "Mcp-Protocol-Version", "Last-Event-ID")
HOP = {"connection", "transfer-encoding", "keep-alive", "server", "date"}  # server · date는 send_response가 이미 쓴다
MAX_BODY = 10 * 1024 * 1024
TIMEOUT = 120  # GET(SSE 흐름)이 아닌 요청 1번의 한도(초). 프로젝트 대기 25초보다 길게


RAY_RE = re.compile(r"[0-9A-Za-z]{8,40}(?:-[A-Za-z]{2,5})?")  # 로그 · 응답에 그대로 쓰므로 모양을 확인한다
MAX_ERR = 64 * 1024  # 오류 본문을 읽는 상한
CF_BLOCK = (403, 429)
BEOT_TEXT = {b"unauthorized", b"forbidden"}


def _beot_error(body):
    """벗 서버가 낸 오류 본문인가: {"error": …} JSON 객체이거나 짧은 글자(unauthorized · forbidden)."""
    if body.strip() in BEOT_TEXT:
        return True
    try:
        return isinstance(d := json.loads(body), dict) and "error" in d
    except (ValueError, RecursionError):  # 깊게 중첩된 JSON은 RecursionError를 낸다: 연결이 끊기지 않게 "벗 형식 아님"으로 본다
        return False


def proxy_url(dest):
    return f"http://{HOST}/r/{secret_store.folder_id(dest)}/mcp"


def proof(n):
    return hmac.new(secret_store.proxy_secret().encode(), n.encode(), hashlib.sha256).hexdigest()


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"  # 응답 뒤 연결을 닫는다: 길이 없는 SSE도 조각 그대로 흘린다

    def log_message(self, *a):
        pass  # 접근 기록을 남기지 않는다

    def _json(self, code, d):
        body = json.dumps(d, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _check(self):
        """(폴더 항목, None) 또는 (None, 이미 보낸 거부)."""
        if self.headers.get("Host") != HOST or self.headers.get("Origin") is not None:  # DNS 리바인딩 · 브라우저 페이지
            return None, self._json(403, {"error": "허용하지 않는 요청"})
        m = PATH_RE.fullmatch(self.path)
        if not m:
            return None, self._json(404, {"error": "없는 경로"})
        e = secret_store.get(fid=m.group(1))
        if not e:
            return None, self._json(404, {"error": "알 수 없는 폴더"})
        got = self.headers.get("Authorization") or ""
        if not hmac.compare_digest(got.encode(), f"Bearer {e['key']}".encode()):
            return None, self._json(403, {"error": "중계 토큰이 틀렸다"})
        return e, None

    def _relay(self):
        e, _ = self._check()
        if not e:
            return
        body = b""
        if self.command != "GET":
            if self.headers.get("Transfer-Encoding"):
                return self._json(411, {"error": "Content-Length가 필요하다"})
            n = self.headers.get("Content-Length") or "0"
            n = int(n) if n.isdigit() else -1
            if n < 0 or n > MAX_BODY:
                return self._json(413, {"error": "요청이 너무 크다"})
            body = self.rfile.read(n)
        u = urllib.parse.urlsplit(e["room_url"].rstrip("/") + "/mcp")
        conn_cls = http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection
        hdr = {h: self.headers[h] for h in PASS_HEADERS if self.headers.get(h) is not None}
        hdr["User-Agent"] = self.headers.get("User-Agent") or "beot-proxy/1"  # 프로젝트는 UA로 에이전트 종류를 본다. Cloudflare는 Python 기본 UA를 막는다
        hdr["Authorization"] = f"Bearer {e['token']}"
        try:
            conn = conn_cls(u.netloc, timeout=None if self.command == "GET" else TIMEOUT)
            conn.request(self.command, u.path, body=body if self.command != "GET" else None, headers=hdr)
            r = conn.getresponse()
        except (OSError, http.client.HTTPException):
            return self._json(502, {"error": "프로젝트 서버에 연결하지 못했다"})
        try:
            first = b""
            ray = (r.getheader("CF-RAY") or "").strip()
            if r.status in CF_BLOCK and RAY_RE.fullmatch(ray):  # CF-RAY는 터널을 지나는 모든 응답에 붙는다: 차단 코드만 본다(벗 서버의 500 · 404 글자 오류는 그대로)
                first = r.read(MAX_ERR)
                if len(first) < MAX_ERR and not _beot_error(first):  # 상한까지 찼으면 잘린 본문이라 판정하지 않고 그대로 넘긴다(Cloudflare 차단 본문은 1KB 안팎). Cloudflare가 막았다: 원래 본문에는 그 PC의 IP가 들어 있을 수 있어 넘기지 않는다
                    return self._json(r.status, {"error": f"Cloudflare가 요청을 막았다(Ray {ray}). 서버장이 Cloudflare 보안 이벤트에서 이 Ray로 원인을 찾는다", "cf_ray": ray})
            self.send_response(r.status, r.reason)
            for k, v in r.getheaders():
                if k.lower() not in HOP:
                    self.send_header(k, v)
            self.end_headers()
            if first:
                self.wfile.write(first)
            while chunk := r.read1(65536):
                self.wfile.write(chunk)
                self.wfile.flush()
        except (OSError, http.client.HTTPException):
            pass  # 에이전트나 프로젝트 서버가 끊었다
        finally:
            conn.close()

    def do_GET(self):
        if self.path.startswith("/health?"):
            if self.headers.get("Host") != HOST or self.headers.get("Origin") is not None:
                return self._json(403, {"error": "허용하지 않는 요청"})
            n = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).get("n", [""])[0]
            if not re.fullmatch(r"[0-9a-f]{32}", n):
                return self._json(400, {"error": "n이 필요하다"})
            return self._json(200, {"beot_proxy": 1, "proof": proof(n)})
        self._relay()

    do_POST = do_DELETE = _relay


class Server(http.server.ThreadingHTTPServer):
    allow_reuse_address = False  # Windows의 SO_REUSEADDR은 다른 프로세스가 같은 포트를 가로채게 한다
    daemon_threads = True

    def server_bind(self):
        if os.name == "nt":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def health(timeout=1.0):
    """'ok'(우리 대리) / 'other'(다른 프로그램이 포트를 잡음) / None(응답 없음)."""
    n = secrets.token_hex(16)
    conn = http.client.HTTPConnection(HOST, timeout=timeout)  # urllib이 아니다: 시스템 프록시 설정을 타지 않게 한다
    try:
        conn.request("GET", f"/health?n={n}")
        r = conn.getresponse()
        if r.status != 200:
            return "other"
        d = json.loads(r.read(4096))
    except (OSError, ValueError, http.client.HTTPException):
        return None
    finally:
        conn.close()
    return "ok" if isinstance(d, dict) and hmac.compare_digest(str(d.get("proof", "")), proof(n)) else "other"


OTHER_MSG = f"다른 프로그램이 {HOST}를 쓰고 있어 벗 토큰 중계를 켜지 못했다. 에이전트의 프로젝트 연결이 끊긴다. 그 프로그램을 끄고 벗 앱을 다시 켠다"


def ensure_proxy(spawn=None, wait=3.0):
    """대리가 없으면 분리 프로세스로 켠다. 오류 글(다른 프로그램이 포트를 잡음 · 켜지 못함) 또는 None."""
    st = health()
    if st == "ok":
        return None
    if st == "other":
        return OTHER_MSG
    if spawn is None:
        import subprocess

        from . import paths, start
        spawn = lambda: subprocess.Popen(paths.self_cmd("proxy"), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,  # noqa: E731
                                         stderr=subprocess.DEVNULL, creationflags=start.DETACH, close_fds=True)
    spawn()
    end = time.monotonic() + wait
    while time.monotonic() < end:
        time.sleep(0.2)
        st = health(0.5)
        if st == "ok":
            return None
        if st == "other":
            return OTHER_MSG
    return "벗 토큰 중계를 켜지 못했다. 에이전트의 프로젝트 연결이 끊긴다. 벗 앱을 다시 켠다"


def serve():
    """이미 켜져 있으면(포트를 잡지 못하면) 조용히 끝낸다: 단일 실행은 포트 bind가 보증한다."""
    try:
        srv = Server(("127.0.0.1", PORT), Handler)
    except OSError:
        return 1
    secret_store.proxy_secret()  # 첫 health 전에 만든다
    srv.serve_forever()
    return 0


def main(argv=None):
    import argparse
    argparse.ArgumentParser(description=f"벗 토큰 중계를 {HOST}에 켠다. 벗 앱 · 무인 도우미가 알아서 켠다").parse_args(argv)
    return serve()
