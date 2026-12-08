"""M5a-G(S12 감지): 프로젝트 밖(GitHub 화면)에서 병합된 일반 일의 제출을 승인으로 맞춘다.
실행: python test_outside_merge.py"""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)
import json
import os
import tempfile

from beot.git_error import GitError
from beot.room import Room

from _human import human


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


class FakeGit:
    """states: PR 번호 -> 'open' | 'merged' | 'closed' | 예외(GitError · OSError). commit_files가 있으면 GitHub 방식으로 본다."""
    def __init__(self, github=True):
        self.states, self.n, self.asked = {}, 0, []
        if github:
            self.commit_files = lambda *a, **k: None

    def branch_sha(self, b):
        return "sha-" + b

    def open_pr(self, b, title, body):
        self.n += 1
        return self.n

    def pr_state(self, n):
        self.asked.append(n)
        s = self.states.get(n, "open")
        if isinstance(s, Exception):
            raise s
        return s

    def pr_files(self, n, sha):
        return ["a.txt"]

    def comment(self, n, text):
        pass

    def merge_pr(self, n, sha):
        pass

    def ensure_member(self, *a):
        pass


def setup(github=True):
    g = FakeGit(github)
    room = Room(os.path.join(tempfile.mkdtemp(), "room.db"), git=g)
    room.init("alice")
    O = human(room, "alice")
    B = room.auth(room.admin_add("bob", "member"))
    return g, room, O, B


def submitted(room, O, B, title="일", blocked_by=None):
    t = room.task_create(O, title)["id"]
    room.task_assign(O, t, "bob"); room.task_claim(B, t)
    return t, room.task_submit(B, t, f"member/bob/t{t}", "다 했다")["pr"]


def state(room, O, t):
    return next(x for x in room.task_list(O) if x["id"] == t)["state"]


def outside_events(room, t):
    with room._db() as db:
        return [{"actor": r["actor"], "via": r["via"], **json.loads(r["data"])} for r in db.execute("SELECT actor, via, data FROM events WHERE kind='review_decide'").fetchall()
                if json.loads(r["data"]).get("task") == t]


g, room, O, B = setup()
t1, p1 = submitted(room, O, B)
t2, p2 = submitted(room, O, B, "열려 있음")
t3, p3 = submitted(room, O, B, "닫힘")
t4, p4 = submitted(room, O, B, "GitHub 실패")
g.states.update({p1: "merged", p3: "closed", p4: GitError("5xx")})
check("병합된 제출 1건만 바꾼다(번호 목록)", room.outside_merge_check() == [t1])
check("병합된 일은 approved, 열린 · 닫힌 · 실패한 일은 submitted 그대로",
      state(room, O, t1) == "approved" and all(state(room, O, t) == "submitted" for t in (t2, t3, t4)))
ev = outside_events(room, t1)
check("사건 1개: review_decide · system · outside=True · state=approved", len(ev) == 1 and ev[0]["actor"] == "system" and ev[0]["via"] == "system" and ev[0]["outside"] is True and ev[0]["state"] == "approved")
check("GitHub 실패 1건이 나머지를 멈추지 않는다(실패한 일 뒤의 일도 봤다)", p4 in g.asked)
g.states[p2] = OSError("끊김")
check("OSError도 그 일만 건너뛴다", room.outside_merge_check() == [])
check("같은 일은 2번 남기지 않는다", room.outside_merge_check() == [] and len(outside_events(room, t1)) == 1)
g.states[p2] = "merged"
check("나중에 병합된 일은 다음 훑기에 잡는다", room.outside_merge_check() == [t2] and state(room, O, t2) == "approved")

# 풀린 일: 승인 경로와 같은 task_unblocked가 남는다
g, room, O, B = setup()
t1, p1 = submitted(room, O, B, "앞 일")
t2 = room.task_create(O, "뒤 일", blocked_by=[t1])["id"]
g.states[p1] = "merged"
room.outside_merge_check()
with room._db() as db:
    un = [r["data"] for r in db.execute("SELECT data FROM events WHERE kind='task_unblocked'").fetchall()]
check("밖 병합 승인도 task_unblocked를 남긴다", len(un) == 1 and str(t2) in un[0])

# 로컬 방식(commit_files 없음)은 아예 보지 않는다
g, room, O, B = setup(github=False)
t1, p1 = submitted(room, O, B)
g.states[p1] = "merged"
check("로컬 방식은 부르지 않는다(상태도 묻지 않는다)", room.outside_merge_check() == [] and g.asked == [] and state(room, O, t1) == "submitted")

# 계획 행은 건드리지 않는다(main_watch의 몫)
g, room, O, B = setup()
with room._db() as db:
    db.execute("INSERT INTO tasks(title, body, state, kind, pr, sha) VALUES ('계획', '', 'submitted', 'plan', 99, 'x')")
    db.execute("INSERT INTO tasks(title, body, state, kind, sha) VALUES ('초안', '', 'submitted', 'plan', 'draft:abc')")
g.states[99] = "merged"
check("계획 행(kind=plan)은 상태를 묻지도 바꾸지도 않는다", room.outside_merge_check() == [] and 99 not in g.asked)
print("ALL PASS")
