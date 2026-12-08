"""G1 2겹: room.db가 없으면 DB를 새로 만들지 않는다(_db의 파일 확인 · must_exist · backup). 실행: python test_room_rw.py"""
import _path  # noqa: F401
import os
import sqlite3
import tempfile
from pathlib import Path

from beot import backup
from beot.room import Room

TMP = Path(tempfile.mkdtemp())


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


def raises(fn, exc, *a, **k):
    try:
        fn(*a, **k)
    except exc:
        return True
    return False


# 새 경로 + 기본(must_exist=False): 지금처럼 만들어진다
p = TMP / "새 프로젝트" / "room.db"
p.parent.mkdir()
r = Room(str(p))
r.init("alice")
check("must_exist=False + 새 경로 → 파일이 만들어지고 쓸 수 있다", p.is_file() and p.stat().st_size > 0)

# 실행 중 파일이 사라지면 요청이 열기 오류를 내고 빈 파일을 만들지 않는다
p.unlink()
check("room.db를 지운 뒤 요청 → OperationalError", raises(r.members_list, sqlite3.OperationalError, {"name": "alice", "role": "owner", "via": "admin"}))
try:
    r.members_list({"name": "alice", "role": "owner", "via": "admin"})
except sqlite3.OperationalError as e:
    check("오류 글은 SQLite와 같다(서버의 오류 처리가 바뀌지 않는다)", str(e) == "unable to open database file")
check("빈 파일이 생기지 않았다", not p.exists())

# must_exist=True
q = TMP / "없음" / "room.db"
q.parent.mkdir()
check("must_exist=True + 파일 없음 → 열기 오류", raises(Room, sqlite3.OperationalError, str(q), must_exist=True))
check("must_exist=True + 파일 없음 → 파일이 생기지 않았다", not q.exists())
Room(str(TMP / "새 프로젝트" / "x.db")).init("alice")  # 비교: 같은 폴더에 새로 만든 것은 정상
good = TMP / "새 프로젝트" / "x.db"
check("must_exist=True + 파일 있음 → 정상으로 열린다", Room(str(good), must_exist=True).members_list({"name": "alice", "role": "owner", "via": "admin"})[0]["name"] == "alice")

# 상대 경로 "room.db": 임시 폴더로 옮겨 시험하고 되돌린다(저장소 루트에 room.db가 생기지 않게)
here = os.getcwd()
work = TMP / "상대"
work.mkdir()
try:
    os.chdir(work)
    rel = Room("room.db")
    rel.init("bob")
    check("상대 경로 room.db: 생성 · 요청이 된다", (work / "room.db").is_file() and rel.members_list({"name": "bob", "role": "owner", "via": "admin"})[0]["name"] == "bob")
    (work / "room.db").unlink()
    check("상대 경로: 지운 뒤 요청은 오류, 파일이 생기지 않는다", raises(rel.members_list, sqlite3.OperationalError, {"name": "bob", "role": "owner", "via": "admin"}) and not (work / "room.db").exists())
finally:
    os.chdir(here)

# backup.sqlite_copy
out = TMP / "out"
out.mkdir()
check("sqlite_copy + 파일 없음 → RuntimeError, 연결로 빈 파일을 만들지 않는다", raises(backup.sqlite_copy, RuntimeError, str(TMP / "없는파일.db"), str(out), "c.db") and not (TMP / "없는파일.db").exists() and not (out / "c.db").exists())
check("sqlite_copy + 파일 있음 → 복사된다", Path(backup.sqlite_copy(str(good), str(out), "c.db")).is_file())
print("모두 통과")
