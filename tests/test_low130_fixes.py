"""1.3.0 검토 낮음 지적 고치기(low-fix-130). 지적 번호는 report_lowfix.md 표의 번호다. 실행: python test_low130_fixes.py"""
import _path  # noqa: F401
import asyncio
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

os.environ["ROOM_DB"] = os.path.join(tempfile.mkdtemp(), "room.db")  # server.py가 읽기 전에 정한다

from beot import app, server, start
from beot.room import Room
from _human import human
from _js import UI, grab, ui_source

FAILED = []


def check(name, ok):  # 실패해도 끝까지 돌아 한 번에 전부 보인다
    if not ok:
        FAILED.append(name)
    print("PASS" if ok else "FAIL", name)


room = server.room
tok_o = room.init("alice")
tok_b = room.admin_add("bob", "member")
O, B = room.auth(tok_o), room.auth(tok_b)
HO = human(room, "alice")


class Req:
    """api_ui_events가 읽는 것만 가진 가짜 요청."""
    client = None

    def __init__(self, actor, token, seq=0):
        self.scope = {"state": {server.ACTOR_KEY: actor}}
        self.query_params = {"seq": str(seq)}
        self.headers = {"authorization": f"Bearer {token}"}

    async def is_disconnected(self):
        return False


def latest_seq():
    with room._db() as db:
        return db.execute("SELECT MAX(seq) FROM events").fetchone()[0]


# ---- 2 (코드 6 · 보안 N-4): 생성기가 시작하지 못한 SSE 응답이 자리를 새기지 않는다 ----
async def leak_case():
    for _ in range(server.WAIT_PER_UI + 1):  # 응답을 만들고 본문을 한 번도 읽지 않는다(머리 전송 중 끊김)
        await server.api_ui_events(Req(B, tok_b))
    return dict(server._waiting)


check("지적2 본문을 읽지 못한 SSE 응답이 (이름, ui) 자리를 새기지 않는다", asyncio.run(leak_case()) == {})


# ---- 3 (코드 7): 밀린 사건이 쪽 크기(100)를 넘으면 기다리지 않고 바로 이어 읽는다 ----
for i in range(130):
    room.chat_post(HO, f"밀린 글 {i}")


async def backlog_case():
    resp = await server.api_ui_events(Req(O, tok_o, seq=0))
    it = resp.body_iterator
    first = await it.__anext__()
    t0 = time.monotonic()
    try:
        second = await asyncio.wait_for(it.__anext__(), 2.5)
    except asyncio.TimeoutError:
        second = None
    took = time.monotonic() - t0
    await it.aclose()
    return first, second, took


f, s, took = asyncio.run(backlog_case())
check("지적3 밀린 사건의 둘째 쪽이 5초 대기 없이 바로 온다", f.startswith("id: ") and s is not None and took < 1.0)


# ---- 4 (보안 N-6): 회수한 토큰의 SSE는 새 사건을 더 받지 않는다 ----
async def revoke_case():
    resp = await server.api_ui_events(Req(B, tok_b, seq=latest_seq()))
    it = resp.body_iterator
    nxt = asyncio.ensure_future(it.__anext__())  # 사건을 기다리는 중
    await asyncio.sleep(0.2)
    room.revoke("bob")
    room.chat_post(HO, "회수 뒤의 글")
    try:
        got = await asyncio.wait_for(nxt, 3)
    except StopAsyncIteration:
        got = None  # 스트림이 끝났다
    except asyncio.TimeoutError:
        got = "timeout"
    await it.aclose()
    return got


got = asyncio.run(revoke_case())
check("지적4 회수한 토큰의 SSE는 회수 뒤 사건을 보내지 않고 끝난다", got is None)

# ---- 5 (코드 9): _invalidate_review_cache가 다른 스레드의 삽입과 겹쳐도 죽지 않는다 ----
r2 = Room(os.path.join(tempfile.mkdtemp(), "room.db"))
stop, errs = threading.Event(), []


def writer():
    i = 0
    while not stop.is_set():
        r2._sha_cache[("b", f"s{i % 3000}")] = (0.0, "x")
        i += 1


for i in range(3000):
    r2._sha_cache[("b", f"s{i}")] = (0.0, "x")
old = sys.getswitchinterval()
sys.setswitchinterval(1e-6)
th = threading.Thread(target=writer, daemon=True)
th.start()
try:
    for _ in range(3000):
        r2._invalidate_review_cache("b")
except RuntimeError as e:
    errs.append(str(e))
finally:
    stop.set()
    th.join(5)
    sys.setswitchinterval(old)
