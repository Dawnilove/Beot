"""실제 Orca 상태를 바꾸지 않고 자동화 인수 · 응답 복구 · 끄기를 확인한다."""
import _path  # noqa: F401
import json
from pathlib import Path
import subprocess
import tempfile
from beot import join, orca_auto as auto, tf_check

uid = "12345678-1234-4234-8234-123456789012"
calls, shape = [], 0
dest = Path(tempfile.mkdtemp()) / "한글 공백"
listing_project, listing_dest = "시험", dest
def fake_run(*cmd, **kw):
    calls.append(cmd)
    result = {}
    if cmd[2] == "create":
        result = {"id": uid} if shape == 0 else {"automation": {"id": uid}} if shape == 1 else {}
    if cmd[2] == "list":
        result = {"automations": [{"id": uid, "name": auto.auto_name(listing_project, listing_dest, "coord"), "bot": "시험봇"}]} if shape == 2 else {}
    return subprocess.CompletedProcess(cmd, 0, json.dumps({"ok": True, "result": result}), "")
join.which = lambda exe: exe
join.run = fake_run
for shape in (0, 1, 2):
    row = auto.create("시험", dest, "coord", "시험봇")
    assert row == {"id": uid, "on": False, "ver": 1}
    create = next(cmd for cmd in reversed(calls) if cmd[2] == "create")
    assert "--disabled" in create and "--enabled" not in create
    for flag, value in (("--runs-in", "new"), ("--results-to", "chat"), ("--precheck-timeout", "60")):
        assert create[create.index(flag) + 1] == value
shape = 3
try:
    auto.create("시험", dest, "coord", "시험봇")
    raise AssertionError("id 없는 자동화 허용")
except ValueError as exc:
    assert "id를 못 읽었다" in str(exc)
auto.update(uid, "시험", dest, "studypc", {"channel": "예약", "observe": "0"})
assert "--disabled" in calls[-1] and 'channel="예약"' in calls[-1][calls[-1].index("--prompt") + 1]
tf_check.fetch = lambda *args: {"reviews": [], "decides": [], "asks": []}
n = len(calls)
assert auto.run(uid, dest, "coord")["code"] == 1 and len(calls) == n
tf_check.fetch = lambda *args: {"reviews": [], "decides": [{"seq": 1}], "asks": []}
assert auto.run(uid, dest, "coord")["code"] == 0 and calls[-1][2] == "run"
rows = {"coord": {"autos": {"intake": {"id": uid, "on": True}}}}
assert auto.disable_all(rows) == (1, []) and not rows["coord"]["autos"]["intake"]["on"]
auto.remove(uid)
assert calls[-1][2:4] == ("remove", uid)
shape = 0
names = []
for project in ("a.b", "a b"):
    auto.create(project, dest / project, "review", "시험봇")
    created = next(cmd for cmd in reversed(calls) if cmd[2] == "create")
    names.append(created[created.index("--name") + 1])
assert names[0] != names[1], "다른 프로젝트의 자동화 이름이 겹쳤다"
for project, name in zip(("a.b", "a b"), names):
    assert join.orca_tool_name(dest / project).rsplit("-", 1)[1] in name
shape = 2
listing_project, listing_dest = "a.b", dest / "a.b"
before = len(calls)
try:
    auto.create("a b", dest / "a b", "coord", "시험봇")
    raise AssertionError("다른 프로젝트의 자동화를 복구했다")
except ValueError:
    pass
assert not any(cmd[2] == "edit" for cmd in calls[before:])
print("OK")
