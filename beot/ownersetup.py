"""서버장 설정 동작(토큰 확인·권한 검사·설치·서버장 계정·비밀번호 다시 정하기). 앱 화면(app.py)이 불러 쓴다. 설계: docs/설계/설계_H_서버장_설정.md

토큰은 화면 → 이 프로세스의 메모리 → Worker 비밀값으로만 간다. 파일·로그·주소에 남기지 않는다.
"""
import contextlib
import io
import json
import threading

from . import owner


class Controller:
    """화면의 동작. HTTP와 무관해서 그대로 시험한다. 오류는 {"error": 글}로 돌려준다."""

    def __init__(self, home):
        self.home, self.tok, self.domain, self.lock = home, None, None, threading.Lock()
        self.prog = {"steps": [], "done": False, "error": None, "log": ""}
        self.thread = None

    def call(self, action, b):
        fn = getattr(self, "do_" + action, None)
        if not fn or action.startswith("_"):
            return {"error": "알 수 없는 동작"}
        try:
            return fn(b)
        except SystemExit as e:  # owner 함수는 사용자에게 보일 글과 함께 SystemExit으로 끝낸다
            return {"error": str(e)}

    def do_info(self, b):
        return {"token_url": owner.token_url(), "steps": list(owner.STEPS)}

    def do_verify(self, b):
        tok = str(b.get("token", "")).strip()
        if len(tok) < 20 or any(c.isspace() for c in tok):
            return {"error": "토큰 형식이 올바르지 않다. Cloudflare에서 복사한 값을 그대로 붙여 넣는다"}
        v = owner.cf(tok, "GET", "/user/tokens/verify")
        zones = owner.list_zones(tok)
        self.tok = tok  # 메모리에만 둔다
        return {"expires": str((v or {}).get("expires_on") or "")[:10] or None, "zones": zones}

    def do_check(self, b):
        if not self.tok:
            return {"error": "토큰을 먼저 확인한다"}
        domain = str(b.get("domain", ""))
        if not owner.DOMAIN_RE.fullmatch(domain):
            return {"error": "도메인 형식이 올바르지 않다"}
        missing, need_sub = owner.check_permissions(self.tok, domain)
        return {"missing": missing, "need_subdomain": need_sub}

    def do_setup(self, b):
        if not self.tok:
            return {"error": "토큰을 먼저 확인한다"}
        domain, sub = str(b.get("domain", "")), str(b.get("subdomain", "")).strip().lower() or None
        try:  # 값이 없으면(서버 업데이트) 이 서버에 저장된 값을 쓴다
            days = float(b["expire_days"] if b.get("expire_days") is not None else owner.load_cfg(self.home, domain).get("expire_days", 14))
        except (TypeError, ValueError):
            days = 0
        if not owner.DOMAIN_RE.fullmatch(domain) or not 0 < days <= 365:
            return {"error": "도메인 또는 프로젝트 만료 일수(1~365)가 올바르지 않다"}
        if sub and not owner.re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", sub):
            return {"error": "workers.dev 이름 형식이 올바르지 않다(영문 소문자·숫자·-)"}
        with self.lock:
            if self.thread and self.thread.is_alive():
                return {"error": "설치가 이미 진행 중이다"}
            self.prog = {"steps": [{"name": n, "status": "wait"} for n in owner.STEPS], "done": False, "error": None, "log": ""}
            self.thread = threading.Thread(target=self._run_setup, args=(domain, days, sub), daemon=True)
            self.thread.start()
        return {"ok": True}

    def _run_setup(self, domain, days, sub):
        def report(name):
            with self.lock:  # 이 단계 앞은 끝, 이 단계는 진행 중, 뒤는 대기
                i = owner.STEPS.index(name)
                for j, s in enumerate(self.prog["steps"]):
                    s["status"] = "ok" if j < i else "run" if j == i else "wait"
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                owner.setup(self.home, domain, days, sub, tok=self.tok, report=report)
            err = None
            self.domain = domain
        except SystemExit as e:
            err = str(e)
        with self.lock:
            for s in self.prog["steps"]:
                if s["status"] == "run":
                    s["status"] = "err" if err else "ok"
            self.prog.update(done=True, error=err, log=out.getvalue().strip())

    def do_progress(self, b):
        with self.lock:
            return json.loads(json.dumps(self.prog))

    def _need_domain(self):
        if not self.domain:
            raise SystemExit("설치를 먼저 끝낸다")
        return self.domain

    def do_account(self, b):
        owner.register_admin(self._need_domain(), str(b.get("nick", "")).strip(), str(b.get("password", "")))
        return {"ok": True, "entry": f"https://{self.domain}"}

    def do_reset(self, b):
        return {"ok": True, "nick": owner.reset_admin_password(self._need_domain(), str(b.get("password", "")))}
