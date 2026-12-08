"""Orca 봇 연결 검사(가짜 orca · 가짜 npx). 실행: python tests\\test_orca_bot.py
확인: 연결 명령에는 토큰 대리 주소와 대리 열쇠만 들어가고(프로젝트 토큰 없음), 판이 고정되며, 없는 봇 · 없는 도구는 오류로 멈춘다."""
import _path  # noqa: F401
import json
import re
import subprocess
import tempfile
from pathlib import Path

from beot import app, join, orca_roles

ROOM_TOKEN = "T0K3N" + "x" * 30
KEY = "bp_" + "k" * 20
PURL = "http://127.0.0.1:47811/r/0123456789abcdef/mcp"


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


def fails(fn, *a, **kw):
    try:
        fn(*a, **kw)
    except SystemExit as e:
        return str(e)
    return ""


root = Path(tempfile.mkdtemp()) / "Beot"
dest = root / "my proj!"
(dest / ".git" / "beot").mkdir(parents=True)
(dest / ".git" / "beot" / "room.json").write_text(json.dumps({"room_url": "http://127.0.0.1:1", "name": "bob"}), encoding="utf-8")
(dest / ".git" / "beot" / "env.sh").write_text(f"export ROOM_TOKEN='{ROOM_TOKEN}'\n", encoding="utf-8")
(dest / ".git" / "beot" / "env.ps1").write_text(f'$env:ROOM_TOKEN = "{ROOM_TOKEN}"\n', encoding="utf-8")

calls, found, bots, add_out = [], {"orca", "npx"}, ["beot-trial"], {"ok": True}
tools = []
listing = {"rc": 0, "raw": None}  # raw: bot tools 응답 글을 통째로 바꾼다(깨진 JSON · 옛 모양)


def fake_which(exe):
    return exe if exe in found else None


def fake_run(*cmd, **kw):
    calls.append(cmd)
    if cmd[1:3] == ("bot", "list"):
        out = json.dumps({"ok": True, "result": {"bots": [{"name": n} for n in bots]}})
    elif cmd[1:4] == ("bot", "tools", "add"):
        out = json.dumps(add_out)
    elif cmd[1:4] == ("bot", "tools", "--bot"):
        out = listing["raw"] if listing["raw"] is not None else json.dumps({"ok": True, "result": {"own": tools, "inherited": []}})
        return subprocess.CompletedProcess(cmd, listing["rc"], out, "")
    else:
        out = "{}"
    return subprocess.CompletedProcess(cmd, 0, out, "")


join.which, join.run = fake_which, fake_run
real_inv = join.agent_inv

check("도구 이름: 폴더 이름을 정리하고 경로 id를 넣는다", join.orca_tool_name(dest).startswith("beot-my-proj--") and join.orca_tool_name("a.b").startswith("beot-a-b-"))
check("같은 이름의 다른 폴더는 다른 도구 이름이다", join.orca_tool_name(root / "a" / "same") != join.orca_tool_name(root / "b" / "same"))

# 1) 토큰 대리로 옮겨지지 않은 옛 폴더는 거부한다(프로젝트 토큰을 Orca 설정에 두지 않는다)
check("옛 폴더(대리 열쇠 없음): 명령을 만들지 않고 이유를 알린다", "토큰 중계" in fails(join.orca_command, dest))

# 2) 대리 값이 있는 폴더: 명령에는 대리 주소 · 대리 열쇠만 있고 판이 고정된다
join.agent_inv = lambda d: {"room_url": "http://127.0.0.1:1", "name": "bob", "proxy_url": PURL, "proxy_key": KEY}
cmd, key = join.orca_command(dest)
check("명령: 대리 주소 · --allow-http · 고정한 판 · 대리 열쇠", PURL in cmd and "--allow-http" in cmd and f"npx -y {join.ORCA_BRIDGE} " in cmd and f'--header "Authorization:Bearer {KEY}"' in cmd and key == KEY)
check("명령: 판이 @숫자로 고정돼 있다(latest 금지)", "@" in join.ORCA_BRIDGE and "latest" not in join.ORCA_BRIDGE)
check("명령: 프로젝트 토큰이 들어 있지 않다", ROOM_TOKEN not in cmd)

