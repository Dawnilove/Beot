"""1.3.0 새 화면 서버 기능 검사(설계 7.1절 S2 · S3 · S8). S5(읽지 않은 수)는 test_beot2_be_mcp.py의 BEU-03 · BEU-10이 덮는다. 실행: python test_ui130_server.py"""
import _path  # noqa: F401
import os
import tempfile
from datetime import datetime, timedelta

os.environ["ROOM_DB"] = os.path.join(tempfile.mkdtemp(), "room.db")  # server.py가 읽기 전에 정한다
from starlette.testclient import TestClient

from beot import server
from beot.room import RoomError
from beot.untrusted import unwrap
from _human import human

room = server.room
tok_o = room.init("alice")
tok_b = room.admin_add("bob", "member")
tok_c = room.admin_add("carol", "member")
tok_v = room.admin_add("dave", "viewer")
O, B, C = (room.auth(t) for t in (tok_o, tok_b, tok_c))
HO, HB = human(room, "alice"), human(room, "bob")
c = TestClient(server.Bearer(server.mcp.streamable_http_app()))
H = lambda t: {"Authorization": f"Bearer {t}"}


def check(name, ok):
    room._fail.clear()
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


def raises(fn, *a):
    try:
        fn(*a)
    except RoomError:
        return True
    return False


def seqs(rows):
    return [r["seq"] for r in rows]


def last_seq():
    with room._db() as db:  # 채널 · 스레드 · DM 글도 센다
        return db.execute("SELECT MAX(seq) FROM events WHERE kind='chat'").fetchone()[0]


# ---- S2 my_asks ----
real_now = room.now
room.now = lambda: datetime.now() - timedelta(days=8)  # BRIEF_DAYS(7일) 밖의 오래된 ask
room.chat_post(O, "@bob 오래된 질문", kind="ask")
room.now = real_now
room.chat_post(O, "@bob @carol 첫 질문", kind="ask")
a1 = last_seq()
room.chat_post(O, "혼자 묻기", kind="ask")
a_none = last_seq()
room.chat_post(O, "DM 질문", kind="ask", channel="dm:alice:carol")
a_dm = last_seq()
room.chat_post(O, "그냥 메모 @bob", kind="note")
room.chat_post(B, "@alice 남의 질문", kind="ask")
m0 = last_seq()  # S3에서도 alice를 부른 글이다
room.chat_post(B, "첫 질문의 답", kind="answer", reply_to=a1)

mine = room.my_asks(O)
by = {m["seq"]: m for m in mine}
check("S2 내 ask 3개만(남의 ask · 메모 · 8일 전 ask는 없다)", sorted(by) == sorted([a1, a_none, a_dm]))
check("S2 answered: 답이 달린 1개만 True", [by[s]["answered"] for s in (a1, a_none, a_dm)] == [True, False, False])
check("S2 to는 늘 목록: @ 둘 · @ 없음([]) · DM 상대", by[a1]["to"] == ["bob", "carol"] and by[a_none]["to"] == [] and by[a_dm]["to"] == ["carol"])
check("S2 DM 글은 channel 칸이 있다", by[a_dm]["channel"] == "dm:alice:carol" and "channel" not in by[a1])
check("S2 오래된 순 · 최근 20개 한도", seqs(mine) == sorted(seqs(mine)) and len(mine) <= 20)
check("S2 다른 멤버는 자기 글만 본다", [(m["text"], m["to"]) for m in room.my_asks(B)] == [("@alice 남의 질문", ["alice"])])
check("S2 viewer는 거부", raises(room.my_asks, room.auth(tok_v)))
check("S2 REST: 팀원 토큰도 부를 수 있다 · viewer는 400",
      c.post("/api/call/my_asks", headers=H(tok_b), json={}).status_code == 200 and c.post("/api/call/my_asks", headers=H(tok_v), json={}).status_code == 400)

# ---- S3 mentions ----
room.channel_create(O, "dev")
tid = room.task_create(HO, "스레드 일")["id"]
room.chat_post(B, "@alice 전체", kind="note")
m1 = last_seq()
room.chat_post(B, "@alice 채널", channel="dev")
m2 = last_seq()
room.chat_post(B, "@alice 스레드", task=tid)
m3 = last_seq()
room.chat_post(C, "carol이 bob을 부른다 @bob")  # alice를 부르지 않는 글
room.chat_post(B, "@alice 남의 DM", channel="dm:bob:carol")
dm_seq = last_seq()
check("S3 준비: 남의 DM 글에 @alice가 실제로 저장됐다",
      "alice" in room.chat_read(B, 0, 5, channel="dm:bob:carol")[-1]["mentions"] and dm_seq > m3)
