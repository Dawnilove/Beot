"""1.2.3 안정화 시험(2026-11-25 P0.5 발견 2 · 4). 실행: python tests/test_stability_123.py
가짜 winreg · 가짜 프로세스 목록만 쓴다. 이 PC의 사용자 환경 변수 · 레지스트리 · 프로세스는 건드리지 않는다."""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)
import contextlib
import io
import json
import os
import sys
import tempfile
import types
from pathlib import Path

from beot import start

# 결함 1: 앱이 물려받은 옛 비밀값보다 레지스트리(사용자 환경 변수)의 새 값을 쓴다
if os.name == "nt":
    reg = {}
    fake = types.ModuleType("winreg")
    fake.HKEY_CURRENT_USER = "HKCU"
    fake.OpenKey = lambda root, sub, *a: contextlib.nullcontext((root, sub))

    def _query(k, name):
        assert k == ("HKCU", "Environment"), k
        if name not in reg:
            raise FileNotFoundError(name)
        return reg[name], 1
    fake.QueryValueEx = _query
    real_winreg = sys.modules.get("winreg")
    sys.modules["winreg"] = fake
    N, OTHER = start.secret_name("TUNNEL_TOKEN", "beotp05test"), start.secret_name("TUNNEL_TOKEN", "nova")
    saved = {n: os.environ.get(n) for n in (N, OTHER)}
    try:
        os.environ[N], reg[N] = "OLD-fake", "NEW-fake"  # 앱을 띄울 때 물려받은 옛 값 · 프로젝트를 다시 만들 때 저장한 새 값
        assert start.read_secret(N) == "NEW-fake", start.read_secret(N)
        del reg[N]
        assert start.read_secret(N) == "OLD-fake", "레지스트리에 없으면(셸에서만 정한 값) 프로세스 환경을 쓴다"
        reg[N] = ""
        assert start.read_secret(N) == "", "레지스트리에서 비운 값(--connect-off)을 옛 프로세스 값으로 되살리지 않는다"
        os.environ.pop(OTHER, None); reg[OTHER] = "nova-fake"
        reg[N] = "NEW-fake"
        assert start.read_secret(OTHER) == "nova-fake" and start.read_secret(N) == "NEW-fake", "이름마다 따로 읽는다"
    finally:
        for n, v in saved.items():
            os.environ.pop(n, None) if v is None else os.environ.__setitem__(n, v)
        if real_winreg is None:
            sys.modules.pop("winreg", None)
        else:
            sys.modules["winreg"] = real_winreg
    print("PASS: 결함 1 — 레지스트리의 새 비밀값이 물려받은 옛 값보다 앞선다")