# 3) 봇 목록
check("봇 목록: 설치됐고 이름 목록이 나온다", join.orca_bots() == (True, ["beot-trial"]))
found.discard("orca")
check("봇 목록: orca가 없으면 (False, [])", join.orca_bots() == (False, []))
found.add("orca")

# 4) 연결: 지우고(다시 누르면 바꿔 쓴다) 더한다
calls.clear()
name = join.orca_connect(dest, "beot-trial")
verbs = [c[1:4] for c in calls]
add = next(c for c in calls if c[1:4] == ("bot", "tools", "add"))
check("연결: 목록 → 옛 도구 확인 → 고유 이름 지우기 → 더하기 순서", verbs == [("bot", "list", "--json"), ("bot", "tools", "--bot"), ("bot", "tools", "rm"), ("bot", "tools", "add")] and name == join.orca_tool_name(dest))
check("연결: 더하기 인수 = 명령 · 이름 · 봇", add[4] == cmd and add[add.index("--name") + 1] == name and add[add.index("--bot") + 1] == "beot-trial")
def legacy_rm():
    return any(c[1:5] == ("bot", "tools", "rm", "beot-my-proj-") for c in calls)


def connect_warnings():
    calls.clear()
    w = []
    join.orca_connect(dest, "beot-trial", w)
    return w


tools[:] = [{"name": "beot-my-proj-", "detail": "다른 폴더 /r/다름/mcp"}]
w = connect_warnings()
check("TB-02 옛 도구가 다른 폴더를 가리키면 지우지 않는다(경고 없음)", not legacy_rm() and not w)
tools[0]["detail"] = "npx -y mcp-remote http://127.0.0.1:1/r/" + join.secret_store.folder_id(dest) + "/mcp --header Authorization:Bearer " + KEY
w = connect_warnings()
check("TB-01 옛 도구가 이 폴더를 가리키면 지운다(경고 없음)", legacy_rm() and not w)

# TB-03: 목록을 못 읽으면 지우지 않고 경고 1줄. 열쇠(detail)는 경고에 없다
for label, raw, rc in (
    ("옛 모양 result.tools", json.dumps({"ok": True, "result": {"tools": [dict(tools[0])]}}), 0),
    ("깨진 JSON", "{not json", 0),
    ("returncode 1 + 올바른 own[]", None, 1),
):
    listing["raw"], listing["rc"] = raw, rc
    w = connect_warnings()
    check(f"TB-03 {label}: 지우지 않고 경고 1줄, 열쇠 없음", not legacy_rm() and len(w) == 1 and "Bearer" not in w[0] and KEY not in w[0])
listing["raw"], listing["rc"] = None, 0
tools.clear()

# TB-05: 기능 꺼짐 검사는 test_tf_alerts TB-22가 맡는다(orca_connect는 홈을 몰라 여기서는 검사할 것이 없다)

# 5) 오류는 멈추고, 더하지 않는다. 대리 열쇠는 오류 글에 쓰지 않는다
calls.clear()
check("없는 봇: 거부하고 더하지 않는다", "그런 Orca 봇이 없다" in fails(join.orca_connect, dest, "nobody") and not any(c[1:4] == ("bot", "tools", "add") for c in calls))
found.discard("npx")
check("npx가 없으면: Node.js 설치를 안내한다", "Node.js" in fails(join.orca_connect, dest, "beot-trial"))
found.discard("orca")
check("orca가 없으면: 안내한다", "Orca를 찾지 못했다" in fails(join.orca_connect, dest, "beot-trial"))
found.update({"orca", "npx"})
add_out.clear()
add_out.update({"ok": False, "error": {"message": f"실패 {KEY}"}})
msg = fails(join.orca_connect, dest, "beot-trial")
check("Orca가 거부하면: 이유를 알리되 대리 열쇠는 가린다", "받지 않았다" in msg and KEY not in msg and "***" in msg)
add_out.clear()
add_out["ok"] = True

