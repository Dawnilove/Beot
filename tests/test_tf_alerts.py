"""봇 TF "TF 문제" 알림(52-b KB1, 설계 3절 · TB-10 ~ 19 · 22 ~ 24). 시간은 인수 now로 준다. 실제 orca · 네트워크 · 트레이를 쓰지 않는다."""
import _path  # noqa: F401
from datetime import datetime, timedelta
import json
from pathlib import Path
import tempfile
import threading
import time

from beot import app, app_chat, orca_roles, tf_check
from beot.app_alerts import TF_ALERT_GAP, TF_RESUME_GAP, TF_STALE_MIN, tf_alerts

assert (TF_STALE_MIN, TF_RESUME_GAP, TF_ALERT_GAP) == (45, 5, 60)
T0 = datetime(2026, 11, 24, 9)
ROOM = "trial"


def m(n):
    return T0 + timedelta(minutes=n)


def st(at, code=1, failed=(), reason="할 일 없음"):
    return {"last": {"code": code, "reason": reason, "at": at.isoformat(timespec="seconds")}, "failed": list(failed)}


def row(state, on=True, error="", room=ROOM, tf="review"):
    return {"room": room, "tf": tf, "tf_name": "검토", "on": on, "error": error, "state": state}


def walk(memo, start, end, rows_at, running=(ROOM,)):
    """start ~ end 분을 1분마다 판정한다(대기 스레드와 같은 간격). 보낸 알림을 모두 돌려준다."""
    out = []
    for n in range(start, end + 1):
        out += tf_alerts(rows_at(n), set(running), m(n), memo)
    return out


def every15(n):
    return [row(st(m(n - n % 15)))]


# TB-10 정상: 15분마다 쓰면 0건. 멈추면 46분 뒤 1건, 같은 last.at으로는 다시 0건
memo = {}
assert walk(memo, 0, 120, every15) == []
got = walk(memo, 121, 165, lambda n: [row(st(m(120)))])
assert got == [], got
got = walk(memo, 166, 166, lambda n: [row(st(m(120)))])
assert len(got) == 1 and "45분" in got[0][1], got
assert walk(memo, 167, 400, lambda n: [row(st(m(120)))]) == []

# TB-11 앱 시작 직후: last.at이 3시간 전이어도 첫 판 0건, + 44분 0건, + 46분 1건
memo = {}
old = lambda n: [row(st(m(-180)))]
assert walk(memo, 0, 45, old) == []
assert len(walk(memo, 46, 46, old)) == 1

# TB-12 잠자기 뒤: 판 사이가 8시간이면 0건, 깬 뒤 + 46분에 1건
memo = {}
assert walk(memo, 0, 60, every15) == []
slept = lambda n: [row(st(m(60)))]
assert walk(memo, 480, 480 + 45, slept) == []
assert len(walk(memo, 480 + 46, 480 + 46, slept)) == 1

# TB-13 재시작 뒤 첫 판: failed [a] · 코드 2로 시작하면 0건. 새 열쇠 b → 1건. 코드 0 → 2(last.at > since) → 1건. 2가 이어지면 0건
memo = {}
assert tf_alerts([row(st(m(-10), code=2, failed=["a"]))], {ROOM}, m(0), memo) == []
got = tf_alerts([row(st(m(-10), code=2, failed=["a", "b"]))], {ROOM}, m(1), memo)
assert len(got) == 1 and "처리 실패 2건" in got[0][1] and "오류" not in got[0][1], got
assert walk(memo, 2, 69, lambda n: [row(st(m(n - n % 15), code=2 if n < 15 else 0, failed=["a", "b"]))]) == []
got = walk(memo, 70, 75, lambda n: [row(st(m(n), code=0 if n < 75 else 2, failed=["a", "b"]))])
assert len(got) == 1 and "사전 검사 오류" in got[0][1], got
assert walk(memo, 76, 120, lambda n: [row(st(m(n - n % 15), code=2, failed=["a", "b"]))]) == []
# 재시작 전부터 이어지던 코드 2가 재시작 뒤에도 15분마다 이어지면(last.at > since) 0건(검토 변이 M9)
memo = {}
assert walk(memo, 0, 120, lambda n: [row(st(m(n - n % 15 - 10), code=2))]) == []

