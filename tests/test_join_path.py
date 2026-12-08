"""A96: 앱이 켜진 뒤 설치한 에이전트도 찾는다(레지스트리 PATH 다시 읽기). 실행: python test_join_path.py"""
import _path  # noqa: F401
import os
import tempfile
from pathlib import Path

from beot import join

tmp = Path(tempfile.mkdtemp())
(tmp / "codex.cmd").write_text("@echo off\n", encoding="utf-8")
(tmp / "claude.cmd").write_text("@echo off\n", encoding="utf-8")
saved_path, saved_reg = os.environ["PATH"], join._registry_path
try:
    os.environ["PATH"] = os.environ.get("SystemRoot", r"C:\Windows")  # 앱이 켜질 때의 PATH: 새 설치 폴더가 없다
    calls = []
    join._registry_path = lambda: (calls.append(1), os.pathsep.join([os.environ["SystemRoot"], str(tmp)]))[1]  # 설치 뒤 레지스트리
    if os.name == "nt":
        assert join.which("codex") and Path(join.which("codex")).parent == tmp, "앱을 다시 켜지 않아도 codex를 찾는다"
        assert str(tmp) in os.environ["PATH"].split(os.pathsep), "새 터미널이 물려받도록 프로세스 PATH에 더한다"
        n = len(calls)
        assert join.which("claude") and len(calls) == n, "이미 찾으면 레지스트리를 다시 읽지 않는다"
        assert os.environ["PATH"].split(os.pathsep).count(str(tmp)) == 1
        join.which("no-such-agent-xyz")
        assert os.environ["PATH"].split(os.pathsep).count(str(tmp)) == 1, "여러 번 읽어도 PATH가 늘어나지 않는다"
        st = {a["id"]: a["installed"] for a in join.mcp_status(tmp)}
        assert st["codex"] and st["claude"]
    join._registry_path = saved_reg
    if os.name == "nt":
        assert isinstance(join._registry_path(), str)  # 실제 레지스트리를 읽어도 오류가 없다
finally:
    os.environ["PATH"], join._registry_path = saved_path, saved_reg
print("test_join_path OK")
