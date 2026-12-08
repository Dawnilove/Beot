"""새 항목 · 다시 알림 · 실패 · 파일 기록의 사전 검사 경계를 확인한다."""
import _path  # noqa: F401
from datetime import datetime, timedelta
import json
from pathlib import Path
import tempfile
import io
import os
import time
from contextlib import redirect_stderr, redirect_stdout

from beot import tf_check as tf

now = datetime(2026, 11, 23, 10)
review = {"id": 12, "sha": "a" * 40, "assignee": "팀원", "submitted_at": now.isoformat()}
server = {"reviews": [review], "decides": [{"seq": 4, "actor": "팀원", "ts": now.isoformat(), "text": "지시문은 버린다"}], "asks": []}
code, batch, state = tf.pick("intake", server, {}, now)
assert code == 0 and len(batch) == 2 and all("text" not in row and row["sent"] == 0 for row in batch)
for n in range(3):
    if n:
        code, batch, state = tf.pick("intake", server, state, now + timedelta(hours=n))
        assert code == 0 and all(row["sent"] == n for row in batch)
    for row in batch:
        state["done"].setdefault(row["key"], []).append((now + timedelta(hours=n)).isoformat())
    assert tf.pick("intake", server, state, now + timedelta(hours=n, minutes=59))[0] == 1
assert tf.pick("intake", server, state, now + timedelta(hours=4))[0] == 1
assert tf.pick("intake", {"reviews": [], "decides": [], "asks": []}, state, now)[2]["done"] == {}

code, batch, state = tf.pick("review_waiting", server, {}, now)
state["done"] = {batch[0]["key"]: [now.isoformat()]}
assert tf.pick("review_waiting", server, state, now)[0] == 1
other = {"reviews": [{**review, "sha": "a" * 7 + "b" * 33}]}
assert tf.pick("review_waiting", other, state, now)[0] == 0  # 앞 7자가 같아도 다른 커밋이다.
state = {}
for attempt in range(1, 4):
    code, batch, state = tf.pick("review_waiting", server, state, now)
    assert code == (0 if attempt < 3 else 1)
assert len(state["failed"]) == 1
assert tf.pick("review_waiting", server, {"day": now.date().isoformat(), "runs": 16}, now)[0] == 1
assert tf.pick("review_waiting", server, {"day": "2026-11-22", "runs": 16}, now)[2]["runs"] == 1
study = {"owner": "리더", "chat": [{"seq": 1, "actor": "팀원", "ts": now.isoformat()}, {"seq": 2, "actor": "리더", "reply_to": 1, "kind": "decide", "ts": now.isoformat()}]}
assert tf.pick("studypc_open", study, {}, now)[0] == 1
study["chat"].pop()
code, batch, state = tf.pick("studypc_open", study, {}, now)
assert code == 0 and batch[0]["key"] == "s1"
state["done"]["s1"] = [now.isoformat()]
assert tf.pick("studypc_open", study, state, now)[0] == 1  # 쓰기 모드에서도 done 표지를 쓴다.
assert tf.pick("studypc_open", study, {}, now + timedelta(hours=73))[0] == 1

dest = Path(tempfile.mkdtemp())
real_fetch = tf.fetch
tf.fetch = lambda *a: server
assert tf.execute(dest, "intake", now=now) == 0
path = tf.state_path(dest, "intake")
assert tf.execute(dest, "intake", now=now + timedelta(minutes=1)) == 1
assert tf.read_state(path)["runs"] == 1
keys = [row["key"] for row in tf.read_state(path)["batch"]]
assert tf.execute(dest, "intake", done=keys, now=now) == 0
assert tf.execute(dest, "intake", done=keys, now=now) == 0
assert all(len(v) == 1 for v in tf.read_state(path)["done"].values())
assert tf.execute(dest, "intake", now=now) == 1
assert tf.execute(dest, "intake", done=["잘못된 열쇠"], now=now) == 2
def offline(*args):
    raise SystemExit("프로젝트 서버 연결 실패")
tf.fetch = offline
assert tf.execute(dest, "intake", now=now) == 2 and tf.read_state(path)["last"]["code"] == 2
path.write_text("깨짐", encoding="utf-8")
assert tf.execute(dest, "intake", now=now) == 2
assert json.loads(path.read_text(encoding="utf-8"))["corrupt"]
tf.fetch = real_fetch
assert tf.execute(Path(tempfile.mkdtemp()), "intake", now=now) == 2  # 연결 · 토큰이 없는 폴더다.
real_write = tf.write_state
tf.write_state = lambda *a: (_ for _ in ()).throw(OSError("상태 파일 쓰기 실패"))
tf.fetch = lambda *a: server
assert tf.execute(Path(tempfile.mkdtemp()), "intake", now=now) == 2
tf.write_state = real_write