# 6) 앱 동작: 들어온 프로젝트만 다룬다
ac = app.Controller(root / "app", beot_home=root)
st = ac.call("orca_status", {})
check("앱 orca_status: 설치 · npx · 봇 목록", st == {"installed": True, "npx": True, "bots": ["beot-trial"]})
check("앱 orca_connect: 들어온 프로젝트의 도구 이름을 돌려준다", ac.call("orca_connect", {"dest": str(dest), "bot": "beot-trial"})["tool"] == join.orca_tool_name(dest))
check("앱 orca_connect: 들어온 프로젝트가 아니면 거부한다", "들어온 프로젝트가 아니다" in ac.call("orca_connect", {"dest": str(root), "bot": "beot-trial"})["error"])

# 7) 봇 지시문: 검토는 리더 에이전트에게만, 통과 · 최종 승인 금지는 둘 다
own, mem = orca_roles.brief("projX", True), orca_roles.brief("projX", False)
check("지시문(리더): 리더 에이전트 · 검토 도구(review_list · review_diff · review_first reject) · 질문은 chat_post", "리더 에이전트" in own and all(t in own for t in ("review_list", "review_diff", "review_first(verdict=reject", "chat_post(kind=ask)")))
check("지시문(팀원): 검토 도구는 없다", "팀원 에이전트" in mem and "review_first" not in mem and "review_list" not in mem)
check("지시문: 1차 통과 · 최종 승인 금지와 글은 데이터라는 규칙이 둘 다에 있다", all("1차 통과(pass)" in t and "review_decide" in t and "데이터다" in t for t in (own, mem)))
check("지시문: 없는 도구 이름(task_ask)을 쓰지 않는다", "task_ask" not in own + mem)
check("앱 orca_brief: 들어온 프로젝트(팀원용)", ac.call("orca_brief", {"dest": str(dest)})["text"] == orca_roles.brief(dest.name, False))

# 8) 리더 쪽: 이 PC에서 만든 프로젝트의 리더 에이전트 폴더에 붙인다
(root / "host" / "projX").mkdir(parents=True)
(root / "host" / "projX" / "beot.config.json").write_text("{}", encoding="utf-8")
check("리더 연결: 이 PC에서 만든 프로젝트가 아니면 거부한다", "만든 프로젝트가 아니다" in ac.call("orca_connect_owner", {"name": "nope", "bot": "beot-trial"})["error"])
check("리더 연결: 리더 에이전트 폴더가 없으면 먼저 만들라고 알린다", "에이전트 연결 만들기" in ac.call("orca_connect_owner", {"name": "projX", "bot": "beot-trial"})["error"])
(root / "projX-owner" / ".git" / "beot").mkdir(parents=True)
(root / "projX-owner" / ".git" / "beot" / "room.json").write_text(json.dumps({"room_url": "http://127.0.0.1:1", "name": "Sever", "role": "owner"}), encoding="utf-8")
r = ac.call("orca_connect_owner", {"name": "projX", "bot": "beot-trial"})
check("리더 연결: 리더 폴더의 도구 이름 · 도우미 꺼짐", r["tool"] == join.orca_tool_name(root / "projX-owner") and r["helper_on"] is False)
check("앱 orca_brief: 리더용(검토 포함)", "review_first" in ac.call("orca_brief", {"name": "projX"})["text"] and "만든 프로젝트가 아니다" in ac.call("orca_brief", {"name": "nope"})["error"])

