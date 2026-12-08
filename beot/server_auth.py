"""프로젝트 서버의 멤버 초대 · 토큰 · 로그인 경로. server.py가 불러 등록한다(⑨ 분리: 동작은 그대로).
시험이 바꿔 끼우는 server의 전역(room · git · PUBLIC_URL · GIT_*)은 srv.로 부를 때마다 읽는다."""
import re
import secrets
import threading
import time
from asyncio import to_thread
from urllib.parse import urlencode

from starlette.responses import JSONResponse, RedirectResponse

from . import server as srv
from .room import OLD_CLIENT_MSG, RoomError, need_human
from .server import INVITE_HOURS, TOKEN_DAYS, _local, _src, _token, mcp


# --- 리더 전용 멤버 관리(화면에서 부른다) ---
def _invite_info(name, rtok, gtok):
    """초대 코드에 담는 연결 정보. GitHub 방식은 git 토큰이 없다(팀원이 본인 GitHub 로그인으로 push한다)."""
    info = dict(room_url=srv.PUBLIC_URL, git_url=srv.GIT_URL, repo=srv.GIT_REPO, name=name, room_token=rtok)
    info["git_provider"] = srv.GIT_PROVIDER
    if srv.GIT_PROVIDER != "github":
        info["git_token"] = gtok
    return info


def _issue(name, role, new, git_user=None, me=None):
    """토큰을 새로 만들고 팀원에게 줄 정보를 돌려준다. 코드와 토큰은 이 응답에만 있고 어디에도 남지 않는다.
    보기 전용은 git이 필요 없어서 프로젝트 토큰을 그대로 준다. 그 밖의 역할은 일회용 초대 코드를 준다."""
    if role == "viewer":
        token = srv.room.admin_add(name, role, TOKEN_DAYS, by=me) if new else srv.room.rotate(name, TOKEN_DAYS, by=me)
        return {"name": name, "role": role, "token": token, "room_url": srv.PUBLIC_URL}
    github = srv.GIT_PROVIDER == "github"
    local = srv.GIT_PROVIDER == "local"
    gtok = None
    rtok = srv.room.admin_add(name, role, TOKEN_DAYS, git_user=git_user, by=me) if new else srv.room.rotate(name, TOKEN_DAYS, by=me)
    if local:
        gtok = srv.room._git(srv.git.ensure_member, name)  # admin_add가 이미 한 번 불렀지만 그 토큰은 버려졌다. 새로 받아 초대에 담는다
    if github and not new:
        srv.room.git_ensure(name)  # GitHub 초대는 7일 뒤 만료된다. 다시 보낸다(내보냈던 사람은 rotate가 이미 보냈다)
    code = srv.room.invite_create(name, _invite_info(name, rtok, gtok), INVITE_HOURS, by=me)
    out = {"name": name, "role": role, "code": code, "room_url": srv.PUBLIC_URL, "hours": INVITE_HOURS, "provider": srv.GIT_PROVIDER}
    if github:
        out["git_invite_url"] = f"{srv.GIT_URL}/{srv.GIT_REPO}/invitations"  # 팀원이 GitHub 초대를 수락하는 주소
    return out


def _need_invite_setup(role):
    if not srv.PUBLIC_URL:
        raise RoomError("프로젝트 주소(ROOM_PUBLIC_URL)가 프로젝트 서버에 설정되지 않았다. 설정한 뒤 프로젝트를 다시 켠다")
    if role != "viewer" and not (srv.git and srv.GIT_URL):
        raise RoomError("git 연동(ROOM_GIT=github 또는 local)이 없어 초대 코드를 만들 수 없다")


def _member(me, name):
    srv.room._need(me, "owner")
    row = next((m for m in srv.room.members_list(me) if m["name"] == name), None)
    if not row:
        raise RoomError(f"없는 멤버: {name}")
    if row["role"] == "owner":
        raise RoomError("리더는 이 동작의 대상이 아니다")
    return row


