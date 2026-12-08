"""앱 Controller의 계정 · 로그인 · 프로필 · 서버장 초대 · 프로젝트 입장. app.py의 Controller가 이 섞기 클래스를 물려받는다(⑨ 분리: 동작은 그대로)."""
import hashlib
import hmac
import json
import os
import re
import secrets
import subprocess

from . import owner, paths, start
from .app import _protect


JOIN_BUSY_RE = re.compile(r"폴더가 비어 있지 않다: (.+)\. 다른 --dest를 쓴다")  # join.DEST_BUSY의 꼴


def screen_join_error(err, joined):
    """join(명령줄)의 "다른 --dest를 쓴다"를 화면 사용자가 할 수 있는 다음 행동으로 바꾼다. joined: 이미 들어온 프로젝트의 폴더 목록."""
    m = JOIN_BUSY_RE.search(err)
    if not m:
        return err
    norm = lambda p: os.path.normcase(os.path.abspath(p))  # noqa: E731
    return "이미 들어온 프로젝트다. [들어온 프로젝트]에서 연다" if norm(m.group(1)) in {norm(d) for d in joined} else "그 폴더에 다른 파일이 있다. 빈 폴더를 고른다"


class AuthMixin:
    """계정 · 프로필 · 서버장 관리 · 입장. self._api · self._save_json 등은 Controller(app.py)에 있다."""

    def _state(self):
        return {"domain": self.domain, "signed_in": bool(self.token), "nick": self.nick, "kind": self.kind, "last_nick": self.last_nick}

    def _signed(self, status, j, fail, remember=False):
        if status != 200 or not j.get("token"):
            return {"error": j.get("error") or f"{fail}({status})"}
        self.token, self.nick, self.kind = j["token"], j.get("nick"), j.get("kind")
        self.last_nick = self.nick
        self._remember(remember)
        return self._state()

    def do_state(self, b):
        return self._state()

    def do_server(self, b):
        """서버 주소를 정한다. 입구가 벗 서버인지 /api/version 으로 확인한다."""
        d = str(b.get("domain", "")).strip().lower().removeprefix("https://").removeprefix("http://").rstrip("/")
        if not owner.DOMAIN_RE.fullmatch(d):
            return {"error": "입구 주소 형식이 올바르지 않다(예: beot.example.com)"}
        old, self.domain = self.domain, d
        status, j = self._api("GET", "/api/version")
        if status != 200 or "latest" not in j:
            self.domain = old
            return {"error": "이 주소는 벗 입구(서버장의 접속 창구)가 아니다. 주소를 확인한다"}
        self.domain = old
        return self._set_domain(d)

    def _set_domain(self, d):
        if d != self.domain:
            self._signout()
            self.last_nick = None
        self.domain = d
        self._save_json(nick=self.last_nick) if self.last_nick else self._save_json()
        return self._state()

    def do_forget(self, b):
        self._signout()
        self.domain = self.last_nick = None
        self.file.unlink(missing_ok=True)
        return self._state()

    def _pw(self, b):
        """화면이 보낸 비밀번호. 비어 있고 profile이 켜져 있으면 프로필 비밀번호를 쓴다."""
        pw = str(b.get("password", ""))
        return (pw or self.profile_pw or "") if b.get("profile") else pw

    def do_login(self, b):
        if not self.domain:
            return {"error": "입구를 먼저 연결한다"}
        return self._signed(*self._api("POST", "/api/account/login", {"nick": str(b.get("nick", "")).strip(), "password": self._pw(b)}), "로그인하지 못했다", bool(b.get("remember")))

    def do_register(self, b):
        """초대 코드(리더 열쇠 bh_…)로 계정을 한 번 만든다."""
        if not self.domain:
            return {"error": "입구를 먼저 연결한다"}
        body = {"nick": str(b.get("nick", "")).strip(), "password": self._pw(b), "key": str(b.get("code", "")).strip()}
        return self._signed(*self._api("POST", "/api/account/register", body), "계정을 만들지 못했다", bool(b.get("remember")))

    def do_logout(self, b):
        if self.token:
            self._api("POST", "/api/account/logout")
        self._signout()
        return self._state()

    def _signout(self):
        """로그인 상태와 저장된 로그인 유지 파일을 지운다(닉네임은 남긴다)."""
        self.token = self.nick = self.kind = None
        self.session_file.unlink(missing_ok=True)

    def _remember(self, on):
        """[로그인 유지]면 세션(비밀번호가 아님)을 Windows 사용자 암호화로 저장한다. 끄면 지운다."""
        self.session_file.unlink(missing_ok=True)
        if self.nick:
            self._save_json(nick=self.nick)
        blob = _protect(json.dumps({"domain": self.domain, "token": self.token, "nick": self.nick, "kind": self.kind}).encode()) if on and self.token else None
        if blob:
            self.session_file.write_bytes(blob)

    # ---- 프로필: 이 PC에서 쓰는 닉네임·비밀번호. 파일(profile.json)에는 닉네임과 scrypt 해시만 둔다. 접근을 막는 장치가 아니라 신원(닉네임·비밀번호)을 한 번에 정하는 장치다 ----
    NICK_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{1,9}")

    @staticmethod
    def _pw_hash(pw, salt):
        return hashlib.scrypt(pw.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)

    def _profile(self):
        try:
            j = json.loads(self.profile_file.read_text(encoding="utf-8"))
            return {"nick": j["nick"], "salt": bytes.fromhex(j["salt"]), "hash": bytes.fromhex(j["hash"])} if self.NICK_RE.fullmatch(j["nick"]) else None
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def do_profile_state(self, b):
        p = self._profile()
        return {"exists": bool(p), "nick": p["nick"] if p else None, "unlocked": self.profile_pw is not None and bool(p)}

    def do_profile_create(self, b):
        nick, pw = str(b.get("nick", "")).strip(), str(b.get("password", ""))
        if self._profile():
            return {"error": "프로필이 이미 있다. 로그인한다"}
        if not self.NICK_RE.fullmatch(nick):
            return {"error": "닉네임은 영문자·숫자로 시작하고 영문자·숫자·-·_ 2~10자여야 한다"}
        if not 8 <= len(pw) <= 128 or pw == nick:
            return {"error": "비밀번호는 8자 이상 128자 이하이고 닉네임과 달라야 한다"}
        salt = secrets.token_bytes(16)
        self.profile_file.parent.mkdir(parents=True, exist_ok=True)
        self.profile_file.write_text(json.dumps({"nick": nick, "salt": salt.hex(), "hash": self._pw_hash(pw, salt).hex()}), encoding="utf-8")
        self.profile_pw = pw
        return self.do_profile_state({})

    def do_profile_login(self, b):
        p = self._profile()
        if not p:
            return {"error": "프로필이 없다. 먼저 만든다"}
        pw = str(b.get("password", ""))
        if not hmac.compare_digest(self._pw_hash(pw, p["salt"]), p["hash"]):
            return {"error": "비밀번호가 올바르지 않다"}
        self.profile_pw = pw
        self._pw_bad.clear()  # 다시 로그인하면 비밀번호가 달랐던 프로젝트도 대기 스레드가 다시 시도한다
        return self.do_profile_state({})

    def do_profile_reset(self, b):
        """프로필만 지운다. 서버 계정과 프로젝트는 그대로다."""
        self.profile_file.unlink(missing_ok=True)
        self.profile_pw = None
        return self.do_profile_state({})

    # ---- 서버장: 리더 초대·관리 (3d). 서버장 로그인 세션으로 서버의 관리 API를 부른다(관리 토큰이 필요 없다) ----
    def _admin(self, method, path, body=None):
        if not self.token:
            return {"error": "로그인한다", "expired": True}
        if self.kind != "admin":
            return {"error": "서버장만 쓸 수 있다"}
        status, j = self._api(method, path, body)
        if status == 401:
            self._signout()
            return {"error": "로그아웃됐다. 다시 로그인한다", "expired": True}
        return j if status == 200 else {"error": j.get("error") or f"실패({status})"}

    def do_host_list(self, b):
        return self._admin("GET", "/api/admin/hosts")

    def do_host_invite(self, b):
        name = str(b.get("name", "")).strip()
        try:
            mx = int(b.get("max", 2))
        except (TypeError, ValueError):
            mx = 0
        if not owner.NAME_RE.fullmatch(name) or not 1 <= mx <= 20:
            return {"error": "이름은 영문자·숫자·-·_ 32자까지, 프로젝트 수는 1~20"}
        r = self._admin("POST", "/api/admin/hosts", {"name": name, "max_rooms": mx})
        return r if r.get("error") else {"name": r["name"], "max": r["max_rooms"], "key": r["token"], "entry": self.domain}

    def _host_act(self, b, act):
        name = str(b.get("name", ""))
        return self._admin("POST", f"/api/admin/hosts/{name}/{act}") if owner.NAME_RE.fullmatch(name) else {"error": "이름이 올바르지 않다"}

    def do_host_revoke(self, b):
        return self._host_act(b, "revoke")

    def do_host_unbind(self, b):
        return self._host_act(b, "unbind")

    # ---- 팀원: 초대 코드로 프로젝트에 들어간다 (3d). `beot join` 에 맡긴다. 초대 코드는 그 프로세스의 환경 변수로만 넘기고 저장하지 않는다 ----
    def do_join_list(self, b):
        out = []
        for f in sorted(self.beot_home.glob("*/.git/beot/room.json")):
            try:
                info = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            out.append({"dest": str(f.parents[2]), "name": f.parents[2].name, "room": str(info.get("room_url", ""))})
        return {"projects": out}

    def _join(self, args, env=None):
        r = subprocess.run(paths.self_cmd("join", *args), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300,
                           creationflags=start.NOWIN, stdin=subprocess.DEVNULL, env={**os.environ, **(env or {})})
        lines = chr(10).join([r.stdout or "", r.stderr or ""]).strip().splitlines()
        return {"ok": True, "log": chr(10).join(lines[-4:])} if r.returncode == 0 else {"error": chr(10).join(lines[-3:]) or f"실패({r.returncode})"}

    def do_join_room(self, b):
        from . import join as joinmod
        server = str(b.get("server", "")).strip().lower().removeprefix("https://").rstrip("/")
        code, invite = str(b.get("code", "")).strip().lower(), str(b.get("invite", "")).strip()
        if not owner.DOMAIN_RE.fullmatch(server):
            return {"error": "입구 주소 형식이 올바르지 않다(예: beot.example.com)"}
        if not start.CODE_RE.fullmatch(code):
            return {"error": "프로젝트 코드 형식이 올바르지 않다(예: amber-river-moss-123)"}
        if not 4 <= len(invite) <= 4000:
            return {"error": "초대 코드를 넣는다"}
        p = self._profile()
        if not (p and self.profile_pw):  # 첫 비밀번호는 입장 때 필수다(M0a-16)
            return {"error": "프로필에 로그인한다"}
        known = self.file.parent / "join_servers.json"  # 이미 들어간 적 있는 입구 주소(비밀값 없음)
        try:
            seen = set(json.loads(known.read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            seen = set()
        if server not in seen and str(b.get("confirm_server", "")).strip().lower().removeprefix("https://").rstrip("/") != server:
            # F1: 프로필 비밀번호는 이 입구가 알려 주는 서버로 간다. 가짜 초대 링크로 들어가는 것을 사람이 한 번 확인한다(화면만 믿지 않고 여기서도 막는다)
            return {"error": f"처음 들어가는 입구 주소다: {server}. 프로필 비밀번호가 이 주소의 서버로 간다. 확인이 필요하다", "confirm_server": server}
        prof = {"BEOT_NICK": p["nick"], "BEOT_PASSWORD": self.profile_pw}  # 프로필 닉네임·비밀번호로 닉네임과 프로젝트 비밀번호를 정한다(환경 변수로만 넘긴다)
        apps = [str(x) for x in b.get("apps") or []]
        if bad := [x for x in apps if x not in joinmod.APPS]:
            return {"error": "알 수 없는 에이전트: " + ", ".join(bad)}
        before = {x["dest"] for x in self.do_join_list({})["projects"]}
        r = self._join(["--server", server, "--code", code, "--no-browser", *(["--apps", ",".join(apps)] if apps else [])], {"BEOT_INVITE": invite, **prof})
        if r.get("error"):
            r["error"] = screen_join_error(r["error"], before)
        if r.get("ok") and server not in seen:
            try:
                known.write_text(json.dumps(sorted(seen | {server})), encoding="utf-8")
            except OSError:  # 못 쓰면 다음에 한 번 더 물을 뿐이다
                pass
        new = [x["dest"] for x in self.do_join_list({})["projects"] if x["dest"] not in before]
        a = next((x for x in ("claude", "codex") if joinmod.which(x)), None)
        if r.get("ok") and len(new) == 1 and a:  # K8-2: 새 작업 폴더가 1개일 때만 그 도우미의 [켜기] 카드를 보인다(F23)
            r.update(dest=new[0], agent=a)
        return r