check("지적5 _sha_cache를 도는 중 다른 스레드가 넣어도 RuntimeError가 없다", not errs)


# ---- 6 (코드 10): 저장 위치 감시는 연속 2번 실패일 때만 서버를 끈다 ----
class Proc:
    pid = 4242

    def poll(self):
        return None


def watch(seq):
    """check()가 seq대로 답한다. 끝난 뒤 죽인 pid 목록을 돌려준다."""
    killed, answers = [], list(seq)
    left = threading.Event()

    def check_fn():
        v = answers.pop(0) if answers else None
        if not answers:
            left.set()
        return v

    kt, start._kill_tree = start._kill_tree, lambda pid: killed.append(pid)
    stop = threading.Event()
    d = Path(tempfile.mkdtemp())
    th = threading.Thread(target=start.watch_storage, args=(check_fn, [Proc()], d, stop, 0.02), daemon=True)
    th.start()
    left.wait(5)
    time.sleep(0.1)
    stop.set()
    th.join(5)
    start._kill_tree = kt
    return killed


check("지적6 한 번만 실패하고 다음에 통과하면 서버를 끄지 않는다", watch(["일시 오류", None]) == [])
check("지적6 연속 2번 실패하면 서버를 끈다", watch(["오류", "오류"])[:1] == [4242])

# ---- 8 (코드 13): 깨진 설정 파일은 오류 글로 돌려준다 ----
hh = Path(tempfile.mkdtemp())
(hh / "gam").mkdir()
(hh / "gam" / start.CONFIG).write_text('{"storage_dir": "x', encoding="utf-8")  # 반쯤 쓰인 파일
ctl = app.Controller(Path(tempfile.mkdtemp()), host_home=hh)
try:
    rl = ctl.do_room_relink({"name": "gam", "dir": str(hh)})
except Exception as e:  # 처리기가 예외를 그대로 내면 실패
    rl = {"raised": repr(e)}
check("지적8 do_room_relink: 깨진 설정 파일은 error 글이다", "error" in rl and "raised" not in rl)

# ---- 9 (보안 N-5): 추가 폴더 토큰은 일 메모를 검색하지 못한다 ----
C = room.auth(room.admin_add("carol", "member"))  # bob은 위에서 회수했다
tid = room.task_create(HO, "메모 일")["id"]
room.task_assign(HO, tid, "carol")
room.task_claim(C, tid)
room.task_note(C, tid, "비밀스러운 메모조각")
mem = room.search(C, "비밀스러운", scope="all")
check("지적9 준비: 일반 토큰은 메모를 찾는다", bool(mem.get("notes")))
SEC = {**C, "section": {"name": "aura", "mode": "report"}}
sec = room.search(SEC, "비밀스러운", scope="all")
check("지적9 추가 폴더 토큰은 scope=all에서도 메모가 비어 있다", not sec.get("notes"))
check("지적9 추가 폴더 토큰은 scope=notes에서도 메모가 비어 있다", not room.search(SEC, "비밀스러운", scope="notes").get("notes"))

# ---- 10 (코드 중간 4 나): 파일 목록을 못 얻으면 빈 목록을 확정하지 않는다 ----


class BrokenGit:
    def branch_sha(self, b):
        return "sha-" + b

    def open_pr(self, b, title, body):
        return 1

    def pr_state(self, n):
        return "open"

    def pr_files(self, n, sha):
        return ["a.py"]

    def pr_diff(self, n, sha=None):
        raise OSError("시간 초과")

    def comment(self, n, text):
        pass

    def ensure_member(self, *a):
        pass


r3 = Room(os.path.join(tempfile.mkdtemp(), "room.db"), git=BrokenGit())
r3.init("alice")
H3 = human(r3, "alice")
B3 = r3.auth(r3.admin_add("bob", "member"))
t3 = r3.task_create(H3, "일")["id"]
r3.task_assign(H3, t3, "bob")
r3.task_claim(B3, t3)
r3.task_submit(B3, t3, f"member/bob/t{t3}", "다 했다")
rv = r3.review_list(H3, include_files=True)[0]
check("지적10 pr_diff가 실패하면 files를 확정하지 않는다(앱이 옛 경로로 간다)", "files" not in rv and rv["files_preview"] == [])
src = (Path(app.__file__).parent / "app_task.py").read_text(encoding="utf-8")
check("지적10 앱 창은 diff_stats 없는 미리보기를 확정 목록으로 쓰지 않는다", "not isinstance(dstats, dict) or" not in src)

