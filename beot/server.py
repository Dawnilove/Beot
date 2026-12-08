"""프로젝트 MCP 서버. Streamable HTTP + 사람별 Bearer 토큰.

서버 PC에서 (관리자 CLI는 DB 파일을 가진 사람 = 관리자라는 전제):
  python -m beot server init --owner alice          # 로그인 토큰을 1회 출력한다
  python -m beot server add-member bob --role member
  python -m beot server serve --host 0.0.0.0 --port 8765
"""
import argparse
import asyncio
import base64
import faulthandler
import ipaddress
import signal
import sys
import traceback
import json
import re
import os
import socket
import sqlite3
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path

import uvicorn
from mcp import types as mcp_types
from mcp.server.fastmcp import Context, FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.responses import JSONResponse, RedirectResponse, Response, StreamingResponse

from . import connect
from .github_client import GitHub
from .local_client import GitError, Local, MAX_FILE_BYTES
from .plan import PLAN_FILES, PLAN_SOURCE
from .room import HUMAN_VIA, MAIN_CHANNEL, PLAN_PATHS, PW_CONFIRM_ACTS, HumanOnly, Room, RoomError, StaleConflict, mcp_info, need_human, protected_files
from .untrusted import as_data

DB = os.environ.get("ROOM_DB", "room.db")
CONNECTIONS, CONNECT_REJECTED = connect.load(os.environ.pop("ROOM_CONNECTIONS", ""))  # pop: 자식 프로세스(git 등)가 연결 토큰을 물려받지 않게
PUBLIC_URL = os.environ.get("ROOM_PUBLIC_URL", "").rstrip("/")  # 팀원이 쓰는 프로젝트 주소 (초대 코드용). 예: https://서버.ts.net
PROJECT = os.environ.get("ROOM_PROJECT", "")  # 팀원 PC의 폴더 이름. 공개 정보(비밀이 아니다)
ENTRY = {"server": os.environ.get("ROOM_ENTRY", ""), "code": os.environ.get("ROOM_CODE", "")}  # 서버장 입구와 프로젝트 코드(start.py가 정한다). 초대 안내문에 쓴다
GIT_URL = os.environ.get("ROOM_GIT_URL", "").rstrip("/")  # 팀원이 쓰는 git 주소 (초대 코드용). 예: https://서버.ts.net:8443
from . import paths
HERE = str(paths.RES)  # 묶인 읽기 전용 파일(ui/, VERSION)의 위치
try:
    VERSION = open(os.path.join(HERE, "VERSION"), encoding="utf-8").read().strip()
except OSError:
    VERSION = "unknown"
# git 방식: github(공개 저장소) 또는 local(리더 PC의 bare git). 없으면 git 연동 없이 동작한다.
GIT_PROVIDER = os.environ.get("ROOM_GIT", "").lower()
GITHUB_REPO = os.environ.get("ROOM_GITHUB_REPO", "")  # 소유자/이름
GITHUB_TOKEN = os.environ.get("ROOM_GITHUB_TOKEN", "")  # 세밀한 개인 액세스 토큰(저장소 하나). 환경 변수로만 둔다
if GIT_PROVIDER not in ("", "github", "local"):
    raise SystemExit("ROOM_GIT는 github 또는 local이어야 한다")
FILES_DIR = os.environ.get("ROOM_FILES", os.path.join(os.path.dirname(os.path.abspath(DB)), "files"))  # local 방식: 원본 저장소(origin.git)가 있는 폴더
if GIT_PROVIDER == "local":
    # 제출 기록은 FILES_DIR 밖에 둔다. git이 내보내는 폴더 안에 두지 않는다
    git = Local(FILES_DIR, os.path.join(os.path.dirname(FILES_DIR), "files_state.json"))
    GIT_URL_DEFAULT = PUBLIC_URL + "/git"
elif GIT_PROVIDER == "github":
    if not (GITHUB_REPO and GITHUB_TOKEN):
        raise SystemExit("ROOM_GIT=github이면 ROOM_GITHUB_REPO(소유자/이름)와 ROOM_GITHUB_TOKEN이 필요하다")
    git = GitHub(GITHUB_REPO, GITHUB_TOKEN, os.environ.get("ROOM_GITHUB_API", "https://api.github.com"))
    GIT_URL_DEFAULT = "https://github.com"
else:
    git = None
    GIT_URL_DEFAULT = ""
GIT_REPO = {"github": GITHUB_REPO, "local": "room/origin"}.get(GIT_PROVIDER, "")  # local: 주소는 {git_url}/room/origin.git  # 초대 정보에 담는 저장소 이름
GIT_URL = GIT_URL or GIT_URL_DEFAULT  # GitHub 방식의 기본 git 주소는 https://github.com
TUNNEL = os.environ.get("ROOM_TUNNEL") == "1"  # 터널(Cloudflare 등) 뒤에서 운영: 접속자 IP를 터널이 붙인 헤더에서 읽는다
REAL_IP_HEADER = os.environ.get("ROOM_REAL_IP_HEADER", "cf-connecting-ip").lower()
_host_ok = {}  # 리더 열쇠 해시 → 확인이 유효한 시각


def host_check(tok):
    """입구(서버장)의 리더 열쇠가 이 프로젝트의 리더인지 서버장 Worker에 묻는다. 맞으면 10분 동안 다시 묻지 않는다.
    shortcut: 요청을 처리하는 중에 최대 10초 기다린다(첫 로그인 한 번). 사용자가 많아지면 비동기로 바꾼다."""
    import hashlib
    import urllib.request
    h = hashlib.sha256(tok.encode()).hexdigest()
    if _host_ok.get(h, 0) > time.time():
        return True
    req = urllib.request.Request(f"https://{ENTRY['server']}/api/rooms/{ENTRY['code']}/owner",
                                 headers={"Authorization": "Bearer " + tok, "User-Agent": f"beot-room/{VERSION}"})
    try:
        ok = urllib.request.urlopen(req, timeout=10).status == 200
    except Exception:  # 서버장이 거부(401·404)했거나 닿지 않으면 리더로 들이지 않는다
        ok = False
    if ok:
        _host_ok[h] = time.time() + 600
    return ok


room = Room(DB, stale_hours=float(os.environ.get("ROOM_STALE_HOURS", "2")), git=git, must_exist=os.environ.get("ROOM_DB_EXISTING") == "1")  # 감시가 initialized 프로젝트에 넣는다: room.db가 없으면 새로 만들지 않고 멈춘다(G1 2겹)
if ENTRY["server"] and ENTRY["code"]:
    room.host_check = host_check
if os.environ.get("ROOM_WEBHOOK_URL"):  # 옛 설정이 남아 있어도 서버는 정상으로 켠다
    print("주의: ROOM_WEBHOOK_URL은 더 이상 쓰지 않는다(Discord 알림 제거)", flush=True)


# Host 허용 목록(DNS rebinding 방어). 서버 주소를 쓰려면 예: ROOM_ALLOWED_HOSTS="192.168.0.10:*,127.0.0.1:*"
def _default_hosts():
    """env가 없으면 이 PC의 이름과 IPv4 주소를 허용한다(DNS rebinding 방어는 '남의 도메인 이름'을 막는 것이라 안전하다)."""
    names = ["127.0.0.1", "localhost", socket.gethostname()]
    try:
        names += socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        pass
    return ",".join(f"{n},{n}:*" for n in dict.fromkeys(names))  # 포트 없는 Host(HTTPS 443)도 허용한다


ALLOWED_HOSTS = [h.strip() for h in os.environ.get("ROOM_ALLOWED_HOSTS", _default_hosts()).split(",")]
mcp = FastMCP("team-room", stateless_http=True, transport_security=TransportSecuritySettings(
    enable_dns_rebinding_protection=True, allowed_hosts=ALLOWED_HOSTS,
    allowed_origins=[f"http://{h}" for h in ALLOWED_HOSTS]))
TOKEN_DAYS = int(os.environ.get("ROOM_TOKEN_DAYS", "30"))  # 팀원 프로젝트 토큰 기본 만료(일). 0이면 만료 없음
INVITE_HOURS = float(os.environ.get("ROOM_INVITE_HOURS", "24"))  # 초대 단어 코드가 유효한 시간


def _token(headers):
    auth = headers.get("authorization", "")
    return auth[7:] if auth.startswith("Bearer ") else ""


def _real_ip(client, headers):
    """접속자 주소. 터널 모드에서 로컬 연결(터널 프로그램)로 온 요청만 헤더를 믿는다. 헤더가 없으면 로컬 접속이다.
    헤더 값이 IP가 아니면 'invalid'로 돌려 같은 이름으로 실패 횟수가 쌓이게 한다."""
    if TUNNEL and client in ("127.0.0.1", "::1"):
        v = headers.get(REAL_IP_HEADER)
        if v is None:
            return client
        try:
            return str(ipaddress.ip_address(v.strip()))
        except ValueError:
            return "invalid"
    return client


def _src(req):
    return _real_ip(req.client.host if req.client else None, req.headers)


def _is_local(client, headers):
    """이 PC에서 직접 온 요청인가. 터널(cloudflared)과 Tailscale Serve는 늘 헤더를 붙이므로 헤더가 없는 loopback 연결만 로컬이다.
    로컬 요청은 잠금에서 뺀다: 바깥의 틀린 시도가 리더의 앱·프로젝트 화면을 잠그지 못하게 한다(설계 M0a-13).
    Tailscale 결합은 M3에서 없어졌지만 이 조건은 남긴다: 누가 tailscale serve를 계속 쓰면 바깥 요청이 로컬로 보인다."""
    return client in ("127.0.0.1", "::1") and REAL_IP_HEADER not in headers and "tailscale-user-login" not in headers


def _local(req):
    return _is_local(req.client.host if req.client else None, req.headers)


def check_tunnel(host):
    """터널 모드의 시작 조건. 어기면 보호가 무너지므로 시작하지 않는다."""
    if host not in ("127.0.0.1", "::1", "localhost"):
        raise SystemExit("ROOM_TUNNEL=1이면 --host는 127.0.0.1이어야 한다(터널 프로그램만 이 프로젝트 서버에 연결하게 한다)")


def check_binds(env, bound):
    """M3에서 없앤 결합(A8)을 쓰던 프로젝트면 시작하지 않는다. 결합 없이 켜지면 리더가 기대한 보호가 말없이 사라진다.
    env: 환경 변수, bound: 결합 값이 남은 멤버 이름(room.bound_members)."""
    if env.get("ROOM_BIND_IP") == "1" or env.get("ROOM_REQUIRE_TS") == "1":
        raise SystemExit("LAN IP 제한 설정과 Tailscale 제한 설정은 M3부터 없다. 터널로 연결한다. 환경 변수 ROOM_BIND_IP · ROOM_REQUIRE_TS를 지우고 다시 켠다.")
    if bound:  # 관리 명령은 ROOM_DB로 프로젝트를 고른다. 앱이 켠 프로젝트는 room.db가 프로젝트 폴더 안에 있어 경로를 함께 알린다
        raise SystemExit(f"이 프로젝트는 멤버의 IP · Tailscale 제한 설정을 쓴다({', '.join(bound)}). M3부터 제한 설정이 없다. "
                         f"PowerShell에서 $env:ROOM_DB = \"{os.path.abspath(env.get('ROOM_DB', 'room.db'))}\"를 정하고 "
                         f"`{paths.cli('server', 'clear-binds')}`로 제한 설정 값을 지운 뒤 다시 켠다.")


