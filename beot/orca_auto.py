"""리더 앱의 TF 자동화 명령을 모은다. 만들기는 늘 꺼진 상태이며 저장 뒤에만 켠다."""
import json
from pathlib import Path
import re
import subprocess
import uuid

from . import join, orca_roles, paths, tf_check
from .untrusted import mask

VERSION = 1


def command(dest, tf, params=None, *extra):
    duty = orca_roles.TFS[tf]["duty"]
    params = orca_roles.clean_params(params, tf=True)
    args = paths.self_cmd("tf_check", duty["precheck"], "--room", str(Path(dest).resolve()))
    if tf == "studypc":
        args += ["--channel", params["channel"]]
    # 전제(미확인): H5에서 Windows 셸이 공백 · 한글 경로의 list2cmdline 결과를 받는지 확인한다.
    return subprocess.list2cmdline([*args, *extra])


def auto_name(project, dest, tf):
    safe = re.sub(r"[^A-Za-z0-9가-힣_-]", "-", project)[:60]
    folder = join.orca_tool_name(dest).rsplit("-", 1)[1]
    return f'beot-{safe}-{folder}-{tf}-{orca_roles.TFS[tf]["duty"]["id"]}'


def options(project, dest, tf, params=None):
    spec = orca_roles.TFS[tf]
    cmds = {key: command(dest, tf, params, flag) for key, flag in (("show", "--show"), ("done", "--done"))}
    # 전제(미확인): H5 · H6의 cron · 사전 검사 건너뜀, H8b의 셸 명령 · 결과 카드 전달을 사람이 확인한다.
    return ["--trigger", spec["duty"]["schedule"], "--precheck", command(dest, tf, params), "--precheck-timeout", "60",
            "--prompt", orca_roles.brief(project, True, params=params, tf=tf, cmds=cmds),
            "--runs-in", "new", "--results-to", spec["duty"]["results"]]


def invoke(*args):
    exe = join.which("orca")
    if not exe:
        raise ValueError("Orca를 찾지 못했다. Orca를 설치하고 연 뒤 다시 시도한다")
    try:
        result = join.run(exe, "automations", *args, "--environment", "local", "--json", check=False, timeout=60)
        data = json.loads(result.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        raise ValueError("Orca 자동화 응답을 읽지 못했다. 자동화 상태를 Orca에서 확인한다") from None
    if result.returncode or not isinstance(data, dict) or data.get("ok") is not True:
        # 응답 원문은 도구 명령의 비밀값을 담을 수 있어 그대로 보여 주지 않는다.
        raise ValueError("Orca가 자동화 명령을 받지 않았다. 자동화 상태를 Orca에서 확인한다")
    return data.get("result", {})


def identifier(value):
    try:
        return str(uuid.UUID(value)) if isinstance(value, str) else None
    except ValueError:
        return None


def create(project, dest, tf, bot, params=None):
    name = auto_name(project, dest, tf)
    try:
        result = invoke("create", "--name", name, "--bot", bot, *options(project, dest, tf, params), "--disabled")
    except ValueError:
        # 응답을 잃어도 생성은 완료됐을 수 있다. 아래 목록에서 복구한다.
        result = {}
    # 전제(미확인): 실제 create 출력은 H0에서 확인한다. 명시한 칸 이외의 id를 재귀 탐색하지 않는다.
    uid = identifier(result.get("id")) if isinstance(result, dict) else None
    if not uid and isinstance(result, dict) and isinstance(result.get("automation"), dict):
        uid = identifier(result["automation"].get("id"))
    if not uid:
        try:
            listing = invoke("list")
            rows = listing.get("automations", []) if isinstance(listing, dict) else []
            matches = [row for row in rows if row.get("name") == name and row.get("bot") in (bot, None)]
            if len(matches) == 1:
                uid = identifier(matches[0].get("id"))
        except ValueError:
            pass
    if not uid:
        raise ValueError("자동화를 만들었지만 id를 못 읽었다. 꺼진 자동화를 Orca에서 확인한다: " + name)
    # 목록 복구가 기존 항목을 찾았더라도 먼저 꺼짐을 확정한다.
    set_enabled(uid, False)
    invoke("edit", uid, *options(project, dest, tf, params), "--disabled")
    return {"id": uid, "on": False, "ver": VERSION}


def set_enabled(uid, enabled):
    if not identifier(uid):
        raise ValueError("자동화 id 형식이 틀리다")
    invoke("edit", uid, "--enabled" if enabled else "--disabled")


def update(uid, project, dest, tf, params=None):
    set_enabled(uid, False)
    invoke("edit", uid, *options(project, dest, tf, params), "--disabled")


def remove(uid):
    set_enabled(uid, False)
    invoke("remove", uid)


def run(uid, dest, tf, params=None):
    params = orca_roles.clean_params(params, tf=True)
    spec = orca_roles.TFS[tf]["duty"]
    code = tf_check.execute(dest, spec["precheck"], params["channel"])
    if code == 0:
        invoke("run", uid)
    return {"code": code, "state": tf_check.read_state(tf_check.state_path(dest, spec["precheck"]))}


def disable_all(tfs):
    """실패를 숨기지 않고 항목마다 결과를 돌려준다. 호출자는 갱신된 설정을 저장한다."""
    errors, count = [], 0
    for tf, row in tfs.items():
        for duty, auto in row.get("autos", {}).items():
            if not auto.get("id"):
                continue
            try:
                set_enabled(auto["id"], False)
                auto["on"] = False
                count += 1
            except ValueError as exc:
                errors.append(f"{tf}/{duty}: {mask(str(exc))}")
    return count, errors
