"""토큰 대리(설계 S17b-T T-2): 가짜 프로젝트 서버로 중계 · 거부 · health 증명. 실행: python test_proxy.py"""
import _path  # noqa: F401
import http.client
import http.server
import json
import tempfile
import threading
from pathlib import Path

from beot import proxy, secret_store

seen = []


class Room(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *a):
        pass

    def _go(self):
        n = int(self.headers.get("Content-Length") or 0)
        seen.append({"method": self.command, "path": self.path, "headers": dict(self.headers), "body": self.rfile.read(n)})
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Mcp-Session-Id", "sess-1")
        self.end_headers()
        for i in range(3):  # 길이 없는 SSE 조각
            self.wfile.write(f"data: {i}\n\n".encode())
            self.wfile.flush()

    do_GET = do_POST = do_DELETE = _go


room = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Room)
threading.Thread(target=room.serve_forever, daemon=True).start()
TOKEN = "R" * 32
a, b = Path(tempfile.mkdtemp()) / "a", Path(tempfile.mkdtemp()) / "b"
key_a = secret_store.put(a, f"http://127.0.0.1:{room.server_address[1]}", TOKEN)
key_b = secret_store.put(b, "http://127.0.0.1:9", "Q" * 32)

srv = proxy.Server(("127.0.0.1", 0), proxy.Handler)
port = srv.server_address[1]
proxy.HOST = f"127.0.0.1:{port}"  # 시험은 빈 포트를 쓴다(47811은 진짜 대리 자리)
threading.Thread(target=srv.serve_forever, daemon=True).start()
path_a = f"/r/{secret_store.folder_id(a)}/mcp"


def call(method, path, key=None, extra=None, body=b""):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    h = {**({"Authorization": f"Bearer {key}"} if key else {}), **(extra or {})}
    c.request(method, path, body=body if method != "GET" else None, headers=h)
    r = c.getresponse()
    out = r.status, dict(r.getheaders()), r.read()
    c.close()
    return out


# 중계: 프로젝트 서버는 프로젝트 토큰을 받고(대리 열쇠는 받지 않는다), SSE 조각과 Mcp-Session-Id가 그대로 돌아온다
st, hdr, body = call("POST", path_a, key_a, {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
                                             "Mcp-Session-Id": "sess-1", "Cookie": "x=1", "User-Agent": "claude-code/9"}, b'{"jsonrpc":"2.0"}')
assert st == 200 and body == b"data: 0\n\ndata: 1\n\ndata: 2\n\n", (st, body)
assert hdr.get("Mcp-Session-Id") == "sess-1"
got = seen[-1]
assert got["path"] == "/mcp" and got["body"] == b'{"jsonrpc":"2.0"}'
assert got["headers"]["Authorization"] == f"Bearer {TOKEN}" and key_a not in json.dumps(got["headers"])
assert "Cookie" not in got["headers"] and got["headers"]["User-Agent"] == "claude-code/9" and got["headers"]["Mcp-Session-Id"] == "sess-1"
assert TOKEN not in json.dumps(hdr) and TOKEN.encode() not in body, "응답에 프로젝트 토큰이 없다"
assert call("GET", path_a, key_a)[0] == 200 and seen[-1]["method"] == "GET"
assert call("DELETE", path_a, key_a)[0] == 200 and seen[-1]["method"] == "DELETE"
g = Path(tempfile.mkdtemp()) / "guide"  # 1.1.7 안내 폴더: 저장한 주소가 <프로젝트>/guide면 안내 MCP(/guide/mcp)로 넘긴다
key_g = secret_store.put(g, f"http://127.0.0.1:{room.server_address[1]}/guide", "gb_" + "g" * 32)
assert call("POST", f"/r/{secret_store.folder_id(g)}/mcp", key_g, {"Content-Type": "application/json"}, b"{}")[0] == 200 and seen[-1]["path"] == "/guide/mcp"
assert seen[-1]["headers"]["Authorization"] == "Bearer gb_" + "g" * 32

# 거부
n = len(seen)
assert call("POST", path_a, "bp_" + "0" * 32)[0] == 403, "열쇠 틀림"
assert call("POST", path_a, key_b)[0] == 403, "다른 폴더의 열쇠"
assert call("POST", path_a)[0] == 403, "열쇠 없음"
assert call("POST", path_a, key_a, {"Origin": "https://evil.example"})[0] == 403, "브라우저 페이지"
assert call("POST", path_a, key_a, {"Host": "evil.example"})[0] == 403, "DNS 리바인딩"
assert call("POST", "/r/" + "0" * 16 + "/mcp", key_a)[0] == 404, "모르는 폴더"
assert call("POST", path_a + "/../x", key_a)[0] == 404 and call("POST", "/mcp", key_a)[0] == 404
assert call("POST", path_a, key_a, {"Transfer-Encoding": "chunked"})[0] == 411
assert len(seen) == n, "거부한 요청은 프로젝트 서버로 가지 않는다"
st, _h, body = call("POST", f"/r/{secret_store.folder_id(b)}/mcp", key_b)
assert st == 502 and "Q" * 32 not in body.decode(), "닿지 않는 프로젝트는 502, 토큰은 글에 없다"

# health 증명: 우리 대리는 ok, 증명을 못 하는 다른 프로그램은 other, 없으면 None
assert proxy.health() == "ok"
assert proxy.ensure_proxy_real(spawn=lambda: 1 / 0) is None, "있으면 켜지 않는다"
fake = http.server.ThreadingHTTPServer(("127.0.0.1", 0), type("F", (http.server.BaseHTTPRequestHandler,), {
    "log_message": lambda *a: None,
    "do_GET": lambda s: (s.send_response(200), s.end_headers(), s.wfile.write(b'{"beot_proxy":1,"proof":"00"}'))}))
threading.Thread(target=fake.serve_forever, daemon=True).start()
proxy.HOST = f"127.0.0.1:{fake.server_address[1]}"
assert proxy.health() == "other" and proxy.ensure_proxy_real(spawn=lambda: 1 / 0) == proxy.OTHER_MSG
fake.shutdown()
fake.server_close()
spawned = []
assert proxy.health() is None
assert proxy.ensure_proxy_real(spawn=lambda: spawned.append(1), wait=0.5) and spawned == [1], "없으면 켜 보고, 끝내 없으면 오류 글"

# 같은 포트를 두 번 잡지 못한다(단일 실행)
try:
    proxy.Server(("127.0.0.1", port), proxy.Handler)
    raise AssertionError("두 번째 bind가 되면 안 된다")
except OSError:
    pass
print("OK test_proxy")