SECTION_FNS = {"members_list", "search", "doc_read", "chat_post", "chat_read", "channel_list"}  # 추가 폴더 토큰(sc_)이 쓸 수 있는 도구. 그 밖은 모두 거부한다


def _section_guard(actor, name):
    if actor.get("section") and name not in SECTION_FNS:
        raise RoomError("추가 폴더 토큰은 채팅·보고만 할 수 있다. 일·문서·파일 도구는 기본 작업 폴더에서 쓴다")


BUSY = "서버가 다른 요청을 처리 중이다. 잠시 뒤 다시 시도한다"  # DB 잠금이 DB_TIMEOUT을 넘었다(M4 R-3). 다시 보내는 코드는 만들지 않는다: 부르는 쪽이 이 글을 읽는다


def _is_lock(e):
    return "locked" in str(e) or "busy" in str(e)


STATUS_KEY = "상태"


def _status(actor):
    """상태 줄(설계 G5-4). 상태 줄 때문에 도구가 실패하면 안 되어 DB 오류는 줄 없음으로 본다."""
    try:
        return room.status_line(actor)
    except (RoomError, sqlite3.Error):
        return None


def _run(actor, fn, *args, **kw):
    """MCP 도구(_call)와 REST /api/call이 함께 쓰는 실행 입구: 추가 폴더 토큰 검사를 한 곳에서 한다(REST 우회를 막는다)."""
    _section_guard(actor, getattr(fn, "__name__", ""))
    with ROOM_LOCK:
        return fn(actor, *args, **kw)


# V3 검토 반영: 프로젝트 동작은 한 번에 하나만 돈다. V3 전에는 이벤트 루프가 이것을 보장했다. Room에는 "읽고 나서 쓰기"(task_claim의 상태 확인 뒤 UPDATE,
# 재설정 · 초대 코드 1번 쓰기)가 있어 스레드에서 겹치면 둘 다 성공한다. 이 잠금은 루프 밖(스레드)에서 기다리므로 push · 대기 요청은 막지 않는다
ROOM_LOCK = threading.RLock()


def _call(ctx: Context, fn, *args, each=None, **kw):
    """토큰 -> 행위자. 규칙 위반은 에이전트가 읽을 오류 문장으로 돌려준다.
    결과가 dict이면 상태 줄 열쇠를 더한다. each(항목마다 거치는 함수)를 준 목록 도구는 끝에 상태 줄 항목을 더한다.
    seq를 커서로 쓰는 목록(chat_read · events_since · task_thread)은 each를 주지 않는다: seq 없는 항목이 커서를 깨지 않게 한다."""
    try:
        actor = _actor(ctx.request_context.request)
        r = _run(actor, fn, *args, **kw)
        if each is not None:
            r = [each(x) for x in r]
        if (each is not None or isinstance(r, dict) and STATUS_KEY not in r and fn != room.briefing) and (line := _status(actor)):  # briefing은 같은 값을 이미 준다
            r = [*r, {STATUS_KEY: line}] if each is not None else {**r, STATUS_KEY: line}
        return r
    except RoomError as e:
        raise ValueError(str(e))
    except sqlite3.OperationalError as e:
        if _is_lock(e):
            raise ValueError(BUSY) from e
        raise


@mcp.tool()
def docbox_put(ctx: Context, path: str, content: str):
    """내 문서함(문서함/<내 이름>/<path>)에 정리 문서 같은 글 파일을 승인 없이 올린다(UTF-8 글, 50MB 이하, 같은 이름은 덮어쓴다).
    다른 사람의 폴더와 에이전트 설정 파일은 거부한다. 작업 결과(코드 변경)는 이 도구가 아니라 task_submit으로 제출한다. 비밀값은 올리지 않는다."""
    try:
        me = _actor(ctx.request_context.request)
        room._need(me, "owner", "member")
        _need_local()
        sec = me.get("section")
        if sec:  # 추가 폴더 토큰: docs 모드만, 경로는 문서함/<이름>/<섹션>/ 아래로 고정, 비밀 파일 이름은 거부
            if sec["mode"] != "docs":
                raise RoomError("이 추가 폴더는 보고 전용이라 문서를 올릴 수 없다")
            if re.search(r"(^|/)(\.env[^/]*|\.git|id_(rsa|ed25519|ecdsa)|credentials\.json|\.mcp\.json)(/|$)|\.(pem|key|p12|pfx)$", path.strip("/")):
                raise RoomError("비밀 파일로 보이는 이름은 올리지 않는다")
            path = f"{sec['name']}/{path.strip('/')}"
        rel = git._rel(f"{DOCBOX}/{me['name']}/{path.strip('/')}")
        data = content.encode("utf-8")
        if len(data) > MAX_FILE_BYTES:
            raise GitError("파일 하나는 50MB 이하여야 한다")
        _docbox_put(me, rel, data)
        return {"saved": rel, "size": len(data)}
    except (RoomError, GitError) as e:
        raise ValueError(str(e))


DATA_KEYS = ("text", "note", "summary", "reason", "tail", "cmd", "snippet", "conclusion", "files_read", "checks", "risks", "look", "msg", "peer_ask", "done_how", "scope", "body")  # msg: 계획서 오류(작성자의 글이 들어간다)  # 사람 · 에이전트가 쓴 글 칸. MCP로 에이전트에게 줄 때만 감싼다(화면 · REST는 그대로)
DATA_LISTS = ("options", "risky", "files", "files_preview", "conflict")  # 원소가 남의 글인 목록: decide의 선택지, 제출자가 정한 파일 이름(보안 검토 1)


def _wrap(d, who, via=None):
    """d의 글 칸을 출처와 데이터 표식으로 감싼다(A10). 사본을 돌려준다."""
    return {k: as_data(v, who, via) if k in DATA_KEYS and isinstance(v, str) and v
            else [as_data(o, who, via) if isinstance(o, str) else o for o in v] if k in DATA_LISTS and isinstance(v, list) else v for k, v in d.items()}


def _task_wrap(t):
    d = t.get("decided")  # 요청 D: 승인 · 반려 사유는 사람이 쓴 글이다
    return {**_wrap(t, f"일 {t['id']}"), **({"decided": _wrap(d, d["by"])} if d else {})}


def _review_wrap(r):
    f = r.get("first")
    return {**_wrap(r, r["assignee"]), "checks": [_wrap(c, r["assignee"]) for c in r["checks"]],
            "first": {**f, "report": _wrap(f["report"], f["by"])} if f else None}  # 1차 보고도 리더 에이전트가 쓴 글이다


def _chat_wrap(m):
    return _wrap(m, m["actor"])


def _event_wrap(e):  # events_since · 대기 응답의 data는 JSON 문자열이다
    return {**e, "data": json.dumps(_wrap(json.loads(e["data"]), e["actor"], e["via"]), ensure_ascii=False)}


def _thread_wrap(e):  # task_thread의 data는 dict다
    return {**e, "data": _wrap(e["data"], e["actor"], e["via"])}


def _attach_wrap(a):  # 첨부 이름은 붙인 사람이 정한 글이다(보안 검토 3)
    return {**a, "name": as_data(a["name"], a.get("added_by") or "?")}


def _activity_wrap(e):  # activity의 data는 dict다(task_thread와 같다)
    return {**e, "data": _wrap(e["data"], e["actor"], e["via"])}


def _weekly_view(r):  # 반려 사유 · 주간 요약 글은 남의 글이 섞인다
    return {**r, "rejected": [_wrap(x, f"일 {x['id']}") for x in r["rejected"]], "markdown": as_data(r["markdown"], "주간 요약(일 제목 · 반려 사유 포함)")}


def _search_view(r):
    return {**r, "tasks": [_task_wrap(t) for t in r["tasks"]], "chats": [_chat_wrap(c) for c in r["chats"]],
            **({"notes": [_wrap(n, n["actor"]) for n in r["notes"]]} if "notes" in r else {})}


def _briefing_view(r):
    return {**r, "tasks": [_task_wrap(t) for t in r["tasks"]], "asks": [_chat_wrap(a) for a in r["asks"]]}


def _brief_view(r):  # 결정 답 글은 남의 글이다. 일 제목은 다른 목록처럼 감싸지 않는다
    return {**r, "decided": [_wrap(x, x["by"]) for x in r["decided"]], "stuck": [_wrap(x, x["by"]) if x.get("kind") == "stuck" else x for x in r["stuck"]]}  # 막힘 보고 글(S17b 3.5). agent_off의 text는 서버 고정 문구다


def _diff_wrap(r):
    who = f"{r['assignee']} · 제출 #{r['task']}"
    return {**r, "files": [{**f, "name": as_data(f["name"], who), **({"old": as_data(f["old"], who)} if f.get("old") else {}),
                            **({"patch": as_data(f["patch"], who)} if f.get("patch") else {}),
                            **({"hunks": [{**h, "header": as_data(h["header"], who)} if h.get("header") else h for h in f["hunks"]]} if "hunks" in f else {})}
                           for f in r["files"]]}  # 파일 이름 · hunk 헤더도 제출자가 정한 글이다


# REST(/api/call)로 사람 세션이 아닌 토큰이 읽을 때 MCP와 같은 범위의 남의 글을 표식으로 감싼다(통합 검토 지적 9, 사용자 결정 2026-11-16 "REST에도 표식").
# 사람 세션(화면)은 원문 그대로다. 새 읽기 도구를 MCP에서 감싸면 여기에도 더한다
REST_VIEWS = {"task_list": lambda r: [_task_wrap(t) for t in r], "my_tasks": lambda r: [_task_wrap(t) for t in r],
              "review_list": lambda r: [_review_wrap(x) for x in r], "chat_read": lambda r: [_chat_wrap(m) for m in r],
              "mentions": lambda r: [_chat_wrap(m) for m in r],
              "events_since": lambda r: [_event_wrap(e) for e in r], "task_thread": lambda r: [_thread_wrap(e) for e in r],
              "search": _search_view, "briefing": _briefing_view, "room_brief": _brief_view, "review_diff": _diff_wrap,
              "decides_for": lambda r: [{**_chat_wrap(m), **({"peer_answer": [_wrap(a, a["actor"]) for a in m["peer_answer"]]} if m.get("peer_answer") else {})} for m in r], "task_attachments": lambda r: [_attach_wrap(a) for a in r],
              "activity": lambda r: [_activity_wrap(e) for e in r], "weekly_report": _weekly_view}


def _rest_view(me, name, r):
    return REST_VIEWS[name](r) if name in REST_VIEWS and me.get("via") not in HUMAN_VIA else r


# --- 파일(원본 main). 큰 파일·이미지는 도구 대신 셸 명령 `beot file put|get`을 쓴다 ---
FILE_READ_MAX = 256 * 1024  # 대화에 싣는 글 파일의 한도


def _file_call(ctx, fn):
    try:
        me = _actor(ctx.request_context.request)
        room._need(me, "owner", "member")
        _section_guard(me, "")  # 파일 도구는 추가 폴더 토큰이 쓰지 못한다
        _need_local()
        return fn(me)
    except (RoomError, GitError) as e:
        raise ValueError(str(e))


@mcp.tool()
def files_list(ctx: Context):
    """프로젝트 원본(main)의 파일 목록(경로와 바이트)."""
    return _file_call(ctx, lambda me: [{"path": p, "size": n} for p, n in git.list_files()])


