"""벗 리더 시작 도우미 (H1). 벗 앱이 만든 프로젝트 설정으로 `python -m beot start` 한 줄로 프로젝트를 켠다.

  python -m beot start                 프로젝트를 켠다(설정이 없으면 벗 앱에서 프로젝트를 만든다)
  python -m beot start --room 이름     프로젝트가 여러 개일 때
  python -m beot start --dry-run       켜지 않고 무엇을 할지만 보여 준다(값은 가린다)
  python -m beot start --code 프로젝트코드     입구의 리더 화면에서 만든 프로젝트를 이 PC에서 켠다
  python -m beot start --no-browser    프로젝트 화면을 브라우저로 자동으로 열지 않는다
  python -m beot start --close         프로젝트를 닫는다(입구에서 프로젝트 주소·터널을 지운다. 프로젝트 데이터는 이 PC에 남는다)
  python -m beot start --background    프로젝트를 창 없는 백그라운드 프로세스로 켠다(.exe는 기본). 터미널을 닫아도 프로젝트는 켜져 있다
  python -m beot start --ask           Windows 로그인 때 실행된다. "프로젝트를 켤까?"를 묻고 예면 백그라운드로 켠다
  python -m beot start --no-ask-at-login   로그인 때 묻기를 끈다(--ask-at-login 으로 다시 켠다)
  python -m beot start --home 폴더      설정·데이터 위치(기본 ~/Beot/host)

입구 주소(예: example.com)와 리더 토큰(서버장에게 받는다)을 넣으면 프로젝트 만들기, 터널, 프로젝트 코드를 입구가 준다.
입구 주소를 비우면 이 PC 안에서만 켠다.

비밀값(GitHub 토큰, 터널 토큰)은 파일에 쓰지 않는다. 사용자 환경 변수에만 저장한다(Windows).
"""
import argparse
import contextlib
import getpass
import json
import os
import re
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from secrets import token_hex  # build_env · plan의 인수 이름 secrets와 겹치지 않게 함수만 가져온다

from . import connect, paths
HERE = paths.APP
NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,31}")  # join.py의 이름 규칙과 같다
REPO_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*")
HOST_RE = re.compile(r"(?=.{4,253}$)([A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?\.)+[A-Za-z]{2,}")
CODE_RE = re.compile(r"[a-z]+-[a-z]+-[a-z]+-[0-9]{3}")
HOST_TOKEN_RE = re.compile(r"(bh_|ws_)[0-9a-f]{32}")  # 리더 열쇠(bh_) 또는 앱 로그인 세션(ws_, 앱이 프로젝트를 켤 때 저장한다)
CONFIG = "beot.config.json"
PORT = 8780
NOWIN = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
DETACH = (0x00000008 | 0x00000200 | NOWIN) if os.name == "nt" else 0  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW
CLOSE_REQ = "close.request"  # "프로젝트 닫기" 의사 표지. 종료 코드 3은 신호로 죽어도 나와서 닫기를 뜻하지 못한다(W1-C 실측). 리더가 누른 쪽(서버의 프로젝트 닫기)만 이 파일을 만든다
STOP_REQ = "stop.request"  # start --stop이 서버를 끄기 직전에 쓰는 표지: 감시가 이 종료를 "예기치 않은 꺼짐"으로 읽어 다시 켜지 않게 한다
CLOSE_FRESH = 120  # 초. 이보다 오래된 표지는 옛 것으로 보고 무시한다
LOG_MAX = 5 * 1024 * 1024  # server.log가 이보다 크면 켤 때 server.log.1 로 돌린다
SECRET_RE = re.compile(r"#[kt]=\S+|\b(?:rs|ra|sc|rd|lt|adm)_[0-9a-f]{16,}|\b(?:tk|ws|bh)_[0-9A-Za-z]{16,}|\b(?:ghp|gho|ghs|github_pat)_\w{10,}|\beyJ[\w-]{20,}|\bsk-[A-Za-z0-9_-]{20,}")  # 로그인 링크(#k= · #t=) · 세션 · 리더 · 1회용 · 관리 토큰(rs_ · ra_ · sc_ · rd_ · lt_ · adm_) · 열쇠 · 터널 토큰(eyJ) · Claude API 키(sk-ant-…)


PORT_MAX = PORT + 19  # 프로젝트마다 8780~8799 중 하나를 쓴다(설계_방여러개). 설정에 port가 없는 옛 프로젝트는 8780이다


def room_port(cfg):
    return int(cfg.get("port") or PORT)