got = room.mentions(O)
check("S3 전체 · 채널 · 스레드의 @나만(남의 DM 속 @나 · 남을 부른 글은 0)", seqs(got) == [m0, m1, m2, m3])
check("S3 chat_read와 같은 줄 모양", set(got[1]) >= {"seq", "ts", "actor", "text", "urgent", "kind", "mentions"} and got[3]["task"] == tid and got[2]["channel"] == "dev")
check("S3 seq=0은 최근 limit개(오래된 순)", seqs(room.mentions(O, 0, 2)) == [m2, m3])
check("S3 seq>0은 그 뒤 limit개", seqs(room.mentions(O, m1, 1)) == [m2] and seqs(room.mentions(O, m3)) == [])
check("S3 limit은 1 ~ 200으로 자른다", len(room.mentions(O, 0, 0)) == 1 and len(room.mentions(O, 0, 999)) == 4)
check("S3 내 DM 속 @나는 나온다", (room.chat_post(B, "@alice 내 DM", channel="dm:alice:bob"), last_seq() in seqs(room.mentions(O)))[1])
check("S3 viewer 포함 모든 역할이 읽는다", room.mentions(room.auth(tok_v)) == [])
rest = lambda t: c.post("/api/call/mentions", headers=H(t), json={}).json()[0]["text"]
check("S3 REST: 사람 세션은 원문, 프로젝트 토큰은 남의 글 표식", rest(human(room, "alice", token=True)[1]) == "@alice 남의 질문" and rest(tok_o) != "@alice 남의 질문" and unwrap(rest(tok_o)) == "@alice 남의 질문")

# ---- S8 member_ips via ----
with room._db() as db:
    room._seen_ip(db, "bob", "10.0.0.1", "session")
    room._seen_ip(db, "bob", "10.0.0.2", "agent")
ips = [r for r in room.member_ips(O, 100) if r.get("ip") in ("10.0.0.1", "10.0.0.2")]
check("S8 ip_seen 행에 via(session · agent)", sorted((r["ip"], r["via"]) for r in ips) == [("10.0.0.1", "session"), ("10.0.0.2", "agent")])
check("S8 member_ips는 리더만", raises(room.member_ips, B))

# ---- M4: 5초 조회(/api/state)는 GitHub를 1차 통과 건만 부른다 ----
from beot.room import Room


class FakeGit:
    def __init__(self):
        self.sha_calls = self.diff_calls = 0

    def branch_sha(self, branch):
        self.sha_calls += 1
        return "moved" if branch == "b1" else "sb" + branch[1:]

    def pr_diff(self, pr, sha=None):
        self.diff_calls += 1
        return []


fg = FakeGit()
r4 = Room(os.path.join(tempfile.mkdtemp(), "m4.db"), git=fg)
r4.init("alice")
O4 = human(r4, "alice")
ids = [r4.task_create(O4, f"일{i}")["id"] for i in (1, 2, 3)]
with r4._db() as db:
    for i, t in enumerate(ids, 1):
        db.execute("UPDATE tasks SET state='submitted', branch=?, sha=?, pr=? WHERE id=?", (f"b{i}", f"sb{i}", i, t))
    r4._log(db, O4, "review_first", task=ids[0], verdict="pass")  # 1번 일만 1차 통과
lst = r4.review_list(O4, meta=False)
check("M4 meta=False: 1차 통과 건만 branch_sha(1번), pr_diff는 0번", fg.sha_calls == 1 and fg.diff_calls == 0)
check("M4 가지가 바뀐 1차 통과는 moved · first 무효, 그 밖은 moved False · meta 비움",
      lst[0]["moved"] is True and lst[0]["first"] is None and not lst[1]["moved"] and lst[1]["diff_stats"] is None and lst[1]["files_preview"] == [])
r4.review_list(O4)
check("M4 기본 호출(MCP · REST review_list)은 meta를 채운다(pr_diff 3번)", fg.diff_calls == 3)
seen = {}
orig = room.review_list
room.review_list = lambda me, **kw: seen.update(kw) or orig(me, **kw)
c.get("/api/state", headers=H(human(room, "alice", token=True)[1]))
room.review_list = orig
check("M4 /api/state는 review_list를 meta=False로 부른다", seen.get("meta") is False)

# ---- M5: read_mark ----
rb = Room(os.path.join(tempfile.mkdtemp(), "m5.db"))
Ob = rb.auth(rb.init("alice"))
Bb = rb.auth(rb.admin_add("bob", "member"))
rb.chat_post(Ob, "하나")
latest = rb.latest_seq()
rb.read_mark(Bb, all_upto=10**12)
rb.chat_post(Ob, "둘")
check("M5a all_upto는 latest_seq로 잘린다 → 뒤에 온 글이 미읽음", rb.channel_list(Bb)[0]["read_seq"] == latest and rb.channel_list(Bb)[0]["unread"] == 1)
rb.read_mark(Bb, items=[{"scope": "ch:전체", "seq": 2**63}])  # 정수 범위 밖: sqlite OverflowError가 아니다
check("M5c 정수 범위 밖 seq도 오류 없이 잘린다", rb.channel_list(Bb)[0]["read_seq"] <= rb.latest_seq())
check("M5c REST도 500이 아니다", c.post("/api/call/read_mark", headers=H(tok_b), json={"items": [{"scope": "ch:전체", "seq": 2**70}]}).status_code == 200)
for sc in ("task:9999999999", "task:99", "ch:없는채널", "ch:dm:bob:zed"):
    check(f"M5b 없는 대상 scope 거부: {sc}", raises(rb.read_mark, Bb, [{"scope": sc, "seq": 1}]))
rb.channel_create(Ob, "dev")
rb.task_create(human(rb, "alice"), "일")
check("M5b 있는 대상은 받는다(채널 · 일 · DM)",
      rb.read_mark(Bb, items=[{"scope": "ch:dev", "seq": 1}, {"scope": "task:1", "seq": 1}, {"scope": "ch:dm:alice:bob", "seq": 1}])["updated"] == 3)