@mcp.tool()
def file_read(ctx: Context, path: str):
    """프로젝트 원본(main)의 글 파일을 읽는다(UTF-8, 256KB 이하). 이미지·큰 파일은 셸에서 `beot file get <경로>`로 받는다."""
    def go(me):
        data = _read_main(path)
        if len(data) > FILE_READ_MAX:
            raise GitError("256KB가 넘는다. 셸에서 `beot file get <경로>`로 받는다")
        try:
            return {"path": path, "content": data.decode("utf-8")}
        except UnicodeDecodeError:
            raise GitError("글 파일이 아니다. 셸에서 `beot file get <경로>`로 받는다")
    return _file_call(ctx, go)


@mcp.tool()
def file_delete(ctx: Context, path: str):
    """파일을 지운다(승인 없음). 팀원은 내 문서함(문서함/<내 이름>/) 아래만, 리더는 어디든 지운다."""
    def go(me):
        _docbox_check(me, git._rel(path))
        _no_plan_delete(git._rel(path))
        git.delete_file(path)
        _file_log(me, "file_delete", path=path)
        _main_changed()
        return {"deleted": path}
    return _file_call(ctx, go)


# 화면(UI)용 JSON API. MCP와 같은 규칙(room.py)을 부른다. 토큰·신원 검사는 Bearer 미들웨어와 같다.
# ⑨ 분리: 아래 모듈은 위의 이름을 server에서 가져간다. 시험 · API가 server.이름으로 쓰므로 다시 둔다
from .server_auth import (_invite_info, _issue, _member, _need_invite_setup, _small_json, api_login, api_logout,  # noqa: E402,F401
                          api_redeem, api_reset, api_ticket, api_ticket_new, ui_ticket, device_token_create, member_add, member_reinvite, member_revoke, my_token_new)
from .server_task import (briefing, my_tasks, plan_draft, plan_prompt, plan_propose, review_diff, review_diff_rest, review_diff_tool, review_first,  # noqa: E402,F401
                          review_list, task_assign, task_attach, task_attachments, task_claim, task_detach, task_list,
                          task_next, task_note, task_submit, task_thread)
from .server_chat import (activity, channel_create, channel_list, chat_post, chat_read, doc_read, events_since,  # noqa: E402,F401
                          members_list, room_search, weekly_report)


API = {n: getattr(room, n) for n in (
    "members_list", "search", "doc_read", "task_create", "task_edit", "task_due", "task_depend", "task_assign", "task_delete", "task_list", "my_tasks", "task_note", "task_attach", "task_detach", "task_attachments",
    "task_claim", "task_submit", "review_list", "review_decide", "events_since", "chat_post", "chat_read", "read_mark", "channel_list", "channel_create", "channel_delete", "activity", "weekly_report",
    "task_thread", "auth_fails", "member_ips", "agent_token_create", "agent_token_revoke", "agent_token_info", "section_token_create", "section_token_revoke", "section_list", "password_set", "reset_code_create", "member_rename", "agent_pause",
    "room_limits_get", "room_limits_set", "thread_chain", "room_pause_all", "briefing", "review_first", "decides_for", "input_stats", "plan_migrate", "plan_flag_clear", "plan_propose", "plan_prompt", "plan_draft", "room_brief", "task_next",
    "device_token_create", "device_token_revoke", "device_list", "wake_claim", "task_take", "agent_status", "agent_usage",
    "task_lend", "task_lend_return", "review_settings_set", "agent_final_grant", "review_final", "my_asks", "mentions")}  # agent_final_grant · review_final: 서버 에이전트의 최종 검토(MCP 도구 없음)  # review_settings_set: 1차 검토 모델 · 보호 경로(사람 세션의 리더만, MCP 도구 없음)  # task_lend*: 병목 임시 담당(사람 세션의 리더만, MCP 도구 없음)  # guide_*: 안내봇 사람 쪽(사람 세션만, MCP 도구 없음)  # decides_for · input_stats는 화면 첫 화면용(MCP 도구 없음)  # 브레이크는 화면용만(room_limits_set · room_pause_all은 사람 전용)
API.update(review_diff=review_diff_rest, member_delete=room.member_delete, member_review=room.member_set_review, member_add=member_add, member_reinvite=member_reinvite, member_revoke=member_revoke, my_token_new=my_token_new,
           device_token_create=device_token_create)  # 기기 토큰: 입장 정보 · local git 토큰을 더한다

# M3-3 (B3) + MCP Option A: 최소 권한 도구 노출 집합
MEMBER_TOOLS = frozenset({"my_tasks", "task_list", "task_claim", "task_next", "task_submit", "chat_read", "chat_post", "task_note",
                          "briefing", "room_brief", "task_thread", "events_since", "docbox_put", "files_list", "file_read", "doc_read", "plan_propose"})
REVIEW_TOOLS = frozenset({"review_list", "review_diff"})  # 검토 권한이 있는 팀원만
SECTION_TOOLS = {
    "report": frozenset({"members_list", "room_search", "doc_read", "chat_post", "chat_read", "channel_list"}),
    "docs": frozenset({"members_list", "room_search", "doc_read", "chat_post", "chat_read", "channel_list", "docbox_put"}),
}
VIEWER_TOOLS = frozenset({"members_list", "room_search", "doc_read", "events_since", "chat_read", "weekly_report",
                          "channel_list", "activity", "task_list", "task_thread", "task_attachments"})


def visible_tools(actor):
    """행위자에게 보일 도구 이름 집합. None이면 등록된 도구 전체."""
    sec = actor.get("section")
    if sec:
        return SECTION_TOOLS.get(sec.get("mode"), SECTION_TOOLS["report"])
    role = actor["role"]
    if role == "viewer":
        return VIEWER_TOOLS
    if role == "member":
        return MEMBER_TOOLS | REVIEW_TOOLS if actor.get("can_review") else MEMBER_TOOLS
    if role == "owner":
        if room.review_settings().get("agent") != "orca":
            return frozenset(t.name for t in mcp._tool_manager.list_tools()) - {"review_final"}
    return None


_list_all_tools = mcp._mcp_server.request_handlers[mcp_types.ListToolsRequest]


async def _list_tools(req):
    """목록만 거른다(숨김). 호출은 막지 않는다: REST /api/call로 우회되고, 숨긴 도구는 room이 역할로 이미 검사한다."""
    res = await _list_all_tools(req)  # 전체 목록이 서버의 _tool_cache를 채운다. 걸러 낸 목록이 채우면 다른 도구의 출력 검증이 빠진다
    try:
        actor = await asyncio.to_thread(_actor, mcp._mcp_server.request_context.request)
    except RoomError as e:
        raise ValueError(str(e))
    keep = visible_tools(actor)
    if keep is None:
        return res
    return mcp_types.ServerResult(mcp_types.ListToolsResult(tools=[t for t in res.root.tools if t.name in keep]))


mcp._mcp_server.request_handlers[mcp_types.ListToolsRequest] = _list_tools


ACTOR_KEY = "beot_actor"  # scope["state"] 안의 열쇠. uvicorn은 요청마다 state를 새로 복사하므로(0.54 h11_impl · httptools_impl) 요청 사이에 새지 않는다


def _actor(req):
    """미들웨어(Bearer)가 이 요청에서 이미 인증했으면 그 행위자를 쓴다(V1: 요청 하나에 인증 1번). 미들웨어를 거치지 않은 호출만 다시 인증한다."""
    actor = getattr(req, "scope", {}).get("state", {}).get(ACTOR_KEY)
    if actor is not None:
        return actor
    return room.auth(_token(req.headers), _src(req), _local(req), req.headers.get("user-agent"))


STARTED = datetime.now().isoformat(timespec="seconds")  # 이 서버가 켜진 시각(프로젝트 관리 화면)


LOG = os.path.join(os.path.dirname(os.path.abspath(DB)), "server.log")


def _stdout_is_log():
    try:
        a, b = os.fstat(sys.stdout.fileno()), os.stat(LOG)
        return a.st_ino == b.st_ino and a.st_dev == b.st_dev
    except (OSError, ValueError, AttributeError):  # 표준 출력이 없거나(창 없는 실행) 기록 파일이 아직 없다
        return False


def _log(msg):
    """한 줄을 표준 출력과 server.log에 남긴다. 창 없이 켠 프로젝트(start --background)는 표준 출력이 버려져서 종료 이유가 사라졌다.
    표준 출력이 이미 server.log(start --detached)면 두 번 쓰지 않는다."""
    line = f"[{datetime.now().isoformat(timespec='seconds')}] {msg}"
    print(line, flush=True)
    if not _stdout_is_log():
        try:
            with open(LOG, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass


_crash_file = None  # faulthandler가 쓰는 동안 열려 있어야 한다


def _watch_crashes():
    """꺼짐 원인을 남기는 안전망 3가지.
    1) 네이티브 충돌(파이썬 밖에서 죽음)은 스택을 server.log에 쓴다  2) 백그라운드 스레드의 처리 안 된 오류를 기록한다
    3) 종료 신호(SIGTERM·Ctrl+Break)는 uvicorn이 정리한 뒤 신호를 다시 보내서 프로세스가 finally 없이 죽는다(실측: Windows 종료 코드 3).
       종료 코드 3은 start.py가 '프로젝트 닫기'로 읽으므로, 신호를 SystemExit(128+신호)로 바꿔서 이유를 남기고 3과 겹치지 않게 한다."""
    global _crash_file
    try:
        _crash_file = open(LOG, "a", encoding="utf-8")
        faulthandler.enable(file=_crash_file)
    except (OSError, ValueError, RuntimeError):
        pass
    threading.excepthook = lambda a: _log(f"스레드 오류 {getattr(a.thread, 'name', '?')}: {a.exc_type.__name__}: {a.exc_value}\n" + "".join(traceback.format_tb(a.exc_traceback)).rstrip())

    def on_signal(sig, _frame):
        raise SystemExit(128 + sig)
    for name in ("SIGTERM", "SIGBREAK"):  # SIGBREAK는 Windows에만 있다
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), on_signal)


def _why(e):
    """main()이 끝난 이유 한 줄(예외가 없으면 uvicorn이 스스로 돌아온 것)."""
    if e is None:
        return "uvicorn이 스스로 끝났다(오류 없음)"
    if isinstance(e, KeyboardInterrupt):
        return "Ctrl+C로 종료"
    if isinstance(e, SystemExit):
        c = e.code if isinstance(e.code, int) else 1
        return f"종료 신호로 종료(신호 {c - 128})" if c > 128 else f"종료 코드 {e.code}"
    return f"오류로 종료: {type(e).__name__}: {e}\n" + "".join(traceback.format_exception(e)).rstrip()


def _exit_later(code):
    """응답을 보낸 뒤 서버를 끝낸다. 0 = 끄기, 3 = 프로젝트 닫기. 켠 쪽(start.py)은 종료 코드가 아니라 room_close가 쓴 표지(ROOM_CLOSE_FILE)로 닫기를 안다."""
    def bye():
        _log(f"서버 종료 pid={os.getpid()} 리더가 화면에서 {'프로젝트 닫기' if code == 3 else '끄기'}를 눌렀다")
        os._exit(code)
    threading.Timer(1.0, bye).start()


def _main_watch():
    """main의 새 커밋을 계획서에 맞춘다(M6 결정 9). 실패는 기록만 한다."""
    try:
        room.main_watch()
    except Exception as e:
        _log(f"계획서 감시 실패: {str(e)[:120]}")


def _outside_merge_watch():
    """프로젝트 밖에서 병합된 일반 일의 제출을 승인으로 맞춘다(S12). 바꾼 게 있으면 남은 제출의 충돌 예상을 다시 본다."""
    try:
        if room.outside_merge_check():
            _main_changed()
    except Exception as e:
        _log(f"밖 병합 감시 실패: {str(e)[:120]}")


