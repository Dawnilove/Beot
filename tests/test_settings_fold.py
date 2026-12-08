"""설정 카드 접힘 복원 시험(node 필요): tests/settings_fold_check.js를 돌려 종료 코드와 끝 줄 OK를 본다."""
import shutil
import subprocess
import sys
from pathlib import Path

node = shutil.which("node")
if not node:
    print("SKIP  node가 PATH에 없어 건너뛴다")  # run_tests.py의 SKIP 표기와 같은 말투. 종료 코드는 0
    sys.exit(0)
r = subprocess.run([node, str(Path(__file__).with_name("settings_fold_check.js"))], capture_output=True, text=True, encoding="utf-8", errors="replace",
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
out = (r.stdout + r.stderr).strip()
if r.returncode != 0 or not out.endswith("OK"):
    print(out)
    sys.exit(1)
print("OK")
