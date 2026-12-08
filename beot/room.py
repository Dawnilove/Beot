"""프로젝트 규칙 로직. MCP와 무관하다. 상태는 SQLite에 저장한다.

할 일 상태: open -> claimed -> submitted -> approved
            assigned(리더 배정) -> claimed,  submitted -> rejected -> claimed
"""
import difflib
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta

from . import plan as planmod
from .git_error import GitError, MergeConflict
from .untrusted import mask

ROLES = ("owner", "member", "viewer")
WORKERS = ("owner", "member")
STATE_KO = {"open": "대기", "assigned": "배정됨", "claimed": "진행 중", "submitted": "검토 대기", "approved": "완료", "rejected": "반려됨"}
ROLE_KO = {"owner": "리더", "member": "팀원", "viewer": "보기 전용"}


def state_ko(state):
    return STATE_KO.get(state, state)


def role_ko(role):
    return ROLE_KO.get(role, role)


CHAT_MAX = 2000
ATTACH_URL_MAX, ATTACH_NAME_MAX, ATTACH_MAX = 500, 60, 20  # 첨부 주소 길이, 이름 길이, 일마다 개수(설계_F)
CHAT_KINDS = ("note", "ask", "decide", "answer")
TASK_ASK_MAX = 10  # 한 사람이 한 일에 올릴 수 있는 질문 수
ASK_RATE_MAX = 10  # 한 멤버가 1분에 올릴 수 있는 ask·decide 수(시험에서 바꾼다)
# 서버 브레이크(설계 G5-2). 리더가 room_limits_set으로 바꾼 값은 room_settings 표에 있다. 숫자는 근거가 없다(M2 뒤에 다시 본다)
LIMITS = {"chain_max": 0, "runs_day": 0, "runaway_posts": 40, "thread_day_posts": 50, "auto_pick": 1, "first_gate": 1, "approve_need": 1}  # auto_pick 기본 1: 사용자 결재 2026-11-18 "켜줘"
# 끄는 값은 없다: 안전장치를 쉽게 끄지 않는다. 예외 auto_pick(자동 분배) · first_gate(1차 통과한 일만 승인)는 S17a의 동작 선택이다(0 · 1)
LIMIT_RANGE = {"chain_max": (0, 100), "runs_day": (0, 500), "runaway_posts": (10, 500), "thread_day_posts": (20, 500), "auto_pick": (0, 1), "first_gate": (0, 1), "approve_need": (1, 50)}
RUNAWAY_MINUTES = 10
NOT_COUNTED_VIA = ("session", "system", "admin")  # 이 밖의 via가 쓴 글이 비세션 글이다(연쇄·폭주에 센다)
MAIN_CHANNEL = "전체"  # 표에 없는 기본 채널. 채널·일 표시가 없는 글이 여기에 속한다
CHANNEL_RE = re.compile(r"[A-Za-z0-9가-힣_-]{1,20}")
INVITE_WORDS = 6  # 단어 6개 = 약 60비트. 한 번만 쓰고 만료되며 틀린 시도는 제한한다
INVITE_FAIL_MAX = 5  # 같은 주소에서 이 횟수만큼 틀리면
INVITE_FAIL_WINDOW = timedelta(minutes=10)  # 이 시간 동안 교환을 막는다
ROOM_FAIL_MAX = 20  # 주소가 달라도 프로젝트 전체의 틀린 시도가 이만큼이면 그 시간 동안 이 프로젝트의 코드 교환을 모두 막는다(여러 주소에서 하는 대입 공격)
DB_TIMEOUT = 15  # 초. 다른 연결의 쓰기 잠금을 이만큼 기다린다(기본 5초는 부하에서 500이 났다. M4 R-3). 시험이 줄인다
AUTH_FAIL_MAX = 5  # 같은 접속 주소에서 틀린 토큰이 이만큼 쌓이면 잠근다
AUTH_FAIL_WINDOW = timedelta(minutes=10)
NAME_FAIL_MAX = 10  # 같은 이름으로 비밀번호가 이만큼 틀리면(주소와 무관) 그 이름의 비밀번호 로그인을 잠근다. 토큰 로그인은 막지 않는다
PW_MIN = 8
NICK_MAX = 10  # 닉네임 길이(화면 칸에 맞춘다). 새로 만들거나 바꾸는 닉네임에만 적용한다. 이미 있는 이름은 그대로 쓴다
SESSION_DAYS = 30  # 비밀번호 로그인으로 받은 세션(rs_…)의 수명
SESSION_MAX = 10  # 한 사람이 동시에 가질 수 있는 세션 수. 넘으면 오래된 것부터 지운다
SECTION_DAYS, MAX_SECTIONS = 90, 10  # 추가 폴더 토큰(sc_…)의 수명과 팀원 한 명이 가질 수 있는 수
SECTION_RE = re.compile(r"[A-Za-z0-9가-힣_-]{1,24}")
SECTION_MODES = ("report", "docs")
AGENT_DAYS = 90  # 리더 에이전트 토큰(ra_…)의 수명. 만료되거나 취소할 때까지 리더 권한으로 쓴다
RESET_HOURS = 24  # 비밀번호 재설정 코드의 수명
IP_SEEN_MAX = 20  # 멤버 하나당 기록하는 서로 다른 접속 IP 수의 상한(기록이 불어나지 않게)
CONFLICT_RETRY = 2  # 병합 충돌 뒤 에이전트가 다시 제출해 보는 횟수(일당)
DEVICE_MAX = 10  # 멤버 하나당 기기 토큰 수의 상한(S17a (h))
DEVICE_MAIN = "기본"  # 멤버의 프로젝트 토큰(members.token_hash)을 쓰는 기기. 기기 토큰 이름으로는 예약이다
AGENT_MAX = 8  # 멤버 하나당 기록하는 에이전트 수의 상한(설계 E). 표시용 기록이라 권한 판단에 쓰지 않는다
AGENT_ONLINE = timedelta(minutes=5)  # 마지막 요청이 이 안이면 "접속 중"
AGENT_APP_ONLINE = timedelta(minutes=35)  # 앱 세션 행(UA 끝 " app-<앱>"): 일하는 동안 대기 요청이 없고 --touch만 온다. agent.LINK_STALE과 같아야 한다(S17b 2.4)
USAGE_MODES, USAGE_MAX, USAGE_PERIOD_DAYS, USAGE_STALE_DAYS, USAGE_DAY_RE = ("key", "sub", "other"), 100000, 40, 31, re.compile(r"^\d{4}-\d{2}-\d{2}$")  # B1 사용량 보고의 받는 범위(설계 3.4)
AGENT_STATES = ("ok", "quota")  # agent_status의 상태(S17b 4.7)
QUOTA_NOTE = "[무인 도우미] {device}의 에이전트가 구독 한도에 도달했다. {hhmm}에 다시 시작한다."
UNTIL_MSG = "until은 시간대가 붙은 지금부터 24시간 안의 시각이다"
SEEN_EVERY = timedelta(seconds=60)  # V1: 접속 시각(last_seen · last_used · agent_seen)은 이보다 자주 쓰지 않는다. 요청마다 쓰기 거래를 열지 않게 한다("접속 중" 5분 판정에는 충분하다)

SCHEMA = """
CREATE TABLE IF NOT EXISTS members(name TEXT PRIMARY KEY, role TEXT NOT NULL,
    token_hash TEXT UNIQUE NOT NULL, last_seen TEXT);
CREATE TABLE IF NOT EXISTS docs(name TEXT PRIMARY KEY, rev INTEGER NOT NULL, content TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL,
    body TEXT NOT NULL, state TEXT NOT NULL, assignee TEXT, branch TEXT, summary TEXT, reason TEXT);
CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, actor TEXT,
    kind TEXT, data TEXT, via TEXT);
CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY, name TEXT NOT NULL, expires TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS agent_tokens(token_hash TEXT PRIMARY KEY, name TEXT NOT NULL, expires TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS section_tokens(token_hash TEXT PRIMARY KEY, name TEXT NOT NULL, section TEXT NOT NULL, mode TEXT NOT NULL, expires TEXT NOT NULL, last_used TEXT);
CREATE TABLE IF NOT EXISTS milestones(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, due TEXT);
CREATE TABLE IF NOT EXISTS channels(name TEXT PRIMARY KEY, created_by TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS attachments(id INTEGER PRIMARY KEY AUTOINCREMENT, task_id INTEGER NOT NULL,
    name TEXT NOT NULL, url TEXT NOT NULL, added_by TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS invites(code_hash TEXT PRIMARY KEY, name TEXT NOT NULL, payload TEXT NOT NULL,
    expires TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS room_settings(key TEXT PRIMARY KEY, value INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS plan_state(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS agent_seen(member TEXT NOT NULL, device TEXT NOT NULL DEFAULT '기본', ua TEXT NOT NULL, client TEXT, version TEXT,
    first_seen TEXT NOT NULL, last_seen TEXT NOT NULL, last_tool TEXT, state TEXT, until TEXT, PRIMARY KEY(member, device, ua));
CREATE TABLE IF NOT EXISTS usage(member TEXT NOT NULL, device TEXT NOT NULL, period TEXT NOT NULL, mode TEXT NOT NULL, runs INTEGER NOT NULL, usd REAL, received TEXT NOT NULL, PRIMARY KEY(member, device));  -- B1: 도우미가 보낸 사용량 누계. (멤버, 기기)마다 1행을 덮어쓴다
CREATE TABLE IF NOT EXISTS device_tokens(token_hash TEXT PRIMARY KEY, name TEXT NOT NULL, device TEXT NOT NULL,
    created TEXT NOT NULL, expires TEXT, last_used TEXT, UNIQUE(name, device));
CREATE TABLE IF NOT EXISTS wake_claims(member TEXT NOT NULL, key TEXT NOT NULL, device TEXT NOT NULL, ts TEXT NOT NULL, PRIMARY KEY(member, key));
CREATE TABLE IF NOT EXISTS read_state(member TEXT NOT NULL, scope TEXT NOT NULL, last_seq INTEGER NOT NULL, PRIMARY KEY(member, scope));
-- 이벤트가 10만 건이어도 task_list가 일마다 events 전체를 훑지 않게 한다(실측 32초 -> 인덱스 후 크게 줄어듦). 기존 DB는 열 때 한 번 만들어진다
CREATE INDEX IF NOT EXISTS events_task ON events(json_extract(data,'$.task'), seq);
CREATE INDEX IF NOT EXISTS events_reply ON events(json_extract(data,'$.reply_to'));  -- decide에 답이 있는지 사건 전체를 훑지 않고 본다
CREATE INDEX IF NOT EXISTS events_kind_task ON events(kind, json_extract(data,'$.task'), ts);  -- 일별 제출·생성 시각 묶음(GROUP BY)을 표를 안 읽고 한다
"""


