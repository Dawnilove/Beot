"""Room의 멤버 · 토큰 · 초대 · 인증 · 로그인. room.py의 Room이 이 섞기 클래스를 물려받는다(⑨ 분리: 동작은 그대로)."""
import base64
import hashlib
import hmac
import json
import re
import secrets
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from datetime import date, datetime, timezone
from datetime import timedelta

from . import paths
from .plan import KEY_RE
from .words import WORDS
from .room import (LEADER_AGENTS, REVIEW_EFFORTS, REVIEW_MODELS, clean_protect, AGENT_APP_ONLINE,AGENT_DAYS, AGENT_MAX, AGENT_ONLINE, AGENT_STATES, QUOTA_NOTE, UNTIL_MSG, DEVICE_MAIN, DEVICE_MAX,INVITE_FAIL_MAX, INVITE_FAIL_WINDOW, INVITE_WORDS, LIMITS, LIMIT_RANGE, MAIN_CHANNEL, MAX_SECTIONS, NAME_FAIL_MAX, OLD_CLIENT_MSG, PW_CONFIRM_MSG, PW_MIN, RESET_HOURS, ROOM_FAIL_MAX, RoomError, HUMAN_VIA, USAGE_DAY_RE, USAGE_MAX, USAGE_MODES, USAGE_PERIOD_DAYS, USAGE_STALE_DAYS, SECTION_DAYS, SEEN_EVERY, SECTION_MODES, SECTION_RE, SESSION_DAYS, SESSION_MAX, WORKERS, _agent_text, _client_key, _dummy_pw, _hash, _new_token, _pw_hash, _pw_key, _pw_ok, chain_exempt, need_human)