def _watch_loop():
    """1시간마다 main의 계획서를 맞추고(M6 결정 9) 밖에서 병합된 제출을 찾는다(S12). 마감 알림을 꺼도(ROOM_DUE_NOTICE=0) 돈다. 첫 번은 켤 때 바로 한다."""
    while True:
        _main_watch()
        _outside_merge_watch()
        time.sleep(3600)


def _due_loop():
    time.sleep(60)
    while True:
        try:
            room.due_check()
        except Exception as e:  # 알림 실패가 프로젝트를 멈추지 않게 한다
            _log(f"마감 알림 실패: {str(e)[:120]}")
        try:
            room.stale_check()
        except Exception as e:
            _log(f"방치 알림 실패: {str(e)[:120]}")
        _main_changed()  # 프로젝트 밖(GitHub 화면)의 병합과 GitHub이 아직 계산 중이던(null) 제출을 따라잡는다
        time.sleep(3600)


def server_stop(me):
    need_human(me)
    r = room.server_stop(me)
    _exit_later(0)
    return r


def room_close(me):
    need_human(me)
    r = room.server_stop(me, close=True)  # 리더가 아니면 위에서 막힌다. 아래 표지는 리더가 눌렀을 때만 생긴다
    if f := os.environ.get("ROOM_CLOSE_FILE"):  # 켠 쪽(start.py)이 정한 경로. 종료 코드 3은 신호로 죽어도 나와서 닫기 표지로 못 쓴다
        try:
            Path(f).write_text(json.dumps({"ts": time.time(), "by": "server"}), encoding="utf-8")
        except OSError as e:
            _log(f"프로젝트 닫기 표지를 쓰지 못했다: {e}")
    _exit_later(3)
    return r


API.update(server_stop=server_stop, room_close=room_close)  # 화면 전용(리더). MCP 도구로는 열지 않는다

