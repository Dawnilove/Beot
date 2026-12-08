"""tools/run_tests.py의 시험 환경: 임시 폴더 위치 · git 천장 · 지우기 · 새 tmp* 비교. 가짜 root만 쓴다(진짜 .test-tmp를 건드리지 않는다)."""
import os
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import run_tests  # noqa: E402

with tempfile.TemporaryDirectory(prefix="한글 경로 ") as folder:
    root = Path(folder)
    env = run_tests.test_env(root, 4242)
    mine = root / ".test-tmp" / "4242"
    assert mine.is_dir(), "이 실행의 폴더를 만든다"
    assert env["TEMP"] == env["TMP"] == env["TMPDIR"] == str(mine), "임시 폴더 3개 변수가 같은 폴더"
    assert env["GIT_CEILING_DIRECTORIES"] == str(root / ".test-tmp"), "git 천장은 .test-tmp"
    assert env["PYTHONUTF8"] == "1"

    # 한글 경로의 가짜 저장소 아래에서 git이 저장소를 찾지 못한다
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    (mine / "x").mkdir()
    r = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=mine / "x", env=env, capture_output=True, text=True)
    assert r.returncode != 0, f"천장이 막아야 한다: {r.stdout}{r.stderr}"
    env2 = {k: v for k, v in env.items() if k != "GIT_CEILING_DIRECTORIES"}
    assert subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=mine / "x", env=env2, capture_output=True).returncode == 0, "천장이 없으면 찾는다(시험이 의미 있음)"

    # 읽기 전용 파일이 든 폴더도 지운다. 다른 pid 폴더는 그대로
    other = root / ".test-tmp" / "1"
    other.mkdir()
    ro = mine / "x" / "obj"
    ro.write_text("a")
    os.chmod(ro, stat.S_IREAD)
    run_tests.remove_tree(mine)
    assert not mine.exists() and other.exists(), "자기 폴더만 지운다"

    # 새 tmp* 비교
    (root / "tmpold").mkdir()
    before = {p.name for p in root.glob("tmp*")}
    assert run_tests.new_tmp(root, before) == []
    (root / "tmpnew").mkdir()
    assert run_tests.new_tmp(root, before) == ["tmpnew"], "실행 전에 없던 이름만"
print("ALL PASS")