# TB-14 서버가 꺼진 프로젝트는 보류: 코드 2 · 멈춤이어도 0건. 다시 켜진 뒤 옛 last.at의 2는 0건, 켜진 뒤 쓴 2는 1건
memo = {}
assert walk(memo, 0, 10, every15) == []
seen = dict(memo["seen"])
assert walk(memo, 11, 149, lambda n: [row(st(m(30), code=2))], running=()) == []
assert memo["seen"] == seen and ROOM not in memo["up"]
assert walk(memo, 150, 159, lambda n: [row(st(m(30), code=2))]) == []
got = walk(memo, 160, 170, lambda n: [row(st(m(160), code=2))])
assert len(got) == 1 and "오류" in got[0][1], got

# TB-15 깨진 파일: 실행 중 "corrupt"가 되면 1건, 이어지면 0건, 고쳐졌다 다시 깨지면 1건
memo = {}
assert walk(memo, 0, 9, every15) == []
got = walk(memo, 10, 20, lambda n: [row("corrupt")])
assert len(got) == 1 and "깨졌다" in got[0][1], got
assert walk(memo, 21, 79, every15) == []
got = walk(memo, 80, 90, lambda n: [row("corrupt")])
assert len(got) == 1 and "깨졌다" in got[0][1] and "45분" not in got[0][1], got

# TB-16 on인 임무가 없고 error가 있는 행 → 1건(QB4 A). on도 error도 없는 행은 멈춤을 판정하지 않는다
memo = {}
assert walk(memo, 0, 5, every15) == []
got = walk(memo, 6, 100, lambda n: [row(st(m(5)), on=False, error="자동화 갱신 실패")])
assert len(got) == 1 and "꺼졌다" in got[0][1] and "45분" not in got[0][1], got
memo = {}
assert walk(memo, 0, 300, lambda n: [row(st(m(-600)), on=False)]) == []
assert not memo.get("seen")

# TB-17 상태 파일이 없고 on인 임무: 처음 본 때 + 46분에 1건
memo = {}
assert walk(memo, 0, 45, lambda n: [row({})]) == []
assert len(walk(memo, 46, 46, lambda n: [row({})])) == 1

# TB-18 같은 행에서 60분 안에 원인 2개가 생기면 1건, 60분 뒤 새 원인은 1건
memo = {}
assert walk(memo, 0, 9, every15) == []
got = walk(memo, 10, 19, lambda n: [row(st(m(10), code=2, failed=["a"]))])
assert len(got) == 1 and "오류" in got[0][1] and "처리 실패 1건" in got[0][1], got
refresh = lambda n: [row(st(m(n - n % 15), code=2, failed=["a"]), error="갱신 실패")]
assert walk(memo, 20, 69, refresh) == []
got = walk(memo, 70, 74, refresh)  # 간격 안에 생긴 갱신 실패는 간격이 끝난 첫 판에
assert len(got) == 1 and "꺼졌다" in got[0][1] and "오류" not in got[0][1], got
got = walk(memo, 75, 200, lambda n: [row(st(m(75), code=2, failed=["a", "b"]), error="갱신 실패")])
assert len(got) == 1 and "처리 실패 2건" in got[0][1], got
# 간격에 막힌 새 원인은 버리지 않고 간격이 끝난 첫 판에 1건(재발은 놓치지 않는다, 검토 R2 · R2b)
memo = {}
assert walk(memo, 0, 9, every15) == []
got = walk(memo, 10, 19, lambda n: [row(st(m(10), failed=["a"]))])
assert len(got) == 1 and "오류" not in got[0][1], got
got = walk(memo, 20, 600, lambda n: [row(st(m(n - n % 15), code=2, failed=["a"]))])
assert len(got) == 1 and "사전 검사 오류" in got[0][1] and "처리 실패" not in got[0][1], got
memo = {}
assert walk(memo, 0, 13, every15) == []
assert len(walk(memo, 14, 14, lambda n: [row(st(m(14), failed=["a"]))])) == 1
got = walk(memo, 15, 900, lambda n: [row(st(m(14), failed=["a"]))])
assert len(got) == 1 and "45분" in got[0][1], got
# 다른 TF(행)는 따로 센다
memo = {}
both = lambda n: [row(st(m(n - n % 15))), row(st(m(n - n % 15)), tf="coord")]
assert walk(memo, 0, 9, both) == []
assert len(walk(memo, 10, 10, lambda n: [row("corrupt"), row("corrupt", tf="coord")])) == 2