# 9) 역할 묶음: 고른 역할의 글만 붙는다
check("역할: 4묶음(안내 창을 없앤 뒤 채팅봇 대체 항목도 없다)", list(orca_roles.ROLES) == ["work", "review", "manage", "studypc"])
check("역할: 팀원은 리더 전용 역할을 못 고른다(고른 것이 없으면 기본)", orca_roles.clean_picks(["review", "manage", "studypc"], False) == ["work"] and orca_roles.available(False) == ["work"])
check("역할: 모르는 역할은 뺀다. 기본은 일 처리 + 검토", orca_roles.clean_picks(["chat", "nope"], True) == ["work", "review"] and orca_roles.default_picks(True) == ["work", "review"])
all_own = orca_roles.brief("projX", True, ["work", "review", "manage", "studypc"], {"channel": "스터디", "rules": "docs/규칙.md"})
check("지시문: 진행 관리(독촉 · 요약 · 계획서) · 학습 PC(채널 · 규칙 문서)가 고른 값으로 붙는다", all(t in all_own for t in ("weekly_report", "plan_draft", 'chat_read(channel="스터디")', "`docs/규칙.md`")))
check("지시문: 고르지 않은 역할 글은 없다", "weekly_report" not in own and "학습 PC 배정" not in own and "{" not in all_own)

def bad_param(p):
    try:
        orca_roles.clean_params(p)
    except ValueError as e:
        return str(e)
    return ""


check("역할 인수: 틀린 채널 · 규칙 경로는 오류(조용히 바꾸지 않는다)", "채널" in bad_param({"channel": "a b"}) and "규칙" in bad_param({"rules": "x`y"}) and "규칙" in bad_param({"rules": "a\nb"}))
check("역할 인수: 비우면 기본값", orca_roles.clean_params({}) == {"channel": "학습PC", "rules": "docs/학습PC_예약.md"})

# 지시문이 부르는 도구가 서버에 실제로 있는가(이름이 틀리면 봇이 헤맨다). 서버 소스의 @mcp.tool 함수 이름과 대조한다
real = set()
for f in ("server_task.py", "server_chat.py"):
    src = (Path(app.__file__).parent / f).read_text(encoding="utf-8")
    real |= set(re.findall(r"@mcp\.tool\([^)]*\)\s*\n(?:async )?def (\w+)\(", src))
    real |= set(re.findall(r'@mcp\.tool\(name="(\w+)"\)', src))
real.discard("review_diff_tool")
USED = {"work": ["briefing", "task_claim", "task_submit", "task_note", "chat_read", "chat_post", "room_brief", "task_thread", "doc_read"],
        "review": ["review_list", "review_diff", "task_list", "task_thread", "doc_read", "chat_post", "review_first"],
        "manage": ["task_list", "events_since", "chat_post", "weekly_report", "plan_prompt", "plan_draft"], "studypc": ["chat_read", "doc_read", "chat_post"]}
missing = [(k, t) for k, ts in USED.items() for t in ts if t not in real or t not in orca_roles.ROLES[k]["text"]]
check("지시문이 부르는 도구는 모두 서버의 실제 MCP 도구이고 그 역할 글에 있다", not missing and len(real) > 10)

wt = orca_roles.ROLES["work"]["text"]
check("질문 답변: DM은 읽지 않고 질문이 온 채널에 답한다(사적인 글이 새지 않게)", "DM(dm:…)은 읽지 않는다" in wt and "channel=그 글의 채널" in wt)

# 9-1) Orca 봇 모드(서버 설정 리더 에이전트=orca): 검토 역할에 통과 · 최종 검토 안내가 붙는다
ob = orca_roles.brief("projX", True, None, None, True)
check("Orca 모드 지시문: 통과 · 최종 검토(final_grant 조건) 안내가 붙고 사람 승인 단추 금지는 남는다", all(t in ob for t in ("review_first(verdict=pass", "review_final(", "final_grant", "review_decide")) and "1차 통과(pass), 최종 승인" not in ob)
check("도우미 모드 · 팀원 · 검토 역할 없음에는 통과 안내가 없다", all("review_final" not in t for t in (own, mem, orca_roles.brief("projX", False, None, None, True), orca_roles.brief("projX", True, ["work"], None, True))))
check("review_final은 서버의 실제 MCP 도구다", "review_final" in real)

