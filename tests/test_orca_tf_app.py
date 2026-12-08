"""TF 기본 숨김 · 확인 · 저장 보존 · 오류와 helper 전환을 가짜 Orca로 확인한다."""
import _path  # noqa: F401
from copy import deepcopy
import json
from pathlib import Path
import tempfile
from beot import app, join, orca_auto, tf_check

root = Path(tempfile.mkdtemp())
(root / "host" / "trial").mkdir(parents=True)
(root / "host" / "trial" / "beot.config.json").write_text("{}", encoding="utf-8")
dest = root / "trial-owner"
(dest / ".git" / "beot").mkdir(parents=True)
(dest / ".git" / "beot" / "room.json").write_text("{}", encoding="utf-8")
c = app.Controller(root / "app", beot_home=root)
settings = {"agent": "orca", "mode": "", "doc_paths": []}
calls = []
uid = "12345678-1234-4234-8234-123456789012"
fail = False
def room_call(name, method, path, body=None):
    calls.append(("server", path, deepcopy(body)))
    if method == "GET":
        return 200, {"review_settings": settings.copy()}
    settings.update(body)
    return 200, settings.copy()
def invoke(*args):
    calls.append(args)
    if fail:
        raise ValueError("가짜 Orca 오류")
    return {"id": uid}
c._room_call = room_call
c._room_up = lambda b: ("trial", {})
c._helper_on = lambda dest: False
join.which = lambda exe: exe
join.orca_bots = lambda: (True, ["시험봇", "새봇"])
join.orca_connect = lambda dest, bot, warnings=None: calls.append(("connect", bot))
orca_auto.invoke = invoke
args = {"name": "trial", "tf": "review", "bot": "시험봇"}
assert c.call("orca_tf_list", {"name": "trial"}) == {"enabled": False, "tfs": []}
for body in ({}, {"name": "없는 프로젝트"}):
    assert c.call("orca_tf_list", body) == {"enabled": False, "tfs": []}
room_file = dest / ".git" / "beot" / "room.json"
room_file.unlink()
assert c.call("orca_tf_list", {"name": "trial"}) == {"enabled": False, "tfs": []}
room_file.write_text("{}", encoding="utf-8")
assert "아직 꺼져" in c.call("orca_tf_set", args)["error"] and calls == []
c.orca_tf_enabled = True
c._save_json(nick="trial")
assert json.loads(c.file.read_text(encoding="utf-8"))["orca_tf_enabled"]
assert len(c.call("orca_tf_list", {"name": "trial"})["tfs"]) == 3
c.call("orca_roles_set", {"name": "trial", "roles": ["work"]})
n = len(calls)
preview = c.call("orca_tf_set", args)
assert preview["need"] == "confirm" and "note" in preview["notice"]
assert not any(item[0] in ("create", "connect", "edit") for item in calls[n:])
assert c.call("orca_tf_set", {**args, "confirm": True})["ok"]
saved = c._orca_saved()["owner:trial"]
assert saved["roles"] == ["work"] and saved["tf"]["review"]["autos"]["note"]["on"] and settings["mode"] == "note"
c.call("orca_roles_set", {"name": "trial", "roles": ["work", "review"]})
assert c._orca_saved()["owner:trial"]["tf"] == saved["tf"]
before = len([item for item in calls if item[0] == "create"])
assert c.call("orca_tf_set", {**args, "confirm": True})["ok"]
assert len([item for item in calls if item[0] == "create"]) == before
study = {"name": "trial", "tf": "studypc", "bot": "시험봇", "params": {"channel": "예약", "rules": "docs/규칙.md", "observe": "1"}, "confirm": True}
connected_count = sum(item[0] == "connect" for item in calls)
assert c.call("orca_tf_set", study)["ok"] and "docs/규칙.md" in settings["doc_paths"]
assert sum(item[0] == "connect" for item in calls) == connected_count
assert c.call("orca_tf_set", {**study, "params": {"channel": "예약", "rules": "docs/새규칙.md", "observe": "0"}})["ok"]
assert "docs/새규칙.md" in settings["doc_paths"] and any(item[0] == "edit" and "--prompt" in item and 'channel="예약"' in item[item.index("--prompt") + 1] for item in calls)
assert c.call("orca_tf_set", {**args, "bot": "새봇", "confirm": True})["ok"]
assert any(item[0] == "remove" for item in calls)
tf_check.fetch = lambda *a: {"reviews": []}
assert c.call("orca_tf_run", {"name": "trial", "tf": "review"})["code"] == 1
result = c.call("leader_agent_set", {"name": "trial", "agent": "helper"})
assert result["tf_stopped"] == 2
assert c.call("orca_tf_list", {"name": "trial"})["tfs"] == []
assert "Orca 봇으로" in c.call("orca_tf_set", args)["error"]
settings["agent"] = "orca"
data = c._orca_saved()
data["owner:trial"]["tf"]["future"] = {"autos": {"future": {"id": uid, "on": True}}}
c._orca_write(data)
rows = c.call("orca_tf_list", {"name": "trial"})["tfs"]
assert rows[-1]["id"] == "future" and not rows[-1]["known"]
assert "알 수 없는 TF" in c.call("orca_tf_set", {"name": "trial", "tf": "future"})["error"]
assert "알 수 없는 동작" in c.call("orca_tf_set", {"name": "trial", "tf": "future", "tf_action": "bogus"})["error"]
assert c.call("orca_tf_set", {"name": "trial", "tf": "future", "tf_action": "disable"})["ok"]
assert c.call("orca_tf_set", {**args, "confirm": True})["ok"]
data = c._orca_saved()
data["owner:trial"]["tf"]["review"]["autos"]["note"]["ver"] = 0
c._orca_write(data)
rows = c.call("orca_tf_list", {"name": "trial"})["tfs"]
assert next(row for row in rows if row["id"] == "review")["autos"]["note"] == {"id": uid, "on": True, "ver": orca_auto.VERSION}
assert c.call("orca_tf_set", {**args, "tf_action": "disable"})["ok"]
fail = True
result = c.call("orca_tf_set", {**args, "confirm": True})
assert "error" in result and not c._orca_saved()["owner:trial"]["tf"]["review"]["autos"]["note"]["on"]
source = (Path(app.__file__).parent.parent / "ui" / "app-shell.html").read_text(encoding="utf-8")
assert all(text in source for text in ("orcaTfConfirm", "확인 내용 보기", "처리 실패", "관찰 모드", "지금 실행", "orca_tf_list"))
from _js import ui_source  # noqa: E402
source = ui_source()
assert all(text in source for text in ('key: "chain_max"','r.review_mode === "note"', 'key: "mode"', "doc_paths:"))
fail = False
roles_file = c.file.parent / "orca_roles.json"
c.orca_tf_enabled = False
for action, body, field in (
    ("orca_roles", {"name": "trial"}, "roles"),
    ("orca_brief", {"name": "trial"}, "text"),
    ("orca_roles_set", {"name": "trial", "roles": ["work"]}, "roles"),
):
    roles_file.write_text("{", encoding="utf-8")
    result = c.call(action, body)
    assert "error" not in result and field in result, (action, result)
