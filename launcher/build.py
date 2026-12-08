"""런처 릴리스 빌드: 경로 정보가 exe에 들어가지 않게(사용자 이름·작업 폴더) 경로를 바꿔서 cargo build --release 를 한다.
실행: python launcher\\build.py   (cargo가 PATH에 있어야 한다)
"""
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
home = Path.home()
maps = [(home / ".cargo", "/cargo"), (home / ".rustup", "/rustup"), (HERE.parent, "/src")]
env = {**os.environ, "RUSTFLAGS": " ".join(f"--remap-path-prefix={a}={b}" for a, b in maps)}
sys.exit(subprocess.run(["cargo", "build", "--release"], cwd=HERE, env=env).returncode)