def _state_etag(me):
    """Weak ETag: W/"<max_seq>:<writes>:<minute_bucket>:<role_flags>:<data_version>"."""
    max_seq, dv_sig = room.state_stamp(me)
    minute_bucket = int(room.now().timestamp() // 60)
    role_flags = f"{me['name']}.{me['role']}.{me.get('via') or ''}.{int(bool(me.get('can_review')))}.{int(bool(me.get('can_review_protected')))}"
    return f'W/"{max_seq}:{room.writes}:{minute_bucket}:{role_flags}:{dv_sig}"'


def _etag_match(inm, etag):
    if not inm:
        return False
    want = etag[2:] if etag.startswith("W/") else etag
    for part in inm.split(","):
        tok = part.strip()
        if not tok:
            continue
        if tok == "*" or tok == etag or (tok[2:] if tok.startswith("W/") else tok) == want:
            return True
    return False


@mcp.custom_route("/api/state", methods=["GET"])
async def api_state(req):
    """화면이 한 번에 읽는 상태. 리더·검토자가 아니면 검토 목록은 비운다. Weak ETag 일치 시 304 Not Modified."""
    try:
        me = _actor(req)
    except RoomError as e:
        return JSONResponse({"error": str(e)}, status_code=401)
    inm = req.headers.get("if-none-match", "")

    def go():
        etag = _state_etag(me)
        if _etag_match(inm, etag):
            return etag, None
        return etag, _state(me)

    try:
        etag, body = await asyncio.to_thread(go)  # V3: DB 여러 번 · GitHub(review_list) · 최신 판 HTTP를 루프 밖에서 한다
    except RoomError as e:
        return JSONResponse({"error": str(e)}, status_code=401)
    hdrs = {"ETag": etag, "Cache-Control": "no-store"}
    if body is None:
        return Response(status_code=304, headers=hdrs)
    return JSONResponse(body, headers=hdrs)


BIND = {"host": "127.0.0.1", "port": 8765, "lan": None}  # serve가 채운다. 태블릿 QR 주소에만 쓴다


def _lan_ip():
    """이 PC의 같은 네트워크 IPv4. UDP connect는 패킷을 보내지 않고 나가는 길(인터페이스)만 고른다."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
    except OSError:
        return None


def tablet_url(tunnel, public_url, host, port, lan_ip):
    """태블릿이 여는 프로젝트 화면 주소(로그인 정보 없음). 공개 터널 주소가 먼저, 없으면 같은 네트워크 주소. 이 PC 안에서만 열려 있으면 None."""
    if tunnel and public_url:
        return public_url + "/ui"
    if host in ("127.0.0.1", "::1", "localhost"):
        return None
    ip = lan_ip if host in ("0.0.0.0", "::") else host
    if not ip:
        return None
    return f"http://[{ip}]:{port}/ui" if ":" in ip else f"http://{ip}:{port}/ui"


def _state(me):  # 5초마다 불린다: 화면이 쓰는 칸만 계산한다(설계 D5). 채널 · 결정 요청 · 단계 수는 화면이 보기를 열 때 call로 읽는다
    return {
            "me": {"name": me["name"], "role": me["role"], "via": me["via"], "can_review": me["can_review"], "can_review_protected": me["can_review_protected"]}, "members": room.members_list(me), "agents": room.agent_list(me), "sections": room.section_list(me), "devices": room.device_list(me), "usage": room.usage_list(me),
            "tasks": _rest_view(me, "task_list", room.task_list(me)), "my_tasks": _rest_view(me, "my_tasks", room.my_tasks(me)), "limits": room.room_limits_get(me), "review_settings": room.review_settings_get(me),
            "reviews": _rest_view(me, "review_list", room.review_list(me, meta=False) if me["can_review"] and me["role"] != "viewer" else []), "chat": _rest_view(me, "chat_read", room.chat_read(me)),
            "git": {"provider": GIT_PROVIDER or None, "repo": GIT_REPO if GIT_PROVIDER == "github" else None}, "plan_migrated": room.migrated(), "version": VERSION, "started": STARTED if me["role"] == "owner" else None, "tunnel": TUNNEL,
            "latest": (lambda v: v if v and newer(v, VERSION) else None)(latest_version() if me["role"] == "owner" else None),
            "entry": ENTRY if ENTRY["server"] and ENTRY["code"] else None,
            "tablet_url": tablet_url(TUNNEL, PUBLIC_URL, BIND["host"], BIND["port"], BIND["lan"]),
            "connections": [{"name": n, "title": c["title"], "start": c["start"]} for n, c in CONNECTIONS.items()],
            "mention_seq": next((m["seq"] for m in room.mentions(me, limit=1)), 0)}  # 나를 부른 글 중 가장 큰 seq. 화면이 바뀔 때만 mentions를 부른다(U-11)


_connect_last = {}  # 연결 이름 -> 마지막으로 남긴 로그 글. 꺼진 연결을 5초마다 부르면 같은 줄이 하루 약 1만 7천 줄 쌓인다


def _connect_log(name, log):
    if log is None:
        _connect_last.pop(name, None)
    elif _connect_last.get(name) != log:
        _connect_last[name] = log
        _log(f"연결 {name}: {log}")


@mcp.custom_route("/api/connect/{name}/{rest:path}", methods=["GET"])
async def api_connect(req):
    """[모든 구성원] 방장이 등록한 연결의 페이지(beot.view/1)를 중계한다. GET만(HEAD는 Starlette가 더한다). 쿼리는 버린다."""
    try:
        _actor(req)
    except RoomError as e:
        return JSONResponse({"error": str(e)}, status_code=401)
    name, rest = req.path_params["name"], req.path_params["rest"]
    conn = CONNECTIONS.get(name)
    if not conn:
        return JSONResponse({"error": "연결이 없다"}, status_code=404)
    if not connect.check_path(rest):
        return JSONResponse({"error": connect.NOT_FOUND}, status_code=404)
    if not connect.try_acquire():
        return JSONResponse({"error": "잠시 뒤 다시 읽는다"}, status_code=503)
    status, body, log = await asyncio.to_thread(connect.relay, conn, rest)
    _connect_log(name, log)
    return Response(body, status_code=status, media_type="application/json; charset=utf-8",
                    headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


WAIT_MAX = 25      # 초. Cloudflare 프록시 한도(약 100초)보다 훨씬 짧게
WAIT_POLL = 0.5    # 초. 새 사건 확인 간격(별도 알림 장치 없이 단순하게)
WAIT_RECHECK = 10  # 이 프로세스의 쓰기가 없어도 이만큼 깨어날 때마다 DB를 한 번 묻는다(다른 프로세스, 예: CLI의 쓰기 때문)
WAIT_PER_MEMBER = 3
WAIT_PER_TRAY = 1  # 앱 알림(client=tray)의 자리. 멤버마다 에이전트 자리와 따로 센다(M5a-11)
WAIT_PER_UI = 4    # Room UI 전용 SSE 스트림 자리(에이전트 · 트레이와 완전 분리, BEU-08)
UI_SSE_KEEPALIVE = 15.0  # 초. Cloudflare 터널 유휴 끊김 방지 keepalive
UI_SSE_MAX_LIFE = 55.0   # 초. 터널 100초 한도 전 정상 reconnect 종료
UI_SSE_SAFETY_WAIT = 5.0  # 초. 외부 CLI 쓰기 대비 안전 폴백 간격
UI_SSE_PAGE = 100  # 한 번에 읽는 사건 수
_waiting = {}      # 멤버 이름 또는 (이름, "tray") 또는 (이름, "ui") -> 지금 열려 있는 대기 요청 수


@mcp.custom_route("/api/events/wait", methods=["GET"])
async def api_events_wait(req):
    """seq 이후 새 사건이 있으면 바로, 없으면 생기거나 timeout초가 지날 때까지 기다렸다 준다(롱폴링). 시간 초과는 빈 목록으로 정상 응답."""
    try:
        me = _actor(req)
    except RoomError as e:
        return JSONResponse({"error": str(e)}, status_code=401)
    try:
        seq = int(req.query_params.get("seq", "0"))
        timeout = int(req.query_params.get("timeout", str(WAIT_MAX)))
        if seq < 0 or timeout < 0:
            raise ValueError
    except ValueError:
        return JSONResponse({"error": "seq와 timeout은 0 이상의 정수여야 한다"}, status_code=400)
    name = me["name"]
    tray = req.query_params.get("client") == "tray"  # 앱 알림의 대기: 에이전트 자리와 따로 세고, 사람 PC가 "에이전트 접속"으로 보이지 않게 agent_touch를 뺀다
    slot, cap = ((name, "tray"), WAIT_PER_TRAY) if tray else (name, WAIT_PER_MEMBER)
    if not tray:
        try:
            await asyncio.to_thread(room.agent_touch, name, req.headers.get("user-agent"), client="beot-watch", device=me.get("device"))  # 대기 요청은 25초마다 다시 오므로 "도우미가 붙어 있다"는 표지가 된다
        except Exception:
            pass
    if _waiting.get(slot, 0) >= cap:
        return JSONResponse({"error": f"대기 요청이 너무 많다(동시에 {cap}개까지). 쓰지 않는 연결을 닫고 다시 시도한다"}, status_code=429)
    _waiting[slot] = _waiting.get(slot, 0) + 1
    try:
        end = time.monotonic() + min(timeout, WAIT_MAX)
        while True:
            mark = room.writes  # 조회 전에 읽는다: 그 뒤 커밋이 있으면 아래에서 다시 묻는다
            events = await asyncio.to_thread(room.events_since, me, seq)  # 보이는 사건 규칙은 여기서만 정한다. V3: 잠금 대기(DB_TIMEOUT)가 루프를 멈추지 않게
            if events or time.monotonic() >= end or await req.is_disconnected():
                wrap = me.get("via") not in HUMAN_VIA
                return JSONResponse({"events": _rest_view(me, "events_since", events), "seq": events[-1]["seq"] if events else seq, **await asyncio.to_thread(room.wait_state, name),
                                     **({"wrapped": True} if wrap else {})})  # watch가 본문을 꺼내 줄여 다시 감싼다
            for _ in range(WAIT_RECHECK):  # 바뀐 게 없으면 DB 연결·조회 없이 잔다(5명이 열어 두면 초당 10번 조회하던 것)
                await asyncio.sleep(WAIT_POLL)
                if room.writes != mark or time.monotonic() >= end or await req.is_disconnected():
                    break
    finally:  # 끊김·취소에도 자리를 돌려준다
        _waiting[slot] -= 1
        if not _waiting[slot]:
            del _waiting[slot]


@mcp.custom_route("/api/ui/events", methods=["GET"])
async def api_ui_events(req):
    """[Room UI 전용] SSE 실시간 변경 스트림(BEU-08). agent_touch를 호출하지 않고 (name, 'ui') 슬롯만 사용한다."""
    try:
        me = _actor(req)
    except RoomError as e:
        return JSONResponse({"error": str(e)}, status_code=401)
    raw_seq = req.query_params.get("seq")
    if raw_seq is None:
        raw_seq = req.headers.get("last-event-id", "0")
    try:
        seq = int(raw_seq)
        if seq < 0:
            raise ValueError
    except ValueError:
        return JSONResponse({"error": "seq는 0 이상의 정수여야 한다"}, status_code=400)
    slot = (me["name"], "ui")
    if _waiting.get(slot, 0) >= WAIT_PER_UI:
        return JSONResponse({"error": f"UI 스트림 연결이 너무 많다(동시에 {WAIT_PER_UI}개까지)", "fallback": "poll"}, status_code=429)

    async def stream():
        nonlocal me
        loop = asyncio.get_running_loop()
        wake = asyncio.Event()

        def _notify():
            try:
                loop.call_soon_threadsafe(wake.set)
            except RuntimeError:
                pass

        if _waiting.get(slot, 0) >= WAIT_PER_UI:  # 밖의 검사와 응답 시작 사이에 다른 연결이 자리를 채웠을 수 있다
            return
        room.on_write.append(_notify)
        started = time.monotonic()
        last_ping = started
        cur_seq = seq
        _waiting[slot] = _waiting.get(slot, 0) + 1  # 올리기와 내리기를 같은 try 안에 둔다: 본문이 한 번도 시작하지 못한 응답이 자리를 새기지 않는다(자리 검사는 위에서 한다)
        try:
            while True:
                wake.clear()
                mark = room.writes
                events = await asyncio.to_thread(room.events_since, me, cur_seq, UI_SSE_PAGE)
                if events:
                    try:  # 토큰을 회수하면 열린 스트림도 새 사건을 더 받지 않는다(연결할 때 한 번만 인증하지 않는다)
                        me = await asyncio.to_thread(room.auth, _token(req.headers), _src(req), _local(req), req.headers.get("user-agent"), record_fail=False)  # 역할 변경은 다음 사건부터 반영한다. 끊기는 경로는 실패로 세지 않는다
                    except RoomError:
                        break
                    except sqlite3.OperationalError as e:  # 잠금이면 이번 회차는 보내지 않고 같은 seq로 다음 회차에 다시 한다(미들웨어와 같은 꼴)
                        if not _is_lock(e):
                            raise
                        events = []
                if events:
                    cur_seq = events[-1]["seq"]
                    kinds, tasks, channels = [], [], []
                    for ev in events:
                        k = ev["kind"]
                        if k not in kinds:
                            kinds.append(k)
                        try:
                            d = json.loads(ev["data"])
                        except ValueError:
                            d = {}
                        if "task" in d and d["task"] not in tasks:
                            tasks.append(d["task"])
                        elif k == "chat":
                            ch = d.get("channel") or MAIN_CHANNEL
                            if ch not in channels:
                                channels.append(ch)
                    payload = {"seq": cur_seq, "kinds": kinds, "tasks": tasks, "channels": channels,
                               "events": _rest_view(me, "events_since", events)}
                    yield f"id: {cur_seq}\nevent: change\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
                    last_ping = time.monotonic()
                now = time.monotonic()
                if now - started >= UI_SSE_MAX_LIFE:
                    yield f"event: reconnect\ndata: {json.dumps({'seq': cur_seq})}\n\n"
                    break
                if await req.is_disconnected():
                    break
                if room.writes != mark or len(events) >= UI_SSE_PAGE:  # 쪽이 가득 찼으면 밀린 사건이 더 있다: 기다리지 않고 바로 이어 읽는다
                    continue
                wait_sec = min(UI_SSE_SAFETY_WAIT, max(0.05, UI_SSE_MAX_LIFE - (now - started)),
                               max(0.05, UI_SSE_KEEPALIVE - (now - last_ping)))
                try:
                    await asyncio.wait_for(wake.wait(), timeout=wait_sec)
                except asyncio.TimeoutError:
                    pass
                if not wake.is_set() and time.monotonic() - last_ping >= UI_SSE_KEEPALIVE:
                    yield ": ping\n\n"
                    last_ping = time.monotonic()
        finally:
            try:
                room.on_write.remove(_notify)
            except ValueError:
                pass
            _waiting[slot] -= 1
            if not _waiting[slot]:
                del _waiting[slot]

    return StreamingResponse(stream(), media_type="text/event-stream", headers={
        "Cache-Control": "no-cache, no-store", "X-Accel-Buffering": "no", "X-Content-Type-Options": "nosniff"})


def _backup_zip(me):
    """권한을 보고 기록한 뒤 백업 zip의 바이트를 돌려준다."""
    room.backup_export(me)
    from . import backup
    fd, tmp = tempfile.mkstemp(suffix=".zip")
    os.close(fd)
    try:
        backup.make_backup(tmp, DB)
        return Path(tmp).read_bytes()
    finally:
        os.unlink(tmp)


@mcp.custom_route("/api/backup", methods=["GET"])
async def api_backup(req):
    """[리더] 백업 zip을 내려준다. zip에 비밀값이 있으므로 저장하지 않게 하고 기록을 남긴다."""
    try:
        data = await asyncio.to_thread(_backup_zip, _actor(req))  # V3: 백업 · 압축은 DB 크기만큼 걸린다. 루프 밖에서 한다
    except HumanOnly as e:  # 프로젝트 화면이 need로 비밀번호를 묻는다
        return JSONResponse({"error": str(e), "need": "human"}, status_code=403)
    except RoomError as e:
        return JSONResponse({"error": str(e)}, status_code=403 if "권한" in str(e) else 401)
    except RuntimeError as e:  # V8 무결성 확인 실패 등: 화면에 이유를 보인다
        return JSONResponse({"error": str(e)}, status_code=500)
    return Response(data, media_type="application/zip", headers={
        "Content-Disposition": f'attachment; filename="beot-backup-{datetime.now():%Y%m%d-%H%M%S}.zip"', "Cache-Control": "no-store"})


@mcp.custom_route("/api/call/{name}", methods=["POST"])
async def api_call(req):
    name = req.path_params["name"]
    if name not in API:
        return JSONResponse({"error": f"알 수 없는 동작: {name}"}, status_code=404)
    try:
        me = _actor(req)
    except RoomError as e:
        return JSONResponse({"error": str(e)}, status_code=401)
    try:
        args = await req.json()
        if not isinstance(args, dict):
            raise TypeError("본문은 JSON 객체여야 한다")
        pw, src, local = args.pop("password", None) if name in PW_CONFIRM_ACTS else None, _src(req), _local(req)

        def go():
            if name in PW_CONFIRM_ACTS and me.get("via") in HUMAN_VIA:  # 사람 세션이 아니면 아래 동작이 HumanOnly로 거부한다(화면이 로그인시키고 같은 본문을 다시 보낸다)
                with ROOM_LOCK:
                    room.password_confirm(me, pw, src, local)
            return _run(me, API[name], **args)
        return JSONResponse(_rest_view(me, name, await asyncio.to_thread(go)))  # V3: 잠금 대기 · git · GitHub 호출이 루프(push · 대기 요청)를 멈추지 않게
    except HumanOnly as e:  # 프로젝트 화면이 need로 비밀번호를 묻는다
        return JSONResponse({"error": str(e), "need": "human"}, status_code=403)
    except StaleConflict as e:  # seen_seq 충돌: 구조화 응답(본문 미포함, BEU-06)
        return JSONResponse({"error": str(e), "code": "stale_seq", "latest_seq": e.latest_seq,
                             "summary_ko": e.summary_ko, "changes": e.changes}, status_code=400)
    except (RoomError, TypeError, ValueError) as e:  # 규칙 위반·잘못된 인자는 400
        return JSONResponse({"error": str(e)}, status_code=400)
    except sqlite3.OperationalError as e:
        if _is_lock(e):
            return JSONResponse({"error": BUSY, "retry": True}, status_code=503)
        raise


# --- 리더의 원본 파일 (ROOM_GIT=local). 화면은 Q4가 만든다 ---
def _file_log(me, kind, **data):
    with room._db() as db:
        room._log(db, me, kind, **data)


def _need_local():
    if GIT_PROVIDER != "local":
        raise RoomError("파일 원본은 ROOM_GIT=local 프로젝트에서만 쓴다")


DOCBOX = "문서함"  # 팀원이 승인 없이 올리는 폴더. 문서함/<이름>/ 아래만 자기 것이다
DOCBOX_MAX = 200 * 1024 * 1024  # 한 사람의 문서함 총량 한도(디스크를 채우지 못하게)


def _any_path(me):
    """사람 세션의 리더만 어디든 쓴다(설계 7절 결정 7). 그 밖의 행위자는 팀원과 같은 규칙을 받는다."""
    return me["role"] == "owner" and me.get("via") == "session"


def _docbox_check(me, rel):
    """사람 세션의 리더는 어디든 쓴다. 그 밖에는 문서함/<내 이름>/ 아래만 쓸 수 있고, 에이전트 설정 같은 보호 파일은 승인이 필요해서 못 올린다."""
    if _any_path(me):
        return
    if me["role"] not in ("owner", "member") or not rel.startswith(f"{DOCBOX}/{me['name']}/"):
        if me["role"] == "owner":  # 사람 세션이면 할 수 있는 동작이라서 프로젝트 화면이 비밀번호를 묻게 한다
            need_human(me)
        raise RoomError(f"권한 없음: 팀원은 {DOCBOX}/{me['name']}/ 아래에만 바로 올릴 수 있다. 그 밖의 파일은 일을 제출해서 승인을 받는다")
    if protected_files([rel]):
        raise RoomError("권한 없음: 에이전트 설정 파일은 승인이 필요해서 문서함에 올릴 수 없다. 일을 제출해서 승인을 받는다")


def _docbox_put(me, rel, data, revert=""):
    """권한과 용량을 확인하고 main에 커밋한다. 팀원은 자기 문서함 한도(DOCBOX_MAX)를 넘지 못한다.
    revert: 되돌리기(C2)면 그 판의 sha. 검사는 올리기와 같고 커밋 메시지 · 사건 이름만 다르다."""
    _docbox_check(me, rel)
    if not _any_path(me):
        prefix = f"{DOCBOX}/{me['name']}/"
        used = sum(n for p, n in git.list_files() if p.startswith(prefix) and p != rel)
        if used + len(data) > DOCBOX_MAX:
            raise GitError(f"내 문서함이 한도({DOCBOX_MAX >> 20}MB)를 넘는다. 안 쓰는 파일을 지운다")
    _plan_place(rel)
    by, msg = f"{me['name']} {me.get('via', '')}", f"되돌림: {rel} ({revert[:7]} 판)" if revert else ""
    plan = _plan_put(rel, data, by, msg) if rel in PLAN_PATHS else git.put_file(rel, data, by, msg)
    if revert:
        _file_log(me, "file_revert", path=rel, size=len(data), sha=revert[:12])
    else:
        _file_log(me, "file_put", path=rel, size=len(data))
    _main_changed()
    return plan


def _plan_place(rel):
    """옮긴 프로젝트에서 맨 위(벗/ 밖)에 계획서.md를 올리면 오류 없이 성공하지만 일이 생기지 않는다: 거부한다(K17-2)."""
    if rel.rsplit("/", 1)[-1] == "계획서.md" and rel not in PLAN_PATHS and room.migrated():
        raise GitError("계획서는 폴더 칸에 벗을 넣고 올린다(벗/계획서.md)")


PLAN_NAMES = {p.rsplit("/", 1)[-1].lower(): p for p in PLAN_PATHS | {PLAN_SOURCE}}  # 계획서.md · 작업문서.md · 지시서.md · plan.md -> 제자리


def _plan_hint(me, rel):
    """계획 파일 이름인데 일 목록에 반영되지 않는 올리기면 그 이유(화면이 보인다). 반영되거나 계획 파일이 아니면 None."""
    right = PLAN_NAMES.get(rel.rsplit("/", 1)[-1].lower())
    if not right or rel == right and rel != PLAN_SOURCE:
        return None
    if not _any_path(me):
        return "문서함의 계획 파일은 일 목록에 반영되지 않는다(파일로만 보관). 계획은 리더가 벗/ 폴더에 올린다"
    if not room.migrated():
        return "옛 프로젝트라 계획 파일이 일 목록에 반영되지 않는다(파일로만 보관). 전체 일의 [계획서]로 저장소에 옮긴 뒤 다시 올린다"
    if rel == PLAN_SOURCE:
        return "리더 에이전트가 읽고 계획서 초안을 낸다. 초안을 승인해야 일 목록이 바뀐다"
    return f"{right} 경로가 아니라 반영되지 않는다(파일로만 보관). 폴더 칸에 벗을 넣고 올린다(파일 이름: {right.rsplit('/', 1)[-1]})"


def _plan_put(rel, data, by="", msg=""):
    """계획 파일 올리기(M6 4.2, 사람 세션의 리더만 여기 온다). 계획서는 엄격 해석 · plan_diff를 통과해야 main에 넣고 곧바로 갱신한다.
    옮기지 않은 프로젝트는 거부한다: 옮기기가 main에 계획 파일이 없기를 요구한다. -> 계획서면 4수, 기준 문서면 None"""
    if not room.migrated():
        raise GitError("계획 파일은 계획서를 저장소로 옮긴 뒤에 올린다(전체 일의 [계획서] 단추)")
    if rel != PLAN_FILES["계획서"]:
        with room._plan_lock:  # 계획 제안 승인의 '계획 파일 안 바뀜' 확인과 병합 사이에 끼지 않게
            return git.put_file(rel, data, by, msg)
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise GitError("계획서는 UTF-8 글 파일이어야 한다")
    try:
        return room.plan_upload(text, lambda: git.put_file(rel, text.encode("utf-8"), by, msg))
    except RoomError as e:
        raise GitError(str(e))  # 400: main은 그대로다(M6-5)


def _no_plan_delete(rel):
    if rel in PLAN_PATHS:  # 지우면 모든 일이 "없어진 일"이 된다(M6 에이전트 판단 5)
        raise GitError("계획 파일은 지우지 않는다. 내용을 고쳐 올린다")


def _folder_files(rel):
    """폴더 지우기의 대상(main에서 rel/ 아래의 모든 파일). 계획 · 보호 파일이 들어 있으면 하나도 지우지 않는다."""
    files = [p for p, _ in git.list_files() if p.startswith(rel + "/")]
    if not files:
        raise GitError("없는 폴더다")
    if keep := protected_files(files):
        raise GitError("계획 파일이나 에이전트 설정 파일이 들어 있어 폴더째 지우지 않는다: " + ", ".join(keep[:5]) + (" 등" if len(keep) > 5 else "")
                       + ". 그 밖의 파일을 하나씩 지운다")
    return files


def _read_main(path):
    data = git.read_file(path)
    if data is None:
        raise GitError("없는 파일이다")
    return data


def _main_changed():
    """main이 바뀐 뒤 남은 제출의 충돌 예상을 다시 본다(K11). 실패는 기록만 한다(파일 동작은 이미 끝났다)."""
    try:
        room.conflict_scan()
    except Exception as e:
        _log(f"충돌 예상 검사 실패: {str(e)[:120]}")


@mcp.custom_route("/api/files", methods=["GET", "POST", "DELETE"])
async def api_files(req):
    """GET 목록(리더·팀원) / POST ?path=a/b.txt 본문=파일 내용(50MB 이하) 올리기 / DELETE ?path= 지우기. main에 바로 커밋한다.
    리더는 어디든, 팀원은 문서함/<내 이름>/ 아래만 올리고 지운다. 목록과 내려받기(/api/files/raw)는 팀원에게도 연다(팀원은 git으로 전체를 받을 수 있다)."""
    try:
        me = _actor(req)
        room._need(me, "owner", "member")
        _need_local()
        path, folder = req.query_params.get("path", ""), req.query_params.get("dir", "")
        if req.method == "GET":
            return JSONResponse({"files": [{"path": p, "size": n} for p, n in await asyncio.to_thread(git.list_files)]})
        if req.method == "DELETE" and folder:
            rel = git._rel(folder)
            _docbox_check(me, rel + "/")
            files = await asyncio.to_thread(_folder_files, rel)
            await asyncio.to_thread(git.delete_files, files, f"폴더 지움: {rel}/ ({len(files)}개)")
            _file_log(me, "file_delete", dir=rel, count=len(files))
            await asyncio.to_thread(_main_changed)
            return JSONResponse({"deleted": rel, "files": files})
        _docbox_check(me, git._rel(path))
        if req.method == "DELETE":
            _no_plan_delete(git._rel(path))
            await asyncio.to_thread(git.delete_file, path)
            _file_log(me, "file_delete", path=path)
            await asyncio.to_thread(_main_changed)
            return JSONResponse({"deleted": path})
        data, limit = bytearray(), MAX_FILE_BYTES
        async for chunk in req.stream():
            data += chunk
            if len(data) > limit:
                return JSONResponse({"error": "파일 하나는 50MB 이하여야 한다"}, status_code=413)
        rel = git._rel(path)
        plan = await asyncio.to_thread(_docbox_put, me, rel, bytes(data))
        hint = await asyncio.to_thread(_plan_hint, me, rel)  # 옛 프로젝트 여부는 프로젝트 DB를 읽는다
        return JSONResponse({"saved": path, "size": len(data), **({"plan": plan} if plan else {}), **({"note": hint} if hint else {})})
    except HumanOnly as e:  # 프로젝트 화면이 need로 비밀번호를 묻는다
        return JSONResponse({"error": str(e), "need": "human"}, status_code=403)
    except RoomError as e:
        return JSONResponse({"error": str(e)}, status_code=403 if "권한" in str(e) else 401)
    except GitError as e:
        return JSONResponse({"error": str(e)}, status_code=400)


@mcp.custom_route("/api/files/raw", methods=["GET"])
async def api_files_raw(req):
    """[리더·팀원] ?path= main의 파일 내용을 그대로 돌려준다. 화면이 내려받기·미리보기에 쓴다(실행되지 않도록 항상 octet-stream)."""
    try:
        me = _actor(req)
        room._need(me, "owner", "member")
        _need_local()
        data = await asyncio.to_thread(_read_main, req.query_params.get("path", ""))
        return Response(data, media_type="application/octet-stream", headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"})
    except RoomError as e:
        return JSONResponse({"error": str(e)}, status_code=403 if "권한" in str(e) else 401)
    except GitError as e:
        return JSONResponse({"error": str(e)}, status_code=400)


@mcp.custom_route("/api/files/log", methods=["GET"])
async def api_files_log(req):
    """[리더·팀원] ?path= main에서 그 파일을 바꾼 커밋(판) 목록(C2). 목록 · 내려받기와 같은 사람이 본다."""
    try:
        me = _actor(req)
        room._need(me, "owner", "member")
        _need_local()
        return JSONResponse({"log": await asyncio.to_thread(git.file_log, req.query_params.get("path", ""))})
    except RoomError as e:
        return JSONResponse({"error": str(e)}, status_code=403 if "권한" in str(e) else 401)
    except GitError as e:
        return JSONResponse({"error": str(e)}, status_code=400)


@mcp.custom_route("/api/files/revert", methods=["POST"])
async def api_files_revert(req):
    """[사람 세션] ?path=&sha= 그 판의 내용으로 main에 새 커밋을 만든다(C2). 기록은 지우지 않는다(reset · 강제 push 없음).
    원본 main에 쓰는 일이라 사람 세션만 받고, 그 뒤 권한 · 한도 · 계획서 검사는 올리기(_docbox_put)와 같다."""
    try:
        me = _actor(req)
        room._need(me, "owner", "member")
        _need_local()
        need_human(me)
        rel, sha = git._rel(req.query_params.get("path", "")), req.query_params.get("sha", "")

        def go():
            if not git.on_main(sha):  # 승인되지 않은 가지의 커밋을 main으로 옮기지 못하게
                raise GitError("main 기록에 없는 판이다")
            data = git.read_file(rel, sha)
            if data is None:
                raise GitError("그 판에는 이 파일이 없다")
            return _docbox_put(me, rel, data, revert=sha)
        plan = await asyncio.to_thread(go)
        return JSONResponse({"reverted": rel, "sha": sha, **({"plan": plan} if plan else {})})
    except HumanOnly as e:  # 프로젝트 화면이 need로 비밀번호를 묻는다
        return JSONResponse({"error": str(e), "need": "human"}, status_code=403)
    except RoomError as e:
        return JSONResponse({"error": str(e)}, status_code=403 if "권한" in str(e) else 401)
    except GitError as e:
        return JSONResponse({"error": str(e)}, status_code=400)


@mcp.custom_route("/api/review/files", methods=["GET"])
async def api_review_files(req):
    """[리더] 검토 대기 중인 제출(?task=번호)이 main과 달라진 파일 이름. 앱 [파일] 탭의 검토 목록이 쓴다."""
    try:
        me = _actor(req)
        room._need(me, "owner")
        _need_local()
        with room._db() as db:
            t = room._task(db, int(req.query_params.get("task", "0")))
        if t["state"] != "submitted" or not t["pr"]:
            raise RoomError("검토 대기 중인 제출이 아니다")
        return JSONResponse({"files": await asyncio.to_thread(git.pr_files, t["pr"], t["sha"])})
    except (RoomError, ValueError) as e:
        return JSONResponse({"error": str(e)}, status_code=403 if "권한" in str(e) else 400)
    except GitError as e:
        return JSONResponse({"error": str(e)}, status_code=400)


# --- git http-backend 연결 (ROOM_GIT=local). 경로: /git/<프로젝트>/origin.git/{info/refs, git-upload-pack, git-receive-pack, HEAD} ---
GIT_PATH_RE = re.compile(r"/git/[A-Za-z0-9_-]{1,64}/(origin\.git/(?:info/refs|git-upload-pack|git-receive-pack|HEAD))")
MAX_PUSH_BODY = 512 * 1024 * 1024  # 압축된 pack 크기 상한(서버 보호). 파일당 50MB는 pre-receive 훅이 센다
GIT_ENV_KEEP = ("PATH", "SYSTEMROOT", "SYSTEMDRIVE", "TEMP", "TMP", "HOME", "USERPROFILE", "COMSPEC", "PATHEXT", "LANG")


async def _plain(send, status, text, headers=()):
    await send({"type": "http.response.start", "status": status, "headers": [(b"content-type", b"text/plain; charset=utf-8"), *headers]})
    await send({"type": "http.response.body", "body": text.encode()})


async def git_http(scope, receive, send):
    """git 클라이언트(clone·fetch·push)의 요청을 git http-backend(CGI)에 넘긴다. 본문과 응답을 쪼개서 흘린다."""
    if GIT_PROVIDER != "local":
        return await _plain(send, 404, "not found")
    hdrs = {k.decode().lower(): v.decode("latin-1") for k, v in scope["headers"]}
    m = GIT_PATH_RE.fullmatch(scope["path"])
    if not m or scope["method"] not in ("GET", "POST"):
        return await _plain(send, 404, "not found")
    try:  # Basic: 아이디=이름, 비밀번호=프로젝트가 준 git 토큰
        name, _, tok = base64.b64decode(hdrs.get("authorization", "")[6:]).decode().partition(":")
    except Exception:
        name = tok = ""
    if not (hdrs.get("authorization", "").startswith("Basic ") and git.verify_token(name, tok)):
        return await _plain(send, 401, "unauthorized", [(b"www-authenticate", b'Basic realm="beot"')])
    try:
        clen = int(hdrs.get("content-length", "0") or 0)
    except ValueError:
        clen = 0
    if clen > MAX_PUSH_BODY:
        return await _plain(send, 413, "요청이 너무 크다")
    env = {k: os.environ[k] for k in GIT_ENV_KEEP if k in os.environ}  # 서버 환경 변수(토큰 등)는 넘기지 않는다
    env.update(GIT_PROJECT_ROOT=git.root, GIT_HTTP_EXPORT_ALL="1", REQUEST_METHOD=scope["method"], PATH_INFO="/" + m.group(1),
               QUERY_STRING=scope["query_string"].decode("latin-1"), CONTENT_TYPE=hdrs.get("content-type", ""),
               REMOTE_USER=name, BEOT_PUSH_USER=name, GIT_TERMINAL_PROMPT="0")
    if clen:
        env["CONTENT_LENGTH"] = str(clen)
    for h, e in (("content-encoding", "HTTP_CONTENT_ENCODING"), ("git-protocol", "HTTP_GIT_PROTOCOL")):
        if h in hdrs:
            env[e] = hdrs[h]
    try:
        proc = await asyncio.create_subprocess_exec("git", "http-backend", env=env, stdin=asyncio.subprocess.PIPE,
                                                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    except FileNotFoundError:
        return await _plain(send, 500, "프로젝트 서버가 도는 PC에 git이 설치돼 있지 않다. 리더가 git을 설치한 뒤 다시 시도한다")
    too_big = False

    async def pump():
        nonlocal too_big
        got = 0
        try:
            while True:
                msg = await receive()
                if msg["type"] != "http.request":
                    break
                got += len(msg.get("body", b""))
                if got > MAX_PUSH_BODY:
                    too_big = True
                    proc.kill()
                    return
                proc.stdin.write(msg.get("body", b""))
                await proc.stdin.drain()
                if not msg.get("more_body"):
                    break
        except (ConnectionError, OSError):
            pass
        finally:
            try:
                proc.stdin.close()
            except Exception:
                pass
    pumping = asyncio.create_task(pump())
    try:
        head = await proc.stdout.readuntil(b"\r\n\r\n")  # CGI 머리말: 'Status: 200 OK' 같은 줄과 Content-Type 등
        status, out = 200, []
        for line in head.decode("latin-1").split("\r\n"):
            k, _, v = line.partition(":")
            if k.lower() == "status":
                status = int(v.split()[0])
            elif k:
                out.append((k.lower().encode(), v.strip().encode("latin-1")))
        await send({"type": "http.response.start", "status": status, "headers": out})
        while chunk := await proc.stdout.read(65536):
            await send({"type": "http.response.body", "body": chunk, "more_body": True})
        await send({"type": "http.response.body", "body": b""})
    except asyncio.IncompleteReadError:  # 머리말 전에 끝났다: 본문이 너무 크거나 git 오류
        await _plain(send, 413 if too_big else 500, "요청이 너무 크다" if too_big else "git 처리에 실패했다")
    finally:
        pumping.cancel()
        if proc.returncode is None:
            proc.kill()
        await proc.wait()


# 화면 파일(비밀이 없는 정적 파일). 허용 목록에 있는 경로만 낸다.
UI_FILES = {"/ui": ("index.html", "text/html; charset=utf-8"), "/ui/app.js": ("app.js", "text/javascript; charset=utf-8"),
            "/ui/app.css": ("app.css", "text/css; charset=utf-8"),
            "/ui/talk.js": ("talk.js", "text/javascript; charset=utf-8"), "/ui/talk.css": ("talk.css", "text/css; charset=utf-8"),
            "/ui/help.js": ("help.js", "text/javascript; charset=utf-8"), "/ui/help.css": ("help.css", "text/css; charset=utf-8"),
            "/ui/help.json": ("help.json", "application/json; charset=utf-8"),
            "/ui/qr.js": ("qr.js", "text/javascript; charset=utf-8"),
            "/ui/tokens.css": ("tokens.css", "text/css; charset=utf-8"), "/ui/theme.js": ("theme.js", "text/javascript; charset=utf-8"),
            "/ui/core.js": ("core.js", "text/javascript; charset=utf-8"), "/ui/flow-layout.js": ("flow-layout.js", "text/javascript; charset=utf-8"),
            "/ui/tasks.js": ("tasks.js", "text/javascript; charset=utf-8"), "/ui/members.js": ("members.js", "text/javascript; charset=utf-8"),
            "/ui/files.js": ("files.js", "text/javascript; charset=utf-8"),
            "/ui/tasks.css": ("tasks.css", "text/css; charset=utf-8"), "/ui/members.css": ("members.css", "text/css; charset=utf-8"),
            "/ui/files.css": ("files.css", "text/css; charset=utf-8")}
UI_HEADERS = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
              "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; connect-src 'self'; img-src 'self' blob:; "
                                         "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"}


def _hdr(base):
    """터널 모드는 HTTPS 뒤에 있으므로 브라우저가 다음부터 HTTPS만 쓰게 한다."""
    return {**base, "Strict-Transport-Security": "max-age=31536000"} if TUNNEL else base


def _ui(path):
    name, ctype = UI_FILES[path]

    async def handler(req):
        with open(os.path.join(HERE, "ui", name), "rb") as f:
            return Response(f.read(), media_type=ctype, headers=_hdr(UI_HEADERS))
    return handler


for _p in UI_FILES:
    mcp.custom_route(_p, methods=["GET"])(_ui(_p))


# 글꼴 파일. 시작할 때 ui/fonts 안에 있던 .woff2/.css 이름만 허용한다(경로 조작 방지).
FONT_DIR = os.path.join(HERE, "ui", "fonts")
FONTS = {n for n in (os.listdir(FONT_DIR) if os.path.isdir(FONT_DIR) else []) if n.endswith((".woff2", ".css"))}
FONT_HEADERS = {**UI_HEADERS, "Cache-Control": "public, max-age=86400"}


@mcp.custom_route("/ui/fonts/{name}", methods=["GET"])
async def font(req):
    name = req.path_params["name"]
    if name not in FONTS:
        return Response(status_code=404)
    with open(os.path.join(FONT_DIR, name), "rb") as f:
        return Response(f.read(), media_type="font/woff2" if name.endswith(".woff2") else "text/css; charset=utf-8", headers=_hdr(FONT_HEADERS))


_latest = {"v": None, "at": 0.0}


def latest_version():
    """서버장 Worker가 알리는 최신 버전을 6시간마다 한 번 읽는다. 입구가 없거나 닿지 않으면 None(알림 없음)."""
    import urllib.request
    if not ENTRY["server"]:
        return None
    if time.time() - _latest["at"] > 6 * 3600:
        _latest["at"] = time.time()  # 실패해도 6시간 뒤에 다시 시도한다
        try:
            req = urllib.request.Request(f"https://{ENTRY['server']}/api/version", headers={"User-Agent": f"beot-room/{VERSION}"})
            with urllib.request.urlopen(req, timeout=5) as r:
                _latest["v"] = (json.load(r).get("latest") or None)
        except Exception:
            _latest["v"] = None
    return _latest["v"]


def newer(latest, current):
    """latest가 current보다 높은 숫자 버전(0.1.0 꼴)이면 True. 읽을 수 없으면 False."""
    try:
        a, b = (tuple(int(x) for x in v.split(".")) for v in (latest, current))
    except (ValueError, AttributeError):
        return False
    return a > b


@mcp.custom_route("/api/info", methods=["GET"])
async def api_info(req):
    """join이 단어 코드를 쓰기 전에 읽는 공개 정보. 비밀값은 없다."""
    return JSONResponse({"project": PROJECT or None, "version": VERSION})


async def _to_ui(req):
    return RedirectResponse("/ui")


for _p in ("/", "/ui/"):  # 프로젝트 주소만 치거나 끝에 /를 붙여도 프로젝트 화면으로 보낸다(전에는 unauthorized가 떠서 헷갈렸다)
    mcp.custom_route(_p, methods=["GET"])(_to_ui)


# 로고(ui/logo). 글꼴처럼 시작할 때 있던 파일 이름만 허용한다. 공개 경로(브라우저가 로그인 전에도 요청한다)
LOGO_DIR = os.path.join(HERE, "ui", "logo")
LOGOS = {n: t for n, t in (("beot-icon.svg", "image/svg+xml"), ("beot-mark-light.svg", "image/svg+xml"), ("beot.ico", "image/x-icon")) if os.path.isfile(os.path.join(LOGO_DIR, n))}


def _logo(name):
    if name not in LOGOS:
        return Response(status_code=404)
    with open(os.path.join(LOGO_DIR, name), "rb") as f:
        return Response(f.read(), media_type=LOGOS[name], headers=_hdr(FONT_HEADERS))


@mcp.custom_route("/ui/logo/{name}", methods=["GET"])
async def logo(req):
    return _logo(req.path_params["name"])


@mcp.custom_route("/favicon.ico", methods=["GET"])
async def favicon(req):  # 브라우저가 자동으로 요청한다. 로고가 없으면 접속 실패 기록에 쌓이지 않게 빈 응답을 준다
    return _logo("beot.ico") if "beot.ico" in LOGOS else Response(status_code=204)


PUBLIC = set(UI_FILES) | {"/favicon.ico", "/api/redeem", "/api/login", "/api/ticket", "/api/reset", "/", "/ui/", "/api/info"}


AGENT_PEEK = 64 * 1024  # 에이전트 현황을 읽으려고 미리 볼 MCP 요청 본문의 최대 크기


async def _note_agent(actor, hdrs, receive):
    """MCP 요청이면 에이전트 현황(설계 E, 표시용)을 기록한다. 본문을 한 번 읽고 같은 내용을 다시 흘려 보내는 receive를 돌려준다.
    서버가 무상태라 이름·버전은 initialize 요청에만 있다. 기록이 실패해도 요청은 그대로 간다."""
    msgs, body, whole = [], b"", True
    while whole:
        m = await receive()
        msgs.append(m)
        if m["type"] != "http.request":
            whole = False  # 연결이 끊겼다
        else:
            body += m.get("body", b"")
            whole = len(body) <= AGENT_PEEK
            if not m.get("more_body"):
                break
    try:
        await asyncio.to_thread(room.agent_touch, actor["name"], hdrs.get("user-agent"), *(mcp_info(body) if whole else (None, None, None)), device=actor.get("device"))
    except Exception:
        pass

    async def replay():
        return msgs.pop(0) if msgs else await receive()
    return replay


class Bearer:
    """유효한 토큰이 없는 요청은 MCP 처리 전에 401로 끊는다."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"].startswith("/git/"):
            return await git_http(scope, receive, send)  # Basic 인증을 따로 한다(git 클라이언트는 Bearer를 못 보낸다)
        if scope["type"] == "http" and scope["path"] not in PUBLIC and not scope["path"].startswith(("/ui/fonts/", "/ui/logo/", "/ui/k/")):  # /ui/k/: 1회용 로그인 표(표가 곧 자격)
            try:
                hdrs = {k.decode(): v.decode() for k, v in scope["headers"]}
                sock = (scope.get("client") or ("?",))[0]
                actor = await asyncio.to_thread(room.auth, _token(hdrs), _real_ip(sock, hdrs), _is_local(sock, hdrs), hdrs.get("user-agent"))  # D14: 잠금 대기(최대 DB_TIMEOUT) 동안 다른 요청을 막지 않게
            except RoomError:
                await send({"type": "http.response.start", "status": 401, "headers": []})
                await send({"type": "http.response.body", "body": b"unauthorized"})
                return
            except sqlite3.OperationalError as e:  # 인증도 last_seen을 쓴다: 잠금이면 여기서 먼저 난다
                if not _is_lock(e):
                    raise
                await send({"type": "http.response.start", "status": 503, "headers": [(b"content-type", b"application/json")]})
                await send({"type": "http.response.body", "body": json.dumps({"error": BUSY, "retry": True}, ensure_ascii=False).encode()})
                return
            scope.setdefault("state", {})[ACTOR_KEY] = actor  # 처리기의 _actor가 다시 인증하지 않게 넘긴다. 요청마다 새로 읽은 값이라 회수가 바로 적용되는 것은 같다
            if actor.get("section") and scope["path"].rstrip("/") != "/mcp":  # 추가 폴더 토큰은 MCP 로만 쓴다(REST·화면·git 에는 못 들어온다)
                await send({"type": "http.response.start", "status": 403, "headers": []})
                await send({"type": "http.response.body", "body": b"forbidden"})
                return
            if scope["method"] == "POST" and scope["path"].rstrip("/") == "/mcp":
                receive = await _note_agent(actor, hdrs, receive)
        await self.app(scope, receive, send)