class RoomError(Exception):
    """권한·상태·버전 규칙 위반. 메시지를 에이전트에게 그대로 보여 준다."""


class StaleConflict(RoomError):
    """seen_seq 낙관적 충돌. str(e)는 기존 형식(seen_seq=N 포함)을 유지하고 구조화 필드를 함께 싣는다."""

    def __init__(self, msg, latest_seq, summary_ko, changes):
        super().__init__(msg)
        self.latest_seq = latest_seq
        self.summary_ko = summary_ko
        self.changes = changes


OPT_RE = re.compile(r"^\s*(?:\d{1,2}[.)]|[-*•]|[A-Za-z][.)])\s+(\S.*)$")  # decide 글의 선택지 줄: "1) 가", "- 나", "A. 다"
PERSON_VIA = ("session", "room", "agent", "host")  # 글쓴이가 사람 계정인 토큰 종류(S3 규칙 3)


TAIL_MENTION_RE = re.compile(r"(?:\s+@[^\s@]+)+$")  # 선택지 끝의 "@이름"들: 단추 글에 받는 사람이 붙지 않게 한다(U-121)


def decide_options(text):
    """decide 글은 쓸 때 options를 저장하고 읽을 때 그 값을 쓴다. 그래서 이 떼기는 새 글에만 듣는다(options 저장 전 글은 예외)."""
    return [TAIL_MENTION_RE.sub("", m.group(1).strip()) for m in map(OPT_RE.match, (text or "").splitlines()) if m][:8]


HUMAN_ONLY_MSG = "이 동작은 사람이 로그인한 화면에서 한다"
PW_CONFIRM_MSG = "최종 승인 · 반려는 결정마다 본인 비밀번호(password)를 다시 넣어야 한다"
PW_CONFIRM_ACTS = ("review_decide", "agent_final_grant")  # 결정마다 비밀번호를 다시 묻는 사람 전용 동작(2026-11-19 사용자 결정 "매번 묻기", 2026-11-20 결재 1)
OLD_CLIENT_MSG = "이 프로그램은 옛 버전이다. 새 버전으로 바꾼다"  # 바뀐 입구·지운 입구가 옛 판의 요청에 돌려준다(M0a-21)
HUMAN_VIA = ("session",)  # 허용 목록: 새 토큰 종류와 via가 없는 행위자는 처음부터 거부된다
FIRST_VIA = ("room", "agent")  # 1차 검토(review_first)를 받는 토큰 종류: 리더의 프로젝트 토큰 · 리더 에이전트 토큰. 리더 열쇠 · 내부 행위자는 뺀다


def chain_exempt(actor):
    """리더 에이전트 토큰(추가 폴더 토큰 제외)은 연쇄 · 24시간 한도를 받지 않는다(2026-11-23 사용자 결정). 폭주 정지는 따로 받는다."""
    return actor["role"] == "owner" and actor.get("via") == "agent" and not actor.get("section")


class HumanOnly(RoomError):
    """사람 세션만 할 수 있는 동작. 화면용 입구가 403과 need=human으로 돌려주려고 따로 둔다."""


def need_human(actor):
    """사람 전용 결정의 검사(설계 2.3). 규칙 층에 이것 1개만 둔다."""
    if actor.get("via") not in HUMAN_VIA:
        raise HumanOnly(HUMAN_ONLY_MSG)


def _client_key(ua):
    """User-Agent의 클라이언트 이름(판 번호를 뺀 첫 낱말)."""
    return (ua or "?").replace("/", " ").split()[0][:40].lower() if (ua or "").strip() else "?"


def _pw_key(source):
    """비밀번호 실패의 주소 열쇠. 토큰 실패와 따로 센다(M3 묶음 2: 옛 토큰 프로그램이 비밀번호 로그인을 잠그지 않게)."""
    return "p:" + source if source else None


def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


# 병합되면 다른 팀원의 에이전트가 읽거나 실행하는 설정 파일. 바꾼 PR은 리더가 직접 확인한 뒤에만 승인할 수 있다.
PROTECTED_NAMES = {"claude.md", "claude.local.md", "agents.md", "gemini.md", ".mcp.json", ".gitmodules", ".envrc",
                   "madang.yaml", "madang.yml", "orca.yaml", "orca.yml"}  # 마당의 worktree 설치 훅·환경 레시피: 바뀌면 팀원 PC에서 명령이 실행될 수 있다
PROTECTED_DIRS = {".claude", ".codex", ".cursor", ".gemini", ".github", ".githooks", ".husky", ".vscode", ".agents", ".pi"}


PLAN_PATHS = set(planmod.PLAN_FILES.values())  # 계획 파일도 보호 파일이다(M6 결정 2): 바꾸면 일 목록이 바뀐다


def protected_files(files, extra=()):
    """경로의 어느 단계에 있든, 대소문자를 가리지 않고 보호 대상을 골라낸다(하위 폴더의 CLAUDE.md도 읽힌다).
    extra: 리더가 정한 보호 경로(clean_protect의 결과). 항목은 그 파일 또는 그 아래 전부다(설계 검토관문 K8)."""
    out = set()
    for f in files:
        parts = f.replace("\\", "/").lower().split("/")
        path = "/".join(parts)
        # 보호 폴더 이름은 마지막 마디에도 본다: 그 이름의 심볼릭 링크 · 파일이면 안의 파일 경로가 목록에 없다
        if (parts[-1] in PROTECTED_NAMES or any(p in PROTECTED_DIRS for p in parts) or path in PLAN_PATHS or path == planmod.PLAN_SOURCE.lower()
                or any(path == e or path.startswith(e + "/") for e in extra)):
            out.add(f)
    return sorted(out)


# 1차 검토 모델 · 노력(요청 A): 선택지가 곧 하한이다(사용자 의견 "Sonnet 5.5 medium 이상")
REVIEW_MODELS = ("claude-sonnet-5-5", "claude-opus-5-5")
REVIEW_EFFORTS = ("medium", "high", "xhigh")
# 서버 에이전트의 최종 검토(2026-11-20 결재 3 "다른 모델 · 높은 노력"): 선택지의 가장 높은 값
FINAL_MODEL, FINAL_EFFORT = REVIEW_MODELS[-1], REVIEW_EFFORTS[-1]
# 리더 에이전트 종류(2026-11-22 결재 "둘 중 하나만 켜기"): 무인 도우미(helper)나 Orca 봇(orca). 서버가 다른 쪽의 검토 호출을 거부한다
LEADER_AGENTS = ("helper", "orca")
ORCA_FIRST = ("Orca 봇", "모델 확인 안 됨")  # Orca 봇 모드의 1차 통과 · 최종 검토 기록(model · effort 자리). 모델을 서버가 확인할 수 없는 약한 검토다
FINAL_GRANT_MIN = 30  # 1회용 허가의 수명(분): 깨기 수 초 + 실행 한도 10분 × 2 + 재시도 대기 5분 = 25분에 여유 5분(설계 4.1)
PROTECT_MAX, PROTECT_LEN = 50, 200
_PROTECT_BAD = re.compile(r"[*?\[\]]")


def clean_protect(paths):
    """리더 보호 경로 목록을 검사하고 맞춘다(소문자, `\\`→`/`, 끝 `/` 지움, 중복 제거). 틀리면 RoomError.
    shortcut: 와일드카드는 받지 않는다. 패턴이 필요해지면 fnmatch로 넓힌다."""
    if not isinstance(paths, list) or len(paths) > PROTECT_MAX:
        raise RoomError(f"보호 경로는 목록이어야 하고 {PROTECT_MAX}개를 넘을 수 없다")
    out = []
    for p in paths:
        if not isinstance(p, str) or len(p) > PROTECT_LEN:
            raise RoomError(f"보호 경로는 글이어야 하고 {PROTECT_LEN}자를 넘을 수 없다")
        e = p.strip().replace("\\", "/").lower().rstrip("/")
        if not e or e.startswith("/") or ":" in e or ".." in e.split("/") or "" in e.split("/") or _PROTECT_BAD.search(e) or not e.isprintable():
            raise RoomError(f"보호 경로가 틀리다: {p!r}. 저장소 안의 상대 경로(예: firmware/ 또는 src/motor.py)를 쓴다. *, ?, .., 전체 경로는 받지 않는다")
        if e not in out:
            out.append(e)
    return out


def _limit(text, label, n=CHAT_MAX):
    """긴 글로 DB·PR을 부풀리지 못하게 한다. 글이 아닌 값은 거부한다."""
    if not isinstance(text, str) or len(text) > n:
        raise RoomError(f"{label} 값은 글이어야 하고 {n}자를 넘을 수 없다")


MAX_CHECKS, CHECK_TAIL = 10, 2000


def _clean_checks(checks):
    """제출에 붙는 검사 결과 목록을 확인한다: [{cmd: 글, ok: 참거짓, tail: 글(선택)}], 10개까지."""
    if checks is None:
        return []
    if not isinstance(checks, list) or len(checks) > MAX_CHECKS:
        raise RoomError(f"checks는 목록이어야 하고 {MAX_CHECKS}개를 넘을 수 없다")
    out = []
    for c in checks:
        if not isinstance(c, dict) or not isinstance(c.get("ok"), bool):
            raise RoomError("checks의 항목은 {cmd, ok(true/false), tail} 모양이어야 한다")
        _limit(c.get("cmd", ""), "검사 명령", 200)
        _limit(c.get("tail", ""), "검사 출력", CHECK_TAIL)
        out.append({"cmd": mask(c.get("cmd", "")), "ok": c["ok"], "tail": mask(c.get("tail", ""))})  # A14: 출력에 찍힌 토큰을 프로젝트에 남기지 않는다
    return out


