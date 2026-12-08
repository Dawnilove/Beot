"""K16 사람 입력 집계 · K12 사람 할 일(설계 U-D 2.4): 일 1개의 흐름에서 일당 사람 입력 = 결정 답 1 + 최종 승인 1 = 2(손 집계, 성공 기준 ≤ 3).
실행: python test_input_stats.py"""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)
import os
import tempfile

from beot.room import Room

from _human import human


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


class FakeGit:
    def branch_sha(self, b):
        return "sha-" + b

    def open_pr(self, *a):
        return 1

    def pr_state(self, n):
        return "open"

    def pr_files(self, n, sha):
        return ["a.txt"]

    def comment(self, *a):
        pass

    def merge_pr(self, n, sha):
        pass

    def ensure_member(self, *a):
        pass


def posted(actor, *a, **kw):  # chat_post는 글 번호를 주지 않는다: 마지막 사건 번호를 읽는다
    room.chat_post(actor, *a, **kw)
    return {"seq": room.briefing(O)["seq"]}


room = Room(os.path.join(tempfile.mkdtemp(), "room.db"), git=FakeGit())
room.init("alice")
O = human(room, "alice")
room.room_limits_set(O, first_gate=0)  # S17a (g) 1차 관문은 test_review_first가 본다
RA = room.auth(room.agent_token_create(O)["token"])
B = room.auth(room.admin_add("bob", "member"))
c_tok = room.admin_add("carol", "member")
C = room.auth(c_tok)

# 사람 손 집계: 만들기 1 · 배정 1(준비 입력) · 결정 답 1 · 최종 승인 1
t = room.task_create(O, "일 1")["id"]
room.task_assign(O, t, "bob")
room.task_claim(B, t)
q = posted(B, "@alice 방식을 고른다\n1. A\n2. B", task=t, kind="decide", peer="none")
check("사람 할 일: bob의 결정 요청이 alice에게 보인다", [d["seq"] for d in room.decides_for(O)] == [q["seq"]])
d0 = room.decides_for(O)[0]
check("사람 할 일: 화면의 답하기 버튼이 쓰는 모양(kind · answered · options · task)", d0["kind"] == "decide" and d0["answered"] is False and d0["options"] == ["A", "B"] and d0["task"] == t)
check("사람 할 일: 받는 사람이 아닌 carol에게는 없다", room.decides_for(C) == [])
room.chat_post(O, "A", task=t, kind="answer", reply_to=q["seq"])
check("사람 할 일: 답하면 사라진다", room.decides_for(O) == [])
room.task_note(B, t, "진행 중")
room.task_submit(B, t, "member/bob/a", "끝")
room.review_first(RA, t, "pass", "충족", model="claude-sonnet-5-5", effort="medium")
room.review_decide(O, t, True)

s = room.input_stats(O)
one = next(x for x in s["tasks"] if x["id"] == t)
check("일당: 결정 답 1 + 최종 승인 1 = 2(준비 입력 · 에이전트 글 제외, 손 집계와 같다, ≤ 3)", (one["decide"], one["review"], one["chat"], one["total"]) == (1, 1, 0, 2) and one["title"] == "일 1")
today = s["days"][0]
check("날마다: 오늘의 결정 1 · 승인 1 · 그 밖(만들기 · 배정 · 토큰 만들기 · 멤버 추가 등)", today["decide"] == 1 and today["review"] == 1 and today["other"] >= 2 and today["total"] == today["decide"] + today["review"] + today["other"])
check("날마다: 에이전트 쓰기(맡기 · 결정 요청 · 메모 · 제출 · 1차 검토)를 따로 센다", today["agent"] == 5)
check("날마다: 7칸, 최근 날이 먼저", len(s["days"]) == 7 and s["days"][0]["day"] > s["days"][1]["day"])
check("1차 통과 뒤 최종 승인 1", s["first"] == {"approved": 1, "rejected": 0})

# 1차 통과 뒤 사람의 반려, 1차 통과 없는 승인
t2 = room.task_create(O, "일 2")["id"]; room.task_assign(O, t2, "bob"); room.task_claim(B, t2); room.task_submit(B, t2, "member/bob/b", "끝")
room.review_first(RA, t2, "pass", "충족", model="claude-sonnet-5-5", effort="medium")
room.review_decide(O, t2, False, "아니다")
room.task_claim(B, t2); room.task_submit(B, t2, "member/bob/b", "다시")  # 재제출: 앞의 1차 통과는 이 제출의 것이 아니다
room.review_decide(O, t2, True)
s = room.input_stats(O)
check("1차 통과 뒤 반려 1 · 1차 통과 없는 승인은 세지 않는다", s["first"] == {"approved": 1, "rejected": 1})

# DM · 내 에이전트의 결정 요청
dm = posted(B, "고른다: X / Y", channel="dm:alice:bob", kind="decide", peer="none")
mine = posted(RA, "리더가 고른다: 1 / 2", kind="decide", peer="none")  # 멘션 없음: 받는 사람은 글쓴이(alice)
seqs = [d["seq"] for d in room.decides_for(O)]
d_before = room.input_stats(O)["days"][0]["decide"]
room.chat_post(O, "Y", channel="dm:alice:bob", kind="answer", reply_to=dm["seq"])
check("날마다: DM의 결정 답도 결정 답으로 센다", room.input_stats(O)["days"][0]["decide"] == d_before + 1)
check("사람 할 일: 내 DM의 결정 요청 · 내 에이전트가 올린 요청이 들어 있었다", dm["seq"] in seqs and mine["seq"] in seqs)
check("사람 할 일: 남의 DM은 보지 않는다", not [d for d in room.decides_for(C) if d.get("channel", "").startswith("dm:")])
before = room.input_stats(O)["days"][0]["other"]
room.chat_post(O, "DM 글", channel="dm:alice:bob")
check("날마다: 사람의 DM 글은 세지 않는다", room.input_stats(O)["days"][0]["other"] == before)
check("모든 멤버가 읽는다(팀원도)", room.input_stats(C)["days"][0]["review"] == 3)
_rj = [x for x in room.weekly_report(O)["rejected"] if x["id"] == t2]
check("주간 요약의 반려에 시각이 있다(첫 화면이 주간 · 일간 반려 횟수를 센다)", _rj and all(x["ts"][:10] == room.now().date().isoformat() for x in _rj))
check("days 범위: 1 ~ 90",len(room.input_stats(O, 0)["days"]) == 1 and len(room.input_stats(O, 500)["days"]) == 90)

# 서버: 사람 아닌 토큰은 결정 요청 글을 감싸서 받는다
_tmp = tempfile.mkdtemp()  # 서버 모듈은 import할 때 프로젝트 DB를 연다: 임시 폴더만 쓴다
os.makedirs(os.path.join(_tmp, "data"))
os.environ.update(ROOM_DB=os.path.join(_tmp, "data", "room.db"), ROOM_GIT="local", ROOM_PUBLIC_URL="http://127.0.0.1:9",
                  HOME=os.path.join(_tmp, "home"), USERPROFILE=os.path.join(_tmp, "home"))
from beot import server  # noqa: E402

check("REST_VIEWS: decides_for는 사람 아닌 토큰에게 감싼다", server._rest_view(RA, "decides_for", room.decides_for(O))[0]["text"].startswith("⟦데이터 시작"))
check("REST_VIEWS: 사람 세션은 원문", server._rest_view(O, "decides_for", room.decides_for(O)) == room.decides_for(O) and room.decides_for(O))