roles_file.write_text("{", encoding="utf-8")
assert c._orca_saved() == {}
helper = {"name": "trial", "agent": "helper"}
result = c.call("leader_agent_set", helper)
assert "TF 끄기를 확인하지 못했다" in result["error"] and "helper_on" not in result, result
assert roles_file.read_text(encoding="utf-8") == "{"
roles_file.unlink()
assert c.call("leader_agent_set", helper) == {"agent": "helper", "helper_on": False}
roles_file.write_text("{}", encoding="utf-8")
assert c.call("leader_agent_set", helper) == {"agent": "helper", "helper_on": False}
assert c.call("orca_roles_set", {"name": "trial", "roles": ["work"]})["roles"]
assert json.loads(roles_file.read_text(encoding="utf-8"))["owner:trial"]["roles"] == ["work"]
c.orca_tf_enabled = True
settings["agent"] = "orca"
for action, body in (
    ("orca_tf_list", {"name": "trial"}),
    ("orca_tf_set", args),
    ("orca_tf_run", {"name": "trial", "tf": "review"}),
):
    roles_file.write_text("{", encoding="utf-8")
    assert "역할 설정 파일" in c.call(action, body)["error"]
    assert roles_file.read_text(encoding="utf-8") == "{"
c._orca_write(data)
review_path = tf_check.state_path(dest, "review_waiting")
study_path = tf_check.state_path(dest, "studypc_open")
tf_check.write_state(review_path, {"corrupt": True})
tf_check.write_state(study_path, {"runs": 1})
assert c.call("orca_tf_set", {**args, "tf_action": "remove"})["ok"]
assert not review_path.exists(), "TF 삭제 후 실행 기록이 남았다"
assert tf_check.read_state(study_path) == {"runs": 1}
assert "review" not in c._orca_saved()["owner:trial"]["tf"]
assert c.call("orca_tf_set", {**args, "tf_action": "remove"})["ok"]
assert c.call("orca_tf_set", {"name": "trial", "tf": "future", "tf_action": "remove"})["ok"]
# 요청 층: do_POST는 본문 action(서버 함수 이름)으로 부른다. TF 동작은 tf_action이다
def post(body):
    return c.call(body["action"], body)
assert post({"action": "orca_tf_set", **args})["need"] == "confirm"
assert post({"action": "orca_tf_set", **args, "confirm": True})["ok"]
assert post({"action": "orca_tf_set", **args, "tf_action": "disable"})["ok"]
assert post({"action": "orca_tf_set", "name": "trial", "tf_action": "disable_all"})["ok"]
print("OK")