# ---- 11 (코드 14): 검색 · 알림에서 이름 있는 채널의 글을 고르면 그 채널이 열린다 ----
ui = ui_source()
talk_src = (UI / "talk.js").read_text(encoding="utf-8")
check("지적11 talk가 채널을 고르는 select를 내보낸다", "select" in talk_src[talk_src.rindex("return { update"):])
open_chat = grab(ui, "openChat")
check("지적11 openChat이 이름 있는 채널이면 talk.select 뒤에 대화형 보기로 간다", "talk.select" in open_chat and 'go("talk")' in open_chat)

# ---- sse-fix: SSE 재인증의 잠금 · me 갱신 · 실패 기록 · 자리 한도 ----
import sqlite3

tok_c = room.admin_add("sseuser", "member")
C = room.auth(tok_c)
real_auth = room.auth


async def relock_case():
    calls = {"n": 0}

    def flaky(*a, **k):
        calls["n"] += 1
        if calls["n"] == 1:
            raise sqlite3.OperationalError("database is locked")
        return real_auth(*a, **k)

    room.auth = flaky
    try:
        resp = await server.api_ui_events(Req(C, tok_c, seq=latest_seq()))
        it = resp.body_iterator
        nxt = asyncio.ensure_future(it.__anext__())
        await asyncio.sleep(0.2)
        room.chat_post(HO, "잠금 뒤의 글")
        try:
            got = await asyncio.wait_for(nxt, server.UI_SSE_SAFETY_WAIT + 3)  # 다음 회차는 안전 대기 뒤다
        except (asyncio.TimeoutError, sqlite3.OperationalError, StopAsyncIteration) as e:
            got = type(e).__name__
        await it.aclose()
        return got, calls["n"]
    finally:
        room.auth = real_auth


got, n = asyncio.run(relock_case())
check("sse-fix1 재인증이 잠금이면 스트림이 죽지 않고 다음 회차에 사건을 보낸다", isinstance(got, str) and got.startswith("id: ") and n >= 2)


async def me_case():
    seen = []
    orig_view = server._rest_view

    def spy(me, *a, **k):
        seen.append(me["role"])
        return orig_view(me, *a, **k)

    room.auth = lambda *a, **k: {**real_auth(*a, **k), "role": "owner"}
    server._rest_view = spy
    try:
        resp = await server.api_ui_events(Req(C, tok_c, seq=latest_seq()))
        it = resp.body_iterator
        nxt = asyncio.ensure_future(it.__anext__())
        await asyncio.sleep(0.2)
        room.chat_post(HO, "역할 바뀐 뒤의 글")
        await asyncio.wait_for(nxt, 4)
        await it.aclose()
    finally:
        room.auth = real_auth
        server._rest_view = orig_view
    return seen


check("sse-fix2 재인증이 돌려준 me로 다음 사건을 만든다(역할 변경 반영)", asyncio.run(me_case())[:1] == ["owner"])


def fails():
    with room._db() as db:
        return db.execute("SELECT COUNT(*) FROM events WHERE kind='auth_fail'").fetchone()[0]


async def quiet_case():
    resp = await server.api_ui_events(Req(C, tok_c, seq=latest_seq()))
    it = resp.body_iterator
    nxt = asyncio.ensure_future(it.__anext__())
    await asyncio.sleep(0.2)
    room.revoke("sseuser")
    before = fails()
    room.chat_post(HO, "carol 회수 뒤의 글")
    try:
        await asyncio.wait_for(nxt, 3)
    except StopAsyncIteration:
        pass
    await it.aclose()
    return fails() - before


check("sse-fix2 회수된 토큰으로 열린 스트림이 끊길 때 auth_fail을 기록하지 않는다", asyncio.run(quiet_case()) == 0)


async def cap_case():
    resp = await server.api_ui_events(Req(O, tok_o, seq=0))  # 밖의 검사는 통과한다
    server._waiting[("alice", "ui")] = server.WAIT_PER_UI  # 응답이 시작하기 전에 다른 연결이 자리를 채웠다
    it = resp.body_iterator
    try:
        await asyncio.wait_for(it.__anext__(), 2)
        ended = False
    except StopAsyncIteration:
        ended = True
    after = server._waiting.get(("alice", "ui"))
    server._waiting.pop(("alice", "ui"), None)
    return ended, after


ended, after = asyncio.run(cap_case())
check("sse-fix3 자리가 찬 뒤 시작한 스트림은 자리를 올리지 않고 바로 끝난다", ended and after == server.WAIT_PER_UI)

if FAILED:
    raise SystemExit(f"{len(FAILED)}개 실패")
print("ALL PASS")