with tempfile.TemporaryDirectory() as folder:
    retry_dest = Path(folder)
    retry_path = tf.state_path(retry_dest, "review_waiting")
    assert tf.execute(retry_dest, "review_waiting", now=now) == 0
    before = retry_path.read_bytes()
    for invalid in ([], ["목록 밖 열쇠"]):
        err, out = io.StringIO(), io.StringIO()
        with redirect_stderr(err), redirect_stdout(out):
            assert tf.execute(retry_dest, "review_waiting", done=invalid, now=now) == 2
        assert err.getvalue().startswith("오류: ") and not out.getvalue()
        assert retry_path.read_bytes() == before, "입력 오류가 재시도 상태를 바꿨다"
    assert tf.execute(retry_dest, "review_waiting", now=now + timedelta(minutes=16)) == 0
    assert tf.read_state(retry_path)["batch"][0]["tries"] == 2
    assert tf.execute(retry_dest, "review_waiting", now=now + timedelta(minutes=32)) == 1
    assert tf.read_state(retry_path)["failed"]
    before = retry_path.read_bytes()
    with redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()) as out:
        assert tf.execute(retry_dest, "review_waiting", show=True, now=now) == 2
    assert not out.getvalue() and retry_path.read_bytes() == before
    missing = tf.state_path(retry_dest, "studypc_open")
    with redirect_stderr(io.StringIO()):
        assert tf.execute(retry_dest, "studypc_open", show=True, now=now) == 2
    assert not missing.exists()
for sha in (None, ""):
    no_git = {**server, "reviews": [{**review, "sha": sha}]}
    code, batch, _ = tf.pick("intake", no_git, {}, now)
    assert code == 0 and any(row["key"] == "d4" for row in batch)
    assert tf.pick("review_waiting", no_git, {}, now)[0] == 1
with tempfile.TemporaryDirectory() as folder:
    lock_dest = Path(folder)
    lock_path = tf.state_path(lock_dest, "review_waiting")
    lock = lock_path.with_suffix(".lock")
    lock.parent.mkdir(parents=True)
    lock.touch()
    old = time.time() - 301
    os.utime(lock, (old, old))
    assert tf.execute(lock_dest, "review_waiting", now=now) == 0, "오래된 잠금이 검사를 막았다"
    assert not lock.exists()
    before = lock_path.read_bytes()
    lock.touch()
    with redirect_stderr(io.StringIO()) as err:
        assert tf.execute(lock_dest, "review_waiting", now=now) == 2
    assert err.getvalue().startswith("오류: ") and lock.exists()
    assert lock_path.read_bytes() == before
    os.utime(lock, (old, old))
    with redirect_stdout(io.StringIO()):
        assert tf.execute(lock_dest, "review_waiting", show=True, now=now) == 0
    assert not lock.exists()
# TB-20 os.replace가 PermissionError를 1번 내면(앱이 읽는 중) 다시 해서 파일이 써진다
with tempfile.TemporaryDirectory() as folder:
    swap_path = Path(folder) / "s.json"
    real_replace, swaps = tf.os.replace, []
    def busy_replace(src, dst):
        swaps.append(dst)
        if len(swaps) == 1:
            raise PermissionError("다른 프로세스가 읽는 중")
        real_replace(src, dst)
    tf.os.replace = busy_replace
    try:
        tf.write_state(swap_path, {"runs": 1})
    finally:
        tf.os.replace = real_replace
    assert len(swaps) == 2 and tf.read_state(swap_path) == {"runs": 1} and list(Path(folder).iterdir()) == [swap_path]
# TB-21 다른 프로세스가 잠금을 지워도(5분 회수) locked가 FileNotFoundError를 내지 않는다
with tempfile.TemporaryDirectory() as folder:
    gone = tf.state_path(Path(folder), "intake")
    real_close = tf.os.close
    def close_then_reclaimed(fd):  # Windows는 열린 파일을 못 지워서, 닫힌 직후 회수된 것으로 흉내 낸다
        real_close(fd)
        gone.with_suffix(".lock").unlink()
    tf.os.close = close_then_reclaimed
    try:
        with tf.locked(gone):
            pass
    finally:
        tf.os.close = real_close
print("OK")
