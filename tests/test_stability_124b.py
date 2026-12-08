"""1.2.4 2차 D 시험(D1 · D2 · D3 · D6). 실행: python tests/test_stability_124b.py
가짜 os.environ · 가짜 프로세스 함수 · 가짜 subprocess.run만 쓴다. 이 PC의 프로세스 · 환경 변수 · 레지스트리는 건드리지 않는다."""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)
import contextlib
import os
import tempfile
import time
import traceback
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from beot import app, paths, start

FAKE = "x" * 8  # 값은 가짜. 이름만 본다


@contextlib.contextmanager
def fake_env(names, prefix="BEOT_"):
    """os.environ을 가짜로 바꾸고 paths.env_prefix가 prefix를 돌려주게 한다."""
    with mock.patch.dict(os.environ, {n: FAKE for n in names}, clear=True), mock.patch.object(paths, "env_prefix", lambda: prefix):
        yield


def d1_installed_vs_portable():
    inst, port, port2 = "BEOT_", "BEOT_PABC123_", "BEOT_PDEF456_"
    names = [f"{p}{k}_T5" for p in (inst, port, port2) for k in ("TUNNEL_TOKEN", "ADMIN_TOKEN")] + [f"{inst}TUNNEL_TOKEN_NOVA", "BEOT_NICK", f"{port}NICK"]
    with fake_env(names, inst):  # 설치판: 같은 프로젝트 이름이어도 포터블 것은 뺀다
        env = start.child_env("t5")
        assert {"BEOT_TUNNEL_TOKEN_T5", "BEOT_ADMIN_TOKEN_T5", "BEOT_NICK", f"{port}NICK"} <= set(env), sorted(env)
        assert not [k for k in env if k.startswith(("BEOT_PABC123_TUNNEL", "BEOT_PABC123_ADMIN", "BEOT_PDEF456_")) or k.endswith("_NOVA")], sorted(env)
    with fake_env(names, port):  # 포터블: 설치판 것과 다른 포터블 것은 뺀다
        env = start.child_env("t5")
        assert f"{port}TUNNEL_TOKEN_T5" in env and f"{port}ADMIN_TOKEN_T5" in env, sorted(env)
        assert not [k for k in env if k.startswith(("BEOT_TUNNEL", "BEOT_ADMIN", "BEOT_PDEF456_"))], sorted(env)


def d2_connect_exact():
    names = ["BEOT_CONNECT_A_TEAM", "BEOT_CONNECT_A_X_TEAM", "BEOT_CONNECT_ZZ_TEAM", "BEOT_CONNECT_B_TEAM"]  # x_team의 a 연결 · 설정에 없는 zz · 내 b
    with fake_env(names):
        env = start.child_env("team", conns=["a", "b"])
        assert sorted(k for k in env if k.startswith("BEOT_CONNECT")) == ["BEOT_CONNECT_A_TEAM", "BEOT_CONNECT_B_TEAM"], sorted(env)
        assert not any(k.startswith("BEOT_CONNECT") for k in start.child_env("team"))  # 연결 이름을 모르면 남기지 않는다


def d3_unknown_start_time_kept():
    d = Path(tempfile.mkdtemp())
    killed = []
    real = {k: getattr(start, k) for k in ("_proc_name", "_proc_started", "_kill_tree")}
    start._proc_name, start._kill_tree = (lambda pid: "cloudflared.exe"), killed.append
    try:
        for started, want, kept in ((None, [], True), (time.time() + 100, [], False), (time.time() - 100, [10], False)):
            killed.clear()
            (d / start.TUNNEL_PID).write_text("10")
            start._proc_started = lambda pid, s=started: s
            start._kill_own_tunnel(d)
            assert killed == want and (d / start.TUNNEL_PID).exists() == kept, (started, killed)  # 시각을 모르면 기록을 남긴다(E4)
    finally:
        for k, v in real.items():
            setattr(start, k, v)


def d6_cli_message():
    def run(rc, out="", err=""):
        with mock.patch.object(app.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=rc, stdout=out, stderr=err)):
            return app.Controller._cli(SimpleNamespace(host_home=Path(tempfile.gettempdir())), "--room", "x")
    tok = "tk_" + "0123456789abcdef" * 2
    r = run(1, out="[터널]\n진행 줄", err=f"설명 1\n설명 2 {tok}\n실패: 서버")
    assert r["error"].splitlines() == ["설명 1", "설명 2 <숨김>", "실패: 서버"] and tok not in r["error"], r  # 앞 줄이 잘리지 않고 비밀은 가린다
    r = run(0, out=f"a\nb\nc\nd {tok}")
    assert r == {"ok": True, "log": "b\nc\nd <숨김>"}, r
    assert run(2) == {"error": "실패(2)"}


fails = 0
for fn in (d1_installed_vs_portable, d2_connect_exact, d3_unknown_start_time_kept, d6_cli_message):
    try:
        fn()
        print("PASS:", fn.__name__)
    except Exception:
        fails += 1
        print("FAIL:", fn.__name__)
        traceback.print_exc(limit=-2)
if fails:
    raise SystemExit(f"{fails}개 실패")
print("OK: 1.2.4 2차 D 시험 통과")
