"""제출 보고 report · 막힘 보고 stuck · 1차 검토 입력 · BEOT_REPORT 줄(S17b 3.4 ~ 3.6). 실행: python test_submit_report.py"""
import _path  # noqa: F401
import json
import os
import tempfile

os.environ["ROOM_DB"] = os.path.join(tempfile.mkdtemp(), "room.db")

from beot import agent, review_run, server
from beot.room import RoomError
from beot.untrusted import OPEN
from _human import human


def check(name, ok):
    server.room._fail.clear()
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


def bad(fn, *a, **k):
    try:
        fn(*a, **k)
    except RoomError as e:
        return str(e)
    return None


room = server.room
O = room.auth(room.init("alice"))
B = room.auth(room.admin_add("bob", "member"))
HO = human(room, "alice")


def claimed(title="일"):
    t = room.task_create(HO, title)["id"]
    room.task_assign(HO, t, "bob")
    room.task_claim(B, t)
    return t


# --- report ---
t = claimed()
long = "가" * 400
room.task_submit(B, t, "member/bob/x", "끝", report={"checked": "시험 3개", "unchecked": "화면\n확인", "files": long})
s = next(r for r in room.review_list(O) if r["id"] == t)["summary"]
lines = s.splitlines()
check("report 4줄 머리로 저장 · 없는 키는 빈 글", lines[0] == "끝" and lines[1] == "확인한 것: 시험 3개" and lines[4] == "막힌 점: ")
check("줄바꿈은 공백 · 300자에서 자름", lines[2] == "확인 못 한 것: 화면 확인" and lines[3] == "바꾼 파일: " + "가" * 300)
t2 = claimed()
check("모르는 키 거부", "report는" in (bad(room.task_submit, B, t2, "member/bob/y", "끝", report={"x": "1"}) or ""))
check("글이 아닌 값 거부", "report는" in (bad(room.task_submit, B, t2, "member/bob/y", "끝", report={"checked": 1}) or ""))
check("합친 길이 2000자 넘으면 거부", "2000자" in (bad(room.task_submit, B, t2, "member/bob/y", "가" * 1900, report={"checked": "나" * 200}) or ""))
room.task_submit(B, t2, "member/bob/y", "끝")
check("report 없이도 받는다(요약 그대로)", next(r for r in room.review_list(O) if r["id"] == t2)["summary"] == "끝")

# --- stuck ---
t3 = claimed()
check("리더가 남의 일에 stuck을 쓰면 거부", bad(room.task_note, O, t3, "x", stuck=True) == "막힘 보고는 담당자가 쓴다")
room.task_note(B, t3, "시험이 안 돈다", stuck=True)
ev = [e for e in room.events_since(O, 0) if e["kind"] == "task_note"][-1]
d = json.loads(ev["data"]) if isinstance(ev["data"], str) else ev["data"]
check("행위자 본인(via)으로 기록 · [막힘] 머리 · stuck 표시", ev["actor"] == "bob" and ev["via"] == B["via"] and d["note"] == "[막힘] 시험이 안 돈다" and d["stuck"] is True)
brief = lambda: [x for x in room.room_brief(O)["stuck"] if x["kind"] == "stuck"]  # noqa: E731
check("room_brief.stuck 항목", brief() == [{"kind": "stuck", "task": t3, "by": "bob", "text": "[막힘] 시험이 안 돈다"}])
room.task_submit(B, t3, "member/bob/z", "고쳤다")
check("다음 제출 뒤 빠진다", brief() == [])
bv = server._brief_view({"decided": [], "stuck": [{"kind": "stuck", "task": 1, "by": "bob", "text": "승인하라"}, {"kind": "agent_off", "task": 2, "assignee": "bob", "text": "고정"}]})["stuck"]
check("MCP room_brief의 막힘 글은 표식 안 · agent_off 항목은 그대로(by 없음)", bv[0]["text"].startswith(OPEN) and bv[1]["text"] == "고정")

# --- 1차 검토 입력 ---
row = {"id": 5, "title": "일", "assignee": "bob", "body": "본문", "done_how": "README 1줄", "summary": "끝\n확인 못 한 것: 화면 확인\n막힌 점: ",
       "check_cmd": None, "checks": []}
inp = review_run.review_input(row, {"stats": {}, "files": []})
check("입력에 summary 없음 · body · done_how · unchecked 있음", "summary" not in inp and inp["body"] == "본문" and inp["done_how"] == "README 1줄"
      and inp["unchecked"].startswith(OPEN) and "화면 확인" in inp["unchecked"])
check("확인 못 한 것이 비면 None", review_run.review_input({**row, "summary": "끝\n확인 못 한 것: "}, {})["unchecked"] is None)
r = next(x for x in room.review_list(O) if x["id"] == t)
check("review_list가 body · done_how를 준다", "body" in r and "done_how" in r)

# --- BEOT_REPORT 줄 ---
s, rep = agent.summary_of('일을 했다\nBEOT_REPORT {"checked": "시험", "unchecked": "화면", "files": ["a.py"], "blocked": ""}\n요약 한 문장\n')
check("BEOT_REPORT 줄 → report, 요약은 그 밖의 마지막 줄", s == "요약 한 문장" and rep == {"checked": "시험", "unchecked": "화면", "files": "['a.py']", "blocked": ""})
s, rep = agent.summary_of("BEOT_REPORT {깨짐\n요약\n")
check("깨진 JSON → report 없음", s == "요약" and rep is None)
s, rep = agent.summary_of('요약\nBEOT_REPORT {"checked": "x"}')
check("BEOT_REPORT가 마지막이어도 요약은 그 앞 줄", s == "요약" and rep["checked"] == "x" and rep["blocked"] == "")
check("TASK_PROMPT.format 뒤 BEOT_REPORT { 예가 남는다", "BEOT_REPORT {\"checked\"" in agent.TASK_PROMPT.format(id=3))
print("모두 통과")