class AuthMixin:
    """멤버 · 토큰 · 초대 · 인증 · 로그인. self._db · self._log · self._task 등은 Room(room.py)에 있다."""

    # --- 관리 (서버 PC의 로컬 관리자 CLI에서 호출한다) ---
    def init(self, owner):
        with self._db() as db:
            if db.execute("SELECT 1 FROM members").fetchone():
                raise RoomError("이미 초기화된 프로젝트다")
            token = self._add(db, owner, "owner")
            db.execute("INSERT OR REPLACE INTO room_settings(key, value) VALUES('approve_need', 2)")
            self._log(db, "admin", "room_init", via="admin", owner=owner)
            return token

    def admin_add(self, name, role, days=None, git_user=None, by=None):
        """git_user: git 서비스(GitHub)의 사용자 이름. 다른 방식에서는 쓰지 않는다."""
        if git_user:
            self.check_git_user(git_user)
        with self._db() as db:
            token = self._add(db, name, role, days, git_user)
            self._log(db, by or "admin", "member_add", via=None if by else "admin", name=name, role=role, days=days)
        if self.git and role in WORKERS:
            self._git_after(name, "ensure_member", git_user, raise_msg=f"멤버({name})는 만들었다. git 권한을 주지 못했다. 다시 초대(reinvite)로 다시 시도한다")
        return token

    def _git_after(self, name, step, git_user, raise_msg=None):
        """V4: 커밋한 뒤 거래 밖에서 git 권한을 바꾼다(GitHub가 늦어도 쓰기 잠금을 쥐지 않고, 실패해도 프로젝트의 변경은 되돌리지 않는다).
        실패는 리더가 보게 기록한다. raise_msg가 있으면 그 글로 알린다(사람이 지금 다시 시도해야 하는 경우)."""
        try:
            self._git(getattr(self.git, step), name, git_user)
        except RoomError as e:
            with self._db() as db:
                self._log(db, "system", "git_member_failed", via="system", name=name, step=step, error=str(e)[:300])
            if raise_msg:
                raise RoomError(f"{raise_msg}: {e}") from e

    def revoke(self, name, by=None):
        """프로젝트 토큰을 즉시 무효로 하고 git 쓰기 권한을 거둔다. 이미 clone된 사본은 회수할 수 없다.
        그 멤버의 토큰(세션 · 에이전트 · 추가 폴더 · 안 쓴 초대 코드)을 모두 지우고, 아직 승인되지 않은 담당 일 목록을 돌려준다(A21). 재배정은 사람이 한다."""
        with self._db() as db:
            row = db.execute("SELECT git_user FROM members WHERE name=?", (name,)).fetchone()
            if not db.execute("UPDATE members SET revoked=1, can_review=0, can_review_protected=0 WHERE name=?", (name,)).rowcount:
                raise RoomError(f"없는 멤버: {name}")
            db.execute("DELETE FROM sessions WHERE name=?", (name,))
            db.execute("DELETE FROM agent_tokens WHERE name=?", (name,))
            db.execute("DELETE FROM section_tokens WHERE name=?", (name,))
            db.execute("DELETE FROM device_tokens WHERE name=?", (name,))
            db.execute("DELETE FROM invites WHERE name=?", (name,))
            open_tasks = [dict(r) for r in db.execute("SELECT id, title, state FROM tasks WHERE assignee=? AND state<>'approved' ORDER BY id", (name,))]
            self._log(db, by or "admin", "member_revoke", via=None if by else "admin", name=name, open_tasks=len(open_tasks))
        if self.git:  # 토큰은 이미 끊겼다. git 회수가 실패해도 되돌리지 않고 크게 알린다(다시 내보내면 다시 시도한다: 위 동작은 같은 결과를 다시 낸다)
            self._git_after(name, "remove_member", row["git_user"], raise_msg=f"{name}의 프로젝트 토큰은 끊었다. git 쓰기 권한을 거두지 못했다. 다시 내보내기를 해서 다시 시도한다")
        return open_tasks

    def member_delete(self, actor, name):
        """[리더] 내보낸(폐기된) 멤버를 목록에서 지운다. 리더는 지울 수 없고, 먼저 내보내야 한다. 진행 중·검토 대기 일이 있으면 거부한다.
        배정만 된 일(배정됨·반려됨)은 담당 없는 대기로 돌린다. 승인된 일과 기록(events)에는 이름이 그대로 남는다."""
        need_human(actor)
        self._need(actor, "owner")
        with self._db() as db:
            row = db.execute("SELECT role, revoked FROM members WHERE name=?", (name,)).fetchone()
            if not row:
                raise RoomError(f"없는 멤버: {name}")
            if row["role"] == "owner":
                raise RoomError("리더는 지울 수 없다")
            if not row["revoked"]:
                raise RoomError("먼저 내보낸 뒤 지울 수 있다")
            busy = db.execute("SELECT COUNT(*) FROM tasks WHERE assignee=? AND state IN ('claimed','submitted')", (name,)).fetchone()[0]
            if busy:
                raise RoomError(f"진행 중이거나 검토를 기다리는 일이 {busy}건 있다. 담당을 바꾸거나 일을 정리한 뒤 지운다")
            if self._has_pending_vote(db, name):
                raise RoomError("승인을 모으는 중인 일이 있어 멤버를 지울 수 없다")
            for t in db.execute("SELECT * FROM tasks WHERE assignee=? AND state IN ('assigned','rejected') AND temp_from IN "
                                "(SELECT name FROM members WHERE revoked=0)", (name,)).fetchall():
                self._lend_back(db, actor, t, why=f"리더가 임시 담당 멤버를 지웠다: {name}")  # 임시 담당을 지우면 원래(계획) 담당에게 돌아간다(검토 Major 4). 인계 · 사건 · 알림을 같이 한다. 원래 담당도 내보냈으면 아래에서 대기로 돌린다
            freed = db.execute("UPDATE tasks SET state='open', assignee=NULL, temp_from=NULL WHERE assignee=? AND state IN ('assigned','rejected')", (name,)).rowcount
            db.execute("UPDATE tasks SET temp_from=NULL WHERE temp_from=?", (name,))  # 돌려줄 사람이 없다
            for table in ("sessions", "invites", "agent_tokens", "section_tokens", "device_tokens"):
                db.execute(f"DELETE FROM {table} WHERE name=?", (name,))
            db.execute("DELETE FROM agent_seen WHERE member=?", (name,))
            db.execute("DELETE FROM usage WHERE member=?", (name,))
            db.execute("DELETE FROM members WHERE name=?", (name,))
            self._log(db, actor, "member_delete", name=name, freed=freed)
            return {"name": name, "deleted": True, "freed": freed}

    def rotate(self, name, days=None, by=None):
        """새 토큰을 발급하고 옛 토큰을 무효로 한다. 폐기 표시도 푼다."""
        with self._db() as db:
            row = db.execute("SELECT role, revoked, git_user FROM members WHERE name=?", (name,)).fetchone()
            token = _new_token(row["role"] if row else "member")
            if not db.execute("UPDATE members SET token_hash=?, expires=?, revoked=0 WHERE name=?",
                              (_hash(token), self._expiry(days), name)).rowcount:
                raise RoomError(f"없는 멤버: {name}")
            db.execute("DELETE FROM sessions WHERE name=?", (name,))
            db.execute("DELETE FROM agent_tokens WHERE name=?", (name,))
            db.execute("DELETE FROM section_tokens WHERE name=?", (name,))  # 토큰을 새로 받는 것은 노출을 의심하는 경우다. 에이전트 토큰도 끊는다
            db.execute("DELETE FROM device_tokens WHERE name=?", (name,))  # 기기 토큰도 모두 끊는다(S17a (h) H1)
            db.execute("DELETE FROM invites WHERE name=?", (name,))  # 안 쓴 초대 · 재설정 코드도 끊는다(쥔 쪽이 비밀번호를 바꾸지 못하게)
            db.execute("UPDATE members SET reset_hash=NULL, reset_expires=NULL WHERE name=?", (name,))
            self._log(db, by or "admin", "member_rotate", via=None if by else "admin", name=name)
            if row and row["role"] == "owner":  # 로그인 토큰이 바뀌면 모두가 본다. 탈취·분실을 알아채게 한다
                self._log(db, "system", "chat", via="system", text=f"{name}의 프로젝트 토큰이 재발급됐다. 본인이 한 일이 아니면 리더에게 알린다.", urgent=False)
        if row["revoked"] and self.git and row["role"] in WORKERS:  # 내보냈던 사람을 다시 초대하면 쓰기 권한도 돌려준다
            self._git_after(name, "ensure_member", row["git_user"])  # 기록만 한다: 새 토큰을 돌려줘야 한다(초대 경로는 뒤에서 git 권한을 다시 맞추고 실패를 알린다)
        if getattr(self.git, "device_drop", None):  # local git의 기기 토큰도 끊는다(노출 의심, 검토 지적). 실패는 기록만 한다
            try:
                self._git(self.git.device_drop, name)
            except RoomError as e:
                with self._db() as db:
                    self._log(db, "system", "git_member_failed", via="system", name=name, step="device_drop", error=str(e)[:300])
        return token

    # --- 리더 에이전트 토큰: 리더가 쓰는 에이전트(Claude 등)를 프로젝트에 연결한다. 리더 로그인·세션은 건드리지 않는다 ---
    def agent_token_create(self, actor):
        """[리더] 에이전트용 토큰(ra_…)을 새로 만든다. 평문은 이 반환값뿐이다. 이전 에이전트 토큰은 무효가 된다(리더 하나에 하나).
        이 토큰은 리더 권한 전부를 가진다. AGENT_DAYS 뒤 만료되고 agent_token_revoke·토큰 재발급·내보내기로 끊는다."""
        need_human(actor)
        self._need(actor, "owner")
        tok = "ra_" + secrets.token_hex(16)
        with self._db() as db:
            db.execute("DELETE FROM agent_tokens WHERE name=?", (actor["name"],))
            db.execute("INSERT INTO agent_tokens(token_hash, name, expires) VALUES(?,?,?)",
                       (_hash(tok), actor["name"], (self.now() + timedelta(days=AGENT_DAYS)).isoformat(timespec="seconds")))
            self._log(db, actor, "agent_token_create", days=AGENT_DAYS)
        return {"token": tok, "days": AGENT_DAYS}

    def agent_token_revoke(self, actor):
        """[리더] 에이전트 토큰을 끊는다."""
        need_human(actor)
        self._need(actor, "owner")
        with self._db() as db:
            n = db.execute("DELETE FROM agent_tokens WHERE name=?", (actor["name"],)).rowcount
            self._log(db, actor, "agent_token_revoke")
        return {"revoked": bool(n)}

    def agent_token_info(self, actor):
        """[리더] 쓸 수 있는 에이전트 토큰이 있는지(토큰 값은 돌려주지 않는다)."""
        self._need(actor, "owner")
        with self._db() as db:
            r = db.execute("SELECT expires FROM agent_tokens WHERE name=? AND expires>?", (actor["name"], self.now().isoformat(timespec="seconds"))).fetchone()
        return {"exists": bool(r), "expires": r["expires"] if r else None}

    # --- 추가 폴더 토큰(설계_추가폴더): 프로젝트의 기본 작업 폴더가 아닌 폴더에서 일하는 에이전트가 채팅·보고만 하게 한다 ---
    def section_token_create(self, actor, section, mode="report"):
        """[팀원·리더] 추가 폴더 토큰(sc_…)을 새로 만든다(같은 섹션은 옛 토큰을 끊고 바꾼다). 평문은 이 반환값뿐이다."""
        self._need(actor, *WORKERS)
        if actor.get("section"):
            raise RoomError("추가 폴더 토큰으로는 토큰을 만들 수 없다")
        if not isinstance(section, str) or not SECTION_RE.fullmatch(section) or mode not in SECTION_MODES:
            raise RoomError("섹션 이름(한글·영문·숫자·-·_ 24자까지) 또는 모드(report·docs)가 올바르지 않다")
        tok = "sc_" + secrets.token_hex(16)
        with self._db() as db:
            db.execute("DELETE FROM section_tokens WHERE name=? AND section=?", (actor["name"], section))
            if db.execute("SELECT COUNT(*) FROM section_tokens WHERE name=?", (actor["name"],)).fetchone()[0] >= MAX_SECTIONS:
                raise RoomError(f"추가 폴더 토큰은 팀원마다 {MAX_SECTIONS}개까지다")
            db.execute("INSERT INTO section_tokens(token_hash, name, section, mode, expires) VALUES(?,?,?,?,?)",
                       (_hash(tok), actor["name"], section, mode, (self.now() + timedelta(days=SECTION_DAYS)).isoformat(timespec="seconds")))
            self._log(db, actor, "section_token_create", section=section, mode=mode)
        return {"token": tok, "section": section, "mode": mode, "days": SECTION_DAYS}

    def section_token_revoke(self, actor, section):
        """[팀원·리더] 내 추가 폴더 토큰을 끊는다."""
        self._need(actor, *WORKERS)
        if actor.get("section"):
            raise RoomError("추가 폴더 토큰으로는 토큰을 끊을 수 없다")
        with self._db() as db:
            n = db.execute("DELETE FROM section_tokens WHERE name=? AND section=?", (actor["name"], section)).rowcount
            if n:
                self._log(db, actor, "section_token_revoke", section=section)
        return {"revoked": bool(n)}

    def section_list(self, actor):
        """섹션별 활동(프로젝트 화면): 팀원·섹션·모드·마지막 사용 시각·접속 중(마지막 사용이 AGENT_ONLINE 안). 토큰 값은 주지 않는다. 보기 전용도 읽는다."""
        edge = (self.now() - AGENT_ONLINE).isoformat(timespec="seconds")
        with self._db() as db:
            return [{"member": r["name"], "section": r["section"], "mode": r["mode"], "last_used": r["last_used"], "online": bool(r["last_used"] and r["last_used"] >= edge)}
                    for r in db.execute("SELECT s.name, s.section, s.mode, s.last_used FROM section_tokens s JOIN members m ON m.name=s.name WHERE m.revoked=0 AND s.expires>? ORDER BY s.last_used DESC, s.section",
                                        (self.now().isoformat(timespec="seconds"),))]

    def git_ensure(self, name):
        """git 쪽 권한을 다시 맞춘다. 다시 초대할 때 쓴다(GitHub 초대는 7일 뒤 만료되므로 다시 보낸다). 쓰기 역할만 해당한다."""
        with self._db() as db:
            row = db.execute("SELECT role, revoked, git_user FROM members WHERE name=?", (name,)).fetchone()
            if not row:
                raise RoomError(f"없는 멤버: {name}")
        if self.git and row["role"] in WORKERS and not row["revoked"]:  # V4: 읽기 거래를 닫은 뒤 부른다
            self._git(self.git.ensure_member, name, row["git_user"])

    # --- 초대 단어 코드 ---
    @staticmethod
    def _code_keys(code):
        """단어 코드에서 (찾기 값, 암호 키)를 만든다. 대소문자와 구분 기호(공백·하이픈)는 무시한다.
        scrypt 한 번에서 둘로 나눈다. DB에는 찾기 값과 암호문만 있어서 코드를 모르면 토큰을 읽을 수 없다."""
        norm = "-".join((code or "").lower().replace("-", " ").split())
        dk = hashlib.scrypt(norm.encode(), salt=b"beot-invite-v1", n=2 ** 14, r=8, p=1, dklen=64)
        return dk[:32].hex(), dk[32:]

    def invite_create(self, name, payload, hours=24, by=None):
        """연결 정보(payload)를 담은 일회용 단어 코드를 만든다. 서버 PC의 관리자 CLI나 리더 화면에서 부른다.
        payload는 코드로 만든 키로 암호화해 둔다(AES-GCM). DB 파일이나 백업을 가져가도 코드 없이는 토큰이 보이지 않는다.
        같은 사람의 이전 코드는 폐기한다."""
        code = "-".join(secrets.choice(WORDS) for _ in range(INVITE_WORDS))
        now = self.now()
        lookup, key = self._code_keys(code)
        nonce = secrets.token_bytes(12)
        sealed = "enc1:" + base64.b64encode(nonce + AESGCM(key).encrypt(nonce, json.dumps(payload).encode(), name.encode())).decode()
        with self._db() as db:
            db.execute("DELETE FROM invites WHERE expires<=? OR name=?", (now.isoformat(timespec="seconds"), name))
            db.execute("INSERT INTO invites(code_hash, name, payload, expires) VALUES(?,?,?,?)",
                       (lookup, name, sealed,
                        (now + timedelta(hours=hours)).isoformat(timespec="seconds")))
            self._log(db, by or "admin", "invite_create", via=None if by else "admin", name=name, hours=hours)
        return code

    def invite_redeem(self, code, source=None, *, password=None, local=False):
        """코드와 첫 비밀번호를 내면 연결 정보와 사람 세션을 한 번 준다(코드는 바로 사라진다). 같은 주소에서 틀리면 횟수를 센다.
        비밀번호가 규칙에 맞지 않으면 코드를 소모하지 않고 틀린 시도로도 세지 않는다(M0a-16)."""
        if not isinstance(password, str):  # 1.0.x 입장 명령은 비밀번호를 보내지 않는다
            raise RoomError(OLD_CLIENT_MSG)
        now = self.now()
        payload, why, name = None, None, None
        with self._db() as db:
            since = (now - INVITE_FAIL_WINDOW).isoformat(timespec="seconds")
            recent = [json.loads(r["data"]).get("source") for r in db.execute("SELECT data FROM events WHERE kind='invite_fail' AND ts>=?", (since,))]
            if recent.count(source) >= INVITE_FAIL_MAX:
                why = "코드 입력 실패가 너무 많다. 10분 뒤에 다시 시도한다"
            elif len(recent) >= ROOM_FAIL_MAX:
                why = "이 프로젝트의 입장이 잠시 닫혔다. 10분 뒤에 다시 시도한다"
            else:
                lookup, key = self._code_keys(code)
                row = db.execute("SELECT name, payload FROM invites WHERE code_hash=? AND expires>?",
                                 (lookup, now.isoformat(timespec="seconds"))).fetchone()
                if row:
                    try:
                        self.check_password(password, row["name"])
                    except RoomError as e:
                        why = str(e)
                if why:  # 비밀번호 규칙 위반: 코드를 남기고 틀린 시도로 세지 않는다
                    pass
                elif row and db.execute("DELETE FROM invites WHERE code_hash=?", (lookup,)).rowcount:
                    self._log(db, row["name"], "invite_redeem", via="none", source=source)
                    try:
                        raw = base64.b64decode(row["payload"][5:])
                        payload = json.loads(AESGCM(key).decrypt(raw[:12], raw[12:], row["name"].encode()))
                    except Exception:  # 옛 형식이거나 손상된 행. 코드는 이미 소모됐으니 리더가 다시 초대한다
                        why = "코드가 올바르지 않거나 만료됐다. 리더에게 새 초대 코드를 받는다"
                    else:  # 다시 초대 코드면 비밀번호가 바뀐다(7절 결정 4). 이전 세션·재설정 코드는 끝난다
                        name = row["name"]
                        db.execute("UPDATE members SET pw_hash=?, reset_hash=NULL, reset_expires=NULL WHERE name=?", (_pw_hash(password), name))
                        db.execute("DELETE FROM sessions WHERE name=?", (name,))
                        self._log(db, name, "password_set", via="none", source="invite")
                else:
                    self._log(db, "system", "invite_fail", via="none", source=source)
                    why = "코드가 올바르지 않거나 만료됐다. 리더에게 새 초대 코드를 받는다"
        if payload is None:  # with 블록 밖에서 낸다. 안에서 내면 실패 기록이 취소된다
            raise RoomError(why)
        try:
            return {**payload, "session": self._session_for(name, source, local)["token"]}
        except RoomError:  # 내보냄·만료. 코드는 이미 소모됐고 비밀번호는 정했다
            return {**payload, "session": None, "note": "비밀번호는 정했다. 프로젝트 화면에서 로그인한다"}

    # --- 기기 토큰(S17a (h)): 한 멤버가 여러 PC로 일한다. 기기마다 토큰 1개, 끊으면 그 기기만 끊긴다 ---
    def device_token_create(self, actor, device):
        """[사람 세션, 본인] 기기 토큰(rd_…)을 만든다. 평문은 이 반환값뿐이다. 같은 이름이 있으면 그 기기의 토큰만 바꾼다.
        권한은 프로젝트 토큰과 같다(via=room). 만료는 그 멤버의 프로젝트 토큰과 같다."""
        need_human(actor)
        if not isinstance(device, str) or not KEY_RE.fullmatch(device):
            raise RoomError("기기 이름은 영문자 · 숫자 · 한글 · _ · - 로만 1~24자로 정한다")
        if device == DEVICE_MAIN:
            raise RoomError(f"'{DEVICE_MAIN}'은 프로젝트 토큰의 기기 이름이다. 다른 이름을 쓴다")
        tok = "rd_" + secrets.token_hex(16)
        with self._db() as db:
            m = db.execute("SELECT expires FROM members WHERE name=?", (actor["name"],)).fetchone()
            others = db.execute("SELECT COUNT(*) FROM device_tokens WHERE name=? AND device<>?", (actor["name"], device)).fetchone()[0]
            if others >= DEVICE_MAX:
                raise RoomError(f"기기는 {DEVICE_MAX}개까지다. 안 쓰는 기기를 끊는다")
            db.execute("DELETE FROM device_tokens WHERE name=? AND device=?", (actor["name"], device))
            db.execute("INSERT INTO device_tokens(token_hash, name, device, created, expires) VALUES(?,?,?,?,?)",
                       (_hash(tok), actor["name"], device, self.now().isoformat(timespec="seconds"), m["expires"]))
            self._log(db, actor, "device_token_create", device=device)
        return {"token": tok, "device": device}

    def device_token_revoke(self, actor, device, member=None):
        """[사람 세션] 기기 토큰 1개를 끊는다. 본인 기기, 또는 리더가 남의 기기."""
        need_human(actor)
        member = member or actor["name"]
        if member != actor["name"]:
            self._need(actor, "owner")
        if device == DEVICE_MAIN:
            raise RoomError(f"'{DEVICE_MAIN}' 토큰은 [내 토큰 새로 받기]로 바꾼다")
        if getattr(self.git, "device_drop", None):  # local git의 기기 토큰을 먼저 끊는다: 실패하면 프로젝트 토큰도 그대로 두어 다시 [끊기]가 된다
            self._git(self.git.device_drop, member, device)
        with self._db() as db:
            if not db.execute("DELETE FROM device_tokens WHERE name=? AND device=?", (member, device)).rowcount:
                raise RoomError(f"없는 기기: {member}의 {device}")
            db.execute("DELETE FROM agent_seen WHERE member=? AND device=?", (member, device))
            db.execute("DELETE FROM usage WHERE member=? AND device=?", (member, device))
            self._log(db, actor, "device_token_revoke", member=member, device=device)
        return {"member": member, "device": device, "revoked": True}

    def device_list(self, actor):
        """기기 토큰 목록(본인, 리더는 모두). 토큰 값은 돌려주지 않는다."""
        own = actor["role"] == "owner"
        with self._db() as db:
            return [dict(r) for r in db.execute("SELECT name AS member, device, created, last_used FROM device_tokens "
                                                + ("" if own else "WHERE name=? ") + "ORDER BY name, device", () if own else (actor["name"],))]

    # --- 인증 ---
    @staticmethod
    def _token_via(token):
        """토큰의 접두어로 토큰 종류 값을 정한다(설계 2.1). 리더 열쇠는 모양이 맞을 때만 host다."""
        t = token or ""
        if re.fullmatch(r"(bh|ws)_[0-9a-f]{32}", t):
            return "host"
        return {"rs_": "session", "ra_": "agent", "sc_": "section"}.get(t[:3], "room")

    @staticmethod
    def _actor_of(row, via):
        """요청마다 새로 읽은 값이라 권한을 회수하면 바로 적용된다. 리더는 항상 검토·보호 파일 승인 권한이 있다."""
        own = row["role"] == "owner"
        return {"name": row["name"], "role": row["role"], "via": via,
                "can_review": own or bool(row["can_review"]), "can_review_protected": own or bool(row["can_review_protected"])}

    def _stale(self, ts):
        """접속 시각 ts를 다시 쓸 때인가: 없거나, SEEN_EVERY가 지났거나, 시계가 거꾸로 갔다."""
        return not ts or not timedelta(0) <= self.now() - datetime.fromisoformat(ts) < SEEN_EVERY

    def _seen(self, db, row):
        """V1: 멤버 접속 시각은 SEEN_EVERY마다 한 번만 쓴다. 쓰지 않는 인증은 읽기만 해서 쓰기 잠금을 잡지 않고 대기 요청도 깨우지 않는다."""
        if self._stale(row["last_seen"]):
            db.execute("UPDATE members SET last_seen=? WHERE name=?", (self.now().isoformat(timespec="seconds"), row["name"]))

    def auth(self, token, source=None, local=False, client=None, record_fail=True):
        """local: 이 PC에서 직접 온 요청. 주소별 잠금을 보지도 세지도 않는다(바깥의 틀린 시도가 리더를 잠그지 못하게).
        client: 요청의 User-Agent. 실패 기록에 클라이언트 이름만 남긴다.
        잠긴 주소에서도 맞는 토큰은 통과한다(M3 묶음 2): 토큰은 128비트 난수라 성공 여부가 새어도 추측할 수 없고,
        같은 공유기의 옛 토큰 프로그램 하나가 모두를 잠그지 못하게 한다."""
        why = "unknown"
        locked = not local and self._locked(source)
        via = self._token_via(token)
        with self._db() as db:
            sc = (token or "").startswith("sc_")  # sc_: 추가 폴더 토큰. 그 팀원의 신원이지만 도구가 server.py 에서 제한된다(채팅·보고만)
            if (token or "").startswith(("rs_", "ra_", "sc_")):  # rs_: 비밀번호 로그인 세션, ra_: 리더 에이전트 토큰. 멤버 상태(폐기·만료)는 토큰과 같은 규칙으로 본다
                tbl = "agent_tokens" if token.startswith("ra_") else "section_tokens" if sc else "sessions"  # 고정된 세 이름 중 하나다(사용자 값이 아니다)
                row = db.execute(f"SELECT m.name, m.role, m.expires, m.revoked, m.can_review, m.can_review_protected, m.last_seen{', s.section AS sec, s.mode AS smode, s.last_used AS sused' if sc else ''} FROM {tbl} s JOIN members m ON m.name=s.name "
                                 "WHERE s.token_hash=? AND s.expires>?", (_hash(token), self.now().isoformat(timespec="seconds"))).fetchone()
            elif (token or "").startswith("rd_"):  # rd_: 기기 토큰(S17a (h)). 프로젝트 토큰과 같은 권한(via=room)에 기기 이름을 더한다
                row = db.execute("SELECT m.name, m.role, m.expires, m.revoked, m.can_review, m.can_review_protected, m.last_seen, s.device, s.last_used AS dused "
                                 "FROM device_tokens s JOIN members m ON m.name=s.name WHERE s.token_hash=? AND (s.expires IS NULL OR s.expires>?)",
                                 (_hash(token), self.now().isoformat(timespec="seconds"))).fetchone()
            else:
                row = db.execute("SELECT name, role, expires, revoked, can_review, can_review_protected, last_seen FROM members WHERE token_hash=?",
                                 (_hash(token or ""),)).fetchone()
            if row and row["revoked"]:
                why = "revoked"
            elif row and row["expires"] and datetime.fromisoformat(row["expires"]) <= self.now():
                why = "expired"
            elif not row and not locked and self.host_check and re.fullmatch(r"(bh|ws)_[0-9a-f]{32}", token or "") and self.host_check(token):
                # 잠긴 주소는 서버장에 묻지 않는다(바깥 요청 폭주 방지)
                # 입구(서버장)에서 쓰는 리더 열쇠. 서버장이 이 프로젝트의 리더라고 확인하면 리더로 들인다(프로젝트 토큰을 다시 묻지 않는다)
                row = db.execute("SELECT name, role, can_review, can_review_protected, last_seen FROM members WHERE role='owner' AND revoked=0 ORDER BY rowid LIMIT 1").fetchone()
                if row:
                    self._seen(db, row)
                    self._seen_ip(db, row["name"], source, via)
                    return self._actor_of(row, via)
            elif row:
                self._seen(db, row)
                self._seen_ip(db, row["name"], source, via)
                actor = self._actor_of(row, via)
                if sc:
                    if self._stale(row["sused"]):
                        db.execute("UPDATE section_tokens SET last_used=? WHERE token_hash=?", (self.now().isoformat(timespec="seconds"), _hash(token)))
                    actor["section"] = {"name": row["sec"], "mode": row["smode"]}
                if token.startswith("rd_"):
                    if self._stale(row["dused"]):
                        db.execute("UPDATE device_tokens SET last_used=? WHERE token_hash=?", (self.now().isoformat(timespec="seconds"), _hash(token)))
                    actor["device"] = row["device"]
                elif via in ("room", "agent"):  # 옛 프로젝트 토큰 · 리더 에이전트 토큰은 "기본" 기기다(옮기기 없음)
                    actor["device"] = DEVICE_MAIN
                return actor
            if locked:  # 잠긴 동안의 틀린 토큰은 세지도 기록하지도 않는다(지금까지와 같다)
                raise RoomError("인증 실패: 시도가 너무 많다. 10분 뒤에 다시 시도한다")
            if not record_fail:  # 열린 SSE 스트림의 재확인: 회수된 토큰으로 끊기는 것은 공격이 아니므로 실패 기록 · 주소 횟수를 올리지 않는다
                raise RoomError("인증 실패: 토큰이 올바르지 않다. 토큰을 다시 받아 쓴다")
            if not local and self._note_fail(source):
                self._log(db, "system", "auth_lock", via="system", source=source)
            # 실패는 기록한다(토큰 값은 남기지 않는다). 폭주해도 DB가 불지 않게 분당 50건까지만 쓴다.
            since = (self.now() - timedelta(seconds=60)).isoformat(timespec="seconds")
            if db.execute("SELECT COUNT(*) FROM events WHERE kind='auth_fail' AND ts>?", (since,)).fetchone()[0] < 50:
                self._log(db, row["name"] if row else "?", "auth_fail", via=via, source=source, why=why, client=_client_key(client))
        raise RoomError("인증 실패: 토큰이 올바르지 않다. 토큰을 다시 받아 쓴다")

    def members_list(self, actor):
        with self._db() as db:
            return [{**dict(r), "revoked": bool(r["revoked"]), "has_password": bool(r["has_password"]),
                     "can_review": bool(r["can_review"]), "can_review_protected": bool(r["can_review_protected"]), "agent_paused": bool(r["agent_paused"])} for r in db.execute(
                "SELECT name, role, last_seen, revoked, git_user, pw_hash IS NOT NULL AS has_password, can_review, can_review_protected, agent_paused FROM members ORDER BY name")]

    def agent_pause(self, actor, member, paused):
        """[리더] 그 멤버 PC의 무인 도우미(beot agent)를 멈추거나(true) 다시 켠다. 도우미는 사건을 기다릴 때마다 이 값을 확인한다."""
        self._need(actor, "owner")
        if not isinstance(paused, bool):
            raise RoomError("paused는 true 또는 false여야 한다")
        if not paused:  # 다시 켜는 것만 사람 전용이다. 멈추기는 에이전트도 한다
            need_human(actor)
        with self._db() as db:
            if not db.execute("UPDATE members SET agent_paused=? WHERE name=? AND revoked=0", (int(paused), member)).rowcount:
                raise RoomError(f"없는 멤버: {member}")
            self._log(db, actor, "agent_pause", member=member, paused=paused)
            return {"member": member, "paused": paused}

    def room_pause_all(self, actor, paused):
        """[리더] 프로젝트 전체 킬 스위치: 모든 멤버의 에이전트를 한 번에 멈추거나(true) 모두 푼다(false). 사람 세션만 한다(⑥ 프로젝트 운영).
        푸는 쪽은 폭주로 자동 정지된 멤버도 푼다."""
        need_human(actor)
        self._need(actor, "owner")
        if not isinstance(paused, bool):
            raise RoomError("paused는 true 또는 false여야 한다")
        with self._db() as db:
            n = db.execute("UPDATE members SET agent_paused=? WHERE revoked=0", (int(paused),)).rowcount
            self._log(db, actor, "room_pause_all", paused=paused, members=n)
            return {"paused": paused, "members": n}

    def agent_paused(self, name):
        with self._db() as db:
            r = db.execute("SELECT agent_paused FROM members WHERE name=?", (name,)).fetchone()
            return bool(r and r["agent_paused"])

    def wait_state(self, name):
        """도우미가 사건을 기다릴 때마다 받는 값(정지 · 프로젝트 실행 상한). 연결 1개로 읽는다."""
        with self._db() as db:
            r = db.execute("SELECT agent_paused FROM members WHERE name=?", (name,)).fetchone()
            lim = self._limits(db)
            return {"paused": bool(r and r["agent_paused"]), "limits": {"runs_day": lim["runs_day"], "auto_pick": lim["auto_pick"]}}

    @staticmethod
    def _limits(db):
        return {**LIMITS, **{r["key"]: r["value"] for r in db.execute("SELECT key, value FROM room_settings") if r["key"] in LIMITS}}

    @staticmethod
    def _reviewer_count(db):
        return db.execute("SELECT COUNT(*) FROM members WHERE role='member' AND revoked=0 AND can_review=1").fetchone()[0]

    @classmethod
    def _approve_need(cls, db):
        return max(1, min(cls._limits(db)["approve_need"], cls._reviewer_count(db)))

    def room_limits_get(self, actor):
        """프로젝트의 브레이크 값. 비밀이 아니고 도우미가 알아야 해서 모든 멤버가 읽는다."""
        with self._db() as db:
            return {**self._limits(db), "approve_max": self._reviewer_count(db)}

    def room_limits_set(self, actor, chain_max=None, runs_day=None, runaway_posts=None, thread_day_posts=None, auto_pick=None, first_gate=None, approve_need=None):
        """[리더] 브레이크 값을 바꾼다(사람 전용 ⑥ 프로젝트 운영). chain_max: 1시간 안에 사람 글 없이 이어지는 비세션 글의 한도(0 = 해제, 아니면 2~100. 기본 0).
        runs_day: 도우미 하루 실행 상한(0 = 프로젝트 상한 없음, 도우미 한도를 낮추기만 한다). runaway_posts: 10분에 이 수를 넘으면 자동 정지(10~500).
        thread_day_posts: 24시간 안에 사람 글 없이 이어지는 비세션 글의 한도(20~500). 천천히 주고받는 연쇄를 막는다.
        auto_pick: 1이면 한가한 팀원 도우미가 담당 없는 일을 서버 규칙으로 맡는다(task_next, S17a (b)).
        first_gate: 1이면 1차 검토 대상인 일은 1차 통과가 있어야 승인된다(S17a (g), 기본 1).
        approve_need: 방장이 아닌 검토 팀원의 승인에 필요한 서로 다른 팀원 수(1~검토 권한 팀원 수)."""
        need_human(actor)
        self._need(actor, "owner")
        new = {k: v for k, v in (("chain_max", chain_max), ("runs_day", runs_day), ("runaway_posts", runaway_posts),
                                 ("thread_day_posts", thread_day_posts), ("auto_pick", auto_pick), ("first_gate", first_gate),
                                 ("approve_need", approve_need)) if v is not None}
        for k, v in new.items():
            lo, hi = LIMIT_RANGE[k]
            if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi or (k == "chain_max" and v == 1):
                raise RoomError(f"{k} 값은 {lo}~{hi}의 정수여야 한다" + (" (1은 안 된다. 0 = 해제)" if k == "chain_max" else ""))
        with self._db() as db:
            if "approve_need" in new:
                mx = self._reviewer_count(db)
                if mx == 0:
                    raise RoomError("검토 권한이 있는 팀원이 없다. 팀원에게 검토 권한을 준 뒤 바꾼다")
                if new["approve_need"] > mx:
                    raise RoomError(f"팀원 승인 인원은 1~{mx}명이다. 최대는 검토 권한이 있는 팀원 수다")
            old = self._limits(db)
            for k, v in new.items():
                if old[k] != v:
                    db.execute("INSERT OR REPLACE INTO room_settings(key, value) VALUES(?,?)", (k, v))
                    self._log(db, actor, "limits_set", key=k, old=old[k], new=v)
            return {**old, **new}

    def _review_settings(self, db):
        """1차 검토 모델 · 노력과 리더 보호 경로(요청 A · C①). plan_state에 글로 둔다(room_settings는 정수 값만 받는다)."""
        prot = self._plan_get(db, "protect_paths")
        docs = self._plan_get(db, "doc_paths")
        return {"model": self._plan_get(db, "review_model") or REVIEW_MODELS[0], "effort": self._plan_get(db, "review_effort") or REVIEW_EFFORTS[0],
                "protect_paths": json.loads(prot) if prot else [], "agent": self._plan_get(db, "leader_agent") or LEADER_AGENTS[0],
                "mode": self._plan_get(db, "review_mode") or "", "doc_paths": json.loads(docs) if docs else []}

    def _review_mode(self, db):
        settings = self._review_settings(db)
        return settings["mode"] if settings["agent"] == "orca" else ""

    def _need_review_action(self, db):
        if self._review_mode(db) == "note":
            raise RoomError("이 프로젝트는 검토 의견 모드다. 에이전트는 의견(chat_post kind=note)만 쓴다. 리더가 [1차 검토 · 보호 경로]에서 모드를 지우면 다시 된다")

    def review_settings(self):
        """1차 검토 설정 요약(내부 조회용: visible_tools 등)."""
        with self._db() as db:
            return self._review_settings(db)

    def review_settings_get(self, actor):
        """1차 검토 설정과 보호 경로. 비밀이 아니다(도우미 · 화면이 읽는다). models · efforts: 화면 선택지(서버 목록 하나만 둔다)."""
        with self._db() as db:
            return {**self._review_settings(db), "models": list(REVIEW_MODELS), "efforts": list(REVIEW_EFFORTS)}

    def review_settings_set(self, actor, model=None, effort=None, protect_paths=None, agent=None, mode=None, doc_paths=None):
        """[리더] 1차 검토 모델 · 노력, 보호 경로, 리더 에이전트 종류를 바꾼다(사람 전용 ⑥ 프로젝트 운영). 에이전트가 모델을 낮추거나 보호 경로를 지우지 못하게 한다.
        agent: 리더 에이전트로 무인 도우미(helper)와 Orca 봇(orca) 중 하나만 켠다(2026-11-22 결재). 서버가 다른 쪽의 검토 호출을 거부한다.
        보호 경로가 바뀌면 제출 중인 일의 보호 표시(risky)를 다시 센다(제출 뒤에 더한 경로가 승인 확인을 건너뛰지 않게)."""
        need_human(actor)
        self._need(actor, "owner")
        if agent is not None and agent not in LEADER_AGENTS:
            raise RoomError("리더 에이전트는 " + " / ".join(LEADER_AGENTS) + " 중 하나다")
        if model is not None and model not in REVIEW_MODELS:
            raise RoomError("모델은 " + " / ".join(REVIEW_MODELS) + " 중 하나다")
        if effort is not None and effort not in REVIEW_EFFORTS:
            raise RoomError("노력 수준은 " + " / ".join(REVIEW_EFFORTS) + " 중 하나다")
        if mode is not None and mode not in ("", "note"):
            raise RoomError("검토 모드는 note 또는 빈 값이다")
        if doc_paths is not None:
            if not isinstance(doc_paths, list) or len(doc_paths) > 10:
                raise RoomError("허용 문서 경로는 목록으로 10개까지 받는다")
            for path in doc_paths:
                if (not isinstance(path, str) or not path or len(path) > 200 or path.startswith(("/", "\\"))
                        or "\\" in path or ":" in path or any(p in ("", ".", "..") for p in path.split("/"))
                        or not path.endswith(".md") or any(c in path for c in "\r\n\x00*?[]")):
                    raise RoomError("허용 문서는 상대 경로의 .md 파일이다. 상위 경로 · 전체 경로 · 무늬는 쓰지 않는다")
            doc_paths = list(dict.fromkeys(doc_paths))
        prot = clean_protect(protect_paths) if protect_paths is not None else None
        with self._db() as db:
            old = self._review_settings(db)
            # 허용 문서는 보호 경로를 따로 고쳐도 빠지지 않게 한다.
            docs = old["doc_paths"] if doc_paths is None else doc_paths
            if docs:
                prot = clean_protect(list(dict.fromkeys((old["protect_paths"] if prot is None else prot) + docs)))
            new = {k: v for k, v in (("model", model), ("effort", effort), ("protect_paths", prot), ("agent", agent), ("mode", mode), ("doc_paths", doc_paths)) if v is not None and v != old[k]}
            for k, v in new.items():
                self._plan_set(db, {"model": "review_model", "effort": "review_effort", "protect_paths": "protect_paths", "agent": "leader_agent", "mode": "review_mode", "doc_paths": "doc_paths"}[k],
                               json.dumps(v, ensure_ascii=False) if k in ("protect_paths", "doc_paths") else v)
                self._log(db, actor, "review_settings", key=k, old=old[k], new=v)
        if "protect_paths" in new:
            self._risky_refresh()
        return {**old, **new}

    def _chain_count(self, db, task, channel, lim):
        """이 스레드에서 사람 세션 글 뒤로 이어진 비세션 글: (최근 1시간 수, 최근 24시간 수, 그 안에 decide가 있는가). 한도 수만큼만 읽는다."""
        cond, args = self._chat_where(task, channel)
        hour = (self.now() - timedelta(hours=1)).isoformat(timespec="seconds")
        day = (self.now() - timedelta(days=1)).isoformat(timespec="seconds")
        chain = total = 0
        decided = False
        # system · admin 글은 연쇄를 끊지도 늘리지도 않는다. LIMIT의 칸을 차지하지 않게 SQL에서 뺀다
        for r in db.execute(f"SELECT via, ts, json_extract(data,'$.msg_kind') AS mk FROM events WHERE kind='chat' AND ts>=? AND COALESCE(via,'') NOT IN ('system','admin') {cond} "
                            "ORDER BY seq DESC LIMIT ?", (day, *args, max(lim["chain_max"], lim["thread_day_posts"]))):
            if r["via"] == "session":
                break
            total += 1
            chain += r["ts"] >= hour
            decided = decided or r["mk"] == "decide"
        return chain, total, decided

    def thread_chain(self, actor, task=None, channel=None):
        """이 스레드의 연쇄 수와 한도. blocked면 에이전트는 사람이 글을 쓸 때까지 note · ask · answer를 쓰지 못한다."""
        channel = None if channel in (None, "", MAIN_CHANNEL) else channel
        if self._dm_parts(channel):
            self._dm_access(actor, channel)
        with self._db() as db:
            lim = self._limits(db)
            n, day, _ = self._chain_count(db, task, channel, lim)
            return {"count": n, "chain_max": lim["chain_max"], "day_count": day, "thread_day_posts": lim["thread_day_posts"],
                    "blocked": not chain_exempt(actor) and (bool(lim["chain_max"]) and n >= lim["chain_max"] or day >= lim["thread_day_posts"])}

    def agent_touch(self, name, ua, client=None, version=None, tool=None, device=None):
        """MCP·대기 요청이 올 때 에이전트 기록을 갱신한다. 같은 멤버의 (기기, User-Agent)마다 한 줄이다(S17a (h) H3).
        이름·버전·도구는 알 때만 덮어쓴다(initialize는 연결 때 한 번만 오고 무상태 서버는 그 값을 따로 기억하지 못한다)."""
        ua = _agent_text(ua, 80) or "?"
        device = device or DEVICE_MAIN
        now = self.now().isoformat(timespec="seconds")
        args = (_agent_text(client, 40), _agent_text(version, 20), _agent_text(tool, 40))
        key = (name, device, ua)
        last = self._touched.get(key)
        if last and not self._stale(last[0]) and all(a is None or a == b for a, b in zip(args, last[1])):
            return  # V1: 같은 내용을 SEEN_EVERY 안에 다시 쓰지 않는다(대기 요청 25초마다 · MCP 요청마다 쓰기 거래가 열리던 것)
        self._agent_write(name, device, ua, now, args)
        if len(self._touched) > 5000:
            self._touched.clear()
        self._touched[key] = (now, tuple(a if a is not None else b for a, b in zip(args, last[1] if last else (None,) * 3)))  # 쓰기가 성공한 뒤에만 기억한다

    def _agent_write(self, name, device, ua, now, args):
        with self._db() as db:
            on = f"SELECT 1 FROM agent_seen WHERE member=? AND {self._online_sql()} LIMIT 1"  # room_brief의 "꺼짐"과 같은 판정
            was_on = db.execute(on, (name, *self._online_args())).fetchone()
            self._agent_row(db, name, device, ua, now, args)
            if not was_on and db.execute(on, (name, *self._online_args())).fetchone():
                self.lend_return_auto(db, name)  # 꺼짐 → 돌아옴: 시작 전인 빌린 일을 돌려받는다(설계_병목재배정 3.3)

    def _agent_row(self, db, name, device, ua, now, args):
        if not db.execute("UPDATE agent_seen SET last_seen=?, client=COALESCE(?,client), version=COALESCE(?,version), last_tool=COALESCE(?,last_tool) "
                          "WHERE member=? AND device=? AND ua=?", (now, *args, name, device, ua)).rowcount:
            key = _client_key(ua)  # 판이 오르면 UA가 바뀐다: 클라이언트 이름만 비교한다
            if not any(_client_key(r["ua"]) == key for r in db.execute("SELECT ua FROM agent_seen WHERE member=?", (name,))):
                first = not db.execute("SELECT 1 FROM agent_seen WHERE member=? LIMIT 1", (name,)).fetchone()
                self._log(db, name, "client_seen", via="system", client=key, first=first)  # A19: 리더의 접속 기록에 "새 클라이언트"로 보인다
            db.execute("DELETE FROM agent_seen WHERE member=? AND rowid NOT IN "
                       "(SELECT rowid FROM agent_seen WHERE member=? ORDER BY last_seen DESC, rowid DESC LIMIT ?)", (name, name, AGENT_MAX - 1))
            db.execute("INSERT INTO agent_seen(member, device, ua, client, version, first_seen, last_seen, last_tool) VALUES(?,?,?,?,?,?,?,?)",
                       (name, device, ua, args[0], args[1], now, now, args[2]))

    def agent_list(self, actor):
        """멤버별 에이전트 현황(내보낸 멤버는 뺀다). online: 마지막 요청이 5분(앱 세션 행은 35분) 안이다. 원본 User-Agent는 돌려주지 않는다.
        app: 앱 세션 행의 앱 이름(UA 끝 " app-<앱>"). state · until: 도우미의 한도(agent_status). until이 지났으면 ok."""
        now = self.now()
        edge, app_edge = ((now - d).isoformat(timespec="seconds") for d in (AGENT_ONLINE, AGENT_APP_ONLINE))
        out = []
        with self._db() as db:
            for r in db.execute("SELECT a.* FROM agent_seen a JOIN members m ON m.name=a.member WHERE m.revoked=0 ORDER BY a.member, a.last_seen DESC"):
                app, quota = _app_of(r["ua"]), _quota_left(r, now)
                out.append({"member": r["member"], "device": r["device"], "client": r["client"] or r["ua"].replace("/", " ").split()[0][:40], "version": r["version"],
                            "last_seen": r["last_seen"], "last_tool": r["last_tool"], "online": r["last_seen"] >= (app_edge if app else edge), "helper": _helper_of(r["ua"]),
                            "app": app, "state": "quota" if quota else "ok", "until": r["until"] if quota else None})
        return out

    def agent_status(self, actor, state, until=None):
        """내 도우미(이 기기)의 상태를 칩에 알린다(S17b 4.7). state: ok · quota. until: 시간대가 붙은 ISO 시각(24시간 안).
        이 기기의 앱 세션이 아닌 행에만 쓴다. 처음 quota가 될 때만 프로젝트 기본 채널에 알림 1개. 사람 결정이 아니다(내 도우미 상태만)."""
        self._need(actor, *WORKERS)
        if state not in AGENT_STATES:
            raise RoomError("state는 ok 또는 quota다")
        now, t = self.now(), None
        if state == "quota":
            try:
                t = datetime.fromisoformat(until) if isinstance(until, str) else None
            except ValueError:
                t = None
            if t is None or t.tzinfo is None or not now.astimezone() < t <= now.astimezone() + timedelta(hours=24):
                raise RoomError(UNTIL_MSG)
        device = actor.get("device") or DEVICE_MAIN
        where = "member=? AND device=? AND instr(ua, ' app-')=0"
        with self._db() as db:
            was = any(_quota_left(r, now) for r in db.execute(f"SELECT state, until FROM agent_seen WHERE {where}", (actor["name"], device)))
            db.execute(f"UPDATE agent_seen SET state=?, until=? WHERE {where}",
                       (state, t.astimezone(timezone.utc).isoformat(timespec="seconds") if t else None, actor["name"], device))
            if t and not was:
                self._log(db, "system", "chat", via="system", text=QUOTA_NOTE.format(device=device, hhmm=t.astimezone().strftime("%H:%M")), urgent=False)
        return {"state": state, "until": t.isoformat() if t else None}

    def agent_usage(self, actor, period, mode, runs, usd=None):
        """내 도우미(이 기기)가 센 사용량 누계를 저장한다(B1). (멤버, 기기)마다 1행을 덮어쓴다. 값은 추정이다.
        글 칸이 없다: period(날짜) · mode(낱말 3개 중 1개) · runs(정수) · usd(수 또는 null)만 받는다."""
        self._need(actor, *WORKERS)
        today = self.now().date()
        try:
            day = date.fromisoformat(period) if isinstance(period, str) and USAGE_DAY_RE.match(period) else None
        except ValueError:
            day = None
        if day is None or not today - timedelta(days=USAGE_PERIOD_DAYS) <= day <= today:
            raise RoomError(f"period는 오늘에서 {USAGE_PERIOD_DAYS}일 전부터 오늘까지의 YYYY-MM-DD여야 한다")
        if mode not in USAGE_MODES:
            raise RoomError(f"mode는 {'·'.join(USAGE_MODES)} 중 하나여야 한다")
        if isinstance(runs, bool) or not isinstance(runs, int) or not 0 <= runs <= USAGE_MAX:
            raise RoomError(f"runs는 0~{USAGE_MAX} 정수여야 한다")
        if mode == "key":
            if isinstance(usd, bool) or not isinstance(usd, (int, float)) or not 0 <= usd <= USAGE_MAX:  # NaN은 범위 비교가 거짓이라 여기서 걸린다
                raise RoomError(f"key 모드의 usd는 0~{USAGE_MAX} 수여야 한다")
            usd = round(float(usd), 2)
        elif usd is not None:
            raise RoomError("key 모드가 아니면 usd는 null이어야 한다")
        device = actor.get("device") or DEVICE_MAIN
        with self._db() as db:
            db.execute("INSERT INTO usage(member, device, period, mode, runs, usd, received) VALUES(?,?,?,?,?,?,?) "
                       "ON CONFLICT(member, device) DO UPDATE SET period=excluded.period, mode=excluded.mode, runs=excluded.runs, usd=excluded.usd, received=excluded.received",
                       (actor["name"], device, period, mode, runs, usd, self.now().astimezone().isoformat(timespec="seconds")))
        return {"ok": True}

    def usage_list(self, actor):
        """사용량 행(/api/state의 usage 칸). 리더의 사람 세션은 전원, 그 밖(팀원 · 에이전트 토큰)은 자기 행만. 31일보다 오래된 period는 뺀다. 합산은 화면이 한다."""
        edge = (self.now().date() - timedelta(days=USAGE_STALE_DAYS)).isoformat()
        all_rows = actor["role"] == "owner" and actor.get("via") in HUMAN_VIA
        with self._db() as db:
            return [{"member": r["member"], "device": r["device"], "period": r["period"], "mode": r["mode"], "runs": r["runs"], "usd": r["usd"], "received": r["received"]}
                    for r in db.execute("SELECT u.* FROM usage u JOIN members m ON m.name=u.member WHERE m.revoked=0 AND u.period>=? ORDER BY u.member, u.device", (edge,))
                    if all_rows or r["member"] == actor["name"]]

    def member_set_review(self, actor, member, review, protected=False):
        """[리더] 팀원에게 검토 권한(review)과 보호 파일 승인 권한(protected)을 주거나 거둔다. 리더만 할 수 있고 다시 위임할 수 없다."""
        need_human(actor)
        self._need(actor, "owner")
        if not isinstance(review, bool) or not isinstance(protected, bool):
            raise RoomError("review와 protected는 true 또는 false여야 한다")
        if protected and not review:
            raise RoomError("보호 파일 승인 권한은 검토 권한이 있을 때만 줄 수 있다")
        with self._db() as db:
            m = db.execute("SELECT role, revoked FROM members WHERE name=?", (member,)).fetchone()
            if not m:
                raise RoomError(f"없는 멤버: {member}")
            if m["role"] != "member" or m["revoked"]:
                raise RoomError(f"검토 권한은 내보내지 않은 팀원(member)에게만 줄 수 있다: {member}")
            db.execute("UPDATE members SET can_review=?, can_review_protected=? WHERE name=?", (int(review), int(protected), member))
            self._log(db, actor, "review_grant", member=member, review=review, protected=protected)
            return {"member": member, "can_review": review, "can_review_protected": protected}


    @staticmethod
    def _has_pending_vote(db, name):
        return bool(db.execute(
            "SELECT 1 FROM tasks t JOIN events e ON e.kind='review_vote' AND json_extract(e.data,'$.task')=t.id AND e.actor=? "
            "WHERE t.state='submitted' AND e.seq > COALESCE((SELECT MAX(seq) FROM events WHERE kind='task_submit' AND json_extract(data,'$.task')=t.id), 0)",
            (name,),
        ).fetchone())

    # --- 닉네임·비밀번호 로그인 ---
    def member_rename(self, actor, new_name):
        """멤버(리더 포함)가 닉네임을 한 번 바꾼다. 이름은 가지 이름·담당·git 이름에 쓰여서 일을 시작하기 전에만 된다.
        git 계정 이름이 멤버 이름인 git(free_names가 없는 대역)에서는 바꿀 수 없다."""
        old = actor["name"]
        self.check_nick(new_name)
        if new_name == old:
            return {"name": old}
        if self.git is not None and not getattr(self.git, "free_names", False):
            raise RoomError("이 프로젝트에서는 닉네임을 바꿀 수 없다(git 계정 이름이 같다). 리더가 정한 닉네임을 쓴다")
        with self._db() as db:
            if db.execute("SELECT 1 FROM events WHERE kind='member_rename' AND json_extract(data,'$.new')=?", (old,)).fetchone():
                raise RoomError("닉네임은 처음 한 번만 바꿀 수 있다")
            if db.execute("SELECT 1 FROM tasks WHERE assignee=? AND state IN ('claimed','submitted','approved','rejected')", (old,)).fetchone():
                raise RoomError("일을 시작한 뒤에는 닉네임을 바꿀 수 없다")
            if self._has_pending_vote(db, old):
                raise RoomError("승인을 모으는 중인 일이 있어 닉네임을 바꿀 수 없다")
            if db.execute("SELECT 1 FROM members WHERE lower(name)=lower(?)", (new_name,)).fetchone():
                raise RoomError(f"이미 있는 닉네임: {new_name}")
            db.execute("UPDATE members SET name=?, git_user=COALESCE(git_user, ?) WHERE name=?", (new_name, old if self.git is not None else None, old))
            db.execute("UPDATE tasks SET assignee=? WHERE assignee=?", (new_name, old))
            db.execute("UPDATE tasks SET temp_from=? WHERE temp_from=?", (new_name, old))  # 빌려준 일의 원래 담당: 남기면 반납(자동 · 돌려주기)이 막힌다
            db.execute("UPDATE sessions SET name=? WHERE name=?", (new_name, old))
            db.execute("UPDATE agent_tokens SET name=? WHERE name=?", (new_name, old))
            db.execute("UPDATE section_tokens SET name=? WHERE name=?", (new_name, old))
            db.execute("UPDATE device_tokens SET name=? WHERE name=?", (new_name, old))
            db.execute("UPDATE agent_seen SET member=? WHERE member=?", (new_name, old))
            db.execute("UPDATE usage SET member=? WHERE member=?", (new_name, old))
            self._log(db, new_name, "member_rename", via=actor["via"], old=old, new=new_name)
        return {"name": new_name}

    @staticmethod
    def check_password(pw, name):
        if not isinstance(pw, str) or not PW_MIN <= len(pw) <= 128:
            raise RoomError(f"비밀번호는 {PW_MIN}자 이상 128자 이하여야 한다")
        if pw.lower() == (name or "").lower():
            raise RoomError("비밀번호가 닉네임과 같다")

    def _new_session(self, db, name):
        """세션 토큰을 만든다. 평문은 반환값뿐이고 DB에는 해시만 둔다."""
        tok = "rs_" + secrets.token_hex(16)
        now = self.now()
        db.execute("DELETE FROM sessions WHERE expires<=?", (now.isoformat(timespec="seconds"),))
        db.execute("INSERT INTO sessions(token_hash, name, expires) VALUES(?,?,?)",
                   (_hash(tok), name, (now + timedelta(days=SESSION_DAYS)).isoformat(timespec="seconds")))
        db.execute("DELETE FROM sessions WHERE name=? AND rowid NOT IN (SELECT rowid FROM sessions WHERE name=? ORDER BY rowid DESC LIMIT ?)",
                   (name, name, SESSION_MAX))
        return tok

    def _login_fail(self, db, name, source, why, local=False):
        """실패를 센다(주소별·이름별)하고 기록한다. 로컬 요청은 세지 않고 기록만 한다. 비밀번호는 남기지 않는다."""
        exists = db.execute("SELECT 1 FROM members WHERE name=?", (name,)).fetchone()
        started = not local and self._note_fail(_pw_key(source))
        if exists and not local:  # 없는 이름은 세지 않는다: 꾸며 낸 이름으로 잠금 기록(메모리)을 채우지 못하게. shortcut: 잠금 여부로 이름이 있는지 짐작할 수 있다
            self._note_fail("n:" + name, NAME_FAIL_MAX)
        if started:
            self._log(db, "system", "auth_lock", via="system", source=source)
        since = (self.now() - timedelta(seconds=60)).isoformat(timespec="seconds")
        if db.execute("SELECT COUNT(*) FROM events WHERE kind='auth_fail' AND ts>?", (since,)).fetchone()[0] < 50:
            self._log(db, name if exists else "?", "auth_fail", via="none", source=source, why=why)

    def _session_for(self, name, source, local=False):
        """세션을 만들고 토큰 로그인과 같은 검사(폐기·만료)를 거친다. 통과하지 못하면 세션을 지우고 실패를 낸다."""
        with self._db() as db:
            tok = self._new_session(db, name)
        try:
            who = self.auth(tok, source, local)
        except RoomError:
            with self._db() as db:
                db.execute("DELETE FROM sessions WHERE token_hash=?", (_hash(tok),))
            raise
        return {"token": tok, "name": who["name"], "role": who["role"]}

    def login(self, name, password, source=None, local=False):
        """닉네임·비밀번호로 세션 토큰(rs_…)을 받는다. 어떤 이유로 실패하든 같은 문장을 낸다(이름이 있는지 알려 주지 않는다)."""
        bad = RoomError("닉네임 또는 비밀번호가 올바르지 않다")
        name, password = str(name or ""), str(password or "")
        if len(name) > 64 or len(password) > 128:
            raise bad
        if not local and (self._locked(_pw_key(source)) or self._locked("n:" + name, NAME_FAIL_MAX)):
            raise RoomError("로그인 실패가 너무 많다. 10분 뒤에 다시 시도한다")
        with self._db() as db:
            row = db.execute("SELECT revoked, expires, pw_hash FROM members WHERE name=?", (name,)).fetchone()
            ok = _pw_ok(password, row["pw_hash"] if row and row["pw_hash"] else _dummy_pw())
            why = None if row and row["pw_hash"] and ok else ("pw_unset" if row and not row["pw_hash"] else "pw_wrong" if row else "unknown")
            if why is None and row["revoked"]:
                why = "revoked"
            elif why is None and row["expires"] and datetime.fromisoformat(row["expires"]) <= self.now():
                why = "expired"
            if why:
                self._login_fail(db, name, source, why, local)
        if why:
            raise bad
        return self._session_for(name, source, local)

    def password_confirm(self, actor, password, source=None, local=False):
        """결정마다 본인 비밀번호를 다시 확인한다(브라우저를 조작하는 에이전트가 로그인된 화면으로 승인 · 반려하지 못하게). 틀리면 로그인 실패와 같이 센다."""
        password = str(password or "")
        if not password:
            raise RoomError(PW_CONFIRM_MSG)
        if not local and (self._locked(_pw_key(source)) or self._locked("n:" + actor["name"], NAME_FAIL_MAX)):
            raise RoomError("비밀번호 확인 실패가 너무 많다. 10분 뒤에 다시 시도한다")
        with self._db() as db:
            row = db.execute("SELECT pw_hash FROM members WHERE name=?", (actor["name"],)).fetchone()
            bad = len(password) > 128 or not (row and row["pw_hash"] and _pw_ok(password, row["pw_hash"]))
            if bad:
                self._login_fail(db, actor["name"], source, "pw_confirm", local)
        if bad:  # 거래 밖에서 낸다: 안에서 내면 실패 기록이 되돌려진다
            raise RoomError("비밀번호가 올바르지 않다. 결정을 보내지 않았다")

    def logout(self, token):
        with self._db() as db:
            db.execute("DELETE FROM sessions WHERE token_hash=?", (_hash(token or ""),))

    def password_set(self, actor, new_password, current_password=""):
        """내 비밀번호를 정하거나 바꾼다. 이미 비밀번호가 있으면 현재 비밀번호가 필요하다.
        바꾸면 이 사람의 모든 세션이 끝나고 새 세션을 돌려준다(다른 기기의 로그인이 풀린다)."""
        need_human(actor)
        self.check_password(new_password, actor["name"])
        key = "n:" + actor["name"]
        if self._locked(key, NAME_FAIL_MAX):
            raise RoomError("비밀번호 확인 실패가 너무 많다. 10분 뒤에 다시 시도한다")
        with self._db() as db:
            row = db.execute("SELECT pw_hash FROM members WHERE name=?", (actor["name"],)).fetchone()
            if row and row["pw_hash"] and not _pw_ok(str(current_password or ""), row["pw_hash"]):
                self._note_fail(key, NAME_FAIL_MAX)
                raise RoomError("현재 비밀번호가 올바르지 않다")
            db.execute("UPDATE members SET pw_hash=?, reset_hash=NULL, reset_expires=NULL WHERE name=?", (_pw_hash(new_password), actor["name"]))
            db.execute("DELETE FROM sessions WHERE name=?", (actor["name"],))
            self._log(db, actor, "password_set")
            tok = self._new_session(db, actor["name"])
        return {"token": tok, "name": actor["name"], "role": actor["role"]}

    @staticmethod
    def _norm_code(code):
        return "-".join((code or "").lower().replace("-", " ").split())

    def reset_code_create(self, actor, name):
        """[리더] 팀원의 비밀번호 재설정 코드를 만든다(24시간, 한 번만). 리더 본인은 프로젝트 서버 PC에서 set-password를 쓴다."""
        need_human(actor)
        self._need(actor, "owner")
        with self._db() as db:
            row = db.execute("SELECT role, revoked FROM members WHERE name=?", (name,)).fetchone()
            if not row:
                raise RoomError(f"없는 멤버: {name}")
            if row["role"] == "owner":
                raise RoomError(f"리더의 비밀번호는 프로젝트 서버 PC에서 `{paths.cli('server', 'set-password', name)}`로 바꾼다")
            if row["role"] == "viewer":
                raise RoomError("보기 전용 계정은 비밀번호가 없어 재설정 코드를 만들지 않는다")
            if row["revoked"]:
                raise RoomError("내보낸 멤버다. 먼저 다시 초대한다")
            code = "-".join(secrets.choice(WORDS) for _ in range(INVITE_WORDS))
            db.execute("UPDATE members SET reset_hash=?, reset_expires=? WHERE name=?",
                       (_hash(self._norm_code(code)), (self.now() + timedelta(hours=RESET_HOURS)).isoformat(timespec="seconds"), name))
            self._log(db, actor, "reset_code_create", name=name)
        return {"name": name, "code": code, "hours": RESET_HOURS}

    def password_reset(self, name, code, new_password, source=None, local=False):
        """재설정 코드로 새 비밀번호를 정하고 세션을 받는다. 코드는 한 번만 되고 틀린 시도는 주소별·이름별로 센다."""
        bad = RoomError("코드가 올바르지 않거나 만료됐다. 리더에게 새 재설정 코드를 받는다")
        name = str(name or "")
        if len(name) > 64 or len(str(code or "")) > 200:
            raise bad
        if not local and (self._locked(_pw_key(source)) or self._locked("n:" + name, NAME_FAIL_MAX)):
            raise RoomError("코드 입력 실패가 너무 많다. 10분 뒤에 다시 시도한다")
        self.check_password(new_password, name)
        with self._db() as db:  # role: 보기 전용은 비밀번호가 없다. 이전 판이 남긴 코드도 reset_code_create 처럼 막는다
            row = db.execute("SELECT reset_hash, reset_expires, revoked, role FROM members WHERE name=?", (name,)).fetchone()
            good = bool(row and row["reset_hash"] and not row["revoked"] and row["role"] != "viewer" and datetime.fromisoformat(row["reset_expires"]) > self.now()
                        and hmac.compare_digest(row["reset_hash"], _hash(self._norm_code(str(code)))))
            if not good:
                self._login_fail(db, name, source, "reset_bad", local)
            else:
                db.execute("UPDATE members SET pw_hash=?, reset_hash=NULL, reset_expires=NULL WHERE name=?", (_pw_hash(new_password), name))
                db.execute("DELETE FROM sessions WHERE name=?", (name,))
                self._log(db, name, "password_reset", via="none")
        if not good:
            raise bad
        return self._session_for(name, source, local)

    def admin_set_password(self, name, new_password, if_unset=False):
        """프로젝트 서버 PC에서 직접 정한다(리더가 비밀번호를 잃었을 때). 그 사람의 세션은 모두 끝난다.
        if_unset: 비밀번호가 없을 때만 정한다(앱이 리더의 프로젝트 비밀번호를 처음 정할 때). 정했으면 True."""
        self.check_password(new_password, name)
        with self._db() as db:
            if not db.execute("UPDATE members SET pw_hash=?, reset_hash=NULL, reset_expires=NULL WHERE name=?" + (" AND pw_hash IS NULL" if if_unset else ""),
                              (_pw_hash(new_password), name)).rowcount:
                if if_unset and db.execute("SELECT 1 FROM members WHERE name=?", (name,)).fetchone():
                    return False
                raise RoomError(f"없는 멤버: {name}")
            db.execute("DELETE FROM sessions WHERE name=?", (name,))
            self._log(db, "admin", "password_admin_set", via="admin", name=name)
        return True


def _helper_of(ua):
    """무인 도우미 행이면 그 종류(agent.py의 UA 끝 " helper-<종류>"), 아니면 None. 화면의 안내에만 쓴다(스스로 밝힌 값)."""
    m = re.search(r" helper-([a-z]+)$", ua or "")
    return m.group(1) if m else None


def _app_of(ua):
    """앱 세션 행이면 앱 이름(watch --app의 UA 끝 " app-<앱>", S17b 2.4), 아니면 None."""
    m = re.search(r" app-([a-z]+)$", ua or "")
    return m.group(1) if m else None


def _quota_left(row, now):
    """agent_seen 행이 아직 한도 상태인가(until이 지나지 않았다). now: 프로젝트 시계(시간대 없음 = 서버 지역 시각)."""
    return row["state"] == "quota" and bool(row["until"]) and datetime.fromisoformat(row["until"]) > now.astimezone()