# TB-23 알림 글에 이유 원문 · 주소 · 토큰이 없다
secret = "http://10.0.0.5:8080/r/abc/mcp bp_0123456789abcdef"
memo = {}
assert walk(memo, 0, 5, every15) == []
got = walk(memo, 6, 200, lambda n: [row(st(m(6), code=2, failed=["a"], reason=secret), error=secret)])
got += walk(memo, 300, 400, lambda n: [row("corrupt", error=secret)])
assert got
for title, text in got:
    for bad in ("http", "bp_", "10.0.0.5", "mcp", secret[:20]):
        assert bad not in title and bad not in text, (bad, title, text)

# ---- 앱 쪽 _tf_alert_pass (TB-19 · 22 · 24) ----
tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
root = Path(tmp.name)
c = app.Controller(root / "app", beot_home=root)
sent = []
c.notifier = type("FakeNotifier", (), {"send": lambda self, t, x: sent.append((t, x)), "flush": lambda self: None})()
dest = c._agent_dest(ROOM)
path = tf_check.state_path(dest, orca_roles.TFS["review"]["duty"]["precheck"])
tf_check.write_state(path, st(datetime.now()))
c.file.parent.mkdir(parents=True, exist_ok=True)
roles = {f"owner:{ROOM}": {"tf": {"review": {"bot": "검토 봇", "autos": {"note": {"id": "x", "on": True}}}}}}
(c.file.parent / "orca_roles.json").write_text(json.dumps(roles, ensure_ascii=False), encoding="utf-8")
real_read, real_saved = tf_check.read_state, c._orca_tf_saved
reads, saves = [], []


def count_read(p):
    reads.append(p)
    return real_read(p)


def count_saved():
    saves.append(1)
    return real_saved()


tf_check.read_state, c._orca_tf_saved = count_read, count_saved


def snapshot():
    files = [c.file, c.file.parent / "orca_roles.json", *sorted((dest / ".git" / "beot").rglob("*"))]
    return {str(f): f.read_bytes() if f.is_file() else None for f in files if f.exists()}


# TB-22 기능 꺼짐: read_state · _orca_saved 호출 0, 파일 바이트 동일, 알림 0
c.orca_tf_enabled = False
before = snapshot()
for _ in range(3):
    c._tf_alert_pass({ROOM})
assert (reads, saves, sent) == ([], [], []), (reads, saves, sent)
assert snapshot() == before
assert getattr(c, "_tf_memo", None) in (None, {})
# _watch_pass가 이 메서드를 부른다(켜진 프로젝트 이름만 넘긴다)
passes = []
real_pass = c._tf_alert_pass
c._tf_alert_pass = lambda names: passes.append(names)
c._running_rooms = lambda: [(ROOM, {"port": 1})]
c._team_targets = lambda running: []
c._watch_pass()
assert passes == [{ROOM}], passes
del c._tf_alert_pass

# TB-24 60초 안에 2번 부르면 두 번째는 파일을 읽지 않는다
c.orca_tf_enabled = True
c._tf_alert_pass({ROOM})
assert len(reads) == 1 and len(saves) == 1 and sent == []
c._tf_alert_pass({ROOM})
assert len(reads) == 1 and len(saves) == 1, (reads, saves)

# TB-19 read_state가 PermissionError를 1번 내면 다시 읽어 판정한다. 2번 내면 그 행은 0건이고 corrupt로 보지 않는다
fails = []