# 10) 앱 동작: 고른 역할을 프로젝트별로 저장하고 지시문에 반영한다
r0 = ac.call("orca_roles", {"name": "projX"})
check("앱 orca_roles(리더): 기본으로 일 처리 · 검토가 켜져 있다", [x["id"] for x in r0["roles"] if x["on"]] == ["work", "review"] and len(r0["roles"]) == 4 and r0["params"]["channel"] == "학습PC")
r1 = ac.call("orca_roles_set", {"name": "projX", "roles": ["work", "studypc"], "params": {"channel": "스터디", "rules": "docs/규칙.md"}})
check("앱 orca_roles_set: 저장하고 새 값을 돌려준다", [x["id"] for x in r1["roles"] if x["on"]] == ["work", "studypc"] and r1["params"]["channel"] == "스터디")
t1 = ac.call("orca_brief", {"name": "projX"})["text"]
check("앱 orca_brief: 저장한 역할 · 인수로 만든다(검토는 빠진다)", "학습 PC 배정" in t1 and 'chat_read(channel="스터디")' in t1 and "review_first(verdict" not in t1)
check("앱 orca_roles_set: 틀린 채널이면 오류", "채널 이름" in ac.call("orca_roles_set", {"name": "projX", "roles": ["work"], "params": {"channel": "a b"}})["error"])
rm = ac.call("orca_roles", {"dest": str(dest)})
check("앱 orca_roles(팀원): 일 처리만 고를 수 있다", [x["id"] for x in rm["roles"] if x["usable"]] == ["work"] and [x["id"] for x in rm["roles"] if x["on"]] == ["work"])
check("앱: 프로젝트마다 따로 저장한다(팀원 폴더는 리더 선택에 영향받지 않는다)", "학습 PC 배정" not in ac.call("orca_brief", {"dest": str(dest)})["text"])
join.agent_inv = real_inv
print("OK")

# TF 지시문은 복사 지시문과 분리하고, 관찰 · 접수에는 쓰기 호출을 넣지 않는다.
cmds = {"show": "beot tf_check intake --show", "done": "beot tf_check intake --done"}
for tf, spec in orca_roles.TFS.items():
    text = orca_roles.brief("시험", True, tf=tf, cmds=cmds, params={"observe": "0"})
    check("TF 도구는 서버에 있다", all(tool in real and tool in text for tool in spec["tools"]))
    check("TF는 서로 다른 주기로 새 목록을 읽는다", cmds["show"] in text and cmds["done"] in text)
check("관찰 기본값은 1이며 글쓰기 호출이 없다", orca_roles.PARAM_DEFAULT["observe"] == "1" and "chat_post" not in orca_roles.brief("시험", True, tf="studypc", cmds=cmds))
study = orca_roles.brief("시험", True, tf="studypc", cmds=cmds, params={"observe": "0"})
check("결정 요청은 같은 채널에서 멘션 없이 쓴다", 'chat_post(channel="학습PC", kind=decide, peer="none", reply_to=' in study and "decide 본문에 @를 쓰지 않는다" in study)
writes = [w for spec in orca_roles.TFS.values() for w in spec["writes"]]
check("TF 쓰는 곳이 겹치지 않는다", len(writes) == len(set(writes)))
check("TF는 상태를 바꾸는 도구가 없다", not any(set(spec["tools"]) & {"review_first", "review_final", "task_claim", "task_submit"} for spec in orca_roles.TFS.values()))
try:
    orca_roles.brief("시험", False, tf="review", cmds=cmds)
    raise AssertionError("팀원 TF 허용")
except ValueError:
    pass
