"""백업: 서버를 멈추지 않고 backups/backup-<시각>.zip 하나로 묶는다.

담는 것: room.db(sqlite 백업 API로 일관된 사본). GitHub 프로젝트(와 옛 git 없는 프로젝트)는 이것만 담는다.
        ROOM_GIT=local 프로젝트는 파일 탭 원본도 담는다: origin.bundle(`git bundle create --all`로 만든 일관된 사본)과
        files_state.json(제출 기록·토큰 해시). 위치는 ROOM_FILES(없으면 ROOM_DB 폴더 아래 files/)를 따른다.
        files_state.json은 ROOM_FILES 폴더 "옆"에 있다(server.py 기준). 큰 저장소면 번들이 커지고 만드는 데 시간이 든다.
제외:    큐·세션·색인(다시 만들어진다).
복원(파일 탭): zip의 README_복원.txt를 따른다. 요약: `git clone --mirror origin.bundle files/origin.git` 후 files_state.json을 ROOM_FILES 옆에 둔다.
주의:    zip에 비밀값이 있다(room.db의 초대 정보 암호문·토큰 해시). 서버와 다른 곳(잠긴 드라이브)에 두고 디스크 암호화나 암호 압축으로 보호한다.
사용: python -m beot backup [출력폴더]    (리더 화면의 "백업 내보내기" 버튼도 make_backup을 쓴다)
"""
import argparse
import os
import shutil
import sqlite3
import subprocess
import tempfile
import zipfile
from contextlib import closing
from datetime import datetime

from . import paths
from . import room as roommod
HERE = str(paths.APP)


def sqlite_copy(path, tmp, name):
    dst = os.path.join(tmp, name)
    if not os.path.isfile(path):  # connect가 빈 DB를 새로 만들어 "백업했다"고 속이지 않게 한다
        raise RuntimeError(f"백업할 room.db가 없다: {path}")
    with closing(sqlite3.connect(path, timeout=roommod.DB_TIMEOUT)) as src, closing(sqlite3.connect(dst)) as d:  # 프로젝트 서버와 같은 잠금 대기. 실패해도 닫는다(D15)
        src.backup(d)
        if (ok := d.execute("PRAGMA integrity_check").fetchone()[0]) != "ok":  # V8: 깨진 사본을 백업으로 내지 않는다
            raise RuntimeError(f"백업 사본 검사에 실패했다: {ok}")
    return dst


README = """벗 백업 복원 안내
1. 새 PC에 벗을 설치하고 프로젝트 서버를 멈춘다.
2. 이 zip을 빈 폴더에 푼다.
3. room.db를 ROOM_DB 위치에 복사한다.
{files}"""
README_FILES = """4. (파일 탭) git을 설치한다.
5. 명령을 실행한다: git clone --mirror origin.bundle <ROOM_FILES>/origin.git
6. files_state.json을 <ROOM_FILES> 폴더 옆(같은 부모 폴더)에 복사한다.
7. ROOM_GIT=local로 프로젝트 서버를 시작하고 [파일] 탭에서 목록을 확인한다.
8. 이 zip에는 비밀값(토큰 확인값 등)이 있다. 복원 후 안전한 곳에 보관하거나 지운다.
"""


def bundle_files(files, tmp):
    """원본 저장소를 번들 1개로 만든다. 서버가 쓰는 중에도 git이 일관된 사본을 만든다. 빈 저장소면 None."""
    origin = os.path.join(files, "origin.git")
    if not os.path.isdir(origin):
        return None
    if not shutil.which("git"):
        raise RuntimeError("git 명령을 찾을 수 없다. git을 설치한 뒤 다시 실행한다 (파일 탭 원본을 백업하려면 필요하다)")
    dst = os.path.join(tmp, "origin.bundle")
    r = subprocess.run(["git", "-C", origin, "bundle", "create", dst, "--all"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        if "empty bundle" in r.stderr:  # 아직 커밋이 없는 저장소
            return None
        raise RuntimeError("파일 탭 원본 묶음을 만들지 못했다: " + r.stderr.strip()[-300:])
    return dst


def make_backup(out, db, files=None):
    """out(zip 경로)을 만든다. files(ROOM_FILES)가 있으면 파일 탭 원본도 담는다."""
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        copy = sqlite_copy(db, tmp, "room.db")
        with closing(sqlite3.connect(copy)) as d:  # 안내봇 자격은 백업에 남기지 않는다: 끊었던 gb_가 복원으로 되살아나지 않게(서버가 켤 때 빈 표를 다시 만든다)
            d.executescript("DROP TABLE IF EXISTS guide_bot; DROP TABLE IF EXISTS guide_codes; VACUUM;")
        z.write(copy, "room.db")
        fb = files and bundle_files(files, tmp)
        if fb:
            z.write(fb, "origin.bundle")
            state = os.path.join(os.path.dirname(os.path.abspath(files)), "files_state.json")
            if os.path.exists(state):
                z.write(state, "files_state.json")
        z.writestr("README_복원.txt", README.format(files=README_FILES if fb else ""))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="프로젝트 백업을 zip 하나로 만든다(프로젝트 서버를 멈추지 않는다).")
    ap.add_argument("out_dir", nargs="?", default=os.path.join(HERE, "backups"), help="zip을 둘 폴더를 지정한다(기본: backups)")
    out_dir = ap.parse_args(argv).out_dir
    os.makedirs(out_dir, exist_ok=True)
    db = os.environ.get("ROOM_DB", os.path.join(HERE, "room.db"))
    local = os.environ.get("ROOM_GIT", "").lower() == "local"
    files = os.environ.get("ROOM_FILES", os.path.join(os.path.dirname(os.path.abspath(db)), "files")) if local else None
    try:
        out = make_backup(os.path.join(out_dir, f"backup-{datetime.now():%Y%m%d-%H%M%S}.zip"), db, files)
    except RuntimeError as e:
        raise SystemExit(f"백업 실패: {e}")
    print("백업 완료:", out, f"({os.path.getsize(out) / 1024 / 1024:.1f} MiB)")
    with zipfile.ZipFile(out) as z:
        if "origin.bundle" in z.namelist():
            print(f"파일 탭 원본 {z.getinfo('origin.bundle').file_size / 1024 / 1024:.1f}MB 포함 (복원: zip 안의 README_복원.txt)")
    print("주의: zip에 비밀값(초대 정보·토큰 확인값·파일 탭 원본)이 있다. 프로젝트 서버와 다른 안전한 곳에 보관한다.")


if __name__ == "__main__":
    main()