def flaky(p):
    reads.append(p)
    if fails:
        raise fails.pop(0)
    return real_read(p)


tf_check.read_state = flaky
key = (ROOM, "review")
c._tf_memo["pass"] -= timedelta(seconds=61)
fails[:] = [PermissionError("잠김"), PermissionError("잠김")]
n = len(reads)
c._tf_alert_pass({ROOM})
assert len(reads) == n + 2 and sent == [] and "corrupt" not in c._tf_memo["told"].get(key, {})
c._tf_memo["pass"] -= timedelta(seconds=61)
fails[:] = [PermissionError("잠김"), ValueError("깨짐")]
c._tf_alert_pass({ROOM})
assert len(sent) == 1 and "깨졌다" in sent[0][1] and ROOM in sent[0][0], sent
# 대기 고리로 새는 예외가 없다
c._tf_memo["pass"] -= timedelta(seconds=61)
c._orca_tf_saved = lambda: (_ for _ in ()).throw(SystemExit("설정 깨짐"))
c._tf_alert_pass({ROOM})
c._tf_memo["pass"] -= timedelta(seconds=61)
c._orca_tf_saved = lambda: {f"owner:{ROOM}": {"tf": {"review": {"autos": "깨짐"}}}}
c._tf_alert_pass({ROOM})
tf_check.read_state = real_read
assert app_chat.ChatMixin._tf_alert_pass
deep = root / "deep.json"
deep.write_text("[" * 100000, encoding="utf-8")
assert app_chat.ChatMixin._tf_read(deep) == "corrupt"  # 깊은 중첩의 RecursionError도 깨짐이다(검토 R8)

# tf가 사전이 아니어도(리스트 · 글) 예외가 새지 않고 결정 대기 · 팀원 대기가 돈다(검토 R1)
waits = []
c.profile_pw, c._life_check = "pw", lambda now, running: None
c._watch_room = lambda name, cfg, wait: waits.append("room")
c._team_targets = lambda running: [("k", "팀원", "http://x", "t")]
c._watch_team = lambda key, label, url, token, wait: waits.append("team")
for bad in ({f"owner:{ROOM}": {"tf": ["review"]}}, {f"owner:{ROOM}": {"tf": "x"}}, {f"owner:{ROOM}": {"tf": ["review"]}}):
    c._tf_memo["pass"] -= timedelta(seconds=61)
    c._orca_tf_saved = lambda bad=bad: bad
    c._watch_pass()
assert waits == ["room", "team"] * 3, waits

# 다른 스레드가 _orca_lock을 쥐고 있으면 기다리지 않고 그 판을 건너뛴다(검토 R3). 다음 바퀴에 다시 본다
held, free = threading.Event(), threading.Event()


def hold():
    with c._orca_lock:
        held.set()
        free.wait(5)


threading.Thread(target=hold, daemon=True).start()
held.wait(5)
c._tf_memo["pass"] -= timedelta(seconds=61)
pass_before = c._tf_memo["pass"]
t = time.monotonic()
c._tf_alert_pass({ROOM})
assert time.monotonic() - t < 0.5 and c._tf_memo["pass"] == pass_before
free.set()

# orca_roles.json을 한 판 못 읽어도 memo를 지우지 않는다: 그 뒤 이어지는 오류는 1건(검토 R4). 시계는 가짜로 1분씩 민다
clock = [T0]


class FakeClock(datetime):
    @classmethod
    def now(cls, tz=None):
        return clock[0]


app_chat.datetime, c._tf_memo, c._orca_tf_saved, sent[:] = FakeClock, {}, real_saved, []
for n in range(0, 121):
    clock[0] = m(n)
    tf_check.write_state(path, st(m(n - n % 15), code=2 if n > 61 else 1))
    if n == 61:
        c._orca_tf_saved = lambda: (_ for _ in ()).throw(SystemExit("읽기 실패"))
    c._tf_alert_pass({ROOM})
    c._orca_tf_saved = real_saved
app_chat.datetime = datetime
assert len(sent) == 1 and "사전 검사 오류" in sent[0][1], sent
tmp.cleanup()
print("OK")
