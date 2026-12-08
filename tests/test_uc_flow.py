"""H-1 흉내(U-C 성공 기준 "일 1개에 에이전트 창 사람 입력 0"): 진짜 프로젝트 서버(uvicorn) + 진짜 도우미 loop 2개(bob · carol) + 가짜 에이전트(함수).
가짜 에이전트는 실제 에이전트가 할 도구 호출(맡기 · 묻기 · 답하기 · 제출)만 프로젝트 API로 한다. 사람은 사람 전용 결정(최종 승인)만 한다.
도우미를 깨우는 입력은 모두 프로젝트의 사건이다: 질문(ask) → 답(answer) → 선행 승인(막힘 풀림). 에이전트 창에 사람이 치는 입력은 없다. 실행: python test_uc_flow.py"""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)
import json
import os
import socket
import tempfile
import threading
import time
from pathlib import Path

tmp = tempfile.mkdtemp()
with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    PORT = s.getsockname()[1]
URL = f"http://127.0.0.1:{PORT}"
os.environ.update(ROOM_DB=os.path.join(tmp, "room.db"), ROOM_PUBLIC_URL=URL)

import uvicorn

from _human import human
from beot import agent, join, server, watch

HOME = Path(tempfile.mkdtemp())
join.beot_home = lambda: HOME / "Beot"  # 횟수 · 상태 파일이 사용자 홈에 쓰이지 않게 한다
watch.WAIT = 1  # 긴 대기를 짧게: 시험 시간을 줄인다
room = server.room
srv = uvicorn.Server(uvicorn.Config(server.Bearer(server.mcp.streamable_http_app()),
                                    host="127.0.0.1", port=PORT, log_level="warning"))
threading.Thread(target=srv.run, daemon=True).start()
for _ in range(100):
    try:
        socket.create_connection(("127.0.0.1", PORT), timeout=0.2).close()
        break
    except OSError:
        time.sleep(0.1)


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


room.init("alice")
HO = human(room, "alice")  # 사람 세션: 일 만들기 · 배정 · 최종 승인(사람 전용)
tok = {n: room.admin_add(n, "member") for n in ("bob", "carol")}
t1 = room.task_create(HO, "API 만들기", "")["id"]
t2 = room.task_create(HO, "화면 만들기", "", blocked_by=[t1])["id"]
room.task_assign(HO, t1, "bob")
room.task_assign(HO, t2, "carol")
human_ops = 4  # 화면 조작: 만들기 2 · 배정 2 (아래 승인 2를 더한다)


def workdir(name):
    d = Path(tmp) / name
    (d / ".git" / "beot").mkdir(parents=True)
    (d / ".git" / "beot" / "room.json").write_text(json.dumps({"room_url": URL, "name": name}), encoding="utf-8")
    (d / ".git" / "beot" / "env.sh").write_text(f"export ROOM_TOKEN='{tok[name]}'\n", encoding="utf-8")
    return d


runs = {"bob": [], "carol": []}
dirty = {"bob": False, "carol": False}  # 에이전트가 파일을 고쳤는가(도우미의 git status 대신)
# 발견 25: 일은 도우미가 맡고(start_task) · 제출한다(finish_task). 에이전트는 묻고 · 답하고 · 파일을 고친다
join.start_task = lambda d, i: ((state(i) != "claimed" and room.task_claim(room.auth(tok[Path(d).name]), i)), {"path": str(d)})[1]  # 진짜처럼 맡은 일은 다시 맡지 않는다
join.finish_task = lambda d, i, summ: room.task_submit(room.auth(tok[Path(d).name]), i, f"member/{Path(d).name}/t{i}", summ)
join._git = lambda d, *a: __import__("types").SimpleNamespace(stdout=" M a.py" if a[:1] == ("status",) and dirty[Path(d).name] else "", returncode=1)


def bob_agent(dest, cmd, **k):  # 실행 1(일): carol에게 묻고 멈춘다(파일 안 고침). 실행 2(답에 깬 같은 일): 고친다 → 도우미가 제출
    me = room.auth(tok["bob"])
    runs["bob"].append(time.time())
    if len(runs["bob"]) == 1:
        room.chat_post(me, "@carol 응답 형식은 JSON이면 되나?", task=t1, kind="ask")
    else:
        asked = [m for m in room.chat_read(me, 0, 50, task=t1) if m["kind"] == "answer"]
        assert asked, "답을 읽지 못했다"
        assert agent.TASK_PROMPT.format(id=t1) in cmd, "답에 깬 실행이 그 일의 실행이 아니다"
        dirty["bob"] = True
    return 0, ["끝"]


def carol_agent(dest, cmd, **k):  # 실행 1(질문에 깸): 답한다. 실행 2(선행 승인으로 깸, 일): 고친다 → 도우미가 맡고 제출
    me = room.auth(tok["carol"])
    runs["carol"].append(time.time())
    if len(runs["carol"]) == 1:
        ask = next(m for m in room.chat_read(me, 0, 50, task=t1) if m["kind"] == "ask")
        room.chat_post(me, "JSON이면 된다", task=t1, kind="answer", reply_to=ask["seq"])
    else:
        dirty["carol"] = True
    return 0, ["끝"]


rc = {}
th = [threading.Thread(target=lambda n=n, f=f: rc.__setitem__(n, agent.loop(workdir(n), "claude", "claude", run=f, sleep=lambda s: None, max_turns=2)), daemon=True)
      for n, f in (("bob", bob_agent), ("carol", carol_agent))]
for t in th:
    t.start()


def state(t):
    return next(x["state"] for x in room.task_list(HO) if x["id"] == t)


def wait_for(cond, sec=30):
    end = time.time() + sec
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.2)
    return False


check("H-1: bob이 맡고 묻고, carol의 도우미가 질문에 깨어 답하고, bob의 도우미가 답에 깨어 제출한다",
      wait_for(lambda: state(t1) == "submitted") and len(runs["carol"]) == 1 and len(runs["bob"]) == 2)
check("H-1: 선행 일이 승인 전이면 carol의 도우미는 후행 일을 실행하지 않는다", len(runs["carol"]) == 1)
room.review_decide(HO, t1, True)  # 사람 전용 ①
check("H-1: 선행 승인 뒤 후행 일이 사람 입력 없이 시작되고 제출된다", wait_for(lambda: state(t2) == "submitted"))
room.review_decide(HO, t2, True)
human_ops += 2
for t in th:
    t.join(15)
check("H-1: 도우미 2개가 정상으로 끝난다(실행 2번씩)", rc == {"bob": 0, "carol": 0} and len(runs["bob"]) == 2 and len(runs["carol"]) == 2)
acts = [e["kind"] for e in room.events_since(HO, 0, 1000) if e["via"] == "session" and e["kind"] in ("task_create", "task_assign", "review_decide", "chat")]
check("H-1: 사람 세션의 동작은 만들기 2 · 배정 2 · 최종 승인 2뿐이다(프로젝트 기록으로 센다). 묻고 답하고 맡고 제출한 것은 모두 도우미가 깨운 실행이다",
      sorted(acts) == sorted(["task_create"] * 2 + ["task_assign"] * 2 + ["review_decide"] * 2) and human_ops == len(acts))
srv.should_exit = True
print("ALL PASS")
