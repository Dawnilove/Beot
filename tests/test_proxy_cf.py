"""1.2.4 B4: 위쪽이 Cloudflare 차단(403 + CF-RAY + 벗 형식이 아닌 본문)이면 중계가 안내 JSON을 돌려준다. 실행: python tests\\test_proxy_cf.py"""
import _path  # noqa: F401
import http.client
import http.server
import json
import tempfile
import threading
from pathlib import Path

from beot import proxy, secret_store

mode = {"v": ""}
CF_BODY = b'{"title":"Access denied","ip":"203.0.113.9","detail":"' + b"x" * 600 + b'"}'  # 가짜 IP가 들어 있다(그대로 넘기면 안 된다)


class Room(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *a):
        pass

    def _go(self):
        n = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(n)
        m = mode["v"]
        if m == "cf":
            self.send_response(403)
            self.send_header("CF-RAY", "8abc123def456-HKG")
            self.send_header("Content-Type", "application/json")
            self.send_header("X-Frame-Options", "SAMEORIGIN")
            self.end_headers()
            self.wfile.write(CF_BODY)
        elif m == "cf_html":
            self.send_response(403)
            self.send_header("cf-ray", "8abc123def456-ICN")
            self.end_headers()
            self.wfile.write(b"<html>blocked</html>")
        elif m == "beot_json":
            self.send_response(403)
            self.send_header("CF-RAY", "8abc123def456-HKG")  # 터널을 거치면 CF-RAY는 벗 서버 응답에도 붙는다
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"error": "forbidden tool"}')
        elif m == "beot_text":
            self.send_response(401)
            self.send_header("CF-RAY", "8abc123def456-HKG")
            self.end_headers()
            self.wfile.write(b"unauthorized")
        elif m == "beot_500":  # 벗 서버(Starlette)의 평범한 글자 오류에도 CF-RAY가 붙는다
            self.send_response(500)
            self.send_header("CF-RAY", "8abc123def456-HKG")
            self.end_headers()
            self.wfile.write(b"Internal Server Error")
        elif m == "cf_429":
            self.send_response(429)
            self.send_header("CF-RAY", "8abc123def456-HKG")
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(CF_BODY)
        elif m in ("deep", "beot_big"):  # 보안 검토(1.2.4) 낮음 2건: 깊은 JSON · 64KB 넘는 벗 오류
            self.send_response(403)
            self.send_header("CF-RAY", "8abc123def456-HKG")
            self.end_headers()
            self.wfile.write(b"[" * 5000 if m == "deep" else json.dumps({"error": "x" * 70000}).encode())
        elif m == "no_ray":
            self.send_response(403)
            self.end_headers()
            self.wfile.write(b"<html>nginx</html>")
        else:  # SSE 200
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("CF-RAY", "8abc123def456-HKG")
            self.end_headers()
            for i in range(3):
                self.wfile.write(f"data: {i}\n\n".encode())
                self.wfile.flush()

    do_GET = do_POST = do_DELETE = _go


room = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Room)
threading.Thread(target=room.serve_forever, daemon=True).start()
a = Path(tempfile.mkdtemp()) / "a"
key = secret_store.put(a, f"http://127.0.0.1:{room.server_address[1]}", "R" * 32)
srv = proxy.Server(("127.0.0.1", 0), proxy.Handler)
port = srv.server_address[1]
proxy.HOST = f"127.0.0.1:{port}"  # 시험은 빈 포트를 쓴다(47811은 진짜 중계 자리)
threading.Thread(target=srv.serve_forever, daemon=True).start()
path = f"/r/{secret_store.folder_id(a)}/mcp"


def call(m):
    mode["v"] = m
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    c.request("POST", path, body=b"{}", headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    r = c.getresponse()
    out = r.status, dict(r.getheaders()), r.read()
    c.close()
    return out


def check(name, ok):
    assert ok, name
    print("ok -", name)


st, hdr, body = call("cf")
j = json.loads(body)
check("① Cloudflare 모양 403 → 같은 상태 + 안내 JSON + cf_ray", st == 403 and "Cloudflare" in j["error"] and "8abc123def456-HKG" in j["error"] and j["cf_ray"] == "8abc123def456-HKG")
check("① 원래 본문(IP)은 넘기지 않는다", b"203.0.113.9" not in body and "X-Frame-Options" not in hdr and "CF-RAY" not in hdr)
st, hdr, body = call("cf_html")
check("① HTML 본문도 안내 JSON(상태 유지)", st == 403 and json.loads(body)["cf_ray"] == "8abc123def456-ICN")
st, hdr, body = call("beot_json")
check("② 벗 서버의 403 JSON은 그대로", st == 403 and body == b'{"error": "forbidden tool"}')
st, hdr, body = call("beot_text")
check("② 벗 서버의 짧은 글자(unauthorized)는 그대로", st == 401 and body == b"unauthorized")
st, hdr, body = call("no_ray")
check("② CF-RAY가 없으면 그대로", st == 403 and body == b"<html>nginx</html>")
st, hdr, body = call("beot_500")
check("④ Ray가 있는 500 글자 본문은 그대로", st == 500 and body == b"Internal Server Error")
st, hdr, body = call("cf_429")
check("⑤ Ray가 있는 429 Cloudflare 모양 본문 → 안내 JSON", st == 429 and json.loads(body)["cf_ray"] == "8abc123def456-HKG" and b"203.0.113.9" not in body)
st, hdr, body = call("deep")
check("⑥ 깊게 중첩된 본문도 연결을 끊지 않고 안내 JSON", st == 403 and json.loads(body)["cf_ray"] == "8abc123def456-HKG")
st, hdr, body = call("beot_big")
check("⑦ 64KB 넘는 벗 오류는 잘라 판정하지 않고 그대로", st == 403 and json.loads(body)["error"] == "x" * 70000)
st, hdr, body = call("sse")
check("③ 200 SSE는 그대로", st == 200 and body == b"data: 0\n\ndata: 1\n\ndata: 2\n\n" and hdr.get("Content-Type") == "text/event-stream")
print("OK")