# 결함 3: 감시만 죽고 남은 이 프로젝트의 터널을 [끄기]가 끝낸다. 다른 프로젝트 · 다른 설치의 cloudflared는 그대로
OUR = str(start.HERE / "tools" / "cloudflared.exe")
d = Path(tempfile.mkdtemp())
(d / start.CONFIG).write_text(json.dumps({"room": "t3", "owner": "a", "git": "local", "port": 8790}), encoding="utf-8")
alive = {77: "python.exe", 5000: "beot.exe", **dict.fromkeys((10, 11, 12, 13), "cloudflared.exe")}  # 77: 이 프로젝트의 서버(포트 주인), 5000: 다른 프로젝트의 살아 있는 감시
killed, busy, listed = [], [True], []
real = (start._proc_name, start._proc_started, start._answers_as, start._port_owner, start._kill_tree, start.port_busy, start._list_cloudflared)
start._proc_name = lambda pid: alive.get(pid)
start._proc_started = lambda pid: 1.0  # 시작 시각을 모르면 터널을 끄지 않는다(D3): 아주 오래전에 켠 것으로 한다
start._answers_as = lambda data_dir: True
start._port_owner = lambda port: 77
start._kill_tree = lambda pid: (killed.append(pid), busy.__setitem__(0, False))
start.port_busy = lambda port=start.PORT: busy[0]
start._list_cloudflared = lambda: listed.append(1) or [(10, 4242, OUR), (11, 5000, OUR), (12, 4242, r"C:\Program Files\Beot\tools\cloudflared.exe"), (13, 999, OUR)]
try:
    (d / start.PIDFILE).write_text("4242")  # 감시(4242)는 이미 죽었다
    (d / start.TUNNEL_PID).write_text("10")  # 1.2.4: 감시가 켠 터널의 번호를 기록해 둔다(부모 번호로 찾지 않는다)
    with contextlib.redirect_stdout(io.StringIO()):
        assert start.stop_room(d) == 0
    assert sorted(killed) == [10, 77], killed  # 10: 부모가 이 프로젝트의 죽은 감시인 우리 터널. 11(부모가 살아 있음) · 12(다른 설치) · 13(다른 감시)은 그대로
    killed.clear(); busy[0] = True; alive[10] = "chrome.exe"  # R7: 목록을 읽은 뒤 끄기 전에 10번이 다른 프로그램에 재사용됐다
    (d / start.PIDFILE).write_text("4242")
    (d / start.TUNNEL_PID).write_text("10")
    with contextlib.redirect_stdout(io.StringIO()):
        assert start.stop_room(d) == 0
    assert killed == [77], killed
    alive[10] = "cloudflared.exe"
    killed.clear(); listed.clear(); busy[0] = True; alive[4242] = "beot.exe"
    (d / start.PIDFILE).write_text("4242")  # 감시가 살아 있으면 트리 종료로 충분하다: 목록을 부르지 않는다(끄기가 느려지지 않게)
    with contextlib.redirect_stdout(io.StringIO()):
        assert start.stop_room(d) == 0
    assert killed == [4242] and listed == [], (killed, listed)
    killed.clear(); busy[0] = True; alive[4242] = "chrome.exe"
    (d / start.PIDFILE).write_text("4242")  # 번호가 다른 프로그램에 재사용됐다: 아무것도 끝내지 않는다
    with contextlib.redirect_stdout(io.StringIO()):
        assert start.stop_room(d) == 1
    assert killed == [], killed
finally:
    (start._proc_name, start._proc_started, start._answers_as, start._port_owner, start._kill_tree, start.port_busy, start._list_cloudflared) = real
print("PASS: 결함 3 — 감시가 죽어 남은 이 프로젝트의 터널만 끝낸다(끄기 직전에 이름을 다시 본다: R7)")

# 보안 검토 R2: 기록에 남는 벗의 토큰 모양을 가린다. 모두 가짜 값(접두사 + 32자 16진수)
h = "0123456789abcdef" * 2
hide = lambda s: start.SECRET_RE.sub("<숨김>", s)  # noqa: E731
for k in [f"{p}_{h}" for p in ("rs", "ra", "sc", "rd", "lt", "adm", "tk", "ws", "bh")] + ["ghp_" + "x" * 30, "eyJ" + "a" * 30, "sk-ant-" + "b" * 30]:
    assert k not in hide(f"오류: {k} 끝") and "<숨김>" in hide(f"오류: {k} 끝"), k
for k in (f"http://127.0.0.1:8781/ui#t=rs_{h}", "http://x/ui#k=abc"):
    assert hide(k).endswith("<숨김>") and "rs_" not in hide(k) and "abc" not in hide(k), hide(k)
for s in ("평범한 문장 lt_short", r"C:\Users\x\proj\rs_notes.md", "프로젝트 team_a · adm_page · ra_1234", "sc_" + "g" * 20):
    assert hide(s) == s, s
print("PASS: R2 — 세션 · 리더 · 1회용 · 관리 토큰과 #t= 링크를 가린다. 평범한 글은 그대로")

# 보안 검토 R4: 기록을 읽다 OSError가 나도 파이썬 오류 대신 기록 위치를 알린다
d4 = Path(tempfile.mkdtemp())
(d4 / "tunnel.log").write_text("x\n", encoding="utf-8"); (d4 / "server.log").write_text("y\n", encoding="utf-8")
real_rt = Path.read_text
Path.read_text = lambda self, *a, **k: (_ for _ in ()).throw(PermissionError(13, "잠김")) if self.suffix == ".log" else real_rt(self, *a, **k)
try:
    assert start.last_log_line(d4, 0) == f"기록: {d4 / 'server.log'}", start.last_log_line(d4, 0)
finally:
    Path.read_text = real_rt
assert start.last_log_line(d4, 0) == "마지막 기록(tunnel.log): x" or start.last_log_line(d4, 0) == "마지막 기록(server.log): y"
print("PASS: R4 — 기록을 못 읽어도 실패 문구가 나온다")
print("OK: 1.2.3 안정화 시험 통과")
