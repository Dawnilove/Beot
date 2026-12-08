"""build_exe.py의 MODULES가 beot_main의 모든 하위 명령을 담는다. 빠지면 설치 파일에서 `beot <명령>`이 ModuleNotFoundError로 죽는다(M2에서 beot agent가 그랬다)."""
import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
commands = ast.literal_eval(re.search(r"^COMMANDS = (\(.*\))", (ROOT / "beot" / "main.py").read_text(encoding="utf-8"), re.M).group(1))
modules = ast.literal_eval(re.search(r"^MODULES = (\[.*?\])", (ROOT / "build_exe.py").read_text(encoding="utf-8"), re.M).group(1))
missing = [c for c in commands if f"beot.{c}" not in modules]
assert not missing, f"build_exe.py MODULES에 빠진 명령: {missing}"
assert "beot.tf_check" in modules and "beot.orca_auto" in modules
print("OK test_build_modules")