def member_add(me, name, role="member", git_user=None):
    """[리더] 멤버를 만들고 초대 정보(초대 코드 또는 보기 전용 토큰)를 돌려준다.
    GitHub 방식에서 팀원(member)은 GitHub 사용자 이름(git_user)이 필요하다. 다른 방식에서는 쓰지 않는다."""
    need_human(me)
    srv.room._need(me, "owner")
    if role not in ("member", "viewer"):
        raise RoomError("역할은 member 또는 viewer다")
    srv.room.check_nick(name)  # 외부 계정을 만들기 전에 이름부터 검사한다(화면에서 만드는 이름은 10자 이내)
    if srv.GIT_PROVIDER == "github" and role == "member":
        srv.room.check_git_user(git_user)
    else:
        git_user = None
    if any(m["name"] == name for m in srv.room.members_list(me)):
        raise RoomError(f"이미 있는 멤버: {name}")
    _need_invite_setup(role)
    return _issue(name, role, new=True, git_user=git_user, me=me)


def member_reinvite(me, name):
    """[리더] 코드를 잃었거나 내보낸 멤버를 다시 초대한다. 옛 프로젝트 토큰은 무효가 된다."""
    need_human(me)
    row = _member(me, name)
    _need_invite_setup(row["role"])
    return _issue(name, row["role"], new=False, me=me)


def my_token_new(me):
    """내 프로젝트 토큰을 새로 받는다. 옛 토큰(다른 PC에 넣은 것 포함)과 로그인 세션은 무효가 된다. 값은 이 응답에만 있다.
    link는 다른 PC의 벗 앱 설정 [토큰 등록]에 붙여 넣는 연결 링크다(프로젝트 주소가 있을 때만)."""
    need_human(me)
    tok = srv.room.rotate(me["name"], None if me["role"] == "owner" else TOKEN_DAYS, by=me)
    from urllib.parse import quote
    return {"name": me["name"], "token": tok, "link": f"{srv.PUBLIC_URL}/ui#t={quote(tok, safe='')}" if srv.PUBLIC_URL else None}


def device_token_create(me, device):
    """[사람 세션, 본인] 새 PC(S17a (h))의 기기 토큰을 만들고 입장 정보(초대 코드에 담는 것과 같은 값)를 돌려준다. 값은 이 응답에만 있다.
    local 방식은 그 기기의 git 토큰도 따로 만든다(다른 PC의 git 토큰은 그대로)."""
    out = srv.room.device_token_create(me, device)
    if srv.GIT_PROVIDER == "local" and srv.git:
        gtok = srv.room._git(srv.git.device_token, me["name"], device)
    else:
        gtok = None
    return {**out, **(_invite_info(me["name"], out["token"], gtok) if srv.PUBLIC_URL and srv.git and srv.GIT_URL else {}), "role": me["role"]}


def member_revoke(me, name):
    """[리더] 프로젝트 토큰을 즉시 무효로 하고 쓰기 권한을 거둔다. 이미 clone된 사본은 회수되지 않는다."""
    need_human(me)
    _member(me, name)
    return {"name": name, "revoked": True, "open_tasks": srv.room.revoke(name, by=me)}  # 재배정할 일 목록(A21)


def _locked(fn, *a, **kw):
    """코드 1번 쓰기 · 실패 세기는 "읽고 나서 쓰기"다. 스레드에서 겹치지 않게 프로젝트 동작 잠금 안에서 한다(server.ROOM_LOCK)."""
    with srv.ROOM_LOCK:
        return fn(*a, **kw)


@mcp.custom_route("/api/redeem", methods=["POST"])
async def api_redeem(req):
    """초대 단어 코드를 연결 정보로 바꾼다. 토큰이 없는 사람이 쓰므로 공개 경로다. 한 번만 되고 틀린 시도는 제한한다."""
    try:
        if int(req.headers.get("content-length") or 0) > 1000:  # 코드는 짧다. 토큰 없이 받는 경로라 큰 본문은 읽지 않는다
            raise ValueError("요청이 너무 크다")
        body = await req.json()
        code = body.get("code") if isinstance(body, dict) else None
        if not isinstance(code, str) or len(code) > 200:
            raise ValueError("요청 형식이 올바르지 않다")
        if "password" not in body:  # 1.0.x 입장 명령의 요청 모양(M0a-21)
            return JSONResponse({"error": OLD_CLIENT_MSG}, status_code=400)
        return JSONResponse(await to_thread(_locked, srv.room.invite_redeem, code, _src(req), password=body["password"], local=_local(req)),  # V3: scrypt · DB를 루프 밖에서
                            headers={"Cache-Control": "no-store"})
    except RoomError as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    except (ValueError, TypeError):
        return JSONResponse({"error": "요청 형식이 올바르지 않다"}, status_code=400)