def check_state(check_cmd, checks_json):
    """검토 화면용: None(검사 없음) / 'none'(검사 명령이 있는데 결과가 없다) / 'pass' / 'fail'."""
    checks = json.loads(checks_json) if checks_json else []
    if not checks:
        return "none" if check_cmd else None
    return "pass" if all(c["ok"] for c in checks) else "fail"


def _agent_text(v, n):
    """에이전트가 스스로 밝힌 글(이름·버전·User-Agent)은 표시용이다. 제어 문자를 지우고 n자로 자른다. 글이 아니면 None."""
    if not isinstance(v, str):
        return None
    return "".join(ch for ch in v if ch.isprintable()).strip()[:n] or None


def mcp_info(body):
    """MCP 요청 본문(JSON-RPC)에서 (에이전트 이름, 버전, 도구 이름)을 읽는다. 이름·버전은 initialize에만, 도구 이름은 tools/call에만 있다.
    읽을 수 없으면 (None, None, None). 에이전트가 스스로 밝힌 값이라 위조할 수 있다: 화면 표시에만 쓴다."""
    try:
        j = json.loads(body)
    except ValueError:  # UnicodeDecodeError도 ValueError다
        return None, None, None
    client = version = tool = None
    for m in j if isinstance(j, list) else [j]:
        if not isinstance(m, dict):
            continue
        p = m["params"] if isinstance(m.get("params"), dict) else {}
        if m.get("method") == "initialize" and isinstance(p.get("clientInfo"), dict):
            client, version = p["clientInfo"].get("name"), p["clientInfo"].get("version")
        elif m.get("method") == "tools/call":
            tool = p.get("name")
    return client, version, tool


def _pw_hash(pw, salt=None):
    """비밀번호는 scrypt 해시로만 저장한다(형식: scrypt$n$salt$hash). 평문은 저장·기록하지 않는다."""
    salt = salt or secrets.token_bytes(16)
    return f"scrypt$16384${salt.hex()}${hashlib.scrypt(pw.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=32).hex()}"


def _pw_ok(pw, stored):
    try:
        _, n, salt, want = stored.split("$")
        got = hashlib.scrypt(pw.encode(), salt=bytes.fromhex(salt), n=int(n), r=8, p=1, dklen=32).hex()
    except (ValueError, AttributeError):
        return False
    return hmac.compare_digest(got, want)


_DUMMY_PW = []


def _dummy_pw():  # 없는 이름도 같은 시간이 걸리게 한다(이름이 있는지 응답 시간으로 알아내지 못하게)
    if not _DUMMY_PW:
        _DUMMY_PW.append(_pw_hash("dummy-" + secrets.token_hex(8)))
    return _DUMMY_PW[0]


def _new_token(role):
    """리더는 사람이 직접 입력하므로 읽기 쉬운 토큰(소리 나는 글자 10개, 약 63비트)을 쓴다. 나머지는 무작위 128비트다."""
    if role != "owner":
        return secrets.token_hex(16)
    syl = [secrets.choice("bdfghjklmnprstvz") + secrets.choice("aeiou") for _ in range(10)]
    return "-".join("".join(syl[i:i + 2]) for i in range(0, 10, 2))


class _Con(sqlite3.Connection):
    """logged: 이 거래가 사건(events)을 썼다."""
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.logged = False

    def execute(self, *a, **k):
        try:
            return super().execute(*a, **k)
        except OverflowError:  # sqlite가 받지 못하는 큰 정수(2**70)는 500이 아니라 규칙 위반(400)이다. 정수 인자 검사를 동작마다 두지 않고 질의 입구 한 곳에서 한다
            raise RoomError("숫자가 너무 크다")


from .room_auth import AuthMixin  # noqa: E402  (섞기 클래스는 위의 이름을 room에서 가져간다)
from .room_chat import ChatMixin  # noqa: E402
from .room_task import TaskMixin  # noqa: E402


