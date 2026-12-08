"""beot backup: ROOM_GIT=local 프로젝트의 파일 탭 원본(번들·제출 기록)이 zip에 담기는지 시험한다."""
import sqlite3, subprocess, sys, tempfile, zipfile
from contextlib import closing
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from beot import backup

def git(*a, cwd=None):
    subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True)

tmp = Path(tempfile.mkdtemp())
db = tmp / "room.db"
sqlite3.connect(db).execute("create table t(x)").connection.commit()
files = tmp / "files"
git("init", "--bare", "-b", "main", str(files / "origin.git"))
w = tmp / "w"
git("clone", str(files / "origin.git"), str(w))
(w / "a.txt").write_text("hello", encoding="utf-8")
git("add", ".", cwd=w)
git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-m", "첫 커밋", cwd=w)
git("push", "origin", "HEAD:main", cwd=w)
(tmp / "files_state.json").write_text('{"next": 1, "prs": {}, "tokens": {}}', encoding="utf-8")

# local 프로젝트: 번들 + 상태 파일 + 복원 안내
z1 = backup.make_backup(str(tmp / "a.zip"), str(db), files=str(files))
with zipfile.ZipFile(z1) as z:
    names = set(z.namelist())
    assert {"room.db", "origin.bundle", "files_state.json", "README_복원.txt"} <= names, names
    z.extract("origin.bundle", tmp / "x")
git("clone", "--mirror", str(tmp / "x" / "origin.bundle"), str(tmp / "restored.git"))
assert "첫 커밋" in subprocess.run(["git", "-C", str(tmp / "restored.git"), "log", "main", "--format=%s"], capture_output=True, text=True, encoding="utf-8").stdout

# local이 아닌 프로젝트(files=None): 파일 탭 항목이 없다
z2 = backup.make_backup(str(tmp / "b.zip"), str(db))
assert set(zipfile.ZipFile(z2).namelist()) == {"room.db", "README_복원.txt"}

# git이 없으면 알기 쉬운 오류
with mock.patch("shutil.which", return_value=None):
    try:
        backup.make_backup(str(tmp / "c.zip"), str(db), files=str(files)); assert 0
    except RuntimeError as e:
        assert "git" in str(e) and "설치" in str(e)

# --help는 도움말만 보이고 백업하지 않는다(D12)
with mock.patch.object(backup, "make_backup") as mb:
    try:
        backup.main(["--help"]); assert 0
    except SystemExit as e:
        assert e.code == 0
    mb.assert_not_called()
# D15: DB 복사는 프로젝트 서버와 같은 잠금 대기를 쓰고, 실패해도 두 연결을 닫는다
from beot import room as roommod
opened, real_connect = [], sqlite3.connect


class Spy:
    def __init__(self, *a, **k):
        self.con, self.timeout, self.closed = real_connect(*a, **k), k.get("timeout"), False
        opened.append(self)

    def backup(self, d):
        raise sqlite3.OperationalError("database is locked")

    def close(self):
        self.closed = True
        self.con.close()
with mock.patch.object(backup.sqlite3, "connect", Spy):
    try:
        backup.sqlite_copy(str(db), str(tmp), "d15.db"); assert 0
    except sqlite3.OperationalError:
        pass
assert len(opened) == 2 and all(c.closed for c in opened) and opened[0].timeout == roommod.DB_TIMEOUT, [(c.timeout, c.closed) for c in opened]

# 묶음 S · V8: 깨진 DB의 사본은 백업으로 내지 않는다
bad = tmp / "bad.db"
with closing(sqlite3.connect(bad)) as cx:
    cx.execute("CREATE TABLE x(a TEXT)")
    cx.executemany("INSERT INTO x VALUES(?)", [("v" * 50,)] * 2000)
    cx.execute("CREATE INDEX i ON x(a)")
    cx.commit()
raw = bytearray(bad.read_bytes())
n = len(raw) // 4096
for k in (n - 3, n - 2):  # 색인 쪽 페이지 2개의 내용을 덮어쓴다
    raw[k * 4096 + 100:k * 4096 + 4000] = b"\x07" * 3900
bad.write_bytes(raw)
try:
    backup.sqlite_copy(str(bad), str(tmp), "bad_copy.db"); assert 0, "깨진 사본이 통과했다"
except RuntimeError as e:
    assert "사본 검사" in str(e), e
print("OK")
