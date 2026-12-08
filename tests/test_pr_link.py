"""M5a-H: prLink(state, r) — GitHub 방식 + 정상 repo · 정수 PR일 때만 PR 주소. 실행: python test_pr_link.py"""
import _path  # noqa: F401
import json
import shutil
import subprocess
from pathlib import Path

from _js import grab, ui_source

ROOT = Path(__file__).resolve().parent.parent
if not shutil.which("node"):
    print("SKIP node가 없어 시험을 건너뛴다")
    raise SystemExit(0)
app = ui_source()
gh = {"git": {"provider": "github", "repo": "a-b/c.d"}}
js = grab(app, "prLink") + f"""
const gh = {json.dumps(gh)}, out = [];
out.push(prLink(gh, {{pr: 7}}));
out.push(prLink({{git: {{provider: null, repo: null}}}}, {{pr: 7}}));
out.push(prLink({{git: {{provider: "github", repo: "a/b/../c"}}}}, {{pr: 7}}));
out.push(prLink({{git: {{provider: "github", repo: 'a/b"><x'}}}}, {{pr: 7}}));
out.push(prLink(gh, {{pr: "7"}}), prLink(gh, {{pr: null}}), prLink(gh, {{}}), prLink(null, {{pr: 1}}));
console.log(JSON.stringify(out));
"""
got = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, encoding="utf-8", check=True).stdout)
assert got == ["https://github.com/a-b/c.d/pull/7"] + [None] * 7, got
print("PASS prLink")
