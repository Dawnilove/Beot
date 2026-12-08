"""A7: 서버장 · 리더 작업 폴더(room.json의 role=owner)를 dest 목록으로 열어도 리더 역할을 고를 수 있다. 팀원 폴더는 지금처럼 잠긴다. 실행: python test_orca_target_a7.py"""
import _path  # noqa: F401
import json
import tempfile
from pathlib import Path

from beot import app

root = Path(tempfile.mkdtemp())
(root / "host" / "trial").mkdir(parents=True)  # 이 PC에서 만든 프로젝트 trial(리더 폴더는 trial-owner)
(root / "host" / "trial" / "beot.config.json").write_text("{}", encoding="utf-8")


def folder(name, info, raw=None):
    d = root / name
    (d / ".git" / "beot").mkdir(parents=True)
    (d / ".git" / "beot" / "room.json").write_text(raw if raw is not None else json.dumps({"room_url": "http://127.0.0.1:1", "name": "x", **info}), encoding="utf-8")
    return str(d)


leader = folder("trial-owner", {"role": "owner"})
member = folder("trial-team", {"role": "member"})
agent_folder = folder("other-agent", {"role": "owner"})  # [토큰 등록]으로 만든 리더 폴더: 이 PC의 로컬 프로젝트가 아니다
norole, nullrole = folder("trial-norole", {}), folder("trial-null", {"role": None})
broken = folder("trial-broken", {}, raw="깨진 JSON")
c = app.Controller(root / "app", beot_home=root)
brief_names = []
c.do_leader_agent = lambda b: brief_names.append(b["name"]) or {"agent": "orca"}


def roles(dest):
    return c.call("orca_roles", {"dest": dest})


def usable(dest):
    return {r["id"] for r in roles(dest)["roles"] if r["usable"]}


def picked(res):
    return [r["id"] for r in res["roles"] if r["on"]]


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


check("리더 폴더(dest)는 검토 · 진행 관리 · 학습 PC 배정을 고를 수 있다", {"work", "review", "manage", "studypc"} <= usable(leader))
check("팀원 폴더(dest)는 owner_only 역할이 잠긴다", usable(member) == {"work"})
c.call("orca_roles_set", {"dest": leader, "roles": ["review", "manage"]})
check("리더 폴더에서 고른 역할이 저장된다", picked(roles(leader)) == ["review", "manage"])
c.call("orca_roles_set", {"dest": member, "roles": ["review", "work"]})
check("팀원 폴더는 권한 밖 역할을 걸러 낸다", picked(roles(member)) == ["work"])
check("role 키가 없는 폴더는 팀원으로 잠긴다", usable(norole) == {"work"})
check("role: null 폴더는 팀원으로 잠긴다", usable(nullrole) == {"work"})
res = roles(broken)
check("깨진 room.json은 들어온 프로젝트가 아니라 오류로 거부한다(권한을 넓히지 않는다)", "error" in res and "roles" not in res)
# 🟡 2: 로컬 프로젝트의 리더 폴더는 name 경로와 같은 저장 열쇠 · 이름 · orca 판정을 쓴다
saved = c._orca_saved()
check("로컬 프로젝트의 리더 폴더는 owner:<이름> 열쇠로 저장된다(dest: 열쇠가 아니다)", "owner:trial" in saved and not any(k.startswith("dest:") and k.endswith("trial-owner") for k in saved))
check("name 경로로 읽어도 같은 선택이 보인다", picked(c.call("orca_roles", {"name": "trial"})) == ["review", "manage"])
text = c.call("orca_brief", {"dest": leader})["text"]
check("지시문은 접미사 없는 프로젝트 이름으로 리더 에이전트(orca)를 판정한다", brief_names == ["trial"] and "`trial`" in text and "trial-owner" not in text)
check("그 밖의 리더 폴더(*-agent 등)는 dest: 열쇠 그대로다", usable(agent_folder) >= {"review"} and (c.call("orca_roles_set", {"dest": agent_folder, "roles": ["review"]}) or True) and f"dest:{agent_folder}" in c._orca_saved())