def dir_port(data_dir):
    """프로젝트 폴더의 설정 파일에서 이 프로젝트의 포트를 읽는다. 없거나 못 읽으면 8780."""
    try:
        return room_port(json.loads((Path(data_dir) / CONFIG).read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return PORT


def alloc_port(home, own=None):
    """새 프로젝트에 줄 포트: 다른 프로젝트가 설정에 쓰지 않고 지금 열려 있지도 않은 가장 작은 번호. own은 자기 프로젝트 이름(자기 설정은 세지 않는다)."""
    used = {dir_port(c.parent) for c in Path(home).glob(f"*/{CONFIG}") if c.parent.name != own}
    for port in range(PORT, PORT_MAX + 1):
        if port not in used and not port_busy(port):
            return port
    raise SystemExit(f"이 PC에서는 프로젝트를 {PORT_MAX - PORT + 1}개까지 만들 수 있다(포트 {PORT}~{PORT_MAX}). 쓰지 않는 프로젝트를 닫는다")


def target_port(home, room_arg):
    rooms = sorted(c.parent.name for c in Path(home).glob(f"*/{CONFIG}"))
    room = room_arg or (rooms[0] if len(rooms) == 1 else None)
    return dir_port(Path(home) / room) if room and (Path(home) / room / CONFIG).exists() else None


def port_busy(port=PORT):
    """이 PC에서 프로젝트 서버(또는 다른 프로그램)가 이미 그 포트를 쓰는지(프로젝트마다 포트가 다르다)."""
    with socket.socket() as s:  # 연결하지 않고 묶어 본다. 닫힌 포트에서 연결을 시도하면 Windows가 거부를 약 1초 뒤에 알리기 때문이다
        try:
            s.bind(("127.0.0.1", port))
        except OSError:
            return True  # 이미 쓰고 있거나 쓸 수 없는 포트다
        return False
UA = "beot-host/1"  # Cloudflare는 Python 기본 User-Agent를 막는다(오류 1010)
ALIVE_HOURS = 6    # 서버장 Worker에 "살아 있음"을 알리는 간격(만료 기본 14일)


def secret_name(kind, room):
    """사용자 환경 변수 이름. 프로젝트마다 따로 둔다."""
    return f"{paths.env_prefix()}{kind}_{re.sub(r'[^A-Za-z0-9]', '_', room).upper()}"


SECRET_KINDS = ("ADMIN_TOKEN", "CONNECT", "GITHUB_TOKEN", "HOST_TOKEN", "ROOM_TOKEN", "TUNNEL_TOKEN")  # secret_name()에 넘기는 종류 중 비밀값


SECRET_HEAD = re.compile(r"BEOT_(?:P[0-9A-F]{6}_)?(?:" + "|".join(SECRET_KINDS) + ")_")  # 설치판(BEOT_)과 포터블(BEOT_P<해시 6자>_)의 비밀 환경 변수 머리


def child_env(room, extra=None, conns=()):
    """자식 프로세스의 환경: 이 PC의 환경에서 이 프로젝트의 것이 아닌 비밀 환경 변수를 뺀다(다른 프로젝트 것, 같은 프로젝트라도 설치판 · 포터블 중 다른 쪽 것).
    conns: 이 프로젝트의 연결 이름들(connections(cfg)). 이 이름의 연결 토큰만 남긴다. 비밀이 아닌 BEOT_*는 남긴다."""
    mine = {secret_name(k, room) for k in SECRET_KINDS if k != "CONNECT"} | {connect_secret(n, room) for n in conns}
    return {**{k: v for k, v in os.environ.items() if not (SECRET_HEAD.match(k.upper()) and k.upper() not in mine)}, **(extra or {})}


def validate(cfg):
    """설정 검사. 문제 목록을 돌려준다(빈 목록이면 통과)."""
    bad = []
    if not NAME_RE.fullmatch(cfg.get("room", "")):
        bad.append("프로젝트 이름은 영문자·숫자·-·_만, 32자까지")
    if not NAME_RE.fullmatch(cfg.get("owner", "")):
        bad.append("리더 이름은 영문자·숫자·-·_만, 32자까지")
    if cfg.get("git") not in ("github", "none", "local"):
        bad.append("git 방식은 github 또는 local")
    if cfg.get("git") == "github" and not REPO_RE.fullmatch(cfg.get("repo", "")):
        bad.append("GitHub 저장소는 소유자/이름 형식")
    if cfg.get("tunnel") and not HOST_RE.fullmatch(cfg.get("public_host", "")):
        bad.append("터널을 쓰면 공개 주소(예: room.example.com)가 필요하다. https://는 붙이지 않는다")
    if cfg.get("project") and not NAME_RE.fullmatch(cfg["project"]):
        bad.append("팀원 폴더 이름은 영문자·숫자·-·_만, 32자까지")
    if cfg.get("server") and not HOST_RE.fullmatch(cfg["server"]):
        bad.append("입구 주소는 도메인 형식(예: example.com). https://는 붙이지 않는다")
    if cfg.get("room_code") and not CODE_RE.fullmatch(cfg["room_code"]):
        bad.append("프로젝트 코드 형식이 올바르지 않다")
    if cfg.get("port") is not None and not (isinstance(cfg["port"], int) and not isinstance(cfg["port"], bool) and PORT <= cfg["port"] <= PORT_MAX):
        bad.append(f"포트는 {PORT}~{PORT_MAX} 사이 정수")
    if cfg.get("storage_dir") and not Path(str(cfg["storage_dir"])).is_absolute():
        bad.append("저장 폴더는 전체 경로여야 한다(예: D:/BeotData)")
    return bad


def storage_data(cfg, data_dir):
    """프로젝트 데이터(room.db, 원본 저장소 files/)가 있는 폴더. 설정 파일·pid·로그는 항상 data_dir(프로젝트 폴더)에 둔다."""
    return Path(cfg["storage_dir"]) if cfg.get("storage_dir") else Path(data_dir)


def _inside(a, b):
    """경로 a가 b와 같거나 b 안에 있는가(대소문자 무시는 Windows만)."""
    a, b = os.path.normcase(os.path.abspath(a)), os.path.normcase(os.path.abspath(b))
    return a == b or a.startswith(b.rstrip("/" + os.sep) + os.sep)


UNC_MSG = "네트워크 경로(\\\\로 시작)는 쓸 수 없다. 이 PC의 폴더를 쓴다"


def is_unc(p):
    """Windows는 \\\\ · // · \\/ · /\\ 로 시작하면(\\\\?\\ · \\\\.\\ 포함) 모두 네트워크 경로로 읽는다."""
    return len(p) >= 2 and p[0] in "\\/" and p[1] in "\\/"


def has_data(folder):
    """folder에 0바이트가 아닌 room.db가 있는가(옮긴 데이터가 있는 위치). UNC는 접속하지 않고 False(호출처 가드의 마지막 방어선)."""
    if is_unc(str(folder).strip()):
        return False
    try:
        p = Path(folder) / "room.db"
        return p.is_file() and p.stat().st_size > 0
    except OSError:
        return False


def storage_problem(cfg, data_dir):
    """저장 위치 문제 글 또는 None. initialized가 없으면 새 프로젝트로 보고 room.db 검사를 건너뛴다(plan의 판단과 같다)."""
    sd = storage_data(cfg, data_dir)
    if is_unc(str(cfg.get("storage_dir") or "").strip()):  # 옛 판이 저장한 UNC: stat가 그 호스트에 인증을 시도하기 전에 멈춘다
        return f"저장 위치가 네트워크 경로라 쓰지 않는다: {cfg['storage_dir']}. 이 PC의 폴더로 [저장 위치 바꾸기]를 한다"
    try:
        if not sd.is_dir():
            return f"저장 위치를 찾지 못했다: {sd}. 폴더를 옮겼으면 [저장 위치 바꾸기]로 새 위치를 가리킨다"
        db = sd / "room.db"
        if cfg.get("initialized") and (not db.is_file() or db.stat().st_size == 0):
            return f"저장 위치에 room.db가 없다: {sd}. 폴더를 옮겼으면 [저장 위치 바꾸기]로 새 위치를 가리킨다"
    except OSError as e:  # 권한 · 끊긴 드라이브 등. FileNotFoundError 말고도 문제로 본다
        return f"저장 위치를 읽지 못했다: {sd}({e.strerror or e})"
    return None


def relink_preview(cfg, value, host_home):
    """다시 가리킬 위치의 room.db 정보 {path, mtime, size, owner_ok}. owner_ok: 리더(owner)가 members에 있는가(읽지 못하면 None). 읽기만 하고 닫는다.
    열기 전에 check_storage_dir로 검사한다. 문제가 있으면 열지 않고 {"error": 글}. UNC 경로(\\\\호스트)는 열면 그 호스트에 인증을 시도하므로 열지 않는다."""
    value = str(value or "").strip()
    if err := check_storage_dir(value, host_home, cfg.get("room"), create=False, relink=True):
        return {"error": err}
    db = Path(value) / "room.db"
    try:
        st = db.stat()
        mtime, size = st.st_mtime, st.st_size
    except OSError:
        return {"path": str(db), "mtime": None, "size": None, "owner_ok": None}
    owner_ok = None
    try:
        with contextlib.closing(sqlite3.connect(str(db), timeout=2)) as con:  # URI(mode=ro)는 UNC 경로에서 막힐 수 있어 쓰지 않는다
            owner_ok = con.execute("SELECT 1 FROM members WHERE name=? AND role='owner'", (cfg.get("owner"),)).fetchone() is not None
    except sqlite3.Error:
        pass
    return {"path": str(db), "mtime": mtime, "size": size, "owner_ok": owner_ok}


def check_storage_dir(path, host_home, room=None, create=True, relink=False):
    """저장 폴더 검사. 문제 글 또는 None. 절대 경로·시스템/설치 폴더 아님·다른 프로젝트와 안 겹침·쓰기 가능.
    create=False면 폴더를 만들거나 쓰기 시험을 하지 않는다(--dry-run). relink=True면 데이터가 있는 폴더를 다시 가리키는 것이다: room.db가 있어야 하고 폴더는 만들지 않는다."""
    p = str(path or "").strip()
    if is_unc(p):  # realpath · stat 등이 그 호스트에 인증을 시도하기 전에 막는다
        return UNC_MSG
    if not Path(p).is_absolute():
        return "저장 폴더는 전체 경로여야 한다(예: D:/BeotData)"
    ap = os.path.realpath(p)  # 링크 · junction을 따라가 다른 프로젝트와의 겹침을 놓치지 않는다
    if os.path.dirname(ap) == ap:
        return "드라이브 맨 위는 저장 폴더로 쓸 수 없다. 그 아래 폴더를 쓴다"
    la = os.environ.get("LOCALAPPDATA")
    blocked = [os.environ.get(v) for v in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramData")]
    blocked += [os.path.join(la, "Programs", "Beot") if la else None, str(paths.APP.parent) if paths.FROZEN else None]
    if any(b and _inside(ap, b) for b in blocked):
        return "시스템 폴더나 벗 설치 폴더는 저장 폴더로 쓸 수 없다"
    for f in Path(host_home).glob(f"*/{CONFIG}"):
        if f.parent.name == room:
            continue
        try:
            other = json.loads(f.read_text(encoding="utf-8")).get("storage_dir")
        except (OSError, ValueError):
            other = None
        if other and is_unc(str(other).strip()):  # 옛 판의 UNC 값: realpath가 그 호스트에 접속하므로 겹침 비교에서 뺀다
            other = None
        if any(u and (_inside(ap, u) or _inside(u, ap)) for u in (os.path.realpath(f.parent), os.path.realpath(other) if other else None)):  # 겹치면 두 프로젝트의 room.db가 섞일 수 있다
            return f"다른 프로젝트({f.parent.name})의 폴더와 겹친다"
    if relink:
        if not has_data(ap):
            return "이 폴더에 프로젝트 데이터(room.db)가 없거나 비어 있다"
    elif os.path.exists(os.path.join(ap, "room.db")):
        return "이 폴더에는 이미 프로젝트 데이터(room.db)가 있다. 빈 폴더를 쓴다"
    if create:
        try:
            if not relink:
                os.makedirs(ap, exist_ok=True)
            probe = os.path.join(ap, ".beot-write-test")
            with open(probe, "w", encoding="utf-8") as fh:
                fh.write("x")
            os.unlink(probe)
        except OSError as e:
            return f"이 폴더에 쓸 수 없다: {e.strerror or e}"
    return None


def public_url(cfg):
    return f"https://{cfg['public_host']}" if cfg.get("tunnel") else f"http://127.0.0.1:{room_port(cfg)}"


def build_env(cfg, secrets, data_dir):
    """프로젝트 서버가 읽는 환경 변수. secrets: {'github': 토큰, 'tunnel': 토큰}. 설정 파일에는 비밀값이 없다."""
    sd = storage_data(cfg, data_dir)
    env = {"ROOM_DB": str(sd / "room.db"), "ROOM_PUBLIC_URL": public_url(cfg),
           "ROOM_PROJECT": cfg.get("project") or cfg["room"]}  # 팀원 PC의 폴더 이름(join이 묻는다)
    if cfg.get("storage_dir"):
        env["ROOM_FILES"] = str(sd / "files")  # 원본 저장소도 같은 곳에(없으면 서버가 room.db 옆 files/ 로 잡는다)
    if cfg.get("initialized"):
        env["ROOM_DB_EXISTING"] = "1"  # 이미 만든 프로젝트: room.db가 없으면 서버가 빈 파일을 새로 만들지 않고 멈춘다(G1 2겹)
    if cfg["git"] == "local":
        env["ROOM_GIT"] = "local"
    if cfg["git"] == "github":
        env.update(ROOM_GIT="github", ROOM_GITHUB_REPO=cfg["repo"], ROOM_GITHUB_TOKEN=secrets["github"])
    if cfg.get("tunnel"):
        env.update(ROOM_TUNNEL="1", ROOM_ALLOWED_HOSTS=f"{cfg['public_host']},127.0.0.1:*,localhost:*")
    if cfg.get("server") and cfg.get("room_code"):
        env.update(ROOM_ENTRY=cfg["server"], ROOM_CODE=cfg["room_code"])  # 초대 안내문에 입구와 프로젝트 코드를 넣는다
    tokens = secrets.get("connect") or {}
    conns = {n: {"title": c.get("title"), "url": c.get("url"), "start": c.get("start"), "token": tokens[n]}
             for n, c in connections(cfg).items() if tokens.get(n)}  # 검사는 프로젝트 서버가 한다(connect.load). 여기서 경고하면 --ui-url 출력에 섞인다
    if conns:
        env["ROOM_CONNECTIONS"] = json.dumps(conns, ensure_ascii=False)
    return env


def connections(cfg):
    """프로젝트 설정의 연결 {이름: 객체}. 깨진 설정(객체가 아닌 값·항목)은 건너뛴다."""
    c = cfg.get("connections")
    return {n: v for n, v in c.items() if isinstance(v, dict)} if isinstance(c, dict) else {}


def connect_secret(name, room):
    return secret_name("CONNECT_" + name.upper(), room)


def connect_add(cfg, cfg_path, name, dry_run):
    """--connect: 연결 1개를 묻고 검사해 저장한다. 토큰은 사용자 환경 변수, 나머지는 프로젝트 설정."""
    if not connect.NAME_RE.fullmatch(name):
        raise SystemExit("연결 이름은 영문 소문자·숫자 1–16자다")
    url = ask("접속 주소(예: http://127.0.0.1:8770/api)")
    start_path = ask("시작 경로(예: loops)")
    title = ask("제목", default=name)
    token = ask(f"연결 토큰({connect.MIN_TOKEN}자 이상. 입력이 보이지 않는다. 파일에 저장하지 않는다)", lambda t: len(t) >= connect.MIN_TOKEN, hidden=True)
    c, why = connect.normalize(name, {"title": title, "url": url, "start": start_path}, token)
    if not c:
        raise SystemExit("연결을 저장하지 않았다: " + " / ".join(why))
    if dry_run:
        print("저장할 연결:", json.dumps({name: {**c, "token": "<숨김>"}}, ensure_ascii=False))
        return 0
    key = connect_secret(name, cfg["room"])
    if not persist_secret(key, token):  # 토큰을 먼저 저장한다: 실패하면 설정도 바꾸지 않는다
        raise SystemExit(f"이 OS에서는 저장하지 못했다. 환경 변수 {key}를 직접 정한다")
    cfg_path.write_text(json.dumps({**cfg, "connections": {**connections(cfg), name: c}}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"연결을 저장했다({name}). 프로젝트를 끄고 다시 켠 뒤부터 외부 연결에 보인다.")
    return 0


def connect_off(cfg, cfg_path, name, dry_run):
    """--connect-off: 연결을 프로젝트 설정에서 지우고 토큰을 빈 값으로 저장한다."""
    conns = connections(cfg)
    if name not in conns:
        raise SystemExit(f"없는 연결: {name}")
    if dry_run:
        print(f"지울 연결: {name}")
        return 0
    del conns[name]
    cfg_path.write_text(json.dumps({**cfg, "connections": conns}, ensure_ascii=False, indent=2), encoding="utf-8")
    key = connect_secret(name, cfg["room"])
    if not persist_secret(key, ""):
        raise SystemExit(f"연결은 지웠지만 이 OS에서는 토큰을 지우지 못했다. 환경 변수 {key}를 직접 지운다")
    print(f"연결을 지웠다({name}). 프로젝트를 끄고 다시 켠 뒤부터 적용된다.")
    return 0


def set_storage_dir(cfg, cfg_path, value, home, dry_run=False):
    """기존 프로젝트의 저장 폴더를 정한다. 지금 위치에 데이터(room.db)가 있으면 옮기지 않고 안내만 한다(옮기기는 이번 범위 밖).
    새 위치에 데이터가 있으면 옮긴 폴더를 다시 가리키는 것이다(꺼져 있어야 하고, 로컬 방식은 files/도 있어야 한다)."""
    if cfg.get("storage_dir") == value:
        return cfg
    cur = storage_data(cfg, cfg_path.parent)
    if not is_unc(str(cur).strip()) and has_data(cur):  # UNC는 접속하지 않는다: [저장 위치 바꾸기]가 막히면 안 된다
        raise SystemExit(f"이 프로젝트는 이미 {cur}에 데이터가 있다. 프로젝트를 끈 뒤 그 폴더의 room.db·files를 새 폴더로 직접 옮기고, [저장 위치 바꾸기]로 새 위치를 가리킨다")
    relink = Path(str(value)).is_absolute() and not is_unc(str(value).strip()) and has_data(value)  # UNC는 has_data가 접속하기 전에 check_storage_dir가 거부한다
    if relink and (room_running(cfg_path.parent) or supervisor_alive(cfg_path.parent)):  # 5분 대기 중이면 room_running은 거짓이지만 감시가 살아 있다
        raise SystemExit("프로젝트가 켜져 있거나 감시가 기다리는 중이다. 끈 뒤 다시 한다")
    if err := check_storage_dir(value, home, cfg["room"], create=not dry_run, relink=relink):
        raise SystemExit(err)
    if relink and cfg.get("git") == "local" and not (Path(value) / "files").is_dir():
        raise SystemExit(f"로컬 방식은 새 위치에 원본 저장소 폴더(files)도 있어야 한다: {Path(value) / 'files'}")
    cfg = {**cfg, "storage_dir": value, **({"initialized": True} if relink else {})}  # 데이터가 있는 DB라 리더 만들기(init)를 다시 돌리지 않게
    if not dry_run:
        cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    return cfg


def worker_http(method, url, token=None, body=None):
    """(상태, 응답). 시험이 이 함수를 바꿔 끼운다."""
    h = {"User-Agent": UA, "Content-Type": "application/json", **({"Authorization": "Bearer " + token} if token else {})}
    r = urllib.request.Request(url, data=None if body is None else json.dumps(body).encode(), method=method, headers=h)
    try:
        resp = urllib.request.urlopen(r, timeout=90)
        status, txt = resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        status, txt = e.code, e.read().decode("utf-8", "replace")
    except urllib.error.URLError as e:
        raise SystemExit(f"입구({url.split('/')[2]})에 접속하지 못했다: {e.reason}")
    try:
        return status, json.loads(txt)
    except ValueError:
        return status, {"error": txt[:100]}


def worker_call(cfg, host_token, method, path, body=None):
    status, j = worker_http(method, f"https://{cfg['server']}{path}", host_token, body)
    if status != 200:
        why = {401: "리더 토큰이 올바르지 않거나 폐기됐다", 409: "이 리더가 동시에 열 수 있는 프로젝트 수를 넘었다. 쓰지 않는 프로젝트를 --close로 닫는다"}.get(status)
        raise SystemExit(f"입구 오류 {status}: {why or (j.get('error') if isinstance(j, dict) else j)}")
    return j


PORT_REV = 3  # 프로젝트마다 포트를 지원하는 Worker 번호(worker/index.js WORKER_REV)


def need_port_rev(cfg):
    """8780이 아닌 포트의 프로젝트는 Worker가 그 포트로 터널을 만들 줄 알아야 한다. 옛 Worker는 포트를 무시해 팀원 주소가 닿지 않는다."""
    status, j = worker_http("GET", f"https://{cfg['server']}/api/version")
    if status != 200 or not isinstance(j, dict) or not isinstance(j.get("rev"), int) or j["rev"] < PORT_REV:
        raise SystemExit("입구가 옛 버전이라 두 번째 이후 프로젝트(포트 8780이 아닌 프로젝트)를 만들 수 없다. 서버장이 앱의 [입구 업데이트]를 먼저 한다")


SUB_RE = re.compile(r"r-[0-9a-f]{10}")


def reuse_sub(host, server):
    """다시 쓸 공개 주소(r-<10자>.<입구>)의 앞부분. 꼴이 틀리거나 다른 입구의 주소면 None."""
    sub, _, dom = str(host or "").partition(".")
    return sub if HOST_RE.fullmatch(str(host or "")) and SUB_RE.fullmatch(sub) and dom == server else None


def create_room(cfg, host_token, want=None):
    """서버장 Worker에서 프로젝트(터널·주소)를 만든다. 설정과 터널 토큰을 돌려준다.
    want(--reuse-host) 또는 닫을 때 남긴 옛 주소(last_public_host)가 있으면 그 주소로 다시 만들어 본다. 입구가 거부하면 새 주소로 만들고 알린다."""
    port = room_port(cfg)
    if port != PORT:
        need_port_rev(cfg)
    body = {"name": cfg["room"], **({"port": port} if port != PORT else {})}
    r, old, why = None, want or cfg.get("last_public_host"), None
    if sub := reuse_sub(old, cfg["server"]):
        status, j = worker_http("POST", f"https://{cfg['server']}/api/rooms", host_token, {**body, "sub": sub})
        err = (j.get("error") if isinstance(j, dict) else None) or status
        if status == 200:  # 옛 입구(rev 3까지)는 sub를 모르고 무시해 무작위 주소로 만든다: 돌려받은 주소로 판정한다
            r = j
            if r.get("host") == old:
                print(f"옛 주소 {old}를 다시 썼다. 팀원은 그대로 이어진다", flush=True)
            else:
                why = "입구가 옛 버전이다(서버장이 앱의 [입구 업데이트]를 한다)"
        elif status in (403, 409):  # 허락 없음 · 쓰이는 중: 옛 주소는 쓸 수 없다
            why = err
        else:  # 일시 오류(5xx · 429) · 리더 토큰 오류: 무작위 주소로 넘어가면 팀원이 모두 끊기므로 멈춘다
            what = "입구 오류(401: 리더 토큰이 올바르지 않거나 폐기됐다)" if status == 401 else f"입구 일시 오류({status}: {err}). 잠시 뒤 다시 켠다"
            raise SystemExit(f"{what}. 옛 주소 {old}를 다시 쓰지 못했고 새 주소는 만들지 않았다")
    r = r or worker_call(cfg, host_token, "POST", "/api/rooms", body)
    if why:  # 무작위 주소를 실제로 만든 뒤에만 알린다
        print(f"주의: 옛 주소 {old}를 다시 쓰지 못해({why}) 새 주소가 나왔다. {REUSE_FAIL_NOTE}", flush=True)
    return {**cfg, "tunnel": True, "public_host": r["host"], "room_code": r["code"]}, r["tunnel_token"]


def adopt_room(cfg, host_token, code):
    """입구의 리더 화면에서 만든 프로젝트를 이 PC에서 켠다. 프로젝트 주소는 공개 조회로, 터널 토큰은 리더 열쇠으로 받는다(내 프로젝트가 아니면 거부된다)."""
    status, j = worker_http("GET", f"https://{cfg['server']}/api/rooms/{code}")
    if status != 200:
        raise SystemExit(f"프로젝트 코드 {code}를 찾지 못했다. 입구의 리더 화면에서 프로젝트 코드를 확인한다")
    if not re.fullmatch(rf"r-[0-9a-f]{{10}}\.{re.escape(cfg['server'])}", j.get("host", "")):
        raise SystemExit("입구가 올바르지 않은 프로젝트 주소를 돌려줬다")
    tok = worker_call(cfg, host_token, "GET", f"/api/rooms/{code}/tunnel-token")["tunnel_token"]
    if room_port(cfg) != PORT:  # 웹에서 만든 프로젝트는 8780으로 만들어졌다: 이 프로젝트의 포트로 터널을 옮긴다
        need_port_rev(cfg)
        worker_call(cfg, host_token, "POST", f"/api/rooms/{code}/port", {"port": room_port(cfg)})
    return {**cfg, "tunnel": True, "public_host": j["host"], "room_code": code}, tok


def get_room(cfg, host_token, code=None, want=None):
    """프로젝트 코드가 있으면 그 프로젝트를 켜고, 없으면 새로 만든다(want: 다시 쓸 옛 공개 주소)."""
    return adopt_room(cfg, host_token, code) if code else create_room(cfg, host_token, want)


REOPEN_NOTE = "닫았다가 다시 켜면 옛 주소를 다시 쓰려고 한다(입구가 rev 4 이상이고 닫은 지 90일 안). 못 쓰면 새 주소가 나오고 팀원은 모두 [토큰 등록]으로 다시 잇는다(데이터는 그대로). 프로젝트 코드는 늘 새로 나온다(이미 들어온 팀원은 프로젝트 코드를 쓰지 않는다)"
NEW_ADDR_NOTE = "새 주소 · 새 프로젝트 코드가 나왔다. 이미 들어온 팀원에게 프로젝트 화면의 [내 토큰 받기] → 벗 앱 설정의 [토큰 등록]으로 다시 이으라고 안내한다"
REUSE_FAIL_NOTE = "팀원은 [토큰 등록]으로 다시 이어야 한다(프로젝트 화면의 [내 토큰 받기] → 벗 앱 설정의 [토큰 등록])"
REUSED_NOTE = "옛 주소를 다시 썼다. 팀원은 아무것도 하지 않아도 그대로 이어진다(프로젝트 코드는 새로 나왔다)"


def close_room(cfg, host_token, cfg_path):
    """서버장 Worker에서 프로젝트 주소·터널을 지우고 설정에서 프로젝트 정보를 뺀다. 프로젝트 데이터(room.db)는 그대로 둔다."""
    worker_call(cfg, host_token, "DELETE", f"/api/rooms/{cfg['room_code']}")
    if cfg.get("public_host"):  # 다시 만들 때 이 주소를 다시 쓴다(H3): 팀원 PC의 작업 폴더가 들고 있는 주소다
        cfg["last_public_host"] = cfg["public_host"]
    for k in ("tunnel", "public_host", "room_code"):
        cfg.pop(k, None)
    cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    (cfg_path.parent / CLOSE_REQ).unlink(missing_ok=True)  # 처리한 요청이 남아 다음 종료와 섞이지 않게
    print("프로젝트를 닫았다. 프로젝트 주소와 터널이 지워졌고 팀원은 더 들어오지 못한다. 프로젝트 데이터(room.db)는 이 PC에 그대로 있다. "
          + REOPEN_NOTE, flush=True)


def reachable(url):
    try:
        return worker_http("GET", url)[0] == 200
    except SystemExit:
        return False


open_url = paths.open_url  # 시험이 바꿔 끼운다


def open_browser(cfg, token=None, wait=90):
    """프로젝트 서버가 응답하면 프로젝트 화면을 브라우저로 연다. token이 있으면(리더 첫 실행) 1회용 로그인 표(/ui/k/<표>)로 자동 로그인한다.
    토큰은 주소 · 브라우저 명령줄에 싣지 않는다(설계 S17b-T)."""
    local, url = f"http://127.0.0.1:{room_port(cfg)}/ui", public_url(cfg) + "/ui"
    end = time.time() + wait
    while not reachable(local):  # 터널은 프로젝트 서버보다 먼저 연결된다. 프로젝트 서버가 답하기 전에 공개 주소를 열면 Cloudflare 502가 보인다(#9)
        if time.time() > end:
            return
        time.sleep(1)
    while not (reachable(url) and reachable(url)):  # 두 번 연달아 답해야 연다(터널 경로가 퍼지는 동안 한 번만 답하는 때가 있다)
        if time.time() > end:  # 터널이 늦으면 이 PC 주소로 연다
            url = local if reachable(local) else None
            break
        time.sleep(2)
    if url:
        t = login_ticket(local[:-3], token) if token else None  # 토큰은 주소 · 브라우저 명령줄에 싣지 않는다: 1회용 표(설계 S17b-T)
        open_url(url[:-3] + f"/ui/k/{t}" if t else url)


def login_ticket(base, token):
    """프로젝트 서버에서 1회용 로그인 표(60초, 1번)를 받는다. 실패하면 None(로그인 화면을 연다)."""
    try:
        st, j = worker_http("POST", base + "/api/login/ticket_new", token, {})
    except SystemExit:
        return None
    t = j.get("ticket") if st == 200 and isinstance(j, dict) else None
    return t if isinstance(t, str) and re.fullmatch(r"lt_[0-9a-f]{32}", t) else None


def _box(text, title, flags):
    import ctypes
    return ctypes.windll.user32.MessageBoxW(0, text, title, flags | 0x40000 | 0x10000) == 6  # 맨 앞+포그라운드, 6=예


def confirm_start(room):
    """로그인 때 프로젝트를 켤지 묻는 창. 시험이 바꿔 끼운다."""
    return _box(f"{room} 프로젝트를 켤까?", "벗", 0x24)


def confirm_login_ask(room):
    """컴퓨터를 켤 때마다 프로젝트를 켤지 물을지 묻는 창(처음 한 번). 시험이 바꿔 끼운다."""
    return _box(f"PC를 켤 때마다 {room} 프로젝트를 켤지 물을까?\n(나중에 start --no-ask-at-login으로 끈다)", "벗", 0x24)


def set_login_ask(on, room, home):
    """로그인 때 `start --ask` 실행을 등록·해제한다. 값에 비밀값은 없다. Windows 설치판만(포터블은 레지스트리에 쓰지 않는다)."""
    if os.name != "nt" or paths.PORTABLE:
        return False
    from .app import reg_delete, reg_write  # app이 start를 import한다. 맨 위 import는 순환이다
    name = "Beot_" + re.sub(r"[^A-Za-z0-9]", "_", room)
    if on:
        reg_write(name, subprocess.list2cmdline(paths.self_cmd("start", "--ask", "--room", room, "--home", str(home))))
    else:
        reg_delete(name)
    return True


def show_console(on):
    import ctypes
    if hwnd := ctypes.windll.kernel32.GetConsoleWindow():
        ctypes.windll.user32.ShowWindow(hwnd, 5 if on else 0)


def log_note(data_dir, msg):
    """감시 프로세스가 server.log에 한 줄 덧붙인다(서버 출력과 같은 파일). 비밀값은 가린다."""
    line = f"[{time.strftime('%Y-%m-%dT%H:%M:%S')}] [감시] {SECRET_RE.sub('<숨김>', msg)}\n"
    try:
        with open(Path(data_dir) / "server.log", "a", encoding="utf-8") as f:
            f.write(line)
    except OSError:  # 기록을 못 써도 프로젝트를 켜고 끄는 일은 막지 않는다
        pass


def rotate_log(path):
    """5MB를 넘으면 <이름>.1 로 돌린다(한 세대만 둔다). server.log는 켤 때 한 번, tunnel.log는 터널을 켤 때마다."""
    try:
        if Path(path).stat().st_size > LOG_MAX:
            os.replace(path, str(path) + ".1")
    except OSError:
        pass


CLAIM_REFUSED = 4  # 분리 자식의 종료 코드: 다른 감시가 있어 켜지 않았다
CLAIM_WOKE = 5  # 분리 자식의 종료 코드: 5분 대기 중이던 감시를 깨우고 끝났다(분리 자식 → 부모 사이에서만 쓴다)


def spawn_detached(child, data_dir, room, conns=()):
    """[켜기]의 분리 자식을 띄운다. 자식이 켜다 죽을 때의 오류(stderr)는 프로젝트 폴더의 start.err에 남는다. 읽을 때 비밀값을 가린다(last_log_line)."""
    with open(Path(data_dir) / "start.err", "w", encoding="utf-8") as err:  # 자식이 핸들을 물려받는다. 부모는 바로 닫아도 된다
        return subprocess.Popen(child, env=child_env(room, conns=conns), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=err, creationflags=DETACH, close_fds=True)


def last_log_line(data_dir, since):
    """since 뒤에 바뀐 start.err · tunnel.log · server.log 중 최근 것의 마지막 줄(비밀값은 가린다). 없으면 기록 파일의 위치를 알린다."""
    logs = []
    for p in (Path(data_dir) / "start.err", Path(data_dir) / "tunnel.log", Path(data_dir) / "server.log"):
        try:
            if (m := p.stat().st_mtime) >= since - 1:  # 1초: 파일 시각의 오차. 그 전의 기록은 이번 실패와 무관하다
                logs.append((m, p))
        except OSError:
            pass
    for _, p in sorted(logs, reverse=True):
        try:
            lines = [ln.strip() for ln in p.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()]
        except OSError:  # 잠긴 기록 등: 파이썬 오류 대신 아래 기록 위치 문구를 보인다
            continue
        if lines:
            return f"마지막 기록({p.name}): " + SECRET_RE.sub("<숨김>", lines[-1])
    return f"기록: {Path(data_dir) / 'server.log'}"


def pending_close(data_dir):
    """최근(CLOSE_FRESH초 안) 닫기 표지가 있으면 요청자를, 없거나 옛 것이면 None."""
    try:
        d = json.loads((Path(data_dir) / CLOSE_REQ).read_text(encoding="utf-8"))
        ts = d["ts"]
        return str(d.get("by", "?"))[:20] if isinstance(ts, (int, float)) and -5 <= time.time() - ts <= CLOSE_FRESH else None
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def describe_exit(rc):
    """서버 종료 코드를 사유 한 줄로. 서버(server.py)는 종료 신호를 128+신호로 바꿔 끝낸다. POSIX는 음수, Windows 충돌은 0xC… 값이다."""
    if rc == 0:
        return "프로젝트 서버가 끝났다(종료 코드 0)"
    why = f"신호 {-rc}로 종료" if rc < 0 else f"종료 신호로 종료(신호 {rc - 128})" if 128 < rc <= 192 else f"충돌 또는 강제 종료(0x{rc & 0xFFFFFFFF:X})" if rc & 0xFFFFFFFF >= 0xC0000000 else f"종료 코드 {rc}"
    return f"프로젝트 서버가 예기치 않게 꺼졌다({why}). 프로젝트는 닫지 않았다"


RESTART_MAX, RESTART_WINDOW, RESTART_DELAY = 3, 600, 3  # 예기치 않게 꺼진 서버를 10분(초) 안에 3번까지, 3초 쉬고 다시 켠다
RESTART_LONG = 300  # 그보다 자주 꺼지거나 포트가 차 있으면 포기하지 않고 5분(초)마다 다시 본다(D5: 포기하면 프로젝트가 꺼진 채 남는다)


def _fresh(path):
    try:
        return -5 <= time.time() - path.stat().st_mtime <= CLOSE_FRESH  # 파일 시각이 시계보다 조금 앞설 수 있다(pending_close와 같다)
    except OSError:
        return False


STORAGE_LOST = 6  # 감시의 종료 코드: 저장 위치를 잃어 끝났다(서버는 이 값을 내지 않는다)
WAIT_FILE = "restart.wait"  # 5분 대기 동안만 있는 표지 {"pid", "wait"}: [켜기]가 대기 중인 감시를 알아본다
WAKE_REQ = "wake.request"  # [켜기]가 대기 중 감시를 깨우는 표지 {"wait"}


def wait_or_wake(data_dir, seconds, sleep=time.sleep, tick=1.0, clock=time.monotonic):
    """seconds 동안 쉬되 wake.request가 이 대기의 번호로 오면 바로 True. 끝까지 쉬면 False. 번호가 다른(옛) 깨움 표지는 지우고 무시한다."""
    d, mine = Path(data_dir), token_hex(8)
    tmp = d / f"{WAIT_FILE}.{token_hex(4)}.tmp"
    try:
        tmp.write_text(json.dumps({"pid": os.getpid(), "wait": mine}), encoding="utf-8")
        os.replace(tmp, d / WAIT_FILE)  # 빈 파일인 순간을 [켜기]가 읽지 못하게 한다
    except OSError:  # 표지를 못 쓰면 깨울 수 없을 뿐, 쉬는 일은 한다
        tmp.unlink(missing_ok=True)
    end = clock() + seconds
    try:
        while clock() < end:
            sleep(tick)
            taken = d / f"{WAKE_REQ}.{mine}"
            try:
                os.replace(d / WAKE_REQ, taken)  # 가져간 뒤 읽는다: 읽는 사이 새로 쓴 표지를 지우지 않는다
                try:
                    txt = taken.read_text(encoding="utf-8")
                finally:
                    taken.unlink(missing_ok=True)  # 깨진 표지도 지운다
                if json.loads(txt).get("wait") == mine:
                    return True
            except (OSError, ValueError, AttributeError):  # 표지 없음 · 깨진 표지
                pass
        return False
    finally:
        try:
            if json.loads((d / WAIT_FILE).read_text(encoding="utf-8")).get("wait") == mine:
                (d / WAIT_FILE).unlink()
        except (OSError, ValueError, AttributeError):
            pass


def wake_waiting(data_dir):
    """5분 대기 중인 감시가 있으면(살아 있는 벗의 감시이고 끄는 · 닫는 중이 아님) 깨움 표지를 쓰고 True."""
    d = Path(data_dir)
    try:
        w = json.loads((d / WAIT_FILE).read_text(encoding="utf-8"))
        pf = d / PIDFILE
        pid = int(pf.read_text().strip())
        if w["pid"] != pid or _pid_name(pf, pid) not in OURS or pending_close(d) or _fresh(d / STOP_REQ):
            return False
        tmp = d / f"{WAKE_REQ}.{token_hex(4)}.tmp"  # 동시에 부른 두 [켜기]가 같은 임시 파일을 쓰지 않게 한다
        tmp.write_text(json.dumps({"wait": w["wait"]}), encoding="utf-8")
        os.replace(tmp, d / WAKE_REQ)  # 반쯤 쓴 표지를 감시가 읽지 못하게 한다
        return True
    except (OSError, ValueError, KeyError, TypeError):
        return False


def wait_woken(cfg, data_dir, t0):
    """깨운 감시가 프로젝트를 다시 켰는가: 포트가 열릴 때까지 15초 본다. 열린 뒤에만 "다시 켰다"고 쓴다. 안 열리면 SystemExit."""
    for _ in range(30):
        if port_busy(room_port(cfg)):
            print("기다리던 감시를 깨워 프로젝트를 다시 켰다", flush=True)
            return 0
        time.sleep(0.5)
    raise SystemExit("기다리던 감시를 깨웠지만 15초 안에 켜지지 않았다. " + last_log_line(data_dir, t0))


def run_with_restart(run, data_dir, sleep=time.sleep, check=lambda: None, wait_long=None):
    """run()이 서버를 돌려 종료 코드를 준다. 리더가 끄거나 닫은 것(종료 코드 0·닫기 표지)만 그 종료 코드를 돌려준다.
    그 밖의 꺼짐은 다시 켠다. 자주 꺼지면 RESTART_LONG마다 다시 켠다. 켜기 전에 포트가 차 있으면 기다리고, 그 기다림은 횟수에 세지 않는다.
    check()가 글을 주면(저장 위치를 잃음) run() 앞마다 · 꺼진 직후에 그 글을 기록하고 STORAGE_LOST로 끝낸다(헛된 "다시 켠다"를 남기지 않는다).
    wait_long: RESTART_LONG 대기에 쓸 함수(기본은 sleep). [켜기]가 깨울 수 있게 main이 넘긴다."""
    wait_long = wait_long or sleep

    def lost():
        why = check()
        if why:
            log_note(data_dir, why)
        return bool(why)
    tries = []
    while True:
        if lost():
            return STORAGE_LOST
        rc = run()
        if rc == 0 or pending_close(data_dir) or _fresh(Path(data_dir) / STOP_REQ):
            return rc
        if lost():
            return STORAGE_LOST
        now = time.time()
        tries = [t for t in tries if now - t < RESTART_WINDOW]
        if len(tries) >= RESTART_MAX:
            log_note(data_dir, describe_exit(rc) + f" {RESTART_WINDOW // 60}분 안에 {RESTART_MAX}번 다시 켰으나 또 꺼졌다. {RESTART_LONG // 60}분 뒤 다시 켠다")
            wait_long(RESTART_LONG)
        else:
            tries.append(now)
            log_note(data_dir, describe_exit(rc) + f" {RESTART_DELAY}초 뒤 다시 켠다({len(tries)}/{RESTART_MAX})")
            sleep(RESTART_DELAY)
        port = dir_port(data_dir)
        while port_busy(port):  # 다른 프로세스가 포트를 쥐고 있으면 켜도 바로 꺼진다
            log_note(data_dir, f"포트 {port} 사용 중이라 켜지 않는다. {RESTART_LONG // 60}분 뒤 다시 본다(재시작 횟수에 세지 않는다)")
            wait_long(RESTART_LONG)


def call_server(cmd, env, data_dir, flags, to_log, holder):
    """프로젝트 서버를 이 프로세스에서 돌리고 종료 코드를 돌려준다. to_log면(분리 자식: 표준 출력이 버려진다) 출력을 server.log에 덧붙인다.
    서버가 같은 파일에 직접 쓰는 줄은 server.py가 표준 출력이 그 파일이면 건너뛴다(중복 없음).
    holder[0]에 실행 중인 서버를 둔다(watch_storage가 끈다). subprocess.call처럼 예외 때 서버를 끈다."""
    with open(data_dir / "server.log", "a", encoding="utf-8") if to_log else contextlib.nullcontext() as log:
        with subprocess.Popen(cmd, env=env, creationflags=flags, **({"stdout": log, "stderr": subprocess.STDOUT} if log else {})) as p:
            holder[0] = p
            try:
                return p.wait()
            except BaseException:
                p.kill()
                raise
            finally:
                holder[0] = None


def watch_storage(check, holder, data_dir, stop, every=30):
    """서버가 도는 동안 every초마다 check()를 본다. 저장 위치를 잃었으면 서버를 끈다(run_with_restart가 STORAGE_LOST로 끝낸다). 대기 중(holder[0]이 None)에는 아무것도 하지 않는다.
    절전 USB 드라이브의 일시 오류로 끄지 않게, 연속 2번 실패일 때만 끈다."""
    bad = 0
    while not stop.wait(every):
        p = holder[0]
        if p is None or p.poll() is not None:
            bad = 0
            continue
        why = check()
        bad = bad + 1 if why else 0
        if bad >= 2:
            log_note(data_dir, why + " 서버를 끈다")
            _kill_tree(p.pid)


TUNNEL_PID = "tunnel.pid"  # 감시가 켠 터널의 번호. 감시가 죽어도 [끄기]가 이 프로젝트의 터널만 찾는다
PIDFILE = "supervisor.pid"  # 프로젝트를 켜는 프로세스의 번호. `start --stop`과 런처가 이것으로 프로젝트를 끈다
OURS = ("beot-cli.exe", "beot.exe", "python.exe", "pythonw.exe")  # 번호가 다른 프로그램에 재사용됐을 때 엉뚱한 프로세스를 끝내지 않게 이름을 본다


def _proc_name(pid):
    """pid의 실행 파일 이름(소문자). 없으면 None. 시험이 바꿔 끼운다."""
    if os.name != "nt":
        return "python.exe" if Path(f"/proc/{pid}").exists() else None
    name = _proc_name_win(pid)
    if name != "?":
        return name
    r = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True, text=True, creationflags=NOWIN)  # 권한이 없어 직접 못 읽을 때만
    m = re.match(r'"([^"]+)"', r.stdout.strip())
    return m.group(1).lower() if m else None


def _open_process(pid):
    """(kernel32, 읽기 전용 핸들 또는 0). Windows 전용. 닫기는 부르는 쪽이 CloseHandle로 한다."""
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype = wintypes.HANDLE
    return k, k.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED_INFORMATION


def _proc_name_win(pid):
    """tasklist 프로세스를 띄우지 않고(호출당 약 90ms, 화면이 3초마다 프로젝트마다 부른다) 직접 읽는다. 없으면 None, 읽을 수 없으면 "?"."""
    import ctypes
    from ctypes import wintypes
    k, h = _open_process(pid)
    if not h:
        return None if ctypes.get_last_error() == 87 else "?"  # 87=그 번호의 프로세스가 없다
    try:
        code = wintypes.DWORD()
        if not k.GetExitCodeProcess(h, ctypes.byref(code)) or code.value != 259:  # 259=아직 실행 중. 끝났지만 핸들만 남은 것은 없는 것으로 본다
            return None
        buf, n = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
        if not k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
            return "?"
        return os.path.basename(buf.value).lower()
    finally:
        k.CloseHandle(h)


def _proc_started(pid):
    """pid가 켜진 시각(epoch 초). 모르면 None(_pid_name은 이름만 보고, _kill_own_tunnel은 끄지 않는다). 시험이 바꿔 끼운다."""
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes
    k, h = _open_process(pid)
    if not h:
        return None
    try:
        t = [wintypes.FILETIME() for _ in range(4)]
        if not k.GetProcessTimes(h, *(ctypes.byref(x) for x in t)):
            return None
        return ((t[0].dwHighDateTime << 32) | t[0].dwLowDateTime) / 1e7 - 11644473600  # 1601년부터의 100ns -> epoch 초
    finally:
        k.CloseHandle(h)


def _pid_name(pf, pid):
    """pid 파일의 번호의 실행 파일 이름. 그 번호가 파일을 쓴 뒤에 켜졌으면(다른 python.exe가 번호를 재사용) None(D16)."""
    name = _proc_name(pid)
    started = _proc_started(pid) if name else None
    if started is not None and started > Path(pf).stat().st_mtime + 2:  # 2초: 파일 시각과 프로세스 시각의 오차
        return None
    return name


def _kill_tree(pid):
    """pid와 그 자식(프로젝트 서버·터널)을 끝낸다. 시험이 바꿔 끼운다."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, creationflags=NOWIN)
    else:
        os.kill(pid, 15)


def _is_this_room(base, cfg, timeout):
    """base 주소의 프로젝트 서버가 응답하고 그 이름(/api/info의 project)이 cfg의 프로젝트 것이면 참(서버의 ROOM_PROJECT와 같은 규칙)."""
    req = urllib.request.Request(base + "/api/info", headers={"User-Agent": UA})
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=timeout) as r:
            return json.load(r).get("project") == (cfg.get("project") or cfg["room"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False


def _answers_as(data_dir):
    """이 프로젝트의 포트에서 프로젝트 서버가 이 프로젝트 이름으로 답하면 참. 시험이 바꿔 끼운다."""
    try:
        cfg = json.loads((Path(data_dir) / CONFIG).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(cfg, dict) and _is_this_room(f"http://127.0.0.1:{room_port(cfg)}", cfg, 2)


TUNNEL_POLL = 5  # 초. 터널 프로세스가 살아 있는지 보는 간격
TUNNEL_RESTART_GAP = 60  # 초. 터널이 곧바로 다시 죽어도(토큰 오류 등) 1분에 1번만 다시 켠다
SELF_CHECK = 300  # 초. 외부 주소로 이 프로젝트에 닿는지 확인하는 간격(생존 알림 6시간보다 짧게: 끊김을 기록에 남긴다)


def _public_ok(cfg):
    """외부 주소(터널)로 이 프로젝트에 닿는가. 시험이 바꿔 끼운다."""
    return _is_this_room(public_url(cfg), cfg, 20)


def watch_tunnel(procs, i, start_tunnel, cfg, data_dir, stop):
    """procs[i]의 터널이 죽으면 다시 켠다. SELF_CHECK마다 외부 주소로 자기 확인을 하고, 닿음 · 안 닿음이 바뀔 때 기록한다(A100).
    stop이 서면 돌아온다. 부르는 쪽은 stop을 세우고 이 스레드를 기다린 뒤 procs를 끝낸다(끝낸 뒤 다시 켜지 않게)."""
    now = time.monotonic()
    next_restart, next_check, failing = now, now + SELF_CHECK, False
    while not stop.wait(TUNNEL_POLL):
        now = time.monotonic()
        if procs[i].poll() is not None and now >= next_restart:
            log_note(data_dir, f"터널이 꺼졌다(종료 코드 {procs[i].returncode}). 다시 켠다")
            procs[i], next_restart = start_tunnel(), now + TUNNEL_RESTART_GAP
        if now >= next_check:
            next_check, ok = now + SELF_CHECK, _public_ok(cfg)
            if ok == failing:  # 상태가 바뀔 때만 적는다(5분마다 같은 줄을 쌓지 않는다)
                log_note(data_dir, "외부 주소 자기 확인: " + ("다시 연결된다" if ok else f"{public_url(cfg)}에 연결하지 못했다(인터넷 · 터널 · 입구를 확인한다)"))
                failing = not ok


def lid_sleeps():
    """노트북 덮개를 닫으면 잠자기 · 최대 절전 · 종료로 가는가(A101). keep_awake는 덮개 동작을 막지 못한다.
    덮개 설정이 없는 PC(데스크톱: powercfg가 값을 주지 않는다)나 읽지 못하면 False. 시험이 바꿔 끼운다."""
    if os.name != "nt":
        return False
    try:
        r = subprocess.run(["powercfg", "/q", "SCHEME_CURRENT", "SUB_BUTTONS", "LIDACTION"], capture_output=True, text=True, errors="replace", creationflags=NOWIN, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return False
    return any(int(v, 16) for v in re.findall(r"0x([0-9a-fA-F]{8})", getattr(r, "stdout", None) or ""))  # 현재 AC · DC 값. 0 = 아무 것도 안 함


LID_MSG = "주의: 노트북 덮개를 닫으면 PC가 잠들어 프로젝트가 꺼진다. 제어판 > 전원 옵션 > '덮개를 닫으면'을 '아무 것도 안 함'으로 바꾼다"


def room_running(data_dir):
    """이 프로젝트(data_dir)가 켜져 있는가: 포트가 열려 있고, 이 프로젝트의 pid 파일의 프로세스가 벗이거나 그 포트의 서버가 이 프로젝트 이름으로 답한다.
    포트만 보면 같은 PC의 다른 프로젝트와 헷갈린다(#5). pid 파일만 보면 파일이 사라졌을 때 켜진 프로젝트를 꺼짐으로 본다(A71, 발견 6)."""
    if not port_busy(dir_port(data_dir)):
        return False  # 꺼진 프로젝트는 HTTP를 부르지 않는다(화면이 3초마다 프로젝트마다 부른다)
    if waiting_for_port(data_dir):
        return False  # 감시는 살아 있지만 서버는 없다: 포트를 다른 프로그램이 쥐고 있어 5분 대기 중이다(D3)
    return supervisor_alive(data_dir) or _answers_as(data_dir)


def waiting_for_port(data_dir):
    """감시가 5분 대기 중(WAIT_FILE이 이 감시의 것)인데 포트를 이 프로젝트 서버가 아닌 프로그램이 쥐고 있는가."""
    d = Path(data_dir)
    try:
        waiting = json.loads((d / WAIT_FILE).read_text(encoding="utf-8")).get("pid") == int((d / PIDFILE).read_text().strip())
    except (OSError, ValueError, AttributeError):
        return False
    return waiting and port_busy(dir_port(d)) and supervisor_alive(d) and not _answers_as(d)


def supervisor_alive(data_dir):
    """이 프로젝트의 감시 프로세스(run_with_restart, supervisor.pid)가 살아 있는가. 의도한 종료(끄기 · 닫기 · --stop · 업데이트)는 감시도 끝난다."""
    try:
        pf = Path(data_dir) / PIDFILE
        return _pid_name(pf, int(pf.read_text().strip())) in OURS
    except (OSError, ValueError):
        return False


def claim_pidfile(data_dir):
    """감시 pid 파일에 내 번호를 쓴다. 다른 감시가 살아 있으면(켜는 중이라 포트가 아직 닫혀 있어도) 쓰지 않고 False.
    [켜기]를 겹쳐 눌러도 감시가 하나만 남게 한다. 읽고 쓰는 사이는 잠그지 않는다(shortcut: 같은 순간의 두 시작은 못 막는다, 사람이 누르는 간격에는 충분하다)."""
    pf = Path(data_dir) / PIDFILE
    try:
        other = int(pf.read_text().strip())
    except (OSError, ValueError):
        other = None
    if other and other != os.getpid() and _pid_name(pf, other) in OURS:
        return False
    pf.write_text(str(os.getpid()), encoding="utf-8")
    return True


def _port_owner(port):
    """그 포트를 듣는 프로세스와 그 부모(감시) 중 끝낼 것의 pid. 부모가 벗이고 서버보다 먼저 켜졌으면 부모(서버 · 터널을 같이 끝낸다).
    Windows는 부모가 죽어도 ParentProcessId를 지우지 않는다: 그 번호를 나중에 받은 무관한 프로세스를 끄지 않게 생성 시각을 본다. 못 찾으면 None. 시험이 바꿔 끼운다."""
    if os.name != "nt":
        return None
    q = (f"$p=(Get-NetTCPConnection -LocalPort {int(port)} -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1).OwningProcess;"
         " if ($p) { $o=Get-CimInstance Win32_Process -Filter \"ProcessId=$p\"; $q=Get-CimInstance Win32_Process -Filter \"ProcessId=$($o.ParentProcessId)\";"
         " \"$p|$($o.ParentProcessId)|$([int]($q -and $q.CreationDate -lt $o.CreationDate))\" }")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", q], capture_output=True, text=True, creationflags=NOWIN, timeout=20)
        own, parent, older = (int(x) for x in r.stdout.strip().split("|"))
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return parent if older and _proc_name(parent) in OURS else own


def _kill_own_tunnel(data_dir):
    """이 프로젝트의 감시가 기록한 터널(TUNNEL_PID)이 아직 남았으면 끝낸다. 부모 번호(ppid)로 찾지 않는다:
    죽은 감시의 번호를 나중에 받은 다른 프로젝트의 고아 터널과 헷갈린다(R3). 번호가 다른 프로그램에 재사용됐으면(이름 · 시작 시각) 끝내지 않는다(R7)."""
    tf = Path(data_dir) / TUNNEL_PID
    try:
        t = int(tf.read_text().strip())
        stamp = tf.stat().st_mtime
    except (OSError, ValueError):
        return
    started = _proc_started(t)
    if _proc_name(t) == "cloudflared.exe":
        if started is None:  # 시작 시각을 모르면 끄지 않는다. 기록(TUNNEL_PID)도 남겨 다음 [끄기]가 다시 찾게 한다
            log_note(data_dir, f"터널(pid {t})의 시작 시각을 몰라 끄지 않았다")
            return
        if started <= stamp + 2:  # 2초: 파일 시각과 프로세스 시각의 오차
            _kill_tree(t)
            log_note(data_dir, f"감시 없이 남은 터널을 끝냈다(pid {t})")
    tf.unlink(missing_ok=True)


def stop_room(data_dir):
    """켜진 프로젝트를 끈다(프로젝트 코드·터널 등록은 그대로. 닫기는 --close). 0이면 이제 꺼져 있다."""
    pf = Path(data_dir) / PIDFILE if data_dir else None
    try:
        pid = int(pf.read_text().strip()) if pf and pf.exists() else None
    except ValueError:
        pid = None
    port = dir_port(pf.parent) if pf else PORT
    name = _pid_name(pf, pid) if pid else None
    if pf and not name:  # 감시가 없거나 죽었으면(dev venv 런처가 죽을 때 등) 터널이 고아로 남아 아래 트리 종료에 걸리지 않는다(#123 결함 3)
        _kill_own_tunnel(pf.parent)
    if not name and pf and _answers_as(pf.parent):  # pid 파일이 없거나 낡았지만 이 프로젝트의 서버가 답한다(A71): 포트의 주인을 끈다
        pid = _port_owner(port)
        name = _proc_name(pid) if pid else None
    if not name:  # 이 프로젝트는 켜져 있지 않다. 포트는 옛 설정의 다른 프로젝트(같은 8780)나 다른 프로그램이 쓸 수 있다
        if pf and pf.exists():
            pf.unlink()
        print("켜진 프로젝트가 없다." + (f" (포트 {port}는 이 프로젝트가 아닌 다른 프로젝트나 프로그램이 쓰고 있다. 이 프로젝트는 그대로 꺼져 있다)" if port_busy(port) else ""))
        return 0
    if name not in OURS:
        print(f"기록된 프로세스({pid})가 벗이 아니다({name}). 끄지 않는다.")
        pf.unlink()
        return 1
    log_note(pf.parent, f"start --stop으로 껐다(감시 pid {pid}). 이 줄 뒤에 서버 종료 줄이 없는 것은 강제 종료라서다")  # 강제 종료는 서버가 줄을 못 남긴다
    (pf.parent / STOP_REQ).write_text("stop", encoding="utf-8")
    _kill_tree(pid)
    for _ in range(20):
        if not port_busy(port):
            break
        time.sleep(0.5)
    if pf.exists():
        pf.unlink()
    print("프로젝트를 껐다." if not port_busy(port) else f"끝냈지만 포트 {port}가 아직 열려 있다.")
    return 0 if not port_busy(port) else 1


def _list_cloudflared():
    """실행 중인 cloudflared.exe 목록: [(pid, 부모 pid, 실행 파일 경로 또는 None)]. 시험이 바꿔 끼운다."""
    if os.name != "nt":
        return []
    q = "Get-CimInstance Win32_Process -Filter \"Name='cloudflared.exe'\" | ForEach-Object { \"$($_.ProcessId)|$($_.ParentProcessId)|$($_.ExecutablePath)\" }"
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", q], capture_output=True, text=True, creationflags=NOWIN, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return []
    rows = (ln.strip().split("|", 2) for ln in r.stdout.splitlines())
    return [(int(p[0]), int(p[1]), p[2] or None) for p in rows if len(p) == 3 and p[0].isdigit() and p[1].isdigit()]


def orphan_tunnels():
    """프로젝트를 켠 프로세스(부모)가 없는 cloudflared: ([우리 것 (pid, 경로)], [우리 것인지 모르는 것 (pid, 경로)]).
    우리 것 = 실행 파일이 우리 설치 폴더의 tools/cloudflared.exe. 다른 경로의 cloudflared는 사용자의 것이라 건드리지 않는다.
    부모가 살아 있으면(번호가 재사용된 경우 포함) 고아로 보지 않는다. 감시 pid 파일은 켜기 시작할 때 쓰지만 감시가 죽은 뒤에도 남아 있을 수 있어 기준으로 쓰지 않는다."""
    ours = os.path.normcase(os.path.abspath(HERE / "tools" / "cloudflared.exe"))
    mine, unsure = [], []
    for pid, ppid, exe in _list_cloudflared():
        if _proc_name(ppid):
            continue
        if not exe:  # 권한 등으로 경로를 못 읽으면 우리 것인지 알 수 없다
            unsure.append((pid, exe))
        elif os.path.normcase(os.path.abspath(exe)) == ours:
            mine.append((pid, exe))
    return mine, unsure


def cleanup_orphan_tunnels(log_path=None):
    """고아 터널을 끝내고 화면에 보일 한 줄(없으면 None)을 돌려준다. 끝낸 pid·경로는 log_path에 남긴다. 우리 것인지 모르면 끝내지 않고 알리기만 한다."""
    mine, unsure = orphan_tunnels()
    mine = [(pid, exe) for pid, exe in mine if _proc_name(pid) == "cloudflared.exe"]  # 목록을 읽은 뒤 끝났고 번호가 다른 프로그램에 재사용됐다(R7과 같다)
    lines = [f"{time.strftime('%Y-%m-%d %H:%M:%S')} 남은 터널 정리: pid={pid} {exe}" for pid, exe in mine]
    lines += [f"{time.strftime('%Y-%m-%d %H:%M:%S')} 출처 불명 cloudflared(정리 안 함): pid={pid}" for pid, _ in unsure]
    for pid, _ in mine:
        _kill_tree(pid)
    if log_path and lines:
        with open(log_path, "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    msg = [f"남은 프로젝트 터널 {len(mine)}개를 정리했다"] if mine else []
    if unsure:
        msg.append(f"출처를 알 수 없는 cloudflared {len(unsure)}개가 남아 있다(정리하지 않았다). 작업 관리자에서 확인한다")
    return ". ".join(msg) or None


def notify_no_git():
    """--ask(로그인 때 실행)에는 콘솔이 바로 닫혀 문구가 안 보이므로 창으로 알린다. 시험이 바꿔 끼운다."""
    _box(NO_GIT_MSG, "벗", 0x30)


NO_GIT_MSG = "git 없는 프로젝트는 더 켜지 않는다. 프로젝트 설정에서 저장소를 연결한다(ROOM_GIT=local 또는 github). 안내: docs/안내서/안내서_리더.md"  # A6, M1-5. 프로젝트 서버(server.main serve)도 쓴다


def need_git(cfg):
    """켜기 직전 검사. git 없는 프로젝트("none")는 멈춘다(A6). "local" 프로젝트는 git이 있어야 켠다."""
    if cfg.get("git") == "none":
        raise SystemExit(NO_GIT_MSG)
    if cfg.get("git") != "local":
        return
    try:
        ok = subprocess.run(["git", "--version"], capture_output=True, creationflags=NOWIN).returncode == 0
    except OSError:  # git이 PATH에 없으면 실행 자체가 실패한다
        ok = False
    if not ok:
        from .join import GIT_HINT  # join이 start를 읽지 않아 돌지 않는다. 안내 문구는 1곳에 둔다
        raise SystemExit(GIT_HINT)


def set_owner_password(cfg, env, pw):
    """--owner-password: 리더의 프로젝트 비밀번호가 없을 때만 정한다(켜진 프로젝트에서도 된다). 비밀번호는 표준 입력으로만 넘긴다."""
    r = subprocess.run(paths.self_cmd("server", "set-password", cfg["owner"], "--stdin", "--if-unset"), env=env, input=pw + "\n",
                       capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=NOWIN)
    print((r.stdout or r.stderr or "").strip() or f"실패({r.returncode})", file=sys.stderr if r.returncode else sys.stdout)
    return r.returncode


def open_room_ui(cfg, data_dir):
    """켜진 프로젝트의 로그인 화면을 연다(닉네임·비밀번호로 들어간다). 프로젝트가 꺼져 있으면 열지 않는다. 로그인된 채로 여는 것은 앱이 한다(M0a-9)."""
    if not room_running(data_dir):
        print("이 프로젝트는 켜져 있지 않다. 먼저 프로젝트를 켠다.")
        return 1
    open_url(public_url(cfg) + "/ui")
    return 0


def keep_alive(cfg, host_token, stop):
    """서버장 Worker에 주기적으로 "살아 있음"을 알린다. 실패해도 프로젝트는 계속 돈다(만료는 며칠 단위)."""
    while True:
        try:
            worker_call(cfg, host_token, "POST", f"/api/rooms/{cfg['room_code']}/alive", {"name": cfg["room"]})  # 이름은 입구의 프로젝트 목록에 보인다
        except SystemExit as e:
            print(f"주의: 생존 알림 실패(프로젝트는 계속 켜져 있다): {e}", flush=True)
        if stop.wait(ALIVE_HOURS * 3600):
            return


def persist_secret(name, value):
    """사용자 환경 변수로 저장한다(Windows). 그 밖의 OS는 저장하지 않고 False."""
    if os.name != "nt":
        return False
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, name, 0, winreg.REG_SZ, value)
    return True


def read_secret(name):
    """Windows는 사용자 환경 변수(레지스트리)를 먼저 읽는다. 오래 뜬 앱이 물려준 프로세스 환경에는 프로젝트를 다시 만들기 전의 옛 토큰이 남는다(#123 결함 1).
    레지스트리에 없는 이름만 프로세스 환경(셸에서 정한 값)을 쓴다."""
    if os.name != "nt":
        return os.environ.get(name)
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return os.environ.get(name)


def keep_awake(on):
    """서버가 도는 동안 Windows 잠자기를 막는다(화면은 꺼질 수 있다). 노트북 덮개는 전원 설정에서 따로 바꾼다. 그 밖의 OS는 아무것도 안 한다."""
    if os.name != "nt":
        return False
    import ctypes
    flags = 0x80000000 | (0x00000001 if on else 0)  # ES_CONTINUOUS | ES_SYSTEM_REQUIRED. ES_CONTINUOUS만 주면 해제
    return bool(ctypes.windll.kernel32.SetThreadExecutionState(flags))


def ask(prompt, check=None, default=None, hidden=False):
    while True:
        raw = (getpass.getpass(prompt + ": ") if hidden else input(prompt + (f" [{default}]" if default else "") + ": ")).strip()
        raw = raw or (default or "")
        if check is None or check(raw):
            return raw
        print("  다시 입력한다.")


def tunnel_cmd(cloudflared):
    """터널 토큰은 명령줄이 아니라 환경 변수(TUNNEL_TOKEN)로 넘긴다. 프로세스 목록에 남지 않는다."""
    return [str(cloudflared), "tunnel", "--no-autoupdate", "run"]


def plan(cfg, secrets, data_dir, init_needed):
    """실행할 단계 목록: (설명, 명령, 추가 환경 변수, 계속 도는가). 비밀값은 환경 변수에만 있다."""
    env = build_env(cfg, secrets, data_dir)
    py = paths.self_cmd("server")
    steps = []
    if cfg["git"] == "github":
        steps.append(("GitHub 저장소 점검과 규칙 세트", py + ["setup-git"], env, False))
    if init_needed:
        steps.append(("프로젝트와 리더 만들기(로그인 토큰이 한 번 출력된다. 안전한 곳에 둔다)", py + ["init", "--owner", cfg["owner"]], env, False))
    if cfg.get("tunnel"):
        steps.append(("터널 연결", tunnel_cmd(HERE / "tools" / "cloudflared.exe"), {"TUNNEL_TOKEN": secrets["tunnel"]}, True))
    steps.append(("프로젝트 서버", py + ["serve", "--host", "127.0.0.1", "--port", str(room_port(cfg))], env, True))
    return steps


def mask(env):
    return {k: ("<숨김>" if "TOKEN" in k or "KEY" in k or k == "ROOM_CONNECTIONS" else v) for k, v in env.items()}  # ROOM_CONNECTIONS 안에 연결 토큰이 있다. KEY: API 키 변수(ANTHROPIC_API_KEY)


def find_room(home, room):
    rooms = sorted(c.parent.name for c in Path(home).glob(f"*/{CONFIG}"))
    if room:
        return room
    if len(rooms) == 1:
        return rooms[0]
    if len(rooms) > 1:
        raise SystemExit("프로젝트가 여러 개다. --room <이름>으로 고른다: " + ", ".join(rooms))
    return None


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--home", default=str(paths.beot_home() / "host"))
    p.add_argument("--room", "--project", help="프로젝트 이름을 지정한다")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--close", action="store_true", help="프로젝트를 닫는다(입구의 프로젝트 주소·터널을 지운다). " + REOPEN_NOTE)
    p.add_argument("--open-ui", action="store_true", help="켜진 프로젝트의 로그인 화면을 연다")
    p.add_argument("--storage-dir", help="프로젝트 데이터(room.db, 원본 저장소 files/)를 둘 폴더를 지정한다(전체 경로). 설정 파일·pid·로그는 프로젝트 폴더에 그대로 둔다. 이미 데이터가 있는 프로젝트는 옮기지 않는다")
    p.add_argument("--owner-password", action="store_true", help="표준 입력의 1줄로 리더의 프로젝트 비밀번호를 정한다(없을 때만). 앱이 쓴다")
    p.add_argument("--stop", action="store_true", help="켜진 프로젝트를 끈다(프로젝트 코드·터널 등록은 그대로 둔다. 닫기는 --close)")
    p.add_argument("--code", help="입구의 리더 화면에서 만든 프로젝트 코드를 지정한다. 이 PC에서 그 프로젝트를 켠다")
    p.add_argument("--no-browser", action="store_true", help="프로젝트 화면을 브라우저로 자동으로 열지 않는다")
    p.add_argument("--reuse-host", metavar="HOST", help="닫힌 프로젝트를 다시 만들 때 이 옛 공개 주소(r-xxxxxxxxxx.<입구>)를 다시 쓴다. 입구가 허락한 주소만 된다(같은 리더가 닫은 주소 또는 서버장의 reserve-host)")
    # 1.1.5까지 --project였다. 1.1.6에서 --project는 --room과 같은 뜻이 되어 이름을 옮겼다
    p.add_argument("--folder-name", dest="folder_name", help="팀원 폴더 이름(팀원 PC의 작업 폴더 이름)을 바꾼다. 새로 들어오는 팀원부터 적용된다")
    p.add_argument("--background", action="store_true", help="프로젝트를 창 없는 백그라운드 프로세스로 켠다(.exe는 기본)")
    p.add_argument("--connect", metavar="NAME", help="외부 프로그램 연결을 등록한다(접속 주소·시작 경로·제목·연결 토큰을 묻는다). 프로젝트를 켜지 않는다")
    p.add_argument("--connect-off", metavar="NAME", help="외부 프로그램 연결을 지운다. 프로젝트를 켜지 않는다")
    p.add_argument("--detached", action="store_true", help=argparse.SUPPRESS)  # 내부용: 백그라운드 자식. 다시 분리하지 않는다
    p.add_argument("--ask", action="store_true", help="로그인 때 프로젝트를 켤지 묻고, 예면 백그라운드로 켠다")
    p.add_argument("--ask-at-login", action=argparse.BooleanOptionalAction, default=None,
                   help="Windows 로그인 때 프로젝트를 켤지 묻도록 등록(--ask-at-login)하거나 해제(--no-ask-at-login)한다")
    a = p.parse_args(argv)
    if a.folder_name and not NAME_RE.fullmatch(a.folder_name):
        raise SystemExit("팀원 폴더 이름은 영문자·숫자·-·_만, 32자까지")
    if a.connect and a.connect_off:
        raise SystemExit("--connect와 --connect-off는 함께 쓰지 않는다")
    code = (a.code or "").strip().lower() or None
    if code and not CODE_RE.fullmatch(code):
        raise SystemExit("프로젝트 코드 형식이 올바르지 않다(예: amber-river-moss-123)")
    if a.ask:
        room0 = find_room(Path(a.home), a.room)
        if room0 and port_busy(dir_port(Path(a.home) / room0)):
            return 0  # 이미 켜져 있다
        cfg0 = Path(a.home) / (room0 or "") / CONFIG
        if room0 and cfg0.exists() and json.loads(cfg0.read_text(encoding="utf-8")).get("git") == "none":
            notify_no_git()  # 켜지 못할 프로젝트를 켤지 묻지 않는다
            return 2
        if not confirm_start(room0 or ""):
            return 0
        a.background, a.no_browser = True, True
    port0 = target_port(a.home, a.room)  # 켜려는 프로젝트의 포트. 프로젝트가 정해지지 않았거나 설정이 없는 새 프로젝트면 None(새 프로젝트는 빈 번호를 새로 고른다)
    if not (a.dry_run or a.close or a.stop or a.open_ui or a.owner_password or a.ask_at_login is not None or a.connect or a.connect_off) and port0 is not None and port_busy(port0):
        # 앱은 마지막 줄만 보인다: 한 줄로, 어느 프로젝트가 켜져 있는지와 끄는 길을 함께 쓴다(창이 없는 프로젝트도 있으니 "창을 닫는다"는 쓰지 않는다)
        who = next((c.parent.name for c in sorted(Path(a.home).glob(f"*/{CONFIG}")) if dir_port(c.parent) == port0 and room_running(c.parent)), None)
        raise SystemExit(f"{who} 프로젝트가 이미 켜져 있다(포트 {port0}). 같은 포트를 쓰는 프로젝트는 함께 켜지 못한다. 먼저 그 프로젝트를 끈다(앱의 [끄기] 또는 start --room {who} --stop)" if who
                         else f"다른 프로그램이 이미 포트 {port0}번을 쓰고 있다. 그 프로그램을 끈 뒤 다시 켠다")
    home = Path(a.home)
    room = find_room(home, a.room)
    cfg_path = home / room / CONFIG if room else None
    if a.stop:
        return stop_room(cfg_path.parent if cfg_path else None)
    if cfg_path and cfg_path.exists():
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        if bad := validate(cfg):
            raise SystemExit("설정 파일이 올바르지 않다: " + " / ".join(bad))
        sec = {k: read_secret(secret_name(n, cfg["room"])) for k, n in (("github", "GITHUB_TOKEN"), ("tunnel", "TUNNEL_TOKEN"), ("host", "HOST_TOKEN"))}  # M3 B5: Notion 토큰은 읽지 않는다(옛 값은 무시)
        sec["connect"] = {n: read_secret(connect_secret(n, cfg["room"])) for n in connections(cfg)}
        if a.connect:
            return connect_add(cfg, cfg_path, a.connect, a.dry_run)
        if a.connect_off:
            return connect_off(cfg, cfg_path, a.connect_off, a.dry_run)
        if a.ask_at_login is not None:  # 로그인 때 묻기만 바꾸고 끝낸다
            if not set_login_ask(a.ask_at_login, cfg["room"], home):
                raise SystemExit("이 OS에서는 지원하지 않는다(Windows만)")
            cfg["login_ask"] = a.ask_at_login
            cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
            print("로그인 때 프로젝트를 켤지 묻는다." if a.ask_at_login else "로그인 때 묻기를 껐다.")
            return 0
        if cfg["git"] == "github" and not sec["github"]:
            raise SystemExit(f"GitHub 토큰이 없다. 사용자 환경 변수 {secret_name('GITHUB_TOKEN', cfg['room'])}를 정한다")
        if cfg.get("server") and not sec["host"]:
            raise SystemExit(f"리더 토큰이 없다. 사용자 환경 변수 {secret_name('HOST_TOKEN', cfg['room'])}를 정한다")
        if code and cfg.get("room_code") and cfg["room_code"] != code:
            raise SystemExit(f"이 설정은 다른 프로젝트({cfg['room_code']})를 쓴다. 새 프로젝트는 --room <새이름>으로 따로 켠다")
        if code and not cfg.get("server"):
            raise SystemExit("--code는 입구 주소가 있는 설정에서만 쓴다")
        if a.storage_dir:
            relinked = cfg.get("storage_dir") != a.storage_dir and Path(a.storage_dir).is_absolute() and not is_unc(a.storage_dir.strip()) and has_data(a.storage_dir)  # set_storage_dir의 다시 가리키기 갈래와 같은 정의. UNC는 has_data가 접속하기 전에 set_storage_dir의 check_storage_dir가 거부한다
            cfg = set_storage_dir(cfg, cfg_path, a.storage_dir, home, a.dry_run)
            if relinked:  # 켜지 않는다: 사람이 위치를 확인한 뒤 [켜기]를 누른다
                print("저장 위치를 다시 가리킬 것이다(--dry-run)." if a.dry_run else "저장 위치를 다시 가리켰다. [켜기]로 켠다.")
                return 0
        if a.owner_password:
            if why := storage_problem(cfg, cfg_path.parent):  # 빈 room.db를 새로 만들지 않게 막는다
                raise SystemExit(why)
            return set_owner_password(cfg, child_env(cfg["room"], build_env(cfg, sec, cfg_path.parent), connections(cfg)), sys.stdin.readline().rstrip("\r\n"))
        if a.open_ui:
            return open_room_ui(cfg, cfg_path.parent)
        if a.close:
            if not cfg.get("room_code"):
                raise SystemExit("닫을 프로젝트가 없다")
            close_room(cfg, sec["host"], cfg_path)
            return 0
        need_git(cfg)  # 서버장 Worker에 프로젝트를 만들기 전에 막는다. --close·--open-ui 처럼 git이 필요 없는 동작은 위에서 이미 끝났다
        if not a.dry_run and (why := storage_problem(cfg, cfg_path.parent)):  # setup-git · init · 입구 get_room이 빈 room.db를 만들거나 입구에 새 프로젝트를 만들기 전에 멈춘다(--close는 위에서 끝났다)
            raise SystemExit(why)
        if a.reuse_host and not (cfg.get("server") and not cfg.get("room_code") and not code and reuse_sub(a.reuse_host, cfg["server"])):
            raise SystemExit("--reuse-host는 닫힌 프로젝트를 다시 만들 때만 r-<16진수 10자>.<이 프로젝트의 입구> 꼴로 쓴다(--code와 함께 쓰지 않는다)")
        if cfg.get("server") and not cfg.get("room_code"):  # 프로젝트가 없다(닫았다): 프로젝트 코드가 있으면 그 프로젝트, 없으면 새로 만든다
            if not cfg.get("port"):
                cfg = {**cfg, "port": alloc_port(home, cfg["room"])}
            if a.dry_run:
                print(f"- 입구에서 프로젝트 {'켜기: ' + code if code else '만들기'}: https://{cfg['server']}/api/rooms")
                cfg = {**cfg, "tunnel": True, "public_host": f"r-xxxxxxxxxx.{cfg['server']}"}
                sec["tunnel"] = "<새 터널 토큰>"
            else:
                cfg, sec["tunnel"] = get_room(cfg, sec["host"], code, a.reuse_host)
                if not persist_secret(secret_name("TUNNEL_TOKEN", cfg["room"]), sec["tunnel"]):
                    print("주의: 이 OS에서는 터널 토큰을 저장하지 못했다")
                cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
                print(f"프로젝트를 {'켤 준비를 했다' if code else '만들었다'}. 프로젝트 코드: {cfg['room_code']}")
        if cfg.get("tunnel") and not sec["tunnel"]:  # 터널 토큰을 잃었으면 서버장 Worker에서 다시 받는다
            if not (cfg.get("server") and cfg.get("room_code")):
                raise SystemExit(f"터널 토큰이 없다. 사용자 환경 변수 {secret_name('TUNNEL_TOKEN', cfg['room'])}를 정한다")
            if a.dry_run:
                sec["tunnel"] = "<다시 받음>"
            else:
                sec["tunnel"] = worker_call(cfg, sec["host"], "GET", f"/api/rooms/{cfg['room_code']}/tunnel-token")["tunnel_token"]
                persist_secret(secret_name("TUNNEL_TOKEN", cfg["room"]), sec["tunnel"])
                print("터널 토큰을 입구에서 다시 받았다")
    else:
        if a.connect or a.connect_off:
            raise SystemExit("프로젝트 설정이 없다. 먼저 프로젝트를 만든다")
        print("프로젝트 설정이 없다. 벗 앱에서 프로젝트를 만든다.", file=sys.stderr)
        return 2
    if a.folder_name and cfg.get("project") != a.folder_name:
        cfg["project"] = a.folder_name
        if not a.dry_run:
            cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"팀원 폴더 이름: {a.folder_name} (새로 들어오는 팀원부터 적용)")
    data_dir = cfg_path.parent
    steps = plan(cfg, sec, data_dir, init_needed=not cfg.get("initialized"))  # room.db는 서버를 읽기만 해도 생겨서 파일 유무로 판단하지 않는다
    if a.dry_run:
        for desc, cmd, env, _ in steps:
            print(f"- {desc}: {' '.join(cmd[:4])}  환경: {mask(env)}")
        return 0
    if tool := next((cmd[0] for _, cmd, _, background in steps[:-1] if background and not Path(cmd[0]).exists()), None):  # 분리 자식이 켜다 죽으면 앱이 이유를 못 본다(#123 결함 2)
        raise SystemExit(f"터널 프로그램이 없어 켜지 못했다: {tool}. 벗을 다시 설치한다")
    procs, owner_tok, pidfile, watch_stop, watchers = [], None, None, threading.Event(), []
    detach = (paths.FROZEN or a.background) and not a.detached and os.name == "nt"  # 설정 단계는 터미널에서, 켜는 단계는 분리 프로세스에서
    flags = NOWIN if a.detached else 0
    if not detach:  # 감시가 겹치면 pid 파일을 덮어써 먼저 켠 프로젝트를 앱이 "꺼짐"으로 본다(D6). pid 파일을 켜기 시작할 때 쓴다: 켜는 중에 누른 [켜기]도 막는다
        if room_running(data_dir):
            log_note(data_dir, f"이 프로젝트는 이미 켜져 있어 감시를 하나 더 켜지 않는다(pid {os.getpid()})")
            print("이 프로젝트는 이미 켜져 있다.", flush=True)
            return 0
        t_wake = time.time()
        if not claim_pidfile(data_dir):  # 포트는 닫혀 있다: 다른 감시가 켜는 중이거나 끝나는 중이거나 5분 대기 중이다
            if wake_waiting(data_dir):  # 5분 대기 중이면 깨운다: 기다리던 감시가 바로 다시 켠다
                log_note(data_dir, "[켜기]로 기다리던 감시를 깨웠다")
                return CLAIM_WOKE if a.detached else wait_woken(cfg, data_dir, t_wake)
            log_note(data_dir, f"다른 감시가 켜는 중이거나 끝나는 중이라 감시를 하나 더 켜지 않는다(pid {os.getpid()})")
            print("이미 켜는 중이거나 끝나는 중이다.", flush=True)
            return CLAIM_REFUSED
        pidfile = data_dir / PIDFILE
    try:
        for desc, cmd, extra, background in steps[:-1]:
            if detach and background:  # 터널은 분리 자식이 켠다
                continue
            print(f"[{desc}]", flush=True)
            if background:  # 터널은 계속 돈다. 죽으면 감시 스레드가 다시 켠다(A100)
                def start_tunnel(cmd=cmd, extra=extra):
                    rotate_log(data_dir / "tunnel.log")  # 터널이 파일을 쥐기 전에 돌린다(L3). 다시 켤 때마다 확인한다
                    with open(data_dir / "tunnel.log", "a", encoding="utf-8") as log:  # 터널 기록은 길고 영어라 창 대신 파일로 보낸다
                        p = subprocess.Popen(cmd, env=child_env(cfg["room"], extra, connections(cfg)), stdout=log, stderr=subprocess.STDOUT, creationflags=flags)
                    (data_dir / TUNNEL_PID).write_text(str(p.pid), encoding="utf-8")  # 다시 켤 때마다 갱신한다: 감시가 죽어도 [끄기]가 이 터널을 찾는다
                    return p
                procs.append(start_tunnel())
                watchers.append(threading.Thread(target=watch_tunnel, args=(procs, len(procs) - 1, start_tunnel, cfg, data_dir, watch_stop), daemon=True))
                watchers[-1].start()
                print(f"  터널 기록: {data_dir / 'tunnel.log'}", flush=True)
                continue
            init = cmd[-2] == "--owner"  # 리더 만들기: 출력은 그대로 보이고, 로그인 토큰을 받아 첫 로그인을 자동으로 한다
            r = subprocess.run(cmd, env=child_env(cfg["room"], extra, connections(cfg)), **({"capture_output": True, "text": True, "encoding": "utf-8"} if init else {}))
            if init:
                out = getattr(r, "stdout", None) or ""
                print(out, end="", flush=True)
                print(getattr(r, "stderr", None) or "", end="", file=sys.stderr)
                m = re.search(r"로그인 토큰 \(다시 볼 수 없다\): (\S+)", out)
                owner_tok = m.group(1) if m else None
            if r.returncode:
                raise SystemExit(f"실패: {desc}")
            if init:  # 리더를 만들었으면 기록한다. 다시 만들면 실패한다
                cfg["initialized"] = True
                cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        if not a.detached and cfg.get("login_ask") is None and os.name == "nt" and not paths.PORTABLE:  # 처음 켠 뒤 한 번만 묻는다. 포터블은 등록하지 못하므로 묻지 않는다
            cfg["login_ask"] = bool(confirm_login_ask(cfg["room"]) and set_login_ask(True, cfg["room"], home))
            cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        if detach:
            child = paths.self_cmd("start", "--room", cfg["room"], "--home", str(home), "--no-browser", "--detached")
            t0 = time.time()
            pr = spawn_detached(child, data_dir, cfg["room"], connections(cfg))
            for _ in range(30):  # 최대 15초: 자식이 곧 죽는지 본다(#123 결함 2). 포트가 열리면 바로 끝낸다
                if pr.poll() is not None or port_busy(room_port(cfg)):
                    break
                time.sleep(0.5)
            if (rc := pr.poll()) == CLAIM_REFUSED:
                raise SystemExit("이미 켜는 중이거나 끝나는 중이다. 잠시 뒤 다시 누른다")
            if rc == CLAIM_WOKE:  # 대기 중이던 감시가 다시 켜는 중이다: 포트가 열린 뒤에만 켰다고 한다
                return wait_woken(cfg, data_dir, t0)
            if rc == STORAGE_LOST:
                raise SystemExit(storage_problem(cfg, data_dir) or "저장 위치를 잃어 켜지 못했다")
            if rc:
                raise SystemExit(f"프로젝트를 켜지 못했다(종료 코드 {rc}). " + last_log_line(data_dir, t0))
            print("프로젝트를 백그라운드로 켰다. 끄려면 앱의 [끄기] 또는 start --stop. 이 창은 닫아도 된다.", flush=True)
            if not a.no_browser:
                open_browser(cfg, owner_tok)
            return 0
        desc, cmd, extra, _ = steps[-1]
        (data_dir / CLOSE_REQ).unlink(missing_ok=True)  # 옛 요청이 이번 서버의 종료와 섞이지 않게
        (data_dir / STOP_REQ).unlink(missing_ok=True)
        rotate_log(data_dir / "server.log")
        log_note(data_dir, f"감시 시작 pid={os.getpid()} 부모={os.getppid()}")
        awake = keep_awake(True)
        if lid_sleeps():
            print(LID_MSG, flush=True)
            log_note(data_dir, LID_MSG)  # 분리 실행이면 창이 없다: 꺼짐 원인을 찾을 때 기록으로 본다
        if cfg.get("server") and cfg.get("room_code"):
            threading.Thread(target=keep_alive, args=(cfg, sec["host"], threading.Event()), daemon=True).start()
            print(f"프로젝트 코드: {cfg['room_code']}   입구: https://{cfg['server']}   (팀원에게 전달한다)", flush=True)
        print(f"[{desc}] {public_url(cfg)}/ui  (끝내려면 Ctrl+C)" + ("  잠자기를 막는 중" if awake else ""), flush=True)
        if not a.no_browser:
            threading.Thread(target=open_browser, args=(cfg, owner_tok), daemon=True).start()
        env = {**child_env(cfg["room"], extra, connections(cfg)), "ROOM_CLOSE_FILE": str(data_dir / CLOSE_REQ)}  # 서버가 리더의 "프로젝트 닫기"를 받으면 이 표지를 쓴다
        holder = [None]  # 실행 중인 서버(call_server가 채운다). 30초 감시가 저장 위치를 잃으면 이 서버를 끈다
        watchers.append(threading.Thread(target=watch_storage, args=(lambda: storage_problem(cfg, data_dir), holder, data_dir, watch_stop), daemon=True))
        watchers[-1].start()
        rc = run_with_restart(lambda: call_server(cmd, env, data_dir, flags, a.detached, holder), data_dir,
                              check=lambda: storage_problem(cfg, data_dir), wait_long=lambda s: wait_or_wake(data_dir, s))
        if by := pending_close(data_dir):  # 리더가 "프로젝트 닫기"를 눌렀다(종료 코드는 보지 않는다: 신호로 죽은 서버도 3을 낸다)
            if cfg.get("room_code") and sec.get("host"):
                log_note(data_dir, f"프로젝트 닫기 요청({by}). 서버 종료 코드 {rc}. 입구의 프로젝트를 닫는다")
                close_room(cfg, sec["host"], cfg_path)
                return 0
            log_note(data_dir, f"프로젝트 닫기 요청({by}). 입구에 등록된 프로젝트가 없어 프로젝트 서버만 끝낸다")
            (data_dir / CLOSE_REQ).unlink(missing_ok=True)
            return 0  # 이 PC 안에서만 쓰는 프로젝트(서버장 없음): 리더가 눌렀으니 의도한 종료다
        (data_dir / CLOSE_REQ).unlink(missing_ok=True)  # 닫지 않은 종료에서는 오래된 표지도 남기지 않는다
        if rc == STORAGE_LOST:  # 이유는 run_with_restart가 기록했다. describe_exit는 6을 모른다
            print(storage_problem(cfg, data_dir) or "저장 위치를 잃어 서버를 멈췄다", file=sys.stderr)
            return rc
        log_note(data_dir, describe_exit(rc))
        return rc
    except KeyboardInterrupt:
        return 0
    finally:
        keep_awake(False)
        watch_stop.set()
        for w in watchers:
            w.join(timeout=30)  # 자기 확인 중(최대 20초)이면 끝나기를 기다린다. 끝낸 터널을 다시 켜지 않게
        for pr in procs:
            pr.terminate()
        if pidfile and pidfile.exists() and pidfile.read_text(encoding="utf-8").strip() == str(os.getpid()):
            pidfile.unlink()
            (data_dir / TUNNEL_PID).unlink(missing_ok=True)  # 터널은 위에서 끝냈다. 감시의 pid 파일과 같이 지운다


if __name__ == "__main__":
    sys.exit(main())