async def _small_json(req, keys):
    """토큰 없이 받는 경로의 본문: 작은 JSON 객체에서 문자열 값만 꺼낸다."""
    if int(req.headers.get("content-length") or 0) > 1000:
        raise ValueError("요청이 너무 크다")
    body = await req.json()
    if not isinstance(body, dict) or not all(isinstance(body.get(k, ""), str) for k in keys):
        raise ValueError("요청 형식이 올바르지 않다")
    return [body.get(k, "") for k in keys]


@mcp.custom_route("/api/login", methods=["POST"])
async def api_login(req):
    """닉네임·비밀번호로 세션 토큰을 받는다. 토큰이 없는 사람이 쓰므로 공개 경로다(틀린 시도는 주소별·이름별로 센다)."""
    try:
        name, pw = await _small_json(req, ("name", "password"))
        return JSONResponse(await to_thread(_locked, srv.room.login, name, pw, _src(req), local=_local(req)), headers={"Cache-Control": "no-store"})
    except RoomError as e:
        return JSONResponse({"error": str(e)}, status_code=401)
    except (ValueError, TypeError):
        return JSONResponse({"error": "요청 형식이 올바르지 않다"}, status_code=400)


TICKET_SECONDS = 60
_tickets = {}  # 1회용 로그인 표 -> (발급한 토큰, 만료 시각). 메모리에만 둔다(프로젝트 서버를 다시 켜면 사라진다)
_tickets_lock = threading.Lock()
BACK_RE = re.compile(r"http://127\.0\.0\.1:\d{1,5}/")  # 화면(app.js)이 믿는 '‹ 앱으로' 주소와 같은 꼴


@mcp.custom_route("/api/login/ticket_new", methods=["POST"])
async def api_ticket_new(req):
    """1회용 로그인 표(설계 S17b-T). 프로그램(앱 · start · join)이 프로젝트 화면을 열 때 토큰 대신 주소에 싣는다.
    인증은 Bearer 미들웨어가 했다. 표는 발급한 토큰 그대로를 준다: 프로젝트 토큰으로 받은 표가 사람 세션이 되지 않는다."""
    tok, now = _token(req.headers), time.monotonic()
    t = "lt_" + secrets.token_hex(16)
    with _tickets_lock:
        for k in [k for k, (_v, exp) in _tickets.items() if exp <= now]:
            del _tickets[k]
        _tickets[t] = (tok, now + TICKET_SECONDS)
    return JSONResponse({"ticket": t}, headers={"Cache-Control": "no-store"})


@mcp.custom_route("/ui/k/{ticket}", methods=["GET"])
async def ui_ticket(req):
    """표를 1번 쓰고 화면(/ui#t=<토큰>)으로 보낸다. 화면은 # 뒤를 읽은 즉시 주소에서 지운다. 틀리거나 지난 표는 로그인 화면."""
    with _tickets_lock:
        tok, exp = _tickets.pop(req.path_params["ticket"], (None, 0))
    to = "/ui"
    if tok and exp > time.monotonic():
        q = req.query_params
        extra = {k: v for k, v in (("v", q.get("v")), ("back", q.get("back"))) if v and (BACK_RE.fullmatch(v) if k == "back" else re.fullmatch(r"[a-z]{1,16}", v))}
        to += "#" + urlencode({"t": tok, **extra})
    return RedirectResponse(to, status_code=302, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


@mcp.custom_route("/api/ticket", methods=["POST"])
async def api_ticket(req):
    """지운 입구(M0a-14). 1.0.x 앱이 부르면 세션을 주지 않고 옛 판 문장을 돌려준다(M0a-21)."""
    return JSONResponse({"error": OLD_CLIENT_MSG}, status_code=410)


@mcp.custom_route("/api/reset", methods=["POST"])
async def api_reset(req):
    """리더가 준 재설정 코드로 새 비밀번호를 정한다. 공개 경로다."""
    try:
        name, code, pw = await _small_json(req, ("name", "code", "password"))
        return JSONResponse(await to_thread(_locked, srv.room.password_reset, name, code, pw, _src(req), local=_local(req)), headers={"Cache-Control": "no-store"})
    except RoomError as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    except (ValueError, TypeError):
        return JSONResponse({"error": "요청 형식이 올바르지 않다"}, status_code=400)


@mcp.custom_route("/api/logout", methods=["POST"])
async def api_logout(req):
    """이 세션을 끝낸다(토큰 로그인에는 효과가 없다)."""
    await to_thread(_locked, srv.room.logout, _token(req.headers))
    return JSONResponse({"ok": True})