def app():
    """서버 앱: 프로젝트 MCP(/mcp) · REST. 프로세스에 1번만 부른다."""
    return Bearer(mcp.streamable_http_app())


def _print_invites(name, rtok, gtok):
    """초대 코드(일회용, 만료)를 출력한다."""
    info = _invite_info(name, rtok, gtok)
    print(f"{name} 초대 코드 ({INVITE_HOURS:g}시간 안에 한 번만 쓸 수 있다, 다시 볼 수 없다):", room.invite_create(name, info, INVITE_HOURS))
    print(f"{name} 프로젝트 주소 (초대 코드와 함께 전달한다): {PUBLIC_URL}")


def main(argv=None):
        p = argparse.ArgumentParser()
        sub = p.add_subparsers(dest="cmd", required=True)
        s = sub.add_parser("init")
        s.add_argument("--owner", required=True)
        s = sub.add_parser("add-member")
        s.add_argument("name")
        s.add_argument("--role", default="member")
        s.add_argument("--git-user", help="GitHub 방식(ROOM_GIT=github)에서 팀원의 GitHub 사용자 이름")
        s = sub.add_parser("reinvite")  # 코드를 잃었거나 join이 실패한 팀원에게 새 토큰과 새 단어 코드를 준다
        s.add_argument("name")
        sub.add_parser("clear-binds")  # M3 이전의 IP · Tailscale 결합 값을 지운다(A8)
        s = sub.add_parser("revoke")  # 프로젝트 토큰 즉시 무효 + git 쓰기 권한 회수
        s.add_argument("name")
        s = sub.add_parser("set-password")  # 비밀번호를 직접 정한다(리더가 잃었을 때). 입력은 화면에 보이지 않는다
        s.add_argument("name")
        s.add_argument("--stdin", action="store_true")  # 표준 입력의 1줄을 비밀번호로 쓴다(앱이 넘긴다. 인수·환경 변수로는 넘기지 않는다)
        s.add_argument("--if-unset", action="store_true")  # 이미 비밀번호가 있으면 바꾸지 않는다
        s = sub.add_parser("rotate")  # 새 프로젝트 토큰 발급, 옛 토큰 무효
        s.add_argument("name")
        sub.add_parser("setup-git")  # 봇 계정과 프로젝트 저장소를 한 번 만든다
        s = sub.add_parser("serve")
        s.add_argument("--host", default="127.0.0.1")
        s.add_argument("--port", type=int, default=8765)
        a = p.parse_args(argv)
        if a.cmd == "init":
            print("로그인 토큰 (다시 볼 수 없다):", room.init(a.owner))
        elif a.cmd == "set-password":
            if a.stdin:
                pw = sys.stdin.readline().rstrip("\r\n")
            else:
                import getpass
                pw = getpass.getpass("새 비밀번호: ")
                if pw != getpass.getpass("한 번 더: "):
                    raise SystemExit("두 번 입력한 값이 다르다")
            if room.admin_set_password(a.name, pw, if_unset=a.if_unset):
                print(f"{a.name}의 비밀번호를 바꿨다. 이 사람의 로그인 세션은 모두 끝났다")
            else:
                print(f"{a.name}의 비밀번호가 이미 있다. 바꾸지 않았다")
        elif a.cmd == "clear-binds":
            names = room.clear_binds()
            print(f"제한 설정 값을 지웠다: {', '.join(names)}" if names else "지울 제한 설정 값이 없다")
        elif a.cmd == "setup-git" and GIT_PROVIDER == "github":
            # 리더가 만든 공개 저장소와 토큰을 점검하고 규칙 세트(main은 PR로만, member/** 밖의 가지 금지)를 만든다.
            problems = git.check_setup()
            if problems:
                raise SystemExit("GitHub 준비가 덜 됐다: " + " / ".join(problems))
            git.ensure_base()
            print(f"GitHub 저장소 {GITHUB_REPO}: 점검 통과, 규칙 세트 2개를 만들었다(이미 있으면 갱신)")
        elif a.cmd == "setup-git" and GIT_PROVIDER == "local":
            git.ensure_base()
            print(f"원본 저장소를 만들었다(이미 있으면 훅만 갱신): {git.origin}")
        elif a.cmd == "setup-git":
            raise SystemExit("git 방식이 없다. ROOM_GIT=github 또는 local이어야 한다")
        elif a.cmd == "add-member":
            github = GIT_PROVIDER == "github"
            if github and a.role == "member":
                room.check_git_user(a.git_user)  # 외부 계정·초대를 만들기 전에 검사한다
            gtok = None
            rtok = room.admin_add(a.name, a.role, TOKEN_DAYS, git_user=a.git_user if github else None)
            if GIT_PROVIDER == "local" and a.role != "viewer":
                gtok = room._git(git.ensure_member, a.name)
            print(f"{a.name} 프로젝트 토큰 (다시 볼 수 없다):", rtok)
            if gtok:
                print(f"{a.name} git 토큰 (다시 볼 수 없다):", gtok)
            if (gtok or (github and a.role != "viewer")) and PUBLIC_URL and GIT_URL:  # 팀원이 join 한 줄로 쓰는 초대 코드
                _print_invites(a.name, rtok, gtok)
        elif a.cmd == "reinvite":
            if not (git and PUBLIC_URL and GIT_URL):
                raise SystemExit("ROOM_GIT(github 또는 local), ROOM_PUBLIC_URL, ROOM_GIT_URL이 필요하다")
            rtok = room.rotate(a.name, TOKEN_DAYS)  # 옛 프로젝트 토큰은 무효가 된다
            if GIT_PROVIDER == "github":
                room.git_ensure(a.name)  # GitHub 초대를 다시 보낸다
                _print_invites(a.name, rtok, None)
            else:
                _print_invites(a.name, rtok, room._git(git.ensure_member, a.name))
        elif a.cmd == "revoke":
            left = room.revoke(a.name)
            print(f"{a.name} 폐기됨. 이미 clone된 사본은 회수되지 않는다")
            for t in left:
                print(f"  재배정할 일 #{t['id']} [{t['state']}] {t['title']}")
        elif a.cmd == "rotate":
            print(f"{a.name} 새 프로젝트 토큰 (다시 볼 수 없다):", room.rotate(a.name, TOKEN_DAYS))
        else:
            if not GIT_PROVIDER:  # A6: import와 관리 명령은 git 없이 되고, 프로젝트를 켤 때만 멈춘다(DB는 그대로 둔다)
                from .start import NO_GIT_MSG
                raise SystemExit(NO_GIT_MSG)
            check_binds(os.environ, room.bound_members())
            if TUNNEL:
                check_tunnel(a.host)
            if GIT_PROVIDER == "local":
                git.ensure_base()  # 저장소·main·훅이 없으면 만든다(멱등)
            print("허용 Host:", ", ".join(ALLOWED_HOSTS), "| 터널 모드:", TUNNEL, flush=True)
            # 터널 모드에서는 uvicorn이 X-Forwarded-For로 접속 주소를 바꾸지 못하게 끈다. 우리가 정한 헤더만 읽는다.
            _watch_crashes()
            threading.Thread(target=_watch_loop, daemon=True).start()  # 켤 때 1번(꺼져 있는 동안의 병합을 따라잡는다) + 1시간마다
            if os.environ.get("ROOM_DUE_NOTICE") != "0":  # 마감 임박 알림: 켠 뒤 1분, 그다음 1시간마다(같은 일은 하루 한 번만 알린다)
                threading.Thread(target=_due_loop, daemon=True).start()
            BIND.update(host=a.host, port=a.port, lan=_lan_ip() if a.host in ("0.0.0.0", "::") else None)
            for why in CONNECT_REJECTED:
                _log(f"연결을 끈다: {why}")
            _log(f"서버 시작 pid={os.getpid()} 부모={os.getppid()} 포트={a.port}")  # 시작만 있고 종료 줄이 없으면 강제 종료(프로젝트 끄기·작업 끝내기·로그오프·전원)로 본다. 프로세스를 하드 킬하면 줄을 못 남긴다
            err = None
            try:
                uvicorn.run(app(), host=a.host, port=a.port, log_level="warning", proxy_headers=not TUNNEL)
            except BaseException as e:
                err = e
                raise
            finally:
                _log(f"서버 종료 pid={os.getpid()} {_why(err)}")


if __name__ == "__main__":
    main()