class Room(AuthMixin, TaskMixin, ChatMixin):
    def __init__(self, path, stale_hours=2.0, now=datetime.now, git=None, must_exist=False):
        self.path = path
        if not must_exist and not os.path.isfile(path):  # 새 프로젝트 · 시험만 파일을 만든다. must_exist면 아래 첫 _db()가 열기 오류를 낸다(G1 2겹)
            sqlite3.connect(path).close()
        self.host_check = None  # 리더 열쇠(bh_)을 서버장 Worker에 확인하는 함수. server.py가 입구가 있을 때만 정한다
        self.stale_hours = stale_hours
        self.now = now  # 시험에서 시계를 바꿔 끼운다
        self.writes = 0  # 이 프로세스가 사건(events)을 쓴 거래 수. 대기 요청(/api/events/wait)이 새 사건이 없으면 DB를 묻지 않게 하는 표지
        self.on_write = []  # writes 증가 시 호출할 선택적 콜백 목록(UI SSE 즉시 기상용)
        self._sha_cache = {}  # (branch, sha) -> (monotonic_ts, actual_sha) 10초 캐시
        self._diff_meta_cache = {}  # (pr, sha) -> (diff_stats, files_all)
        self._fail = {}  # 접속 주소 -> 최근 인증 실패 시각들(메모리). 서버를 다시 켜면 풀린다
        self._ips = set()  # (멤버, IP) 중 이번 실행에서 이미 기록을 확인한 것
        self._touched = {}  # (멤버, UA) -> (마지막으로 쓴 시각, 이름 · 버전 · 도구). agent_touch가 같은 값을 SEEN_EVERY 안에 다시 쓰지 않게 한다
        self._review_lock = threading.Lock()  # 제출 · 검토의 git 단계(거래 밖)를 한 번에 하나만: 같은 PR을 두 번 열거나 병합하지 않게 한다
        self._plan_lock = threading.Lock()  # 계획서 갱신(plan_sync)은 한 번에 하나: 승인 · 올리기 · main 감시가 같은 커밋을 두 번 적용하지 않게 한다
        self.git = git  # github_client.GitHub·local_client.Local 또는 같은 메서드를 가진 대역. None이면 git 연동 없이 동작한다
        with self._db() as db:
            db.executescript(SCHEMA)
            cols = {r["name"] for r in db.execute("PRAGMA table_info(tasks)")}
            for col, typ in (("sha", "TEXT"), ("pr", "INTEGER"), ("blocked_by", "TEXT"), ("risky", "TEXT"), ("plan_key", "TEXT"), ("due", "TEXT"), ("milestone", "INTEGER"), ("check_cmd", "TEXT"), ("checks", "TEXT"), ("conflict", "TEXT"),
                             ("kind", "TEXT"), ("plan_flag", "TEXT"), ("plan_summary", "TEXT"), ("plan_who", "TEXT"), ("device", "TEXT"), ("done_how", "TEXT"), ("scope", "TEXT"), ("temp_from", "TEXT")):  # temp_from: 임시 담당의 원래 담당(설계_병목재배정)  # done_how · scope: 계획서의 완료 · 범위(S17b 3.3)  # device: 맡은 기기(S17a (h))  # 기존 DB 보강. kind='plan' = 계획 변경 제안(M6)
                if col not in cols:
                    db.execute(f"ALTER TABLE tasks ADD COLUMN {col} {typ}")
            mcols = {r["name"] for r in db.execute("PRAGMA table_info(members)")}
            for col, typ in (("expires", "TEXT"), ("revoked", "INTEGER DEFAULT 0"), ("ts_login", "TEXT"), ("ip_bind", "TEXT"), ("git_user", "TEXT"),
                         ("pw_hash", "TEXT"), ("reset_hash", "TEXT"), ("reset_expires", "TEXT"),
                         ("can_review", "INTEGER NOT NULL DEFAULT 0"), ("can_review_protected", "INTEGER NOT NULL DEFAULT 0"), ("agent_paused", "INTEGER NOT NULL DEFAULT 0")):
                if col not in mcols:
                    db.execute(f"ALTER TABLE members ADD COLUMN {col} {typ}")
            if "via" not in {r["name"] for r in db.execute("PRAGMA table_info(events)")}:
                db.execute("ALTER TABLE events ADD COLUMN via TEXT")
            if "device" not in {r["name"] for r in db.execute("PRAGMA table_info(agent_seen)")}:  # S17a (h): 열쇠가 (멤버, 기기, UA)로 바뀐다. PK를 바꾸려면 표를 새로 만든다
                db.execute("ALTER TABLE agent_seen RENAME TO agent_seen_old")
                db.executescript(SCHEMA)
                db.execute("INSERT INTO agent_seen(member, ua, client, version, first_seen, last_seen, last_tool) "
                           "SELECT member, ua, client, version, first_seen, last_seen, last_tool FROM agent_seen_old")
                db.execute("DROP TABLE agent_seen_old")
            acols = {r["name"] for r in db.execute("PRAGMA table_info(agent_seen)")}
            for col in ("state", "until"):  # S17b 4.7: 도우미의 한도 상태(칩용). S17a 표 다시 만들기 뒤의 DB 보강
                if col not in acols:
                    db.execute(f"ALTER TABLE agent_seen ADD COLUMN {col} TEXT")
        with self._db() as db:  # DB 형식 1(M0a-15): 로그인 링크로 받은 옛 사람 세션을 모두 끊고 링크 표를 지운다. 한 거래로 한다
            if db.execute("PRAGMA user_version").fetchone()[0] < 1:
                db.execute("DELETE FROM sessions")
                db.execute("DROP TABLE IF EXISTS tickets")
                db.execute("PRAGMA user_version=1")

    @contextmanager
    def _db(self):
        if not os.path.isfile(self.path):  # 저장 위치를 잃었을 때 connect가 빈 DB를 새로 만들지 못하게 한다(오류 글은 SQLite와 같다)
            raise sqlite3.OperationalError("unable to open database file")
        con = sqlite3.connect(self.path, timeout=DB_TIMEOUT, factory=_Con)
        con.row_factory = sqlite3.Row
        try:
            yield con
            con.commit()
            if con.logged:  # 커밋 뒤에 올린다: 기다리는 쪽이 커밋 전 값을 보고 잠드는 일이 없다. V2: 대기 요청은 사건만 기다리므로 접속 시각 같은 쓰기로는 깨우지 않는다
                self.writes += 1
                for cb in list(self.on_write):
                    try:
                        cb()
                    except Exception:
                        pass
        finally:
            con.close()

    def latest_seq(self):
        """전역 최신 사건 번호(없으면 0)."""
        with self._db() as db:
            return db.execute("SELECT COALESCE(MAX(seq), 0) FROM events").fetchone()[0]

    def state_stamp(self, me):
        """/api/state ETag용 경량 지문 (max_seq, data_version_sig). 외부 CLI 쓰기 · read_state · agent_seen 변경까지 감지한다."""
        import os as _os
        with self._db() as db:
            max_seq = db.execute("SELECT COALESCE(MAX(seq), 0) FROM events").fetchone()[0]
            rs = db.execute("SELECT COUNT(*), COALESCE(SUM(last_seq), 0) FROM read_state WHERE member=?", (me["name"],)).fetchone()
            ag = db.execute("SELECT COUNT(*), COALESCE(MAX(last_seen), ''), COALESCE(MAX(state), '') FROM agent_seen").fetchone()
            mb = db.execute("SELECT COUNT(*), COALESCE(SUM(revoked), 0), COALESCE(SUM(can_review), 0), COALESCE(SUM(can_review_protected), 0), COALESCE(SUM(agent_paused), 0) FROM members").fetchone()
            ps = db.execute("SELECT COUNT(*), COALESCE(GROUP_CONCAT(k || '=' || COALESCE(v, '')), '') FROM plan_state").fetchone()
            dv = db.execute("PRAGMA data_version").fetchone()[0]
        fstat = ""
        if self.path and self.path != ":memory:":
            try:
                st = _os.stat(self.path)
                with open(self.path, "rb") as fh:
                    fh.seek(24)
                    chg = int.from_bytes(fh.read(4), "big")
                wal = ""
                if _os.path.exists(self.path + "-wal"):
                    ws = _os.stat(self.path + "-wal")
                    wal = f":{ws.st_mtime_ns}:{ws.st_size}"
                fstat = f"{chg}:{st.st_mtime_ns}:{st.st_size}{wal}"
            except OSError:
                fstat = ""
        raw = f"{dv}|{rs[0]}:{rs[1]}|{ag[0]}:{ag[1]}:{ag[2]}|{mb[0]}:{mb[1]}:{mb[2]}:{mb[3]}:{mb[4]}|{ps[0]}:{ps[1]}|{fstat}"
        sig = hashlib.blake2b(raw.encode("utf-8"), digest_size=6).hexdigest()
        return max_seq, sig

    def _log(self, db, who, kind, *, via=None, **data):
        """who: 행위자 dict(이름과 via를 쓴다) 또는 이름 문자열(via를 꼭 넘긴다). 이름으로 via를 짐작하지 않는다."""
        if isinstance(who, dict):
            actor, via = who["name"], who["via"]
            if who.get("device") and who["device"] != DEVICE_MAIN:  # S17a (h): 기기 사건을 남긴다('기본'은 옛 사건 모양 그대로). _stale_guard가 같은 기기의 사건을 알아본다
                data.setdefault("device", who["device"])
        elif via is None:
            raise ValueError(f"_log({kind}): 문자열 행위자에는 via가 필요하다")
        else:
            actor = who
        db.execute("INSERT INTO events(ts, actor, kind, data, via) VALUES(?,?,?,?,?)",
                   (self.now().isoformat(timespec="seconds"), actor, kind,
                    json.dumps(data, ensure_ascii=False), via))
        db.logged = True

    def _need(self, actor, *roles):
        if actor["role"] not in roles:
            need = " · ".join(role_ko(r) for r in roles)
            raise RoomError(f"권한 없음: 이 동작을 할 수 없는 역할이다 (현재: {role_ko(actor['role'])}, 필요: {need}). 리더에게 부탁한다")

    def _expiry(self, days):
        return (self.now() + timedelta(days=days)).isoformat(timespec="seconds") if days else None

    @staticmethod
    def check_name(name):
        """이름은 가지 이름·셸 스크립트·지시문에 들어가서 문자를 제한한다. 외부 계정(GitHub 등)을 만들기 전에도 검사한다."""
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,31}", name or ""):
            raise RoomError("닉네임은 영문자 · 숫자로 시작하고 영문자 · 숫자 · _ · - 만 쓴다(최대 32자)")

    @staticmethod
    def check_nick(name):
        Room.check_name(name)
        if len(name) > NICK_MAX:
            raise RoomError(f"닉네임은 {NICK_MAX}자 이내여야 한다")

    @staticmethod
    def check_git_user(git_user):
        """git 서비스(GitHub)의 사용자 이름 규칙: 영문자·숫자·하이픈, 하이픈으로 시작하지 않음, 39자 이하."""
        if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})", git_user or ""):
            raise RoomError("GitHub 사용자 이름은 영문자·숫자·하이픈이고 39자 이하여야 한다")

    def _add(self, db, name, role, days=None, git_user=None):
        if role not in ROLES:
            raise RoomError(f"역할은 {' · '.join(role_ko(r) for r in ROLES)} 중 하나여야 한다")
        self.check_name(name)
        if db.execute("SELECT 1 FROM members WHERE name=?", (name,)).fetchone():
            raise RoomError(f"이미 있는 멤버: {name}")
        token = _new_token(role)  # 평문은 이 반환값뿐이다. DB에는 해시만 저장한다.
        db.execute("INSERT INTO members(name, role, token_hash, expires, git_user) VALUES(?,?,?,?,?)",
                   (name, role, _hash(token), self._expiry(days), git_user or None))
        return token

    def bound_members(self):
        """M3 이전의 IP · Tailscale 결합 값이 남은 멤버(내보낸 멤버 제외). 결합은 M3에서 없어졌다(A8). 열은 옛 프로젝트 호환으로 남긴다."""
        with self._db() as db:
            return [r[0] for r in db.execute(
                "SELECT name FROM members WHERE revoked=0 AND (COALESCE(ip_bind,'')<>'' OR COALESCE(ts_login,'')<>'') ORDER BY name")]

    def clear_binds(self):
        """[관리] 모든 멤버의 결합 값을 지운다. 지운 멤버 이름을 돌려준다."""
        with self._db() as db:
            names = [r[0] for r in db.execute(
                "SELECT name FROM members WHERE COALESCE(ip_bind,'')<>'' OR COALESCE(ts_login,'')<>'' ORDER BY name")]
            if names:
                db.execute("UPDATE members SET ip_bind=NULL, ts_login=NULL")
                self._log(db, "admin", "member_binds_cleared", via="admin", names=names)
        return names

    def _locked(self, source, limit=AUTH_FAIL_MAX):
        if not source:
            return False
        q = self._fail.get(source)
        if q:
            while q and q[0] <= self.now() - AUTH_FAIL_WINDOW:
                q.pop(0)
            if not q:
                del self._fail[source]
        return len(q or ()) >= limit

    def _note_fail(self, source, limit=AUTH_FAIL_MAX):
        """실패를 센다. 이 실패로 잠금이 시작되면 True."""
        if not source:
            return False
        if len(self._fail) > 5000:  # 위조된 주소로 메모리를 채우지 못하게 비운다
            self._fail.clear()
        q = self._fail.setdefault(source, [])
        q.append(self.now())
        return len(q) == limit

    def _seen_ip(self, db, name, source, via):
        """멤버가 처음 보이는 IP로 접속하면 기록한다. 리더가 낯선 접속을 알아채는 용도(차단은 아니다)."""
        if not source or (name, source) in self._ips:
            return
        if len(self._ips) > 5000:
            self._ips.clear()
        self._ips.add((name, source))
        if db.execute("SELECT 1 FROM events WHERE kind='ip_seen' AND actor=? AND json_extract(data,'$.ip')=?",
                      (name, source)).fetchone():
            return
        known = db.execute("SELECT COUNT(*) FROM events WHERE kind='ip_seen' AND actor=?", (name,)).fetchone()[0]
        if known < IP_SEEN_MAX:
            self._log(db, name, "ip_seen", via=via, ip=source, first=known == 0)

    def member_ips(self, actor, limit=20):
        """[리더] 최근에 처음 보인 접속 IP와 에이전트 클라이언트(client 칸). first=False 이면 그 멤버에게 새 IP · 새 클라이언트다."""
        self._need(actor, "owner")
        with self._db() as db:
            return [{"ts": r["ts"], "member": r["actor"], "via": r["via"], **json.loads(r["data"])} for r in db.execute(
                "SELECT ts, actor, via, data FROM events WHERE kind IN ('ip_seen','client_seen') ORDER BY seq DESC LIMIT ?", (max(1, min(int(limit), 100)),))]

    def _git(self, fn, *args):
        try:
            return fn(*args)
        except GitError as e:
            raise RoomError(str(e))

    def _pr_comment(self, db, task_id, pr, text):
        """PR 댓글은 알림용이다. 실패해도 프로젝트의 상태 변경은 막지 않고 기록만 남긴다."""
        self._log_comment_fail(db, task_id, pr, [self._comment(pr, text)])

    def _comment(self, pr, text):
        """PR 댓글을 단다(거래 밖에서 부른다). -> 실패하면 오류 글, 성공하면 None."""
        try:
            self._git(self.git.comment, pr, text)
        except RoomError as e:
            return str(e)[:200]
        return None

    def _log_comment_fail(self, db, task_id, pr, errors):
        for err in filter(None, errors):
            self._log(db, "system", "pr_comment_failed", via="system", task=task_id, pr=pr, error=err)

    def _pr_state(self, pr):
        """'open', 'merged', 'closed'. 상태를 물을 수 없는 git 대역이면 'open'으로 본다."""
        fn = getattr(self.git, "pr_state", None)
        return self._git(fn, pr) if fn else "open"

    def _task(self, db, task_id):
        row = db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        if not row:
            raise RoomError(f"없는 일: {task_id}")
        return row

    # --- 계획 왕복(M6, docs/설계/설계_M6_계획왕복.md): 원본은 저장소 main의 벗/계획서.md ---
    PLAN_ACTOR = "system:plan"

    @staticmethod
    def _plan_get(db, k):
        r = db.execute("SELECT v FROM plan_state WHERE k=?", (k,)).fetchone()
        return r["v"] if r else None

    @staticmethod
    def _plan_set(db, k, v):
        db.execute("INSERT OR REPLACE INTO plan_state(k, v) VALUES(?,?)", (k, v))

    def migrated(self):
        """계획서를 저장소로 옮긴 프로젝트면 True(M6-1)."""
        with self._db() as db:
            return self._plan_get(db, "migrated") == "1"

    @staticmethod
    def _workers(db):
        return {r["name"] for r in db.execute("SELECT name FROM members WHERE role IN ('owner','member') AND revoked=0")}

    @staticmethod
    def _plan_tasks(db):
        return [dict(r) for r in db.execute("SELECT id, plan_key, kind, state, title, body, assignee, plan_who, blocked_by, due, check_cmd, done_how, scope, plan_flag, temp_from "
                                            "FROM tasks WHERE plan_key IS NOT NULL AND COALESCE(kind,'')<>'plan' ORDER BY id")]

    def _plan_check(self, db, text):
        """엄격 해석 + plan_diff. -> (해석, 비교, 첫 오류 또는 None). DB를 바꾸지 않는다."""
        p = planmod.parse(text, strict=True)
        d = planmod.plan_diff(p["items"], self._plan_tasks(db), self._workers(db))
        bad = (p["errors"] + d["violations"])[:1]
        return p, d, bad[0] if bad else None

    def plan_check(self, text):
        """올리기 · 제안 전에 부른다(M6-5 · M6-6). 오류면 RoomError, 통과면 4수."""
        if len(text.encode("utf-8")) > planmod.MAX_BYTES:
            raise RoomError(f"계획서는 {planmod.MAX_BYTES // 1000}KB까지")
        with self._db() as db:
            _, d, bad = self._plan_check(db, text)
        if bad:
            raise RoomError(f"계획서에 오류가 있다({bad['line']}줄): {bad['msg']}")
        return self._plan_counts(d)

    @staticmethod
    def _plan_counts(d):
        return {"new": len(d["new"]), "changed": len(d["changed"]), "gone": len(d["gone"]), "reassigned": len(d["reassigned"]), "frozen": len(d["frozen"]),
                "unassigned": len(d["unassigned"]),  # 담당 빈 일 경고(A58, U-E 5.3)
                **{k: len(d[k]) for k in planmod.WARNS}, "warn_keys": {k: d[k][:planmod.WARN_MAX] for k in planmod.WARNS}}  # S17b 4.5

    def _plan_note(self, db, tid, who, text):
        self._log(db, self.PLAN_ACTOR, "chat", via="system", **({"task": tid} if tid else {}), text=text[:CHAT_MAX], urgent=False, mentions=[w for w in who if w])

    def plan_sync(self, text, commit, route):
        """main의 계획서(commit의 글 text)로 프로젝트 DB의 일 목록을 맞춘다(M6 결정 6). 저장소를 읽지 않는다(호출자가 읽어 넘긴다).
        같은 커밋은 다시 적용하지 않는다. 오류 · 위반이 있으면 일을 바꾸지 않고 리더에게 1번 알린다(결정 7). 한 거래로 한다."""
        with self._plan_lock, self._db() as db:
            return self._sync(db, text, commit, route)

    def _sync_head(self, route, expect=None):
        """main의 머리 커밋과 그 계획서를 읽어 맞춘다. 호출자가 _plan_lock을 잡는다: 읽기와 적용 사이에 다른 갱신이 끼지 않는다.
        expect: 호출자가 넣은 계획서 글. 머리의 글이 다르면 그사이 프로젝트 밖 병합이 끼었다: 승인 대기로 보낸다."""
        head = self._git(self.git.branch_sha, self._main())
        with self._db() as db:
            if not head or self._plan_get(db, "commit") == head:
                return {"skip": True}
        data = self._git(self.git.read_file, planmod.PLAN_FILES["계획서"], head)
        text = data.decode("utf-8-sig", "replace") if data is not None else None
        if expect is not None and text != expect:
            route = "outside"
        with self._db() as db:
            return self._sync(db, text, head, route)

    def sync_main(self, route, expect=None):
        with self._plan_lock:
            return self._sync_head(route, expect)

    def plan_upload(self, text, put):
        """리더의 계획서 올리기(M6 4.2): 검사 → put() → 갱신을 잠금 1개 안에서 한다(검사한 계획서 = main에 들어간 계획서)."""
        with self._plan_lock:
            counts = self.plan_check(text)
            put()
            self._sync_head("upload", text)
        return counts

    def _sync(self, db, text, commit, route):
        """plan_sync의 몸통. 호출자가 _plan_lock과 거래를 잡는다. text가 None이면 main에 계획서가 없다(지워졌다).
        오류로 끝난 커밋은 commit을 고치지 않는다: 프로젝트 상태(멤버 추가 · 제출 검토)가 바뀌면 다음 감시가 다시 시도한다."""
        if self._plan_get(db, "commit") == commit:
            return {"skip": True}
        blob = hashlib.sha256(text.encode("utf-8")).hexdigest() if text is not None else "missing"
        if blob == self._plan_get(db, "plan_blob"):
            self._plan_set(db, "commit", commit)
            self._plan_wait_close(db, "main의 계획서가 이미 반영된 내용으로 돌아왔다")
            return {"same": True}
        p, d, bad = self._plan_check(db, text) if text is not None else (None, None, {"line": 0, "msg": "main에 벗/계획서.md가 없다(지워졌다). 파일을 되살린다"})
        if bad:
            if self._plan_get(db, "bad_blob") != blob:  # 같은 내용의 알림은 1번만 한다
                self._plan_set(db, "bad_blob", blob)
                self._plan_note(db, None, self._owner_names(db), f"[계획서 오류] main의 계획서({commit[:8]})를 일 목록에 반영하지 않았다. {bad['line']}줄: "
                                f"{mask(bad['msg'])[:200]}. 계획서를 고치거나 프로젝트 상태(멤버 · 제출 중인 일)를 맞추면 1시간 안에 다시 맞춘다")
                self._log(db, self.PLAN_ACTOR, "plan_sync_error", via="system", commit=commit, route=route, line=bad["line"], msg=mask(bad["msg"])[:200])
            if route == "outside":  # 대기 행이 옛 커밋에 묶여 결정할 수 없게 되지 않게 닫는다. 고친 계획서가 들어오면 다시 대기한다
                self._plan_wait_close(db, "main의 계획서에 오류가 있다([계획서 오류] 알림)")
            return {"error": bad}
        if route == "outside":  # 프로젝트 밖 병합은 리더 승인 전에 반영하지 않는다(2026-11-16 사용자 결재)
            return self._plan_wait(db, d, commit, blob)
        n = self._plan_apply(db, p, commit)
        self._plan_set(db, "commit", commit)
        self._plan_set(db, "plan_blob", blob)
        self._plan_set(db, "wait_rejected", None)
        self._log(db, self.PLAN_ACTOR, "plan_sync", via="system", commit=commit, route=route, **n)
        self._plan_wait_close(db, f"main의 계획서가 다른 경로({route})로 반영됐다")
        return n

    @staticmethod
    def _owner_names(db):
        return [r["name"] for r in db.execute("SELECT name FROM members WHERE role='owner' AND revoked=0")]

    PLAN_WAIT = "kind='plan' AND state='submitted' AND pr IS NULL AND sha NOT LIKE 'draft:%'"  # 프로젝트 밖 병합의 승인 대기 행(많아야 1개). 제안 행은 늘 PR이 있다
    PLAN_DRAFT = "kind='plan' AND state='submitted' AND sha LIKE 'draft:%'"  # 리더 에이전트의 계획서 초안 행(S17a (a), 많아야 1개)

    @staticmethod
    def is_draft(t):
        return t["kind"] == "plan" and (t["sha"] or "").startswith("draft:")

    def _plan_wait(self, db, d, commit, blob):
        """프로젝트 밖 병합의 계획 변경을 반영하지 않고 승인 대기 행 1개에 둔다. commit은 고치지 않는다: 승인할 때 _sync가 그 커밋을 반영한다.
        반려한 내용과 같은 계획서면 대기를 다시 만들지 않는다."""
        if blob == self._plan_get(db, "wait_rejected"):
            self._plan_set(db, "commit", commit)
            self._plan_wait_close(db, "main의 계획서가 반려한 내용으로 돌아왔다")
            return {"rejected": True}
        counts = self._plan_counts(d)
        row = db.execute(f"SELECT id, sha FROM tasks WHERE {self.PLAN_WAIT}").fetchone()
        if row and row["sha"] == commit:
            return {"wait": row["id"], **counts}
        if row:
            tid = row["id"]
            db.execute("UPDATE tasks SET sha=?, plan_summary=? WHERE id=?", (commit, json.dumps(counts), tid))
        else:
            tid = db.execute("INSERT INTO tasks(title, body, state, summary, sha, kind, plan_summary) VALUES(?,?,?,?,?,?,?)",
                             ("[프로젝트 밖 병합] main의 계획서 변경", "", "submitted", "git 서비스 화면에서 병합한 계획서 변경. 리더가 승인해야 일 목록에 반영한다",
                              commit, "plan", json.dumps(counts))).lastrowid
            self._plan_note(db, tid, self._owner_names(db), f"[승인 대기] main의 계획서가 프로젝트 밖에서 바뀌었다({commit[:8]}). 일 목록에 반영하지 않았다. "
                            f"검토에서 #{tid} 일을 승인하면 반영하고, 반려하면 반영하지 않는다")
        self._log(db, self.PLAN_ACTOR, "plan_wait", via="system", task=tid, commit=commit, **counts)
        return {"wait": tid, **counts}

    def _plan_wait_close(self, db, why):
        for r in db.execute(f"SELECT id FROM tasks WHERE {self.PLAN_WAIT}").fetchall():
            db.execute("UPDATE tasks SET state='rejected', reason=? WHERE id=?", (why, r["id"]))
            self._log(db, self.PLAN_ACTOR, "plan_wait_close", via="system", task=r["id"], reason=why)

    def _plan_wait_decide(self, actor, task_id, approve, reason, sha=""):
        """[리더 · 사람] 프로젝트 밖 병합의 대기 행을 결정한다. 승인: 그 커밋의 계획서를 반영한다. 반려: 반영하지 않는다.
        되돌리는 커밋은 만들지 않는다: main의 파일은 그대로라서 다음 반영(올리기 · 제안 승인)에 같이 들어간다. 그래서 리더에게 알린다."""
        if actor["role"] != "owner":
            raise RoomError("계획 변경 제안은 리더만 승인 · 반려한다")
        if not approve and not reason:
            raise RoomError("반려에는 사유가 필요하다")
        with self._plan_lock:
            head = self._git(self.git.branch_sha, self._main())
            with self._db() as db:
                t = self._task(db, task_id)
                if t["state"] != "submitted":
                    raise RoomError(f"검토할 수 없는 상태: {state_ko(t['state'])}")
                self._seen_check(t, sha)
                moved = head != t["sha"]
                if not moved:
                    text = self._plan_text_at(head)
                    state = "approved" if approve else "rejected"
                    db.execute("UPDATE tasks SET state=?, reason=? WHERE id=?", (state, reason or None, task_id))
                    self._log(db, actor, "review_decide", task=task_id, state=state, reason=reason)
                    if not approve:
                        self._plan_set(db, "commit", head)
                        self._plan_set(db, "wait_rejected", hashlib.sha256(text.encode("utf-8")).hexdigest())
                        self._plan_note(db, task_id, self._owner_names(db), f"[프로젝트 밖 병합 반려] main의 계획서({head[:8]})를 일 목록에 반영하지 않았다. main의 파일은 그대로다. "
                                        "다음 계획 변경 제안을 승인하면 이 내용도 같이 반영된다. 원하지 않으면 계획서를 고쳐 다시 올린다")
                        return {"id": task_id, "state": state}
                    res = self._sync(db, text, head, "outside_approved")
                    if "error" in res:
                        raise RoomError(f"지금 프로젝트 상태로 보면 계획서에 오류가 있다({res['error']['line']}줄): {res['error']['msg']}. 반려로 처리한다")
                    return {"id": task_id, "state": state, **res}
            self._sync_head("outside")  # 대기 행을 지금 main 머리로 다시 맞춘다
        raise RoomError("대기 건 뒤에 main이 또 바뀌었다. 대기 건을 지금 main으로 다시 맞췄다. 검토 목록을 다시 보고 결정한다")

    def _plan_apply(self, db, p, commit):
        """해석한 계획서를 DB에 반영한다(plan_sync의 거래 안). -> 4수 + frozen."""
        tasks = self._plan_tasks(db)
        by_key = {t["plan_key"]: t for t in tasks}
        keymap = {t["id"]: t["plan_key"] for t in tasks}
        items = {it["key"]: it for it in p["items"]}
        ids = {k: t["id"] for k, t in by_key.items()}
        n = {"new": 0, "changed": 0, "gone": 0, "reassigned": 0, "frozen": 0}
        skip = set()  # 승인된 일: 선행도 고치지 않는다
        for key in p["order"]:
            it, t = items[key], by_key.get(key)
            if t is None:
                tid = db.execute("INSERT INTO tasks(title, body, state, assignee, plan_who, plan_key, due, check_cmd, done_how, scope) VALUES(?,?,?,?,?,?,?,?,?,?)",
                                 (it["title"], it["body"], "assigned" if it["who"] else "open", it["who"], it["who"], key, it["due"], it["check"], it["done"], it["scope"])).lastrowid
                ids[key] = tid
                n["new"] += 1
                self._log(db, self.PLAN_ACTOR, "task_create", via="system", task=tid, title=it["title"], plan=key, **({"due": it["due"]} if it["due"] else {}))
                if it["who"]:
                    self._log(db, self.PLAN_ACTOR, "task_assign", via="system", task=tid, member=it["who"], previous=None)
                continue
            a, b = planmod.plan_content(it), planmod.task_content(t, keymap)
            if a == b or t["state"] == "approved":
                if a != b:
                    n["frozen"] += 1
                    skip.add(key)
                if t["plan_flag"] == "gone":  # 키가 다시 생겼다
                    db.execute("UPDATE tasks SET plan_flag=NULL WHERE id=?", (t["id"],))
                continue
            n["changed"] += 1
            st, who, flag, tell = t["state"], t["assignee"], t["plan_flag"] if t["plan_flag"] != "gone" else None, []
            moved = a["who"] != b["who"]
            n["reassigned"] += moved
            if st in ("open", "assigned", "rejected"):
                if moved:
                    who, st = a["who"], "assigned" if a["who"] else "open"
            elif st == "claimed":
                flag, tell = "changed", [t["assignee"]]
                if moved and a["who"]:  # 새 계획 담당에게 넘긴다(에이전트 판단 4). 없음이 되면 선점한 사람이 계속한다
                    who, st, tell = a["who"], "assigned", [t["assignee"], a["who"]]
            else:  # submitted: 담당 변경은 위반이라 여기 오지 않는다
                flag, tell = "changed", [t["assignee"]]
            before = self._task(db, t["id"]) if who and who != t["assignee"] else None  # _handover가 UPDATE 전의 전체 행(앞 담당 · 가지 · 요약)을 읽는다
            db.execute("UPDATE tasks SET title=?, body=?, plan_who=?, due=?, check_cmd=?, done_how=?, scope=?, state=?, assignee=?, plan_flag=?, temp_from=? WHERE id=?",
                       (it["title"], it["body"], it["who"], it["due"], it["check"], it["done"], it["scope"], st, who, flag,
                        None if moved else t["temp_from"], t["id"]))  # 계획서가 담당을 새로 정하면 임시 담당(빌림)은 끝난다
            if who != t["assignee"]:
                if who:  # 남의 가지 · 반려 사유를 비우고 [인계] 글을 남긴다(K15-1, U-E 5.4의 2)
                    self._handover(db, before, who)  # UPDATE 전의 행: 다시 읽으면 앞 담당이 이미 새 담당이다
                self._log(db, self.PLAN_ACTOR, "task_assign", via="system", task=t["id"], member=who, previous=t["assignee"])
            if flag:
                self._log(db, self.PLAN_ACTOR, "plan_changed", via="system", task=t["id"], assignee=who, flag=flag)  # 담당 도우미를 깨운다(K15-3)
            if tell:
                self._plan_note(db, t["id"], tell, f"[계획 바뀜] #{t['id']}의 계획 내용이 계획서 커밋 {commit[:8]}에서 바뀌었다. task_thread로 다시 읽고 바뀐 내용에 맞춰 이어 한다")
        plan_ids = set(ids.values())
        for key, it in items.items():  # 새 일이 먼저 생긴 뒤 선행을 번호로 채운다. 계획서 밖의 선행 일은 남긴다
            if key in skip or by_key.get(key, {}).get("state") == "approved":
                continue
            old = db.execute("SELECT blocked_by FROM tasks WHERE id=?", (ids[key],)).fetchone()["blocked_by"]
            keep = [i for i in (json.loads(old) if old else []) if i not in plan_ids]
            new = list(dict.fromkeys([ids[k] for k in it["deps"]] + keep))
            if new != (json.loads(old) if old else []):
                db.execute("UPDATE tasks SET blocked_by=? WHERE id=?", (json.dumps(new) if new else None, ids[key]))
        for key, t in by_key.items():
            if key not in items and t["plan_flag"] != "gone":
                n["gone"] += 1
                db.execute("UPDATE tasks SET plan_flag='gone' WHERE id=?", (t["id"],))
                self._log(db, self.PLAN_ACTOR, "plan_changed", via="system", task=t["id"], assignee=t["assignee"], flag="gone")
                if t["assignee"] and t["state"] in ("assigned", "claimed", "rejected", "submitted"):
                    self._plan_note(db, t["id"], [t["assignee"]], f"[계획에서 빠짐] #{t['id']} 일이 계획서 커밋 {commit[:8]}에서 빠졌다. 일을 멈추고 task_note로 리더에게 확인한다")
        return n

    def _main(self):
        fn = getattr(self.git, "default_branch", None)
        return self._git(fn) if fn else "main"

    def plan_migrate(self, actor, confirm_public=False):
        """[리더 · 사람] 계획서와 기준 문서를 저장소 main의 벗/ 폴더로 옮긴다(M6-0 · M6-1, 설계 5절). 일 목록은 바꾸지 않는다(diff 0 검사).
        GitHub 방식은 공개 저장소에 들어가므로 confirm_public=true가 필요하다. 커밋 1개로 넣고 그 커밋으로 plan_sync(route=migrate)를 부른다."""
        need_human(actor)
        self._need(actor, "owner")
        if not self.git or not hasattr(self.git, "read_file"):
            raise RoomError("git 저장소가 없는 프로젝트는 계획서를 옮기지 못한다")
        github = hasattr(self.git, "commit_files")
        if github and confirm_public is not True:
            raise RoomError("계획서와 지시서가 공개 저장소에 들어간다. 확인(confirm_public=true)한 뒤에 옮긴다")
        with self._plan_lock:
            with self._db() as db:
                if self._plan_get(db, "migrated") == "1":
                    raise RoomError("이미 옮긴 프로젝트다")
                tasks, members = self._plan_tasks(db), self._workers(db)
                docs = {r["name"]: r["content"] for r in db.execute("SELECT name, content FROM docs")}
            used, rename = {t["plan_key"] for t in tasks}, {}
            for t in tasks:  # 옛 가져오기가 만든 키(부모키/제목)는 엄격 형식에 맞지 않아 새 키를 준다
                if not planmod.KEY_RE.fullmatch(t["plan_key"]):
                    k = f"t{t['id']}"
                    while k in used:
                        k += "x"
                    used.add(k)
                    rename[t["id"]] = k
            view = [dict(t, plan_key=rename.get(t["id"], t["plan_key"]), plan_who=w if (w := t["temp_from"] or t["assignee"]) in members else None) for t in tasks]  # 빌린 일은 원래 담당으로 쓴다
            text, warns = planmod.plan_export(view, members)
            p = planmod.parse(text, strict=True)
            d = planmod.plan_diff(p["items"], view, members)
            if p["errors"] or any(d[k] for k in ("new", "changed", "gone", "reassigned", "violations")):
                bad = (p["errors"] + d["violations"])[:1]
                raise RoomError("옮기면 일이 바뀌어서 옮기지 않았다" + (f"({bad[0]['line']}줄: {bad[0]['msg']})" if bad else f": {self._plan_counts(d)}")
                                + ". 일의 제목에 | 를 쓰거나 설명에 - 로 시작하는 줄이 있으면 고친 뒤 다시 한다")
            have = self._git(self.git.read_file, planmod.PLAN_FILES["계획서"])
            resume = have is not None and self._same_plan(have, view, members)
            if not resume and any(self._git(self.git.read_file, path) is not None for path in planmod.PLAN_FILES.values()):
                raise RoomError("main에 벗/ 계획 파일이 이미 있다. 덮어쓰지 않는다")
            files = {planmod.PLAN_FILES["계획서"]: text.encode("utf-8"),
                     planmod.PLAN_FILES["작업문서"]: docs.get("작업문서", "").encode("utf-8"), planmod.PLAN_FILES["지시서"]: docs.get("지시서", "").encode("utf-8")}
            msg = "벗: 계획서와 기준 문서를 저장소로 옮긴다"
            if resume:  # 앞 시도가 main에 커밋한 뒤 끊겼다: 그 계획서로 남은 단계만 한다
                text = have.decode("utf-8-sig", "replace")
            elif github:
                branch = f"member/{actor['name']}/beot-migrate-{self.now().strftime('%Y%m%d%H%M%S')}"
                sha = self._git(self.git.commit_files, branch, files, msg)
                self._git(self.git.merge_pr, self._git(self.git.open_pr, branch, msg, "계획서 · 작업문서 · 지시서(벗 M6 옮기기)"), sha)
            else:
                self._git(self.git.put_files, files, msg)
            head = self._git(self.git.branch_sha, self._main())
            with self._db() as db:
                for t in view:
                    db.execute("UPDATE tasks SET plan_key=?, plan_who=? WHERE id=?", (t["plan_key"], t["plan_who"], t["id"]))
                self._plan_set(db, "migrated", "1")
                self._log(db, actor, "plan_migrate", commit=head, tasks=len(view), renamed={str(k): v for k, v in rename.items()}, warnings=warns[:20])
                n = self._sync(db, text, head, "migrate")
                if n.get("error") or any(n.get(k) for k in ("new", "changed", "gone", "reassigned")):  # 일어나면 안 된다(diff 0을 봤다)
                    self._log(db, actor, "plan_migrate_mismatch", result=n)
                    self._plan_note(db, None, [actor["name"]], f"[계획서 옮기기] 옮긴 뒤 갱신이 일을 바꿨다({n}). 일 목록을 확인한다")
        return {"migrated": True, "commit": head, "tasks": len(view), "renamed": len(rename), "warnings": warns}

    def plan_propose(self, actor, branch, summary):
        """계획 변경 제안(M6 4.1). 계획 파일만 고친 member/<내 이름>/… 가지를 제출한다. 리더(사람)가 최종 승인하면 병합하고 갱신한다.
        가지가 main을 포함해야 한다(병합 결과 = 검사한 내용). 오류 · 위반 · 계획 파일 밖의 변경이면 PR을 닫고 거부한다. 1차 검토는 없다."""
        self._need(actor, *WORKERS)
        _limit(summary, "요약")
        summary = mask(summary)
        if not (self.git and self.migrated()):
            raise RoomError("계획서를 저장소로 옮긴 프로젝트에서만 계획 변경을 제안한다")
        if not branch.startswith(f"member/{actor['name']}/"):
            raise RoomError(f"가지 이름은 member/{actor['name']}/로 시작해야 한다")
        sha = self._git(self.git.branch_sha, branch)
        if not sha:
            raise RoomError(f"원격 저장소에 가지가 없다: {branch}. 먼저 push한다")
        if not self._git(self.git.contains_main, branch):
            raise RoomError("가지가 지금 main을 포함하지 않는다. main을 받아(git fetch · merge) 다시 push한 뒤 부른다")
        pr = self._git(self.git.open_pr, branch, f"[계획 변경] {summary[:80]}", summary)
        try:
            files = self._plan_files_check(pr, sha)
            text = self._plan_text_at(sha)
            with self._db() as db:
                _, d, bad = self._plan_check(db, text)
                if bad:
                    raise RoomError(f"계획서에 오류가 있다({bad['line']}줄): {bad['msg']}")
                counts = self._plan_counts(d)
                tid = db.execute("INSERT INTO tasks(title, body, state, assignee, branch, summary, sha, pr, risky, kind, plan_summary) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                                 (f"[계획 변경] {summary[:80]}", "", "submitted", actor["name"], branch, summary, sha, pr,
                                  json.dumps(files, ensure_ascii=False), "plan", json.dumps(counts))).lastrowid
                self._log(db, actor, "plan_propose", task=tid, branch=branch, sha=sha, pr=pr, **counts)
        except RoomError:
            self._git(self.git.close_pr, pr)  # 거부한 제안의 PR은 닫는다(4.1 단계 4 · 5)
            raise
        return {"id": tid, "state": "submitted", "pr": pr, "summary": counts}

    # --- 계획서 초안(S17a (a), 설계_S17 2.1): 리더 에이전트가 벗/PLAN.md를 읽고 낸다. 리더(사람)가 승인하면 서버가 main에 커밋한다 ---
    def _main_plan_hash(self):
        """main의 계획서 내용 해시. 초안의 기준(draft_base)이다: 계획서와 관계없는 커밋(문서함 올리기)으로 승인이 거부되지 않게 커밋 대신 내용을 본다."""
        data = self._git(self.git.read_file, planmod.PLAN_FILES["계획서"])
        return hashlib.sha256(data or b"").hexdigest()

    def plan_draft(self, actor, text, summary=""):
        """[리더 에이전트] 계획서 초안을 낸다. 엄격 해석을 통과하면 초안 행 1개(대기 중이면 같은 행을 바꾼다)에 둔다. 승인 전에는 일 목록 · main을 바꾸지 않는다."""
        if actor["role"] != "owner" or actor.get("via") not in FIRST_VIA or actor.get("section"):
            raise RoomError("계획서 초안은 리더의 에이전트가 낸다. 사람은 계획서를 직접 올린다")
        if not isinstance(text, str) or not isinstance(summary, str):
            raise RoomError("text · summary는 글이어야 한다")
        _limit(summary, "요약", 200)
        if len(text.encode("utf-8")) > planmod.MAX_BYTES:
            raise RoomError(f"계획서는 {planmod.MAX_BYTES // 1000}KB까지")
        if not (self.git and self.migrated()):
            raise RoomError("계획서를 저장소로 옮긴 프로젝트에서만 초안을 낸다")
        base = self._main_plan_hash()  # git은 거래 밖에서 읽는다
        sha = "draft:" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
        with self._db() as db:
            p = db.execute("SELECT agent_paused FROM members WHERE name=?", (actor["name"],)).fetchone()
            if p and p["agent_paused"]:
                raise RoomError("리더가 에이전트를 멈췄다. 사람이 로그인한 화면에서 풀 때까지 초안을 내지 못한다")
            _, d, bad = self._plan_check(db, text)
            if bad:
                raise RoomError(f"계획서에 오류가 있다({bad['line']}줄): {bad['msg']}")
            counts = json.dumps(self._plan_counts(d))
            row = db.execute(f"SELECT id FROM tasks WHERE {self.PLAN_DRAFT}").fetchone()
            if row:  # 리더가 PLAN.md를 다시 올렸다: 새 초안이 버려지지 않게 같은 행을 바꾼다
                tid = row["id"]
                db.execute("UPDATE tasks SET sha=?, summary=?, plan_summary=? WHERE id=?", (sha, mask(summary), counts, tid))
            else:
                tid = db.execute("INSERT INTO tasks(title, body, state, assignee, summary, sha, kind, plan_summary) VALUES(?,?,?,?,?,?,?,?)",
                                 ("[계획서 초안] PLAN.md에서", "", "submitted", actor["name"], mask(summary), sha, "plan", counts)).lastrowid
            self._plan_set(db, "draft", text)
            self._plan_set(db, "draft_base", base)
            self._log(db, actor, "plan_draft", task=tid, sha=sha, replaced=bool(row), **json.loads(counts))
        return {"id": tid, "state": "submitted", "sha": sha, "summary": json.loads(counts), "replaced": bool(row)}

    def _draft_end(self, db, task_id, state, reason, actor):
        db.execute("UPDATE tasks SET state=?, reason=? WHERE id=?", (state, reason or None, task_id))
        self._plan_set(db, "draft", None)
        self._plan_set(db, "draft_base", None)
        self._log(db, actor, "review_decide", task=task_id, state=state, reason=reason)

    def _plan_draft_decide(self, actor, task_id, approve, reason, draft_sha, sha=""):
        """[리더 · 사람] 초안 행을 결정한다. 승인: 지금 프로젝트 상태로 다시 검사 → main에 커밋 → 갱신. 반려: 초안을 지우고 리더에게 알린다.
        잠금 순서는 _plan_lock → DB다(프로젝트 밖 병합 대기 행과 같다)."""
        need_human(actor)
        if actor["role"] != "owner":
            raise RoomError("계획서 초안은 리더만 승인 · 반려한다")
        if not approve and not reason:
            raise RoomError("반려에는 사유가 필요하다")
        with self._plan_lock:
            with self._db() as db:
                t = self._task(db, task_id)
                if t["state"] != "submitted":
                    raise RoomError(f"검토할 수 없는 상태: {state_ko(t['state'])}")
                if draft_sha != t["sha"]:  # 보는 동안 새 초안으로 바뀌었다(바꿔치기 막기)
                    raise RoomError("초안이 바뀌었다. 다시 보고 결정한다")
                self._seen_check(t, sha)
                if not approve:
                    self._draft_end(db, task_id, "rejected", reason, actor)
                    self._plan_note(db, task_id, self._owner_names(db), f"[초안 반려] 계획서 초안(#{task_id})을 반려했다. 사유: {mask(reason)[:300]}. "
                                    "PLAN.md를 고쳐 다시 올리면 리더 에이전트가 새로 낸다")
                    return {"id": task_id, "state": "rejected"}
                if (w := db.execute(f"SELECT id FROM tasks WHERE {self.PLAN_WAIT}").fetchone()):
                    raise RoomError(f"프로젝트 밖 병합의 계획 변경 건(#{w['id']})이 승인 대기 중이다. 그것을 먼저 승인 · 반려한다")
                text, base = self._plan_get(db, "draft"), self._plan_get(db, "draft_base")
                if text is None:
                    raise RoomError("초안 글이 없다. 리더 에이전트가 새로 낸다")
                bad = self._plan_check(db, text)[2]
            if bad:
                raise RoomError(f"지금 프로젝트 상태로 보면 초안에 오류가 있다({bad['line']}줄): {bad['msg']}. 반려하고 새로 내게 한다")
            if self._main_plan_hash() != base:
                raise RoomError("초안 뒤에 계획서가 바뀌었다. 리더 에이전트가 새로 낸다")
            files, msg = {planmod.PLAN_FILES["계획서"]: text.encode("utf-8")}, "벗: 계획서 초안 반영"
            try:
                if hasattr(self.git, "commit_files"):  # GitHub: plan_migrate와 같은 길(가지 → PR → 병합)
                    branch = f"member/{actor['name']}/beot-plan-draft-{self.now().strftime('%Y%m%d%H%M%S')}"
                    sha = self.git.commit_files(branch, files, msg)
                    self.git.merge_pr(self.git.open_pr(branch, msg, "PLAN.md에서 만든 계획서 초안(벗 S17)"), sha)
                else:
                    self.git.put_files(files, msg)
            except (MergeConflict, GitError) as e:
                raise RoomError(f"main에 넣지 못했다: {e}. 초안을 반려하고 다시 낸다")
            with self._db() as db:
                self._draft_end(db, task_id, "approved", reason, actor)
            res = self._sync_head("review", text)
        self.conflict_scan()
        return {"id": task_id, "state": "approved", **{k: v for k, v in res.items() if k != "skip"}}

    def _draft_diff(self, t):
        """초안 행의 바뀐 줄: main의 계획서와 초안 글의 difflib 결과를 diff_view 형식(파일 1개)으로 준다."""
        with self._db() as db:
            text = self._plan_get(db, "draft") or ""
        old = (self._git(self.git.read_file, planmod.PLAN_FILES["계획서"]) or b"").decode("utf-8-sig", "replace")
        name = planmod.PLAN_FILES["계획서"]
        patch = "".join(difflib.unified_diff(old.splitlines(True), text.splitlines(True), "a/" + name, "b/" + name))
        return [{"name": name, "patch": patch}]

    def _plan_files_check(self, pr, sha):
        files = self._git(self.git.pr_files, pr, sha)
        other = [f for f in files if f.replace("\\", "/") not in PLAN_PATHS]
        if not files or other:
            raise RoomError("계획 변경 제안은 벗/ 계획 파일만 바꾼다" + (f": 다른 파일 {', '.join(other[:5])}" if other else "") + ". 다른 변경은 일로 제출한다")
        return sorted(files)

    def _plan_text_at(self, ref):
        data = self._git(self.git.read_file, planmod.PLAN_FILES["계획서"], ref)
        if data is None:
            raise RoomError("벗/계획서.md가 없다. 계획서는 지우지 않는다")
        return data.decode("utf-8-sig", "replace")

    def main_watch(self):
        """main의 새 머리 커밋을 계획서에 맞춘다(M6 결정 9, 프로젝트 밖의 병합). 주기 실행과 프로젝트를 켤 때 부른다. 옮기지 않은 프로젝트는 아무것도 하지 않는다."""
        if not self.git or not self.migrated():
            return None
        return self.sync_main("outside")  # 계획서를 지웠으면 모든 일을 "없어진 일"로 만들지 않고 리더에게 알린다

    def plan_prompt(self, actor, source="goal"):
        """[리더] 첫 계획서를 쓰게 하는 에이전트 프롬프트(K17-2). 지금 팀원 이름으로 담당 · 예시를 채운다. 리더는 담당 후보에 넣지 않는다(리더 폴더는 일을 하지 않는다).
        source="plan"(S17a (a)): 목표를 묻지 않고 리더가 쓴 벗/PLAN.md를 이 형식으로 바꿔 plan_draft로 낸다."""
        self._need(actor, "owner")
        if source not in ("goal", "plan"):
            raise RoomError("source는 goal 또는 plan")
        with self._db() as db:
            names = sorted(r["name"] for r in db.execute("SELECT name FROM members WHERE role='member' AND revoked=0"))
        who = (names + ["없음", "없음"])[:2]
        github = hasattr(self.git, "commit_files")
        save = (f"GitHub 화면에서 벗/계획서.md를 올리고 새 가지 이름을 member/{actor['name']}/plan-first로 정해 PR을 만든 뒤 병합한다"
                "(다른 가지 이름은 저장소 규칙이 막는다. 프로젝트가 1시간 안에, 또는 프로젝트를 다시 켤 때 승인 대기로 올린다. 프로젝트 화면의 검토에서 승인하면 일 목록이 생긴다)" if github
                else "프로젝트 화면의 파일 탭에서 폴더 칸에 벗을 넣고 이 파일을 올린다")
        team = "팀원(담당 후보): " + (", ".join(names) if names else "아직 없음(담당은 모두 없음으로 쓴다)") + ". 리더는 담당으로 쓰지 않는다."
        head = ([f"`{planmod.PLAN_SOURCE}`를 읽고 아래 형식으로 바꾼다. 담당은 비워도 된다(자동 분배 프로젝트에서는 한가한 팀원이 맡는다).", team,
                 "파일로 저장하지 않는다. 다 쓰면 계획서 글 전체를 `plan_draft`(text)로 낸다. 오류로 거부되면 고쳐 다시 낸다. 리더가 검토 화면에서 승인하면 일 목록이 생긴다."]
                if source == "plan" else
                ["너는 팀 프로젝트의 계획서를 쓰는 에이전트다. 먼저 나에게 프로젝트 목표를 한 번 묻는다. 인원은 묻지 않는다.", team,
                 "답을 받으면 아래 형식의 마크다운 파일 1개를 이 폴더에 벗/계획서.md로 저장한다. git 명령은 쓰지 않는다.",
                 f"저장한 뒤 리더에게 1줄로 알린다: '{save}'."])
        lines = [*head, "",
            "형식 규칙",
            "- 첫 줄: # 계획서: <제목>",
            "- 일은 '- '로 시작하는 목록이다. 한 줄에 일 하나: - [키] 제목 | 담당: 이름 | 선행: 키, 키",
            "- 모든 일에 [키]를 붙인다. 키는 영문 소문자 · 숫자 · - · _만 써서 짧게(24자 이내) 정하고 겹치지 않게 한다.",
            "- 담당은 위 팀원 이름 중 하나 또는 없음이다. 일이 고르게 나뉘게 고른다.",
            "- 들여쓰기는 2칸이다. 들여쓴 일은 바로 위 일이 승인된 뒤에 시작한다.",
            "- `선행:`은 바로 위 일 말고 더 기다려야 하는 일의 키다. 필요할 때만 쓴다. 서로를 기다리는 순환은 만들지 않는다.",
            "- 일 아래에 더 들여쓴 글은 그 일의 설명이다(1~3줄). 설명 줄은 - 로 시작하지 않는다.",
            "- `마감:`은 선택이다(| 마감: 2026-12-01). `검사:`도 선택이다. 에이전트가 제출 전에 돌릴 시험 명령을 200자 이내로 쓴다(| 검사: python -m pytest).",
            "- 모든 일에 `검사:` 또는 `완료:`를 쓴다. 완료는 사람이 그대로 확인할 수 있는 글(파일 · 명령 · 수)로 쓴다(| 완료: tests/test_x.py 통과, 200자 이내).",
            "- 고칠 파일을 알면 `범위:`를 쓴다(| 범위: beot/x.py, docs/, 10개 이내). 다른 일과 겹치지 않게 나눈다.",
            "- 한 일은 한 사람이 하루 안에 끝낼 크기로 나눈다. 깊이는 6단계 이하.", "",
            "예시",
            "# 계획서: 쇼핑몰 만들기",
            f"- [plan] 기획서 쓰기 | 담당: {who[0]}",
            f"  - [ui] 화면 시안 | 담당: {who[1]}",
            "    메인 · 상품 · 장바구니 화면",
            "  - [api] 서버 API | 담당: 없음",
            f"- [test] 통합 시험 | 선행: ui, api | 담당: {who[0]}"]
        return {"text": "\n".join(lines)}

    @staticmethod
    def _same_plan(data, view, members):
        p = planmod.parse(data.decode("utf-8-sig", "replace"), strict=True)
        d = planmod.plan_diff(p["items"], view, members)
        return not p["errors"] and not any(d[k] for k in ("new", "changed", "gone", "reassigned", "violations"))

    def plan_flag_clear(self, actor, task_id):
        """[리더] 계획 바뀜 · 없어진 일 표지를 지운다(에이전트 판단 3). 없어진 일은 계획서 밖의 일이 된다(키 · 계획 담당을 비운다):
        키가 남으면 다음 갱신이 다시 "없어진 일"로 만든다."""
        need_human(actor)
        self._need(actor, "owner")
        with self._db() as db:
            t = self._task(db, task_id)
            db.execute("UPDATE tasks SET plan_flag=NULL" + (", plan_key=NULL, plan_who=NULL" if t["plan_flag"] == "gone" else "") + " WHERE id=?", (task_id,))
            self._log(db, actor, "plan_flag_clear", task=task_id)
            return {"id": task_id, "plan_flag": None}

