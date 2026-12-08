"""벗 앱 화면 (`beot app`). 서버 연결·계정·내 프로젝트를 한 창에서 한다. 설계: ROADMAP 3-3 (3a).

이 PC(127.0.0.1)에 서버를 열고 앱 창으로 ui/app-shell.html 을 띄운다. 계정은 서버(Worker)에 있다. 이 프로세스는 서버 주소만 파일(app.json)에 두고,
로그인 세션(ws_…)은 메모리에만 둔다(파일·환경 변수·주소에 남기지 않는다). 다른 사이트가 보내지 못하게 Host·Origin과 화면의 일회용 값(nonce)을 확인한다.
설계: 서버 설치 동작은 ownersetup.Controller 에 맡긴다.
"""
import http.client
import http.server
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
from pathlib import Path
from urllib.parse import quote

from . import cost_ledger, key_mode, orca_roles, owner, ownersetup, paths, secret_store, start, updater

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def reg_write(name, value):
    """로그인 때 실행 목록(사용자 단위)에 쓴다. 시험이 바꿔 끼운다."""
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
        winreg.SetValueEx(k, name, 0, winreg.REG_SZ, value)


def reg_read(name):
    """로그인 때 실행 목록의 값. 없으면 None. 시험이 바꿔 끼운다."""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return None


def reg_delete(name):
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, name)
    except OSError:
        pass  # 이미 없다


def _forget_env(name):
    """사용자 환경 변수 1개를 지운다(Windows, 없으면 그대로). 시험이 바꿔 끼운다."""
    os.environ.pop(name, None)
    if os.name != "nt":
        return
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, name)
    except OSError:
        pass  # 이미 없다


_protect, _unprotect = secret_store.protect, secret_store.unprotect  # DPAPI 본체는 secret_store 1벌(설계 S17b-T T-1)


def _rmtree(path):
    """폴더를 지운다. git 객체 파일은 Windows에서 읽기 전용이라 그냥은 안 지워진다. 쓰기 권한을 주고 다시 지운다. 끝내 못 지우면 OSError."""
    def retry(func, p, _exc):
        os.chmod(p, 0o700)
        func(p)
    shutil.rmtree(path, onerror=retry) if sys.version_info < (3, 12) else shutil.rmtree(path, onexc=retry)


def _rmtree_config_last(d):
    """프로젝트 폴더를 지운다. 설정 파일은 맨 마지막: 잠긴 파일로 실패해도 남아 "다시 누른다"가 통한다. 못 지우면 OSError."""
    for p in d.iterdir():
        if p.name == start.CONFIG:
            continue
        if p.is_symlink() or getattr(os.path, "isjunction", lambda _p: False)(p):
            p.unlink()  # 링크 · 정션은 따라가지 않는다
        elif p.is_dir():
            _rmtree(p)
        else:
            os.chmod(p, 0o700)
            p.unlink()
    (d / start.CONFIG).unlink(missing_ok=True)
    d.rmdir()


MAX_FILE_BYTES = 50 * 1024 * 1024  # 프로젝트 서버(/api/files)와 같은 한도. 서버도 거부하지만 읽기 전에 막는다
DECIDE_WAIT = 20      # 초. 프로젝트 서버 WAIT_MAX(25)보다 짧게
OPT_RE = re.compile(  # to·options가 없는 옛 사건용(shortcut: 옛 사건 판정이 남는다, M1에서 지운다)
    r"^\s*(?:\d{1,2}[.)]|[-*•]|[A-Za-z][.)])\s+(\S.*)$")  # decide 글의 선택지 줄: "1) 가", "- 나", "A. 다"


PASS_KEYS = ("need_password", "recover", "need_profile")  # 프로젝트 로그인 실패의 표지. 앱 화면이 비밀번호 칸·복구 명령을 띄우므로 다른 오류로 바꾸지 않는다


def _fail(j, default):
    return {**{k: j[k] for k in PASS_KEYS if k in j}, "error": j.get("error") or default}


def local_http(method, path, token=None, body=None, raw=None, timeout=90, port=None):
    """이 PC의 프로젝트 서버(127.0.0.1:port, 프로젝트마다 포트가 다르다)를 부른다. (상태, JSON 객체). 목록 응답은 {"data": 목록}. 연결하지 못하면 (0, {"error": 글}). 시험이 바꿔 끼운다."""
    h = {"Authorization": "Bearer " + token} if token else {}
    data = raw
    if raw is None and body is not None:
        data, h["Content-Type"] = json.dumps(body).encode(), "application/json"
    elif raw is not None:
        h["Content-Type"] = "application/octet-stream"
    c = http.client.HTTPConnection("127.0.0.1", port or start.PORT, timeout=timeout)
    try:
        c.request(method, path, data, h)
        r = c.getresponse()
        txt = r.read().decode("utf-8", "replace")
    except (OSError, http.client.HTTPException) as e:
        return 0, {"error": f"프로젝트 서버에 연결하지 못했다: {e}"}
    finally:
        c.close()
    try:
        j = json.loads(txt)
    except ValueError:
        j = {}
    return r.status, (j if isinstance(j, dict) else {"data": j})


def pick_dialog(kind):
    """앱 서버 PC에서 폴더(dir)·파일(file) 고르기 대화 상자를 띄운다. 고른 경로 또는 None(취소). tkinter가 없으면 RuntimeError. 시험이 바꿔 끼운다."""
    try:
        import tkinter
        from tkinter import filedialog
    except ImportError:
        raise RuntimeError("이 PC에서는 고르기 창을 쓸 수 없다. 경로를 직접 입력한다") from None
    root = tkinter.Tk()
    try:
        root.withdraw()
        root.attributes("-topmost", True)  # 앱 창 뒤에 숨지 않게
        return (filedialog.askdirectory(parent=root) if kind == "dir" else filedialog.askopenfilename(parent=root)) or None
    finally:
        root.destroy()


def _dir_size(path):
    """폴더 크기 합계(바이트). 읽을 수 없는 파일은 건너뛴다."""
    n = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                n += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return n


OWNER_ACTIONS = ("info", "verify", "check", "setup")  # 서버 설치 단계는 ownersetup.Controller 에 맡긴다

# API 키 입력 검사(52-a 설계 7.3). 느슨한 모양 검사: 실제 키는 sk-ant-usr-…였다(B1). 틀린 키는 첫 실행의 인증 실패로 멈춘다
KEY_RE = re.compile(r"sk-ant-[A-Za-z0-9_-]{32,}")
KEY_SHAPE = "Claude API 키 모양이 아니다(sk-ant-로 시작한다)"
BUDGET_MSG = "월 예산은 0보다 크고 10000 이하인 달러 금액이다"
RUN_MSG = "실행 1번 상한은 0.01~100달러이고 월 예산보다 크지 않다"
DAY_MSG = "청구일은 1~28 사이의 정수다"
MODE_MSG = "모드는 API 키 모드 또는 구독 모드다"


def _check_key(key):
    """키 입력(앞뒤 공백은 호출자가 지운 뒤)의 오류 문구 또는 None. 문구에 입력 값을 넣지 않는다."""
    if not isinstance(key, str):
        return KEY_SHAPE
    if re.search(r"\s", key):
        return "API 키에 공백이 있다. Console에서 다시 복사한다"
    if key.startswith("sk-ant-oat"):
        return "이것은 구독 로그인 토큰이다. Console의 API 키를 넣는다"
    return None if KEY_RE.fullmatch(key) else KEY_SHAPE


def _is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and abs(v) <= 1e9  # 비교로 NaN · 무한 · 아주 큰 정수를 한 번에 거른다


def _check_settings(b):
    """(저장할 설정, None) 또는 (None, 오류 문구). 금액은 소수 둘째 자리로 자른다."""
    budget, run, day, mode = b.get("budget_usd"), b.get("run_usd"), b.get("reset_day"), b.get("mode")
    if not _is_num(budget) or not 0 < round(budget, 2) <= 10000:
        return None, BUDGET_MSG
    if not _is_num(run) or not 0.01 <= round(run, 2) <= min(100, round(budget, 2)):
        return None, RUN_MSG
    if not isinstance(day, int) or isinstance(day, bool) or not 1 <= day <= 28:
        return None, DAY_MSG
    if mode not in ("key", "sub"):
        return None, MODE_MSG
    return {"mode": mode, "budget_usd": round(budget, 2), "run_usd": round(run, 2), "reset_day": day}, None


from .app_auth import AuthMixin  # noqa: E402  (섞기 클래스는 위의 이름을 app에서 가져간다)
from .app_chat import ChatMixin  # noqa: E402
from .app_task import TaskMixin  # noqa: E402


class Controller(AuthMixin, TaskMixin, ChatMixin):
    """화면의 동작. HTTP와 무관해서 그대로 시험한다. 오류는 {"error": 글}로 돌려준다."""

    def __init__(self, home, owner_home=None, host_home=None, beot_home=None):
        self.file = Path(home) / "app.json"
        self._problems = {}  # (프로젝트, 저장 위치) -> (확인 시각, 문제 글). 꺼진 줄의 검사 결과 재사용
        self.owner = ownersetup.Controller(owner_home or Path(home).parent / "owner")  # 서버장 설정 파일 위치(~/Beot/owner)
        self.host_home = Path(host_home or Path(home).parent / "host")  # 프로젝트 설정·데이터 위치(~/Beot/host/<프로젝트 이름>)
        self.beot_home = Path(beot_home or Path(home).parent)  # 팀원으로 들어온 작업 폴더는 ~/Beot/<프로젝트>(join.py 와 같다)
        self.session_file = Path(home) / "session.dat"
        self.profile_file = Path(home) / "profile.json"
        self._relink_wait = None  # [토큰 등록] 다시 잇기 확인을 기다리는 (연결 링크, 폴더). 메모리에만 둔다
        self._kept_rules = []  # 사용자가 고쳐서 새 리더 지시문으로 바꾸지 않은 파일 경로(M0a-6). 메모리에만 둔다
        self.profile_pw = None  # 프로필 비밀번호 원문. 메모리에만 둔다(서버 계정·프로젝트 비밀번호에 같은 값을 쓴다). 앱을 끄면 사라진다
        try:
            j = json.loads(self.file.read_text(encoding="utf-8"))
            self.domain, self.last_nick = j.get("domain"), j.get("nick")
            self.update_check = j.get("update_check") is not False  # 새 버전 확인(기본 켜짐)
            self.orca_tf_enabled = j.get("orca_tf_enabled") is True  # P0.5 확인 전에는 숨긴다. 기본 꺼짐이다.
        except (OSError, ValueError):
            self.domain = self.last_nick = None
            self.update_check = True
            self.orca_tf_enabled = False
        self.quit_app = None  # serve()가 정한다: 업데이트 설치 전에 앱을 끝낸다
        self._upd_cache = None  # (시각, 최신 릴리스 정보)
        self.upd = {"phase": "idle", "got": 0, "total": 0, "error": None}  # 업데이트 내려받기 상태(idle·download·ready·error)
        self._upd_lock = threading.Lock()
        self.token = self.nick = self.kind = None
        self.app_url = None  # serve()가 정한다: 프로젝트 화면의 "‹ 앱으로"가 돌아올 이 앱 서버 주소
        self._rs = {}   # 프로젝트 이름 -> 프로젝트 서버의 리더 세션(메모리에만 둔다)
        self._owner_pw_ok = set()  # 리더의 프로젝트 비밀번호를 확인한 프로젝트(이 앱 실행 동안)
        self._dec = {}  # 프로젝트 이름 -> [결정] 목록 상태 {seq, init, open, new, err}
        self._cond = threading.Condition()  # _dec를 대기 스레드와 창의 요청 스레드가 같이 쓴다. 쥐는 것은 읽고 쓰는 순간뿐이다
        self._dec_ver = self._win_ver = 0  # _dec가 바뀐 횟수 / 창이 마지막으로 읽은 횟수
        self._watch_thread = None  # start_watch가 켠 대기 스레드(M5a)
        self.notifier = Notifier()  # serve()가 트레이 아이콘을 붙인다
        self._seen, self._pending, self._ctx = set(), {}, {}  # 보낸 알림 열쇠 / 프로젝트 -> 1차 기다림 / 프로젝트 -> (시각, ctx)
        self._pw_bad, self._skip = set(), {}  # 프로젝트 비밀번호가 다른 프로젝트 / 프로젝트(또는 팀원 열쇠) -> 다시 시도할 시각
        self._team = {}  # 팀원 열쇠 (주소, 멤버 이름) -> {seq, init}
        self._life = {}  # 프로젝트 이름 -> {started, down, told, check}: 꺼짐 · 재시작 알림(M5a-5)
        self._helper_lock = threading.Lock()  # 도우미 켜기는 한 번에 1개(빠른 두 번 누름이 도우미 2개를 켜지 않게)
        self._leader_agent_cache = {}  # 프로젝트 이름 -> (monotonic_ts, {"agent": ...}) 15초 캐시(BEU-07)
        self._orca_lock = threading.RLock()
        self.notice = None  # 화면에 한 번 보일 안내 한 줄(고아 터널 정리 결과). do_local_rooms가 전하고 비운다
        try:  # [로그인 유지]로 저장한 세션. 만료됐으면 첫 요청에서 401이 나서 지워진다
            s = json.loads(_unprotect(self.session_file.read_bytes()) or b"{}")
            if self.domain and s.get("domain") == self.domain and s.get("token"):
                self.token, self.nick, self.kind = s["token"], s.get("nick"), s.get("kind")
        except (OSError, ValueError):
            pass

    def call(self, action, b):
        fn = (lambda b: self.owner.call(action, b)) if action in OWNER_ACTIONS else getattr(self, "do_" + action, None)
        if not fn or str(action).startswith("_"):
            return {"error": "알 수 없는 동작"}
        try:
            return fn(b)
        except SystemExit as e:  # owner.http 는 접속 실패를 SystemExit 으로 알린다
            return {"error": str(e)}
        except Exception:  # noqa: BLE001 창 없는 exe는 traceback이 사라진다: 파일에 남기고 화면에 이유를 보인다(L1)
            self._log_error(action)
            return {"error": "앱 오류. app.log를 본다(설정 > 기록 폴더 열기)"}

    def _log_error(self, action):
        f = self.file.parent / "app.log"
        start.rotate_log(f)
        try:
            f.parent.mkdir(parents=True, exist_ok=True)
            with open(f, "a", encoding="utf-8") as fh:
                fh.write(f"[{time.strftime('%Y-%m-%dT%H:%M:%S')}] {action}\n" + start.SECRET_RE.sub("<숨김>", traceback.format_exc()))
        except OSError:  # 기록을 못 써도 화면의 오류 응답은 돌려준다
            pass

    def _api(self, method, path, body=None):
        h = {"Content-Type": "application/json", **({"Authorization": "Bearer " + self.token} if self.token else {})}
        status, j = owner.http(method, f"https://{self.domain}{path}", h, None if body is None else json.dumps(body).encode())
        return status, (j if isinstance(j, dict) else {})

    def _save_json(self, **kw):
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.file.write_text(json.dumps({"domain": self.domain, **kw, **({} if self.update_check else {"update_check": False}),
                                        **({"orca_tf_enabled": True} if self.orca_tf_enabled else {})}), encoding="utf-8")

    # ---- 업데이트: 새 릴리스 확인 → 내려받기(해시 확인) → 프로젝트를 끄고 앱을 끝낸 뒤 조용히 설치·다시 열기 ----
    UPD_TTL = 30 * 60  # 확인한 값을 이 시간 동안 쓴다(GitHub 호출 제한을 아낀다. 사람이 누르는 [지금 확인]은 이 값을 무시한다)

    def do_update_check(self, b):
        """새 버전이 있는지 본다. 화면이 켜질 때와 6시간마다 부른다. force면 캐시를 무시한다."""
        cur = updater.current_version()
        if not self.update_check and not b.get("force"):
            return {"enabled": False, "current": cur, "newer": False}
        if b.get("force") or not self._upd_cache or time.time() - self._upd_cache[0] > self.UPD_TTL:
            info = updater.check()
            if info.get("error"):
                return {"enabled": self.update_check, "current": cur, "newer": False, "error": info["error"]}
            self._upd_cache = (time.time(), info)
        i = self._upd_cache[1]
        return {"enabled": self.update_check, "current": cur, "latest": i["latest"], "newer": i["newer"], "frozen": paths.FROZEN, "portable": bool(paths.PORTABLE), "phase": self.upd["phase"]}

    def do_worker_check(self, b):
        """서버장에게만: 입구(Worker)의 코드 번호가 이 앱에 묶인 번호보다 낮으면 [서버 업데이트]를 알린다. 번호가 없는 옛 Worker도 낮은 것으로 본다."""
        mine = owner.bundled_worker_rev()
        if self.kind != "admin" or not self.domain or not mine:
            return {"outdated": False}
        if not b.get("force") and getattr(self, "_wk_cache", None) and time.time() - self._wk_cache[0] < self.UPD_TTL:
            return self._wk_cache[1]
        status, j = self._api("GET", "/api/version")
        if status != 200 or "latest" not in j:
            return {"outdated": False}
        theirs = j.get("rev") if isinstance(j.get("rev"), int) else 0
        r = {"outdated": theirs < mine, "server": theirs, "bundled": mine}
        self._wk_cache = (time.time(), r)
        return r

    AUTOSTART = "BeotApp"  # 로그인 때 실행 목록의 이름. 프로젝트마다 쓰는 Beot_<프로젝트>(start --ask-at-login)은 늘 "Beot_"로 시작해서 프로젝트 이름이 app이어도 겹치지 않는다. 제거 프로그램(installer/beot.iss)도 이 이름을 지운다

    def do_autostart(self, b):
        """Windows 로그인 때 앱을 트레이로만 켠다(사용자가 고를 때만, PLAN S11). 프로젝트는 켜지 않는다. on이 없으면 지금 값만 돌려준다."""
        if os.name != "nt" or paths.PORTABLE:  # 포터블은 레지스트리에 쓰지 않는다(설치판의 BeotApp과 겹친다)
            return {"supported": False, "on": False}
        err = None
        if "on" in b:
            try:
                if b["on"]:
                    reg_write(self.AUTOSTART, subprocess.list2cmdline(paths.self_cmd("app", "--tray-only")))
                else:
                    reg_delete(self.AUTOSTART)
            except OSError as e:  # 보안 프로그램·정책이 막으면 화면이 실제 상태를 보이게 한다
                err = f"시작 프로그램을 바꾸지 못했다: {e}"
        return {"supported": True, "on": reg_read(self.AUTOSTART) is not None, **({"error": err} if err else {})}

    def do_update_setting(self, b):
        self.update_check = bool(b.get("enabled"))
        self._save_json(nick=self.last_nick) if self.last_nick else self._save_json()
        return {"enabled": self.update_check}

    def do_update_download(self, b):
        """새 설치 파일을 내려받고 해시를 확인한다(뒤에서 돈다). 진행은 update_progress."""
        if paths.PORTABLE:  # 설치 파일은 설치판 폴더에 깐다. 포터블은 사람이 zip을 받아 바꾼다
            return {"error": "포터블은 자동으로 업데이트하지 않는다. 릴리스 페이지에서 포터블 zip을 받는다"}
        if not self._upd_cache or not self._upd_cache[1].get("newer"):
            return {"error": "받을 새 버전이 없다"}
        info = self._upd_cache[1]
        with self._upd_lock:
            if self.upd["phase"] == "download" or (self.upd["phase"] == "ready" and os.path.isfile(self.upd.get("path", ""))):
                return {"ok": True}  # 받는 중이거나 이미 받았다
            self.upd = {"phase": "download", "got": 0, "total": 0, "error": None}
        dest = self.file.parent / "updates"

        def run():
            def prog(got, total):
                self.upd.update(got=got, total=total)
            try:
                for old in dest.glob("beot-setup-*"):
                    old.unlink(missing_ok=True)
                path = updater.download(info, dest, prog)
                self.upd.update(phase="ready", path=path, sha=updater.file_sha(path), version=info["latest"])
            except SystemExit as e:
                self.upd.update(phase="error", error=str(e))
            except OSError as e:
                self.upd.update(phase="error", error=f"내려받지 못했다({str(e)[:80]})")
        threading.Thread(target=run, daemon=True).start()
        return {"ok": True}

    def do_update_progress(self, b):
        u = self.upd
        return {"phase": u["phase"], "got": u["got"], "total": u["total"], "error": u["error"], "version": u.get("version"), "room": self._running_names()}

    def do_update_install(self, b):
        """내려받은 설치 파일로 업데이트한다. 앱은 곧 끝나고 설치 뒤 다시 열린다.
        켜진 프로젝트는 설치기(installer/update_prep.ps1)가 끄고 설치 뒤 다시 켠다(사용자 2026-11-18: 서버가 켜져 있어도 업데이트)."""
        u = self.upd
        if u["phase"] != "ready" or not u.get("path") or not os.path.isfile(u["path"]):
            return {"error": "내려받은 설치 파일이 없다. 다시 받는다"}
        if not paths.FROZEN and not os.environ.get("BEOT_UPDATE_TEST"):
            return {"error": "자동 설치는 설치한 앱(beot.exe)에서만 한다"}
        if updater.file_sha(u["path"]) != u.get("sha"):
            self.upd = {"phase": "error", "got": 0, "total": 0, "error": "내려받은 파일이 손상됐거나 바뀌었다. 설치하지 않는다. 다시 내려받는다"}
            return {"error": self.upd["error"]}
        updater.launch_helper(u["path"])
        if self.quit_app:
            threading.Timer(1.0, self.quit_app).start()
        return {"ok": True}

    AUTO_EVERY = 30 * 60  # 자동 업데이트 확인 간격(초). 화면의 확인 간격 · UPD_TTL과 같다

    def _install_failed(self, version):
        """같은 판의 설치가 실패한 적이 있나(updater.EXIT_FILE). 있으면 자동으로 다시 하지 않는다: 설치 → 앱 다시 열림 → 또 설치를 끝없이 돌지 않게."""
        try:
            code, name = (self.file.parent / "updates" / updater.EXIT_FILE).read_text(encoding="ascii").split()[:2]
        except (OSError, ValueError):
            return False
        return code != "0" and name == f"beot-setup-{version}.exe"

    def auto_update(self):
        """새 판이 있으면 묻지 않고 받아서 설치한다(사용자 2026-11-18 "업데이트본 확인시 알아서 자동 업데이트"). 설치했으면 True(앱이 곧 끝난다).
        설치한 앱만 한다(포터블 · 소스 실행은 하지 않는다). 설정의 [새 버전이 나오면 자동으로 업데이트한다]를 끄면 하지 않는다."""
        if not self.update_check or not (paths.FROZEN or os.environ.get("BEOT_UPDATE_TEST")) or paths.PORTABLE:
            return False
        r = self.do_update_check({})
        if not r.get("newer") or self._install_failed(r["latest"]) or self.do_update_download({}).get("error"):
            return False
        end = time.time() + 15 * 60
        while self.upd["phase"] == "download" and time.time() < end:
            time.sleep(1)
        return self.upd["phase"] == "ready" and not self.do_update_install({}).get("error")

    def do_rooms(self, b):
        if not self.token:
            return {"error": "로그인한다", "expired": True}
        status, j = self._api("GET", "/api/rooms")
        if status == 401:
            self._signout()
            return {"error": "로그아웃됐다. 다시 로그인한다", "expired": True}
        return j if status == 200 else {"error": j.get("error") or f"프로젝트 목록을 받지 못했다({status})"}

    # ---- 이 PC의 프로젝트 (3c). 켜기·끄기·닫기·열기는 `beot start` 명령에 맡기고 결과 글을 돌려준다 ----
    PROBLEM_WAIT, PROBLEM_KEEP = 2, 30  # 초. 끊긴 네트워크 드라이브에서 화면이 멈추지 않게 2초만 기다리고, 3초마다 부르는 화면을 위해 30초 재사용

    def _storage_problem(self, f, cfg):
        """꺼진 프로젝트의 저장 위치 문제 글 또는 None. 스레드에서 PROBLEM_WAIT초만 기다린다."""
        key, now = (f.parent.name, str(start.storage_data(cfg, f.parent))), time.monotonic()
        if (hit := self._problems.get(key)) and now - hit[0] < self.PROBLEM_KEEP:
            return hit[1]
        res = []
        t = threading.Thread(target=lambda: res.append(start.storage_problem(cfg, f.parent)), daemon=True)
        t.start()
        t.join(self.PROBLEM_WAIT)
        msg = res[0] if res else f"저장 위치가 {self.PROBLEM_WAIT}초 안에 답하지 않는다: {key[1]}"
        self._problems[key] = (now, msg)
        return msg

    def do_local_rooms(self, b):
        out = []
        for f in sorted(self.host_home.glob(f"*/{start.CONFIG}")):
            try:
                cfg = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            waiting = start.waiting_for_port(f.parent)  # 먼저 본다: 대기 중이면 room_running이 같은 HTTP 확인을 또 하지 않게 한다
            on = not waiting and start.room_running(f.parent)
            row ={"name": f.parent.name, "code": cfg.get("room_code"), "server": cfg.get("server"), "git": cfg.get("git"), "on": on,
                   "dir": str(start.storage_data(cfg, f.parent)), "custom_dir": bool(cfg.get("storage_dir"))}
            if waiting:
                row["waiting_port"] = start.dir_port(f.parent)
            if not on and (p := self._storage_problem(f, cfg)):
                row["problem"] = p
            out.append(row)
        r, self.notice = {"rooms": out, **({"notice": self.notice} if self.notice else {})}, None
        return r

    def do_room_relink(self, b):
        """꺼진 프로젝트의 저장 위치를 옮겨 둔 폴더로 다시 가리킨다. confirm이 없으면 미리보기만. 적용해도 켜지 않는다(켜기는 따로)."""
        name, value = str(b.get("name", "")), str(b.get("dir", "")).strip()
        f = self.host_home / name / start.CONFIG if start.NAME_RE.fullmatch(name) else None
        if not f or not f.exists():
            return {"error": "없는 프로젝트다"}
        try:
            cfg = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"error": "설정 파일을 읽지 못했다"}
        if not b.get("confirm"):
            return start.relink_preview(cfg, value, self.host_home)
        try:
            cfg = start.set_storage_dir(cfg, f, value, self.host_home)
        except SystemExit as e:
            return {"error": str(e)}
        self._problems.clear()
        return {"ok": True, "dir": cfg["storage_dir"]}

    def cleanup_orphans(self):
        """앱을 켤 때 한 번: 프로젝트를 켠 프로세스 없이 남은 우리 터널을 정리한다. 결과 한 줄은 화면이 프로젝트 목록을 부를 때 보인다. 정리 실패가 앱을 막으면 안 된다."""
        try:
            self.notice = start.cleanup_orphan_tunnels(self.file.parent / "cleanup.log")
        except (OSError, subprocess.SubprocessError):
            pass

    def _cli(self, *args, timeout=180, input=None):
        """input: 표준 입력으로 넘길 글(비밀번호처럼 인수에 남기면 안 되는 값). 없으면 표준 입력을 닫는다."""
        r = subprocess.run(paths.self_cmd("start", *args, "--home", str(self.host_home)), capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=timeout, creationflags=start.NOWIN, **({"input": input} if input is not None else {"stdin": subprocess.DEVNULL}))
        lines = chr(10).join([r.stdout or "", r.stderr or ""]).strip().splitlines()
        if r.returncode:  # 오류 설명은 표준 오류에 있다. 앞 줄이 잘리지 않게 마지막 3줄을 보인다
            lines = (r.stderr or "").strip().splitlines() or lines
        shown = start.SECRET_RE.sub("<숨김>", chr(10).join(lines[-3:]))
        return {"ok": True, "log": shown} if r.returncode == 0 else {"error": shown or f"실패({r.returncode})"}

    def _room(self, b):
        """(프로젝트 이름, 설정) 또는 오류. 로그인한 서버의 프로젝트여야 하고, 프로젝트 서버가 리더 열쇠로 쓰는 로그인 세션을 이 프로젝트에 저장한다."""
        name = str(b.get("name", ""))
        f = self.host_home / name / start.CONFIG if start.NAME_RE.fullmatch(name) else None
        if not self.token:
            return None, {"error": "로그인한다", "expired": True}
        if not f or not f.exists():
            return None, {"error": "없는 프로젝트다"}
        cfg = json.loads(f.read_text(encoding="utf-8"))
        if cfg.get("server") != self.domain:
            return None, {"error": f"이 프로젝트는 다른 입구({cfg.get('server')})의 프로젝트다. 그 입구로 바꾼 뒤 쓴다"}
        if not start.persist_secret(start.secret_name("HOST_TOKEN", name), self.token):
            return None, {"error": "이 OS에서는 로그인 정보를 저장하지 못한다(Windows만)"}
        return name, cfg

    def do_room_new(self, b):
        """프로젝트 설정을 만들고 바로 켠다. 프로젝트 코드·터널은 켤 때 서버가 준다. 리더 열쇠 대신 이 로그인 세션을 쓴다(쓰는 동안 만료가 밀린다)."""
        if not self.token:
            return {"error": "로그인한다", "expired": True}
        name, git = str(b.get("name", "")).strip(), str(b.get("git", "local"))
        if git not in ("local", "github"):  # A6: git 없는 프로젝트는 새로 만들지 않는다
            return {"error": "자료 공유 방식은 로컬 보관(local) 또는 GitHub(github)이다"}
        cfg = {"room": name, "owner": self.nick or "", "git": git, "server": self.domain, "login_ask": False}  # login_ask False: 처음 켠 뒤 묻는 상자를 띄우지 않는다
        try:
            cfg["port"] = start.alloc_port(self.host_home, name)  # 프로젝트마다 다른 로컬 포트(터널도 이 포트로 만들어진다)
        except SystemExit as e:
            return {"error": str(e)}
        if b.get("project"):
            cfg["project"] = str(b["project"]).strip()
        if git == "github":
            cfg["repo"] = str(b.get("repo", "")).strip()
            gtok = str(b.get("github_token", "")).strip()
            if len(gtok) < 20:
                return {"error": "GitHub 토큰이 올바르지 않다"}
        if bad := start.validate(cfg):
            return {"error": " / ".join(bad)}
        f = self.host_home / name / start.CONFIG
        if f.exists():
            return {"error": "이미 있는 프로젝트 이름이다"}
        mine = start.secret_name("HOST_TOKEN", name)
        if same := next((f2.parent.name for f2 in self.host_home.glob("*/" + start.CONFIG) if start.secret_name("HOST_TOKEN", f2.parent.name) == mine), None):  # '-'와 '_'는 같은 환경 변수 이름이 된다: 만들면 기존 프로젝트의 비밀값을 덮어쓴다
            return {"error": f"기존 프로젝트 '{same}'와 비밀값 이름이 같아 만들 수 없다('-'와 '_'만 다른 이름 등). 다른 이름을 쓴다"}
        if sd := str(b.get("storage_dir", "")).strip():
            if err := start.check_storage_dir(sd, self.host_home, name):
                return {"error": err}
            cfg["storage_dir"] = sd
        if git == "github" and not start.persist_secret(start.secret_name("GITHUB_TOKEN", name), gtok):
            return {"error": "이 OS에서는 토큰을 저장하지 못한다(Windows만)"}
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        r = self.do_room_start({"name": name})
        if r.get("ok") and (w := self._first_migrate(name, b.get("confirm_public") is True)):
            r["warn"] = w
        return r

    MIGRATE_WAIT = 20  # 초. --background는 서버가 준비되기 전에 돌아온다
    MIGRATE_WARN = "계획서를 저장소로 옮기지 못했다. 프로젝트 화면의 전체 일 → [계획서]로 다시 한다"

    def _first_migrate(self, name, confirm_public):
        """새 프로젝트를 옮긴 프로젝트로 시작한다(E-15, 설계 U-E 6.2). 리더가 [프로젝트 만들기]를 누른 것을 사람의 결정으로 본다(이 세션은 사람 세션이다).
        실패해도 프로젝트 만들기는 성공이다: 경고 문장을 돌려준다. 성공이면 None."""
        for _ in range(self.MIGRATE_WAIT):
            st, j = self._room_call(name, "POST", "/api/call/members_list", {})
            if st == 200:
                break
            if j.get("need_profile") or j.get("need_password"):
                return self.MIGRATE_WARN
            time.sleep(1)
        else:
            return self.MIGRATE_WARN
        if not confirm_public and json.loads((self.host_home / name / start.CONFIG).read_text(encoding="utf-8")).get("git") == "github":
            return "공개 확인을 하지 않아 계획서를 저장소로 옮기지 않았다(옛 프로젝트). 프로젝트 화면의 전체 일 → [계획서]로 옮길 수 있다"
        st, j = self._room_call(name, "POST", "/api/call/plan_migrate", {"confirm_public": confirm_public})
        return None if st == 200 else self.MIGRATE_WARN

    def do_room_start(self, b):
        name, cfg = self._room(b)
        if name is None:
            return cfg
        r = self._cli("--room", name, "--background", "--no-browser")  # 아이콘은 앱 아이콘 하나만 쓴다
        if r.get("ok") and cfg.get("server") and not cfg.get("room_code"):  # 닫힌(또는 처음) 프로젝트: 입구가 프로젝트를 새로 만들었다
            try:
                now = json.loads((self.host_home / name / start.CONFIG).read_text(encoding="utf-8")).get("public_host")
            except (OSError, ValueError, AttributeError):
                now = None
            old = cfg.get("last_public_host")
            r["note"] = start.REUSED_NOTE if old and now == old else ("옛 주소를 다시 쓰지 못해 새 주소가 나왔다. " + start.REUSE_FAIL_NOTE) if old else start.NEW_ADDR_NOTE
        if r.get("ok"):  # K8-2: 리더 도우미 [켜기] 카드 자료. 켜지는 않는다(사람이 누른다)
            dest = self._agent_dest(name)
            m = self._helpers().get(str(dest), {})
            r["helper"] = {"dest": str(dest), "folder": (dest / ".git" / "beot" / "room.json").is_file(), "agent": "claude", "max_runs": m.get("max_runs"), "remembered": bool(m)}
        return r

    STORAGE_OURS = ("room.db", "room.db-wal", "room.db-shm", "files", "files_state.json", "server.log", "tunnel.log")  # 저장 폴더에서 지우는 것은 우리가 만든 이것뿐이다

    def do_room_delete(self, b):
        """이 PC의 프로젝트 설정·데이터를 지운다(되돌릴 수 없다). 프로젝트가 꺼져 있고 프로젝트 이름을 그대로 입력해야 한다. 서버에 등록된 프로젝트면 먼저 닫는다."""
        name, cfg = self._room(b)
        if name is None:
            return cfg
        if str(b.get("confirm", "")) != name:
            return {"error": "프로젝트 이름을 그대로 입력해야 지운다"}
        d = self.host_home / name
        if d.resolve().parent != self.host_home.resolve():
            return {"error": "없는 프로젝트다"}
        if start.room_running(d):
            return {"error": "프로젝트가 켜져 있어 지우지 않았다. 먼저 프로젝트를 끈다", "running": True}
        if cfg.get("room_code"):
            r = self.do_room_close({"name": name})
            if r.get("error"):
                return {"error": "입구에서 프로젝트를 닫지 못해 지우지 않았다: " + str(r["error"])}
        sd = start.storage_data(cfg, d)
        if sd.resolve() != d.resolve() and sd.is_dir():  # 사용자가 둔 다른 파일은 건드리지 않는다
            for n in self.STORAGE_OURS:
                t = sd / n
                if t.is_dir():
                    try:
                        _rmtree(t)
                    except OSError as e:  # 반쯤 지워진 채로 "지웠다"고 하지 않는다
                        return {"error": f"다 지우지 못했다: {t.name}({e}). 파일을 쓰는 프로그램을 끄고 다시 누른다"}
                elif t.exists():
                    t.unlink(missing_ok=True)
            try:
                sd.rmdir()  # 비어 있을 때만 폴더도 지운다
            except OSError:
                pass
        try:
            _rmtree_config_last(d)  # git 객체의 읽기 전용(Windows)을 풀고 지운다
        except OSError as e:
            return {"error": f"다 지우지 못했다: {d.name}({e}). 파일을 쓰는 프로그램을 끄고 다시 누른다"}
        # 같은 이름으로 다시 만들면 새 room.db다: 기억을 남기면 리더 비밀번호를 정하지 않아 로그인이 막힌다(M2, 2026-11-18)
        self._owner_pw_ok.discard(name)
        self._rs.pop(name, None)
        return {"ok": True}

    def do_room_stop(self, b):
        name = str(b.get("name", ""))
        return self._cli("--room", name, "--stop") if start.NAME_RE.fullmatch(name) else {"error": "없는 프로젝트다"}

    def do_room_close(self, b):
        name, cfg = self._room(b)
        return cfg if name is None else self._cli("--room", name, "--close")

    def _room_data(self, name):
        f = self.host_home / name / start.CONFIG if start.NAME_RE.fullmatch(name) else None
        if not f or not f.exists():
            raise SystemExit("없는 프로젝트다")
        return start.storage_data(json.loads(f.read_text(encoding="utf-8")), f.parent)

    def do_room_size(self, b):
        """프로젝트 데이터 폴더의 크기. 폴더가 크면 오래 걸려서 화면이 요청할 때만 센다."""
        d = self._room_data(str(b.get("name", "")))
        return {"bytes": _dir_size(d), "dir": str(d)}

    def do_log_folder(self, b):
        """흩어진 기록이 있는 폴더를 탐색기로 연다(L2). app: app.log · cleanup.log, room: server.log · tunnel.log, helper: agent.log."""
        which = b.get("which")
        if which == "app":
            d = self.file.parent
        elif which == "room":  # tunnel.log와 감시 기록은 저장 폴더를 따로 정해도 프로젝트 폴더에 있다(start.py data_dir)
            name = str(b.get("name", ""))
            self._room_data(name)  # 없는 프로젝트 · 나쁜 이름을 거른다
            d = self.host_home / name
        elif which == "helper":
            d = Path(self._project(b)) / ".git" / "beot"
        else:
            return {"error": "알 수 없는 기록"}
        if not d.is_dir():
            return {"error": "기록 폴더가 아직 없다: " + str(d)}
        if os.name == "nt":
            os.startfile(d)  # noqa: S606 탐색기로 연다
        return {"ok": True, "dir": str(d)}

    def do_pick_dialog(self, b):
        kind = "file" if b.get("kind") == "file" else "dir"
        try:
            return {"path": pick_dialog(kind)}
        except RuntimeError as e:
            return {"error": str(e)}

    def _room_ui_url(self, b, view=""):
        """(프로젝트 화면 주소, 오류). 앱이 가진 리더의 사람 세션을 # 뒤에 싣는다. 새 사람 세션은 받지 않는다(세션 수 상한이 다른 기기를 밀어내지 않게)."""
        name, cfg = self._room(b)
        if name is None:
            return None, cfg
        if view and not re.fullmatch(r"[a-z]{1,16}", view):
            return None, {"error": "화면 이름이 올바르지 않다"}
        st, j = self._room_call(name, "POST", "/api/call/members_list", {})  # 사람 세션이 죽었으면 여기서 다시 로그인한다
        if st != 200:
            return None, _fail(j, f"프로젝트 서버 오류({st})")
        url = f"{start.public_url(cfg)}/ui#t={self._rs.get(name, '')}" + (f"&v={view}" if view else "")
        if not re.fullmatch(r"https?://[^\s#]+/ui#t=rs_[0-9a-f]{32}(&v=[a-z]{1,16})?", url):
            return None, {"error": "프로젝트 화면 주소를 받지 못했다"}
        return url, None

    def do_room_url(self, b):
        """같은 창에서 이동할 프로젝트 화면 주소(사람 세션은 # 뒤. 돌아올 앱 주소 back 도 # 뒤에 싣는다)."""
        url, err = self._room_ui_url(b, str(b.get("view") or ""))
        return err or {"url": url + ("&back=" + quote(self.app_url, safe="") if self.app_url else "")}

    def _room_open(self, b, view=""):
        """프로젝트 화면을 리더로 로그인된 채로 새 창에 연다(WebView2가 아닐 때)."""
        url, err = self._room_ui_url(b, view)
        if err:
            return err
        paths.open_url(url)
        return {"ok": True}

    def do_room_open(self, b):
        return self._room_open(b, str(b.get("view") or ""))  # view 검사는 _room_ui_url이 한다

    def do_room_files(self, b):
        return self._room_open(b, "files")

    def do_room_members(self, b):
        return self._room_open(b, "members")

    def do_agent_list(self, b):
        from . import join as joinmod
        """입장 화면의 에이전트 목록. installed = 실행 파일이 PATH에 있다(기본 체크). always = join이 늘 설정을 쓴다."""
        return {"agents": [{"id": k, "name": n, "installed": bool(joinmod.which(exe)), "always": k in ("claude", "codex")} for k, (n, _f, exe) in joinmod.MCP_AGENTS.items()]}

    # ---- 설정 화면: 에이전트 MCP 연결(들어온 프로젝트마다)과 Notion MCP. 작업 폴더는 들어온 프로젝트 목록에 있는 것만 다룬다 ----
    def _project(self, b):
        dest = str(b.get("dest", ""))
        if dest not in [p["dest"] for p in self.do_join_list({})["projects"]]:
            raise SystemExit("들어온 프로젝트가 아니다")
        return dest

    def do_mcp_status(self, b):
        from . import join as joinmod
        return {"projects": [{**p, "agents": joinmod.mcp_status(p["dest"])} for p in self.do_join_list({})["projects"]], "notion_url": joinmod.NOTION_MCP_URL}

    def do_mcp_write(self, b):
        from . import join as joinmod
        agent = str(b.get("agent", ""))
        written, skipped = joinmod.mcp_write(self._project(b), agent)
        return {"written": written, "skipped": skipped}

    def do_mcp_check(self, b):
        from . import join as joinmod
        return joinmod.mcp_check(self._project(b))

    def do_mcp_open(self, b):
        from . import join as joinmod
        return joinmod.mcp_open(self._project(b), str(b.get("agent", "")))

    def do_orca_status(self, b):
        from . import join as joinmod
        installed, bots = joinmod.orca_bots()
        return {"installed": installed, "npx": bool(joinmod.which("npx")), "bots": bots}

    def do_orca_connect(self, b):
        from . import join as joinmod
        warnings = []
        tool = joinmod.orca_connect(self._project(b), str(b.get("bot", "")), warnings=warnings)
        return {"tool": tool, **({"warnings": warnings} if warnings else {})}

    def _owner_folder(self, b):
        """이 PC에서 만든 프로젝트(name)의 리더 에이전트 작업 폴더. 만들지 않았으면 이유를 알리고 멈춘다."""
        name = str(b.get("name", ""))
        if name not in [f.parent.name for f in self.host_home.glob(f"*/{start.CONFIG}")]:
            raise SystemExit("이 PC에서 만든 프로젝트가 아니다")
        dest = self._agent_dest(name)
        if not (dest / ".git" / "beot" / "room.json").is_file():
            raise SystemExit("리더 에이전트 연결이 없다. [에이전트 연결 만들기]를 먼저 누른다")
        return dest

    LEADER_AGENT_TTL = 15.0  # 초. do_helper_status의 do_leader_agent 조회 15초 캐시(BEU-07)

    def _leader_agent_cached(self, room):
        if "do_leader_agent" in self.__dict__:  # 시험이 인스턴스 메서드를 바꿔 끼운 경우 캐시를 우회한다
            return self.do_leader_agent({"name": room})
        hit = self._leader_agent_cache.get(room)
        if hit and time.monotonic() - hit[0] < self.LEADER_AGENT_TTL:
            return dict(hit[1])
        res = self.do_leader_agent({"name": room})
        if "agent" in res and "error" not in res:
            self._leader_agent_cache[room] = (time.monotonic(), res)
        return res

    def do_leader_agent(self, b):
        """프로젝트의 리더 에이전트 종류 {agent: helper | orca}. 무인 도우미와 Orca 봇 중 하나만 켠다(서버가 다른 쪽의 검토를 거부한다). 프로젝트가 켜져 있어야 읽는다."""
        name, cfg = self._room_up(b)
        if name is None:
            return cfg
        st, j = self._room_call(name, "GET", "/api/state")
        if st != 200:
            return {"error": f"프로젝트 상태를 읽지 못했다({st})"}
        res = {"agent": (j.get("review_settings") or {}).get("agent", "helper")}
        self._leader_agent_cache[name] = (time.monotonic(), res)
        return dict(res)

    def do_leader_agent_set(self, b):
        """리더 에이전트 종류를 바꾼다(사람 세션만 서버가 받는다). orca로 바꿀 때 이 폴더의 무인 도우미가 켜져 있으면 알린다."""
        name, cfg = self._room_up(b)
        if name is None:
            return cfg
        agent = str(b.get("agent", ""))
        st, j = self._room_call(name, "POST", "/api/call/review_settings_set", {"agent": agent})
        if st != 200:
            return {"error": j.get("error") or f"바꾸지 못했다({st})"}
        self._leader_agent_cache.pop(name, None)
        if agent == "helper":
            from . import orca_auto
            with self._orca_lock:
                try:
                    data = self._orca_tf_saved()
                except SystemExit as e:
                    return {"agent": agent, "error": "리더 에이전트는 바꿨지만 TF 끄기를 확인하지 못했다: " + str(e)}
                tfs = data.get("owner:" + name, {}).get("tf", {})
                count, errors = orca_auto.disable_all(tfs)
                if tfs:
                    self._orca_write(data)
                if errors:
                    return {"agent": agent, "error": "리더 에이전트는 바꿨지만 TF 끄기에 실패했다: " + " · ".join(errors)}
                return {"agent": agent, "helper_on": False, **({"tf_stopped": count} if tfs else {})}
        return {"agent": agent, "helper_on": agent == "orca" and self._helper_on(self._agent_dest(name))}

    def do_orca_connect_owner(self, b):
        """리더 에이전트(리더 이름으로 일 · 1차 반려)에 Orca 봇을 붙인다. 같은 폴더를 쓰는 도우미가 켜져 있으면 둘이 같은 일을 하므로 알린다."""
        from . import join as joinmod
        dest = self._owner_folder(b)
        warnings = []
        tool = joinmod.orca_connect(dest, str(b.get("bot", "")), warnings=warnings)
        return {"tool": tool, "helper_on": self._helper_on(dest), **({"warnings": warnings} if warnings else {})}

    def _helper_on(self, dest):
        """이 작업 폴더의 무인 도우미가 켜져 있는가."""
        return any(h["dest"] == str(dest) and h.get("state") not in (None, "off") for h in self.do_helper_status({}).get("helpers", []))

    def _orca_target(self, b):
        """(저장 열쇠, 프로젝트 이름, 리더인가). name이 있으면 리더 프로젝트, 아니면 들어온 프로젝트(dest)."""
        if b.get("name"):
            self._owner_folder(b)
            return "owner:" + str(b["name"]), str(b["name"]), True
        from . import agent
        dest = Path(self._project(b))
        leader = agent._read(dest / ".git" / "beot" / "room.json").get("role") == "owner"  # dest 목록에도 리더 폴더(-owner)가 있다. 읽지 못하면 팀원으로 둔다
        base = dest.name.removesuffix(self.OWNER_SUFFIX)
        if leader and dest == self._agent_dest(base) and base in [f.parent.name for f in self.host_home.glob(f"*/{start.CONFIG}")]:
            return "owner:" + base, base, True  # 이 PC에서 만든 프로젝트의 리더 폴더는 name 경로와 같은 열쇠 · 이름을 쓴다
        return "dest:" + str(dest), dest.name, leader

    def _orca_saved(self):
        try:
            return self._orca_tf_saved()
        except SystemExit:
            return {}

    def _orca_tf_saved(self):
        try:
            d = json.loads((self.file.parent / "orca_roles.json").read_text(encoding="utf-8"))
            if not isinstance(d, dict):
                raise ValueError("설정 형식")
            return d
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            raise SystemExit("Orca 역할 설정 파일을 읽지 못했다. orca_roles.json을 확인한다") from None

    def do_orca_roles(self, b):
        """Orca 봇 역할 목록과 이 프로젝트에서 고른 것. usable=false는 이 폴더에서 못 고른다(리더 전용 · 보류)."""
        key, _name, owner = self._orca_target(b)
        saved = self._orca_saved().get(key, {})
        picks = orca_roles.clean_picks(saved.get("roles"), owner)
        try:
            params = orca_roles.clean_params(saved.get("params"))
        except ValueError:  # 저장된 값이 틀렸으면(파일을 손으로 고침) 기본값으로 보인다
            params = orca_roles.clean_params(None)
        return {"roles": [{"id": k, "name": r["name"], "desc": r["desc"], "when": r["when"], "params": list(r.get("params", ())),
                           "on": k in picks, "usable": k in orca_roles.available(owner)} for k, r in orca_roles.ROLES.items()], "params": params}

    def do_orca_roles_set(self, b):
        key, _name, owner = self._orca_target(b)
        try:
            params = orca_roles.clean_params(b.get("params"))
        except ValueError as e:
            raise SystemExit(str(e)) from None
        with self._orca_lock:
            d = self._orca_saved()
            d[key] = {**d.get(key, {}), "roles": orca_roles.clean_picks(b.get("roles"), owner), "params": params}
            self._orca_write(d)
        return self.do_orca_roles(b)

    def _orca_write(self, data):
        from .tf_check import write_state
        write_state(self.file.parent / "orca_roles.json", data)

    def _tf_settings(self, name):
        st, data = self._room_call(name, "GET", "/api/state")
        if st != 200:
            raise SystemExit(data.get("error") or "프로젝트 상태를 읽지 못했다")
        return data.get("review_settings") or {}

    def _orca_tf_refresh(self, name, dest):
        """이미 켠 TF의 지시문 버전만 갱신한다. 실패하면 꺼짐과 오류를 저장한다."""
        from . import orca_auto
        with self._orca_lock:
            data = self._orca_tf_saved()
            saved = data.get("owner:" + name, {}).get("tf", {})
            for tf, row in saved.items():
                spec = orca_roles.TFS.get(tf)
                if not spec or set(row.get("autos", {})) - {spec["duty"]["id"]}:
                    continue
                auto = row.get("autos", {}).get(spec["duty"]["id"], {})
                if not auto.get("on") or auto.get("ver") == orca_auto.VERSION:
                    continue
                try:
                    orca_auto.set_enabled(auto["id"], False)
                    auto["on"] = False
                    self._orca_write(data)
                    orca_auto.update(auto["id"], name, dest, tf, row.get("params"))
                    auto["ver"] = orca_auto.VERSION
                    orca_auto.set_enabled(auto["id"], True)
                    auto["on"] = True
                    row.pop("error", None)
                    self._orca_write(data)
                except (ValueError, OSError) as exc:
                    row["error"] = "TF 갱신에 실패했다: " + str(exc)
                    try:
                        orca_auto.set_enabled(auto["id"], False)
                        auto["on"] = False
                    except ValueError:
                        row["error"] += " · 자동화 끄기도 실패했다. Orca에서 즉시 끈다"
                    self._orca_write(data)
            return saved

    def do_orca_tf_list(self, b):
        if not self.orca_tf_enabled:
            return {"enabled": False, "tfs": []}
        from . import join as joinmod, tf_check
        dest = self._owner_folder(b)
        if not joinmod.which("orca"):
            return {"enabled": False, "tfs": []}
        if self.do_leader_agent(b).get("agent") != "orca":
            return {"enabled": False, "tfs": []}
        saved = self._orca_tf_refresh(str(b["name"]), dest)
        rows = []
        for tf in dict.fromkeys([*orca_roles.TFS, *saved]):
            spec, row = orca_roles.TFS.get(tf), saved.get(tf, {})
            status = {}
            if spec:
                try:
                    status = tf_check.read_state(tf_check.state_path(dest, spec["duty"]["precheck"]))
                except (OSError, ValueError, TypeError):
                    status = {"last": {"code": 2, "reason": "TF 상태 파일을 읽지 못했다"}}
            if row.get("error"):
                status = {**status, "last": {"code": 2, "reason": row["error"]}}
            autos = row.get("autos", {})
            known = bool(spec) and not (set(autos) - {spec["duty"]["id"]})
            rows.append({"id": tf, "name": spec["name"] if known else "알 수 없는 TF(앱 버전이 다르다)",
                         "known": known, "bot": row.get("bot", ""), "params": row.get("params", orca_roles.clean_params(None, tf=True)),
                         "autos": autos, "state": status, "on": any(a.get("on") for a in autos.values()),
                         "limit": spec["duty"]["tf_runs_day"] if spec else 0})
        return {"enabled": True, "tfs": rows}

    def do_orca_tf_set(self, b):
        from . import join as joinmod, orca_auto, tf_check
        dest = self._owner_folder(b)
        name, tf = str(b["name"]), str(b.get("tf", ""))
        action = b.get("tf_action", "enable")
        if action not in ("enable", "disable", "remove", "disable_all"):
            raise SystemExit("알 수 없는 동작이다")
        with self._orca_lock:
            data = self._orca_tf_saved()
            project = data.setdefault("owner:" + name, {})
            tfs = project.setdefault("tf", {})
            old = tfs.get(tf, {})
            if action in ("disable", "remove", "disable_all"):
                targets = tfs if action == "disable_all" else {tf: old}
                count, errors = orca_auto.disable_all(targets)
                self._orca_write(data)
                if errors:
                    return {"error": " · ".join(errors)}
                if action == "remove":
                    for auto in old.get("autos", {}).values():
                        orca_auto.remove(auto["id"])
                    if tf in orca_roles.TFS:
                        tf_check.state_path(dest, orca_roles.TFS[tf]["duty"]["precheck"]).unlink(missing_ok=True)
                    tfs.pop(tf, None)
                    self._orca_write(data)
                return {"ok": True, "tf_stopped": count}
            if action != "enable" or tf not in orca_roles.TFS:
                raise SystemExit("알 수 없는 TF는 끄기 · 지우기만 한다")
            if not self.orca_tf_enabled:
                raise SystemExit("봇 TF는 아직 꺼져 있다. P0.5 전제 시험 뒤 설정을 연다")
            if self.do_leader_agent(b).get("agent") != "orca":
                raise SystemExit("리더 에이전트를 Orca 봇으로 바꾼 뒤 TF를 켠다")
            bot = str(b.get("bot") or old.get("bot") or "")
            if bot not in joinmod.orca_bots()[1]:
                raise SystemExit("고를 Orca 봇이 없다. Orca에서 먼저 만든다")
            try:
                params = orca_roles.clean_params(b.get("params", old.get("params")), tf=True)
            except ValueError as exc:
                raise SystemExit(str(exc)) from None
            spec = orca_roles.TFS[tf]
            duty = spec["duty"]["id"]
            if set(old.get("autos", {})) - {duty}:
                raise SystemExit("알 수 없는 임무는 끄기 · 지우기만 한다")
            notice = (f'Orca 봇 {bot}에 자동화 {orca_auto.auto_name(name, dest, tf)}를 만든다 · 갱신한다.\n'
                      f'주기: {spec["duty"]["schedule"]}\n사전 검사: {orca_auto.command(dest, tf, params)}\n'
                      f'결과 카드: {spec["duty"]["results"]}\n'
                      + ("서버 저장: 검토 의견 모드(note)\n" if tf == "review" else "서버 저장: 규칙 문서 허용 · 보호 경로 " + params["rules"] + "\n" if tf == "studypc" else "")
                      + "전제(미확인): 주기 깨우기 · 사전 검사 · 셸 명령 · 결과 카드 위치는 P0.5에서 확인한다.")
            if b.get("confirm") is not True:
                return {"need": "confirm", "notice": notice, "params": params}
            auto = old.get("autos", {}).get(duty)
            try:
                if auto:
                    orca_auto.set_enabled(auto["id"], False)
                    auto["on"] = False
                    self._orca_write(data)
                settings = self._tf_settings(name)
                if tf in ("review", "studypc"):
                    change = {"mode": "note"} if tf == "review" else {"doc_paths": list(dict.fromkeys(settings.get("doc_paths", []) + [params["rules"]]))}
                    status, result = self._room_call(name, "POST", "/api/call/review_settings_set", change)
                    if status != 200:
                        raise ValueError(result.get("error") or "TF 서버 설정을 저장하지 못했다")
                warnings = []
                if not auto or old.get("bot") != bot:
                    connected = any(item.get("bot") == bot and any(a.get("id") for a in item.get("autos", {}).values()) for item in tfs.values())
                    if not connected:
                        joinmod.orca_connect(dest, bot, warnings=warnings)
                    if auto:
                        orca_auto.remove(auto["id"])
                    auto = orca_auto.create(name, dest, tf, bot, params)
                else:
                    orca_auto.update(auto["id"], name, dest, tf, params)
                    auto["ver"] = orca_auto.VERSION
                tfs[tf] = {"bot": bot, "params": params, "autos": {duty: auto}}
                self._orca_write(data)  # ID를 저장하기 전에는 절대 켜지 않는다.
                orca_auto.set_enabled(auto["id"], True)
                auto["on"] = True
                try:
                    self._orca_write(data)
                except OSError:
                    orca_auto.set_enabled(auto["id"], False)
                    auto["on"] = False
                    raise
                return {"ok": True, "warnings": warnings}
            except (ValueError, OSError, SystemExit) as exc:
                error = str(exc)
                if auto and auto.get("id"):
                    try:
                        orca_auto.set_enabled(auto["id"], False)
                        auto["on"] = False
                        self._orca_write(data)
                    except (ValueError, OSError) as stop_error:
                        error += " · 자동화 끄기도 실패했다. Orca에서 즉시 끈다: " + str(stop_error)
                return {"error": error}

    def do_orca_tf_run(self, b):
        from . import orca_auto
        dest = self._owner_folder(b)
        if not self.orca_tf_enabled or self.do_leader_agent(b).get("agent") != "orca":
            raise SystemExit("봇 TF가 꺼져 있다")
        tf = str(b.get("tf", ""))
        if tf not in orca_roles.TFS:
            raise SystemExit("알 수 없는 TF는 실행하지 않는다")
        with self._orca_lock:
            row = self._orca_tf_saved().get("owner:" + str(b["name"]), {}).get("tf", {}).get(tf, {})
            auto = row.get("autos", {}).get(orca_roles.TFS[tf]["duty"]["id"], {})
            if not auto.get("id") or not auto.get("on"):
                raise SystemExit("켜진 TF만 지금 실행한다")
            try:
                return orca_auto.run(auto["id"], dest, tf, row.get("params"))
            except (ValueError, OSError) as exc:
                return {"error": str(exc)}

    def do_orca_brief(self, b):
        """봇 채팅에 붙여 넣는 지시문. 이 프로젝트에서 고른 역할로 만든다(고른 것이 없으면 기본 역할)."""
        key, name, owner = self._orca_target(b)
        saved = self._orca_saved().get(key, {})
        orca = owner and self.do_leader_agent({"name": name}).get("agent") == "orca"  # 프로젝트가 꺼져 있으면 알 수 없다: 통과 · 최종 검토 안내 없이 만든다
        try:
            return {"text": orca_roles.brief(name, owner, saved.get("roles"), saved.get("params"), orca)}
        except ValueError:
            return {"text": orca_roles.brief(name, owner, saved.get("roles"), None, orca)}

    def do_mcp_prompt(self, b):
        """채팅창에 붙여 넣을 연결 문구(프로젝트 토큰 포함). 화면에는 보이지 않고 복사만 한다."""
        from . import join as joinmod
        dest = Path(self._project(b)).resolve()
        return {"text": joinmod.chat_prompt(joinmod.agent_inv(dest), dest.name)}

    # ---- 추가 작업 폴더(설계_추가폴더): 기본 작업 폴더 밖의 폴더에서 일하는 에이전트가 채팅·보고만 한다. 목록은 앱 설정 폴더에 둔다(토큰은 폴더의 연결 파일에만 있다) ----
    def _extras(self):
        try:
            d = json.loads((self.file.parent / "extra_folders.json").read_text(encoding="utf-8"))
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save_extras(self, d):
        self.file.parent.mkdir(parents=True, exist_ok=True)
        (self.file.parent / "extra_folders.json").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")

    def do_extra_list(self, b):
        from . import join as joinmod
        d = self._extras()
        return {"projects": [{"dest": p["dest"], "name": p["name"], "folders": [{**f, "state": joinmod.extra_state(f["path"], f.get("agent"))} for f in d.get(p["dest"], [])]}
                             for p in self.do_join_list({})["projects"]], "modes": joinmod.EXTRA_MODES, "agents": [{"id": a, "name": joinmod.MCP_AGENTS[a][0]} for a in joinmod.EXTRA_AGENTS]}

    def do_extra_add(self, b):
        """추가 폴더를 등록하고(같은 폴더는 바꿔 쓴다) 에이전트 연결 파일을 쓴다. fresh면 옛 연결 파일을 지우고 다시 쓴다(다시 연결)."""
        from . import join as joinmod
        main = self._project(b)
        path = Path(str(b.get("path", "")).strip().strip('"'))
        if not path.is_absolute() or not path.is_dir():
            return {"error": "존재하는 폴더의 전체 경로를 넣는다"}
        path = path.resolve()
        if path == Path(main).resolve():
            return {"error": "기본 작업 폴더는 추가 폴더로 등록하지 않는다"}
        section = str(b.get("section", "")).strip() or path.name
        mode, agent = str(b.get("mode", "report")), str(b.get("agent", "claude"))
        if not joinmod.SECTION_RE.fullmatch(section):
            return {"error": "섹션 이름은 한글·영문·숫자·-·_ 24자까지다"}
        if mode not in joinmod.EXTRA_MODES:
            return {"error": "모드가 올바르지 않다"}
        d = self._extras()
        rows = [f for f in d.get(main, []) if Path(f["path"]).resolve() != path]
        if len(rows) >= joinmod.MAX_EXTRA:
            return {"error": f"추가 폴더는 프로젝트마다 {joinmod.MAX_EXTRA}개까지다"}
        if any(f["section"] == section for f in rows):
            return {"error": "같은 섹션 이름이 이미 있다"}
        try:
            written, skipped = joinmod.extra_write(path, main, agent, section, mode, fresh=bool(b.get("fresh")))
        except SystemExit as e:
            return {"error": str(e)}
        d[main] = [*rows, {"path": str(path), "section": section, "mode": mode, "agent": agent}]
        self._save_extras(d)
        return {"written": written, "skipped": skipped}

    def do_extra_check(self, b):
        """등록한 폴더 하나를 서버까지 점검한다(토큰 폐기됨 포함)."""
        from . import join as joinmod
        main = self._project(b)
        path = str(Path(str(b.get("path", ""))).resolve())
        f = next((f for f in self._extras().get(main, []) if str(Path(f["path"]).resolve()) == path), None)
        if not f:
            return {"error": "등록된 폴더가 아니다"}
        try:
            return {"state": joinmod.extra_check(main, f["path"], f.get("agent"))}
        except SystemExit as e:
            return {"error": str(e)}

    def do_extra_remove(self, b):
        """목록에서만 지운다. 폴더 안 파일은 지우지 않는다."""
        main = self._project(b)
        from . import join as joinmod
        path = str(Path(str(b.get("path", ""))).resolve())
        d = self._extras()
        gone = [f for f in d.get(main, []) if str(Path(f["path"]).resolve()) == path]
        d[main] = [f for f in d.get(main, []) if str(Path(f["path"]).resolve()) != path]
        self._save_extras(d)
        warn = None
        for f in gone:  # 서버의 섹션 토큰도 끊는다. 서버에 닿지 않으면 목록만 지우고 알린다(토큰은 90일 뒤 만료된다)
            try:
                joinmod.extra_revoke(main, f["section"])
            except SystemExit as e:
                warn = "목록에서 지웠지만 프로젝트 서버의 토큰은 끊지 못했다: " + str(e)
        return {"ok": True, **({"warn": warn} if warn else {})}

    def do_mcp_folder(self, b):
        dest = self._project(b)
        if os.name == "nt":
            os.startfile(dest)  # noqa: S606 탐색기로 연다
        return {"ok": True}

    # ---- 무인 도우미(K8, 설계 G5-5 2 ~ 6 · U-E 3.1): 앱이 켜고 끄고 상태를 읽는다. 동의는 저장하지 않는다(U1). 토큰은 넘기지 않는다(도우미가 작업 폴더에서 읽는다) ----
    HELPER_STALE = 300  # 초. 하트비트가 이보다 오래되면 응답 없음. working이면 실행 1번(agent.MAX_RUN)을 더 기다린다
    HELPER_WAIT = (10, 0.3)  # 켠 뒤 실행 상태 파일을 기다리는 (횟수, 간격 초): 3초
    HELPER_TEXT = {"waiting": "대기", "working": "일하는 중", "paused": "정지(리더)", "off": "꺼짐", "starting": "켜는 중",
                   "app": "쉬는 중(앱 세션 연결)"}  # app: 이 폴더의 앱 세션이 일한다(S17b 2.5)

    def _helpers_file(self):
        return self.file.parent / "helpers.json"

    def _helpers(self):
        """기억한 도우미 설정 {dest: {agent, max_runs}}. 들어온 프로젝트 목록에 없는 dest는 버린다."""
        try:
            d = json.loads(self._helpers_file().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        known = {p["dest"] for p in self.do_join_list({})["projects"]}
        return {k: v for k, v in d.items() if k in known and isinstance(v, dict)} if isinstance(d, dict) else {}

    def _helper_state(self, dest):
        """(상태, 실행 상태 파일). 판정 순서: error → 파일 없음 · 프로세스 없음(off) → 하트비트가 오래됨(stale) → 파일의 state."""
        from . import agent
        st = agent._read(agent.run_file(Path(dest)))
        if st.get("state") == "error":
            return "error", st
        pid, exe = st.get("pid"), st.get("exe")
        if not isinstance(pid, int) or not exe or start._proc_name(pid) != exe:
            return "off", st
        try:  # 파일을 쓴 도우미가 죽고 그 번호를 다른 벗 프로세스(프로젝트 서버 등)가 받았으면 꺼짐이다
            born = start._proc_started(pid)
            if born is not None and st.get("started") and born > time.mktime(time.strptime(st["started"], "%Y-%m-%d %H:%M:%S")) + 2:
                return "off", st
        except (ValueError, TypeError, OSError):
            pass
        try:
            age = time.time() - time.mktime(time.strptime(str(st.get("beat")), "%Y-%m-%d %H:%M:%S"))
        except ValueError:
            age = 0
        if age > (agent.MAX_RUN if st.get("state") == "working" else 0) + self.HELPER_STALE:
            return "stale", st
        return st.get("state") or "waiting", st

    def _helper_text(self, state, st):
        if state == "limit":
            return f"한도 도달(오늘 {st.get('runs', '?')}/{st.get('limit', '?')}회)"
        if state == "quota":  # 구독 한도(S17b 4.3): 벗의 하루 횟수 한도(limit)와 따로다
            return f"한도 도달({str(st.get('until', ''))[11:16] or '?'}에 다시 시작)"
        if state == "error":
            return f"오류({st.get('msg') or '이유 없음'})"
        if state == "stale":
            return f"응답 없음(마지막 {str(st.get('beat', ''))[11:16]})"
        return self.HELPER_TEXT.get(state, state)

    def do_helper_status(self, b):
        """들어온 프로젝트마다 도우미 상태와 카드 자료(기억한 설정). 리더 폴더는 그 프로젝트가 켜져 있는지도 준다."""
        mem, out, cost, loaded = self._helpers(), [], None, False
        for p in self.do_join_list({})["projects"]:
            state, st = self._helper_state(p["dest"])
            m = mem.get(p["dest"], {})
            room = p["name"][:-len(self.OWNER_SUFFIX)] if p["name"].endswith(self.OWNER_SUFFIX) else None
            room_on = bool(room) and (self.host_home / room / start.CONFIG).is_file() and start.room_running(self.host_home / room)
            # 리더 에이전트가 Orca 봇이면 무인 도우미를 켤 수 없다 → 화면이 꺼진 도우미 카드를 숨긴다. 서버 호출은 꺼진 리더 폴더 + 켜진 프로젝트에만 한다
            leader_orca = room_on and state in ("off", "error") and self._leader_agent_cached(room).get("agent") == "orca"
            out.append({"dest": p["dest"], "name": p["name"], "state": state, "text": self._helper_text(state, st), "remembered": p["dest"] in mem,
                        "agent": m.get("agent") or st.get("agent"), "max_runs": m.get("max_runs"), "usage": m.get("usage") is not False, "owner_room": room,
                        "room_on": room_on, "leader_orca": leader_orca,
                        "runs": st.get("runs"), "limit": st.get("limit"), "until": st.get("until"),
                        "beat": st.get("beat"), "error_msg": st.get("msg") if state == "error" else None,
                        "key_mode": st.get("key_mode") is True})
            if st.get("key_mode") is True:  # 키 모드로 켠 도우미만. 봉인 풀기 · 누계 읽기는 호출 1번에 1번
                if not loaded:
                    cost, loaded = self._key_cost(secret_store.get_key()), True
                if cost:
                    out[-1]["cost"] = cost
        return {"helpers": out}

    def do_proxy_status(self, b):
        """토큰 중계(proxy) 실행 상태를 확인한다(BEU-07)."""
        from . import proxy
        return {"state": proxy.health() or "off", "host": proxy.HOST, "port": proxy.PORT}

    def do_proxy_restart(self, b):
        """토큰 중계(proxy)가 꺼져 있으면 다시 켠다(BEU-07)."""
        from . import proxy
        err = proxy.ensure_proxy()
        if err:
            return {"ok": False, "state": proxy.health() or "off", "error": err}
        return {"ok": True, "state": "ok", "host": proxy.HOST, "port": proxy.PORT}

    @staticmethod
    def _key_cost(k):
        """이번 주기의 추정 사용액과 월 예산. k는 get_key()의 값(None이면 풀지 못한 것이라 None)."""
        if k is None:
            return None
        try:
            led = cost_ledger.read(k["reset_day"])
        except OSError:  # 0으로 보이지 않게 비용 글을 생략한다
            return None
        return {"used": round(led["usd"], 2), "budget": k["budget_usd"], "period": led["period"]}

    def do_helper_start(self, b):
        """도우미를 켠다. 구독 로그인일 수 있으면 이번 켜기의 동의(consent)가 있어야 한다(저장하지 않는다)."""
        if not self._helper_lock.acquire(blocking=False):
            return {"error": "무인 도우미를 켜는 중이다. 잠시 뒤 상태를 본다"}
        try:
            return self._helper_start(b)
        finally:
            self._helper_lock.release()

    def _helper_start(self, b):
        from . import agent
        dest = self._project(b)
        a, n = str(b.get("agent", "")), b.get("max_runs", agent.DAY_MAX)
        if a not in agent.AGENTS:
            return {"error": "무인 도우미는 claude · codex · agy(Antigravity)만 켠다"}
        if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= agent.RUNS_CAP:
            return {"error": f"하루 한도는 1~{agent.RUNS_CAP} 사이의 정수다"}
        if self._helper_state(dest)[0] not in ("off", "error"):
            return {"error": "이 프로젝트에서는 무인 도우미가 1개만 돈다. 먼저 끈다"}
        if a != "claude" and agent._read(Path(dest) / ".git" / "beot" / "room.json").get("role") == "owner":
            return {"error": "리더 폴더의 무인 도우미는 claude만 켠다(이 폴더에는 원본 저장소가 없어 Codex가 일을 하지 못한다)"}
        if agent._read(Path(dest) / ".git" / "beot" / "room.json").get("role") == "owner" and self.do_leader_agent({"name": Path(dest).name.removesuffix(self.OWNER_SUFFIX)}).get("agent") == "orca":
            return {"error": "이 프로젝트의 리더 에이전트는 Orca 봇이다. 무인 도우미를 켜려면 먼저 리더 에이전트를 무인 도우미로 바꾼다(둘 중 하나만 켠다)"}
        key_on = a == "claude" and secret_store.key_saved()  # 키 모드(52-a 4.3): 앱은 모드만 본다. 예산 · CLI 확인은 도우미가 시작할 때 한다
        if key_on:
            k = secret_store.get_key()
            if k is None:  # 풀지 못해도 구독으로 바꾸지 않는다(D3과 같은 원칙)
                return {"error": "저장한 API 키를 풀지 못했다(다른 PC나 다른 Windows 사용자가 저장했거나 파일이 바뀌었다). 설정에서 키를 다시 저장하거나 [키 지우기]를 누른다"}
            key_on = k["mode"] == "key"
        consent = b.get("consent") is True
        usage = b.get("usage", self._helpers().get(dest, {}).get("usage", True)) is not False  # 보내지 않으면 기억한 값, 기억이 없으면 켜짐
        if not key_on and agent.may_use_subscription(a) and not consent:
            return {"need": "consent", "notice": agent.notice_for(a)}
        agent.run_file(Path(dest)).unlink(missing_ok=True)  # 지난 오류 파일: 새 도우미가 쓴 결과만 읽는다
        try:  # 키는 넘기지 않는다: 표지만 넣고 도우미가 저장소에서 직접 푼다(토큰 대리 · git 자식의 환경으로 새지 않게, 설계 D8)
            p = subprocess.Popen(paths.self_cmd("agent", "--agent", a, "--room", dest, "--max-runs", str(n), *([] if usage else ["--no-usage"]), *(["--accept-terms"] if consent else [])),
                                 env={**os.environ, key_mode.MARK: "1"} if key_on else None,
                                 creationflags=start.DETACH, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
        except OSError as e:
            return {"error": f"무인 도우미를 켜지 못했다: {e}"}
        times, gap = self.HELPER_WAIT
        for i in range(times):
            state, st = self._helper_state(dest)
            if state == "error":
                return {"error": st.get("msg") or "무인 도우미가 오류로 끝났다"}
            if st:
                break
            if p.poll() is not None:
                return {"error": "켜지 못했다. 작업 폴더의 .git/beot/agent.log를 본다"}
            if i < times - 1:
                time.sleep(gap)
        else:
            state = "starting"
        mem = self._helpers()
        mem[dest] = {"agent": a, "max_runs": n, **({} if usage else {"usage": False})}  # 동의 · 토큰은 쓰지 않는다. usage는 끌 때만 적는다(없으면 켜짐)
        agent._write(self._helpers_file(), mem)
        return {"ok": True, "state": state}

    def do_helper_stop(self, b):
        """벗의 도우미 프로세스일 때만 끝낸다(번호 재사용을 가린다). 기억한 설정은 지우지 않는다."""
        from . import agent
        dest = self._project(b)
        f = agent.run_file(Path(dest))
        st = agent._read(f)
        pid, exe = st.get("pid"), st.get("exe")
        if self._helper_state(dest)[0] not in ("off", "error"):
            if exe not in start.OURS:
                return {"error": "벗의 무인 도우미 프로세스가 아니라 끝내지 않는다"}
            start._kill_tree(pid)
        f.unlink(missing_ok=True)
        return {"ok": True}

    def do_helper_forget(self, b):
        """기억한 도우미 설정 1줄을 지운다(설정 화면의 [기억 지우기])."""
        from . import agent
        dest = self._project(b)
        mem = self._helpers()
        mem.pop(dest, None)
        agent._write(self._helpers_file(), mem)
        return {"ok": True}

    # ---- API 키 모드(52-a 설계 7.2): 사람 화면(앱 요청 입구의 Host · Origin · nonce)에서만. 서버 REST agent_status와 다른 이름이다. 응답 · 로그에 키를 싣지 않는다 ----
    def do_api_key_status(self, b):
        """저장 안 함 / 풀지 못함 / 정상(끝 4자 · 설정 · 이번 주기 추정 사용액). 끝 4자는 저장하지 않고 풀어서 만든다."""
        if not secret_store.key_saved():
            return {"saved": False}
        k = secret_store.get_key()
        if k is None:
            return {"saved": True, "broken": True}
        return {"saved": True, "broken": False, "last4": k["key"][-4:], "mode": k["mode"], "budget_usd": k["budget_usd"],
                "run_usd": k["run_usd"], "reset_day": k["reset_day"], "cost": self._key_cost(k)}

    def do_api_key_save(self, b):
        """키(비우면 저장한 키를 두고 설정만)와 설정을 한 봉인으로 저장한다. 돌고 있는 도우미는 끄지 않는다(다음 실행부터 새 키)."""
        key = b.get("key")
        key = key.strip() if isinstance(key, str) else key
        if not key:
            if not secret_store.key_saved():
                return {"error": "API 키를 넣는다"}
            key = None
        elif err := _check_key(key):
            return {"error": err}
        settings, err = _check_settings(b)
        if err:
            return {"error": err}
        try:  # call()은 일반 예외를 "앱 오류"로 내보낸다. 저장소의 OSError(DPAPI · 잠금 · 깨진 저장소 · 비 Windows)는 이유를 보인다
            secret_store.put_key(settings, key)
        except OSError as e:
            return {"error": "API 키를 저장하지 못했다: " + str(e)}
        return self.do_api_key_status({})

    def do_api_key_drop(self, b):
        """저장한 키를 지우고, 키 모드(run.json의 key_mode)로 켜져 있는 도우미를 끈다."""
        try:
            secret_store.drop_key()
        except OSError as e:
            return {"error": "API 키를 지우지 못했다: " + str(e)}
        stopped = 0
        for p in self.do_join_list({})["projects"]:
            state, st = self._helper_state(p["dest"])
            if st.get("key_mode") is True and state not in ("off", "error") and self.do_helper_stop({"dest": p["dest"]}).get("ok"):
                stopped += 1
        return {"ok": True, "stopped": stopped}

    # ---- 리더 에이전트 연결: 리더 에이전트 토큰(ra_…)을 만들어 ~/Beot/<프로젝트>-owner 작업 폴더에 둔다. 그 뒤는 팀원으로 들어온 프로젝트와 같은 설정 목록(MCP 연결)에서 다룬다 ----
    OWNER_SUFFIX = "-owner"

    def _agent_dest(self, name):
        return self.beot_home / (name + self.OWNER_SUFFIX)

    def do_agent_status(self, b):
        """이 PC의 프로젝트마다: 켜져 있는지, 에이전트 작업 폴더가 있는지, 쓸 수 있는 에이전트 토큰이 있는지(켜져 있고 로그인했을 때만 묻는다)."""
        out = []
        for f in sorted(self.host_home.glob(f"*/{start.CONFIG}")):
            name, on = f.parent.name, start.room_running(f.parent)
            dest = self._agent_dest(name)
            row = {"name": name, "running": on, "dest": str(dest), "folder": (dest / ".git" / "beot" / "room.json").is_file(), "token": None}
            if on and self.token:
                st, j = self._room_call(name, "POST", "/api/call/agent_token_info", {})
                row["token"] = bool(j.get("exists")) if st == 200 else None
                row.update({k: j[k] for k in PASS_KEYS if k in j})
            out.append(row)
        return {"rooms": out, "kept_rules": self._kept_rules}

    def do_agent_setup(self, b):
        """리더 에이전트 토큰을 새로 만들고(이전 것은 끊긴다) 작업 폴더에 연결 파일을 쓴다. 프로젝트가 켜져 있어야 한다."""
        from . import join as joinmod
        name, cfg = self._room_up(b)
        if name is None:
            return cfg
        nick = str(cfg.get("owner", ""))
        if not joinmod.FIELD_RE["name"].fullmatch(nick):
            return {"error": "프로젝트 설정의 리더 이름이 올바르지 않다"}
        if not shutil.which("git"):
            return {"error": joinmod.GIT_HINT}
        st, j = self._room_call(name, "POST", "/api/call/agent_token_create", {})
        if st != 200 or not j.get("token"):
            return _fail(j, f"에이전트 토큰을 만들지 못했다({st})")
        inv = {"room_url": f"http://127.0.0.1:{start.dir_port(self.host_home / name)}", "name": nick, "room_token": j["token"], "role": "owner"}
        dest = self._agent_dest(name)
        err, written = self._write_agent_folder(dest, inv)
        if err:
            return {"error": err}
        return {"ok": True, "dest": str(dest), "written": written, "days": j.get("days")}

    def _write_agent_folder(self, dest, inv):
        """작업 폴더(dest)에 프로젝트 연결 파일을 쓴다. 이미 설정한 다른 앱 파일도 새 토큰으로 다시 쓴다. (오류 글, 쓴 파일 목록)"""
        from . import join as joinmod
        dest.mkdir(parents=True, exist_ok=True)
        if not (dest / ".git").exists() and subprocess.run(["git", "init", "-q", str(dest)], capture_output=True, timeout=60, creationflags=start.NOWIN, stdin=subprocess.DEVNULL).returncode:
            return "작업 폴더를 만들지 못했다(git init 실패)", []
        apps = {".cursor/mcp.json": "cursor", ".gemini/settings.json": "gemini", ".vscode/mcp.json": "vscode", ".agents/mcp_config.json": "agy", ".pi/mcp.json": "pi"}
        again = [a for rel, a in apps.items() if (dest / rel).exists()]
        for rel in joinmod.SECRET_FILES:
            (dest / rel).unlink(missing_ok=True)
        tdir = dest / ".git" / "beot"
        tdir.mkdir(parents=True, exist_ok=True)
        try:
            ainv = joinmod.secure(dest, inv)  # 프로젝트 토큰은 저장소에만. env · 연결 파일에는 대리 열쇠(설계 S17b-T)
        except SystemExit as e:
            return str(e), []
        (tdir / "env.ps1").write_text(joinmod.env_script(ainv), encoding="utf-8")
        (tdir / "env.sh").write_text(joinmod.env_sh(ainv), encoding="utf-8", newline="\n")
        (tdir / "room.json").write_text(json.dumps({"room_url": inv["room_url"], "name": inv["name"], "role": inv["role"]}), encoding="utf-8")
        self._kept_rules = [p for p in self._kept_rules if not p.startswith(str(dest))] + joinmod.refresh_rules(dest, inv)
        written = []
        for agent in ["claude", *again]:
            written += joinmod.mcp_write(dest, agent)[0]
        return None, written

    def refresh_owner_rules(self):
        """~/Beot 아래 작업 폴더(리더 · 팀원)의 옛 지시문을 새 지시문으로 바꾼다(M0a-6, G5 Q-2). 사용자가 고친 파일 경로는 _kept_rules에 둔다."""
        from . import join as joinmod
        kept = []
        for f in sorted(self.beot_home.glob("*/.git/beot/room.json")):
            try:
                info = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if info.get("name"):
                kept += joinmod.refresh_rules(f.parent.parent.parent, info)
        self._kept_rules = kept
        return kept

    def migrate_tokens(self):
        """~/Beot 아래 작업 폴더의 프로젝트 토큰을 저장소로 옮기고 연결 파일을 대리 값으로 바꾼다(설계 S17b-T). 토큰이 남은 파일 경로 목록.
        남은 파일이 있으면 화면에 1번 알린다."""
        from . import join as joinmod
        left = []
        for f in sorted(self.beot_home.glob("*/.git/beot/room.json")):
            d = f.parent.parent.parent
            try:
                left += joinmod.migrate(d)
            except (SystemExit, OSError):
                continue  # 깨진 폴더 · 저장소 실패: 다음 시작에 다시 한다
            if d.name.endswith("-agent"):  # [토큰 등록] 폴더: 옛 판이 사용자 환경 변수에도 저장했다
                _forget_env(start.secret_name("ROOM_TOKEN", d.name[:-len("-agent")]))
        if left:
            self.notice = f"프로젝트 토큰이 그대로 적혀 남은 파일 {len(left)}개(직접 고친 연결 파일): " + ", ".join(left[:3]) + (" …" if len(left) > 3 else "") + ". 지우고 앱 설정에서 다시 연결한다"
        return left

    LINK_RE = re.compile(r"(https?://[A-Za-z0-9.\[\]:-]+)/ui#t=([A-Za-z0-9_-]{8,200})")

    def do_token_register(self, b):
        """다른 PC에서 받은 연결 링크(프로젝트 주소 + 프로젝트 토큰)를 이 PC에 등록한다. 프로젝트에 접속해 확인하고, 사용자 환경 변수에 토큰을 저장하고(값은 응답·화면에 없다),
        ~/Beot/<프로젝트>-agent 작업 폴더에 에이전트 연결 파일을 쓴다."""
        from . import join as joinmod
        m = self.LINK_RE.fullmatch(str(b.get("link", "")).strip())
        if not m:
            return {"error": "연결 링크 모양이 아니다(예: https://r-….example.com/ui#t=…). 프로젝트 화면의 [내 토큰 받기]에서 복사한다"}
        url, tok = m.group(1), m.group(2)
        if not shutil.which("git"):
            return {"error": joinmod.GIT_HINT}
        try:
            me = joinmod.check_room({"room_url": url, "room_token": tok})
        except SystemExit as e:
            return {"error": "프로젝트에 접속하지 못했다: " + str(e)}
        name = str(me.get("name", ""))
        if not joinmod.FIELD_RE["name"].fullmatch(name):
            return {"error": "프로젝트가 올바르지 않은 이름을 돌려줬다"}
        project = str(joinmod.room_info(url).get("project") or "")
        targets = joinmod.relink_targets(self.beot_home, url, name, project)  # 프로젝트를 닫았다 다시 켜 주소가 바뀐 때: 들어와 있던 작업 폴더를 새 주소로 다시 잇는다
        if len(targets) > 1:
            return {"error": "새 주소로 다시 이을 작업 폴더를 정할 수 없다(후보가 여러 개다): " + ", ".join(map(str, targets)) + ". 쓰지 않는 폴더를 옮긴 뒤 다시 누른다"}
        if targets:  # 첫 요청은 두 주소만 보이고, 같은 링크 · 같은 폴더의 확인 요청에서만 바꾼다(F2)
            link, wait, self._relink_wait = m.group(0), self._relink_wait, None
            try:
                if wait != (link, str(targets[0])) or b.get("confirm_dest") != str(targets[0]):
                    old = joinmod.relink_check(targets[0], url)
                    self._relink_wait = (link, str(targets[0]))
                    return {"confirm": True, "dest": str(targets[0]), "old_url": old, "new_url": url, "name": name}
                kept = joinmod.relink(targets[0], url, tok)
            except SystemExit as e:
                return {"error": str(e)}
            return {"ok": True, "dest": str(targets[0]), "name": name, "role": me.get("role"), "relinked": True, "kept": kept}
        label = project if joinmod.FIELD_RE["name"].fullmatch(project) else "room"
        dest = self.beot_home / (label + "-agent")
        if dest.exists() and not (dest / ".git" / "beot" / "room.json").is_file():
            return {"error": f"{dest} 폴더가 이미 있다. 다른 용도의 폴더라서 쓰지 않는다. 폴더를 옮기거나 지운 뒤 다시 누른다"}
        err, written = self._write_agent_folder(dest, {"room_url": url, "name": name, "room_token": tok, "role": me.get("role")})
        if err:
            return {"error": err}
        _forget_env(start.secret_name("ROOM_TOKEN", label))  # 옛 판은 사용자 환경 변수에도 저장했다: 모든 에이전트가 물려받으므로 지운다(설계 S17b-T)
        return {"ok": True, "dest": str(dest), "name": name, "role": me.get("role"), "written": written}

    def do_agent_revoke(self, b):
        name, cfg = self._room_up(b)
        if name is None:
            return cfg
        st, j = self._room_call(name, "POST", "/api/call/agent_token_revoke", {})
        return {"revoked": bool(j.get("revoked"))} if st == 200 else _fail(j, f"토큰을 끊지 못했다({st})")

    def do_notion_add(self, b):
        """Claude Code에 Notion MCP를 추가한다(비밀값 없음). 다른 에이전트는 화면의 복사용 주소를 쓴다."""
        from . import join as joinmod
        return joinmod.notion_add_claude()

    def do_join_url(self, b):
        """들어온 프로젝트(팀원)의 프로젝트 화면 주소. 앱 창에서 같은 창으로 이동할 때 쓴다. 주소에는 프로젝트 토큰 대신 1회용 로그인 표(60초, 1번)만 있다(설계 S17b-T)."""
        dest = str(b.get("dest", ""))
        if dest not in [p["dest"] for p in self.do_join_list({})["projects"]]:
            return {"error": "들어온 프로젝트가 아니다"}
        from . import join as joinmod
        try:
            info, token = joinmod.load_local(Path(dest).resolve())
        except SystemExit as e:
            return {"error": str(e)}
        url = joinmod.ui_link(info["room_url"], token)
        if "/ui/k/" not in url:
            return {"error": "프로젝트 화면 로그인 표를 받지 못했다(프로젝트 서버에 연결하지 못했거나 옛 버전이다)"}
        return {"url": url + ("?back=" + quote(self.app_url, safe="") if self.app_url else "")}

    def do_join_open(self, b):
        dest = str(b.get("dest", ""))
        if dest not in [p["dest"] for p in self.do_join_list({})["projects"]]:
            return {"error": "들어온 프로젝트가 아니다"}
        return self._join(["--open", "--dest", dest])

    def do_open_token(self, b):
        webbrowser.open(owner.token_url())  # 로그인된 기본 브라우저로 연다(앱 창은 Cloudflare 로그인 정보가 다를 수 있다)
        return {"ok": True}

    def do_progress(self, b):
        """설치 진행. 끝나면 이 서버를 연결 서버로 정한다."""
        p = self.owner.call("progress", b)
        if p.get("done") and not p.get("error") and self.owner.domain and self.owner.domain != self.domain:
            self._set_domain(self.owner.domain)
        return p

    def do_owner_account(self, b):
        """서버장 계정을 만들고 바로 로그인한다. 서버장 계정은 리더 권한도 가진다."""
        if not self.domain:
            return {"error": "입구를 먼저 연결한다"}
        self.owner.domain = self.domain
        b = {**b, "password": self._pw(b)}
        r = self.owner.call("account", b)
        return r if r.get("error") else self.do_login(b)

    def do_reset(self, b):
        """서버장 비밀번호를 새로 정하고 바로 로그인한다. 이 PC의 관리 토큰이 있어야 한다."""
        if not self.domain:
            return {"error": "입구를 먼저 연결한다"}
        self.owner.domain = self.domain
        r = self.owner.call("reset", b)
        return r if r.get("error") else self.do_login({"nick": r["nick"], "password": b.get("password", ""), "remember": b.get("remember")})


APP_UI_FILES = {
    "/ui/help.css": ("help.css", "text/css; charset=utf-8"),
    "/ui/help.js": ("help.js", "text/javascript; charset=utf-8"),
    "/ui/help.json": ("help.json", "application/json; charset=utf-8"),
}
_APP_STATIC_CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self' data:; "
                   "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


def _app_html_csp(csp_nonce):
    # 인라인 style="는 화면에 없다(N4d · N4e). style-src-attr 'unsafe-inline'은 뺐다
    return (f"default-src 'none'; script-src 'self' 'nonce-{csp_nonce}'; style-src 'self' 'nonce-{csp_nonce}'; "
            "font-src 'self'; img-src 'self' data:; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


def with_help(page):
    """앱 화면은 '/' 한 장만 내므로 도움말 모드 파일(ui/help.*)과 첫 테마(tokens.css · theme.js)를 페이지 안에 넣는다. '</'는 태그가 닫히지 않게 바꾼다.
    <!--THEME-->는 <head>의 동기 스크립트라 첫 그림 전에 data-theme을 붙인다. <!--HELP-->는 </body> 앞이라 첫 그림 뒤에 돈다(설계 6.2절)."""
    def read(name):
        return Path(paths.data_file("ui", name)).read_text(encoding="utf-8").replace("</", "<\\/")
    theme = f"<style>{read('tokens.css')}</style><script>{read('theme.js')}</script>"
    tags = f"<style>{read('help.css')}</style><script>window.BEOT_HELP={read('help.json')};</script><script>{read('help.js')}</script>"
    return page.replace("<!--THEME-->", theme).replace("<!--HELP-->", tags)


def _running(lock):
    """이미 떠 있는 앱 화면의 포트(없으면 None). 같은 폴더(home)에서 앱을 두 번 열면 화면만 다시 연다."""
    try:
        port = int(Path(lock).read_text(encoding="utf-8").strip())
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
        c.request("GET", "/")
        return port if c.getresponse().status == 200 else None
    except (OSError, ValueError, http.client.HTTPException):
        return None


def _ask_stop_room(name):
    """앱을 끝낼 때 켜진 프로젝트를 어떻게 할지 묻는다: "yes"(프로젝트도 끈다) / "no"(프로젝트는 둔다) / "cancel"(앱을 끝내지 않는다)."""
    try:
        import ctypes
        nl = chr(10)
        r = ctypes.windll.user32.MessageBoxW(0, f"켜진 {name} 프로젝트도 끌까?{nl}{nl}[예] 프로젝트도 끄고 앱을 끝낸다{nl}[아니요] 프로젝트는 켜 둔 채 앱만 끝낸다{nl}[취소] 앱을 끝내지 않는다", "벗", 0x23 | 0x40000)  # YESNOCANCEL | 질문 | TOPMOST
        return {6: "yes", 7: "no"}.get(r, "cancel")
    except (AttributeError, OSError):
        return "no"


def _quit_flow(ctl, ask, quit_app):
    """트레이 [종료]. 켜진 프로젝트가 있으면 프로젝트를 같이 끌지 묻고 끝낸다. 취소하면 아무것도 하지 않는다."""
    names = [n for n, _ in ctl._running_rooms()] if ctl else []
    if names:
        ans = ask(", ".join(names))
        if ans == "cancel":
            return False
        if ans == "yes":
            for name in names:
                ctl.do_room_stop({"name": name})
    quit_app()
    return True


_AGENT_CMD = re.compile(r'^("[^"]*"|\S+)\s+agent(\s|$)')


def _ours(root):
    """root(beot.exe 폴더) 아래 실행 파일로 도는 프로세스의 (pid, 명령줄). 대리 · 도우미 · 프로젝트 서버가 beot-cli.exe를 잡아 지우기 · 덮어쓰기를 막는다."""
    q = str(root).rstrip("\\/").replace("'", "''") + "\\"
    ps = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -and "
          f"$_.ExecutablePath.StartsWith('{q}', [StringComparison]::OrdinalIgnoreCase) }} | ForEach-Object {{ \"$($_.ProcessId)`t$($_.CommandLine)\" }}")
    r = subprocess.run(["powershell.exe", "-NoProfile", "-Command", ps], capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=start.NOWIN, timeout=60)
    if r.returncode or r.stderr.strip():  # 빈 목록과 조회 실패를 가른다: 실패를 "끌 것 없음"으로 읽으면 대리가 남는다
        raise OSError(f"프로세스 목록을 읽지 못했다: {r.stderr.strip()[:200]}")
    return _parse_ours(r.stdout)


def _parse_ours(out):
    """'pid<TAB>명령줄' 줄들 → [(pid, 명령줄)]. 명령줄을 못 읽은 프로세스(권한)는 빈 글로 남긴다: 그래도 끈다."""
    return [(int(p), c) for p, _, c in (ln.partition("\t") for ln in out.splitlines()) if p.strip().isdigit()]


def _kill(pid, tree):
    if tree:
        start._kill_tree(pid)
    else:
        subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True, creationflags=start.NOWIN)


def _full_quit(ctl, ask, quit_app, root, me, ours=_ours, kill=_kill, tell=None, wait=1.0):
    """트레이 [완전 종료](2026-11-19 사용자 결정): 업데이트 · 지우기 전에 이 폴더의 프로젝트 · 무인 도우미 · 토큰 대리까지 끄고 앱을 끝낸다.
    프로젝트는 먼저 정상으로 끈다. 도우미만 자식까지(/T) 끝낸다: 앱이 연 사용자의 에이전트 콘솔은 앱의 자식이라 /T면 같이 죽는다(update_prep.ps1과 같다).
    다 끄지 못하면 알린다(조회 실패 · 남은 프로세스). 그때도 앱은 끝낸다: 앱 자신도 beot-cli.exe를 잡기 때문이다."""
    tell = tell or _tell
    if not ask():
        return False
    try:
        for name, _ in ctl._running_rooms() if ctl else []:
            ctl.do_room_stop({"name": name})
        for pid, cmd in ours(root):
            if pid != me:
                kill(pid, bool(_AGENT_CMD.match(cmd)))
        time.sleep(wait)  # taskkill /F 뒤 목록에서 빠지기까지
        left = [c for p, c in ours(root) if p != me]
        if left:
            tell(f"끄지 못한 벗 프로세스 {len(left)}개가 남았다. 작업 관리자에서 끝낸다.{chr(10)}{chr(10)}" + chr(10).join(c[:120] for c in left[:5]))
    except Exception as e:  # noqa: BLE001 데몬 스레드라 예외가 사라진다. 알리고 앱은 끝낸다
        tell(f"완전 종료를 다 하지 못했다: {e}{chr(10)}작업 관리자에서 이 폴더의 beot-cli.exe가 남았는지 본다.")
    quit_app()
    return True


def _tell(msg):
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, msg, "벗", 0x30 | 0x40000)  # 경고 | TOPMOST
    except (AttributeError, OSError):
        pass


def _ask_full_quit():
    try:
        import ctypes
        nl = chr(10)
        msg = (f"이 폴더의 벗 프로세스를 모두 끄고 앱을 끝낸다: 프로젝트 · 무인 도우미 · 토큰 중계 · 앱 세션의 초인종(/벗 연결) · 터미널의 beot 명령.{nl}"
               f"열린 에이전트 세션의 벗 도구 연결이 끊긴다. 다시 쓰려면 앱을 켜고 /벗 연결을 다시 한다. 업데이트 · 지우기 전에 쓴다.{nl}{nl}계속할까?")
        return ctypes.windll.user32.MessageBoxW(0, msg, "벗", 0x21 | 0x40000) == 1  # OKCANCEL | 질문 | TOPMOST
    except (AttributeError, OSError):
        return False


def tray_title(login_needed):
    """트레이 풍선 도움말. 포터블은 같은 PC의 설치판 아이콘과 구별한다(2026-11-19 사용자 결정). 로그인 전 + 켜진 프로젝트면 "로그인 필요"(M5a-2)."""
    base = "벗(포터블)" if paths.PORTABLE else "벗"
    return f"{base} · 로그인 필요" if login_needed else base


def _tray(show, quit_app, ctl=None):
    """알림 영역 아이콘 하나. 창을 X로 닫아도 앱 서버는 남고, 아이콘의 [종료]로만 끝난다(켜진 프로젝트는 같이 끌지 묻는다). 만들 수 없으면 None."""
    try:
        import pystray
        from PIL import Image
        img = Image.open(paths.data_file("ui", "logo", "beot.ico")).convert("RGBA").resize((64, 64))
        items = [pystray.MenuItem("앱 열기", lambda *_: show(), default=True)]
        if ctl:
            items.insert(0, pystray.MenuItem("로그인 필요 — 앱 열기", lambda *_: show(), visible=lambda *_: ctl.login_needed()))  # M5a-2
            on = lambda *_: bool(ctl._running_rooms())  # noqa: E731 프로젝트가 꺼져 있으면 항목을 숨긴다
            stop_all = lambda *_: threading.Thread(target=lambda: [ctl.do_room_stop({"name": n}) for n, _ in ctl._running_rooms()], daemon=True).start()  # noqa: E731
            items.append(pystray.MenuItem(lambda *_: "프로젝트 모두 끄기" if len(ctl._running_rooms()) > 1 else "프로젝트 끄기", stop_all, visible=on))
        items.append(pystray.MenuItem("종료", lambda *_: threading.Thread(target=_quit_flow, args=(ctl, _ask_stop_room, quit_app), daemon=True).start()))  # 메뉴 처리 안에서 상자를 열면 멈춘다
        if paths.FROZEN and os.name == "nt":  # 소스 실행은 beot.exe 폴더가 없어 엉뚱한 프로세스를 고를 수 있다
            items.append(pystray.MenuItem("완전 종료 (업데이트 · 지우기 전)", lambda *_: threading.Thread(
                target=_full_quit, args=(ctl, _ask_full_quit, quit_app, paths.APP.parent, os.getpid()), daemon=True).start()))
        icon = pystray.Icon("beot-app", img, tray_title(False), pystray.Menu(*items))
        threading.Thread(target=icon.run, daemon=True).start()
        if ctl:
            def watch():  # pystray는 메뉴를 만들 때 한 번만 visible을 계산한다. 프로젝트가 켜지고 꺼지거나 로그인이 바뀌면 메뉴를 다시 만든다
                last = object()
                while getattr(icon, "_beot_stop", False) is False:
                    try:
                        rooms = tuple(n for n, _ in ctl._running_rooms())
                        now = (rooms, bool(rooms) and not ctl.profile_pw)
                        if now != last:
                            last = now
                            icon.title = tray_title(now[1])
                            icon.update_menu()
                    except Exception:  # noqa: BLE001 메뉴 갱신 실패가 앱을 멈추면 안 된다
                        pass
                    time.sleep(2)
            threading.Thread(target=watch, daemon=True).start()
        return icon
    except Exception:  # noqa: BLE001 아이콘이 없어도 앱은 돌아야 한다(창만 열린다)
        return None


class Notifier:
    """알림 1건을 트레이(Windows 알림)로 보낸다. 거르지 않는다. 1분에 LIMIT건을 넘으면 나머지를 "새 알림 N건" 1건으로 묶는다."""
    LIMIT, WINDOW = 10, 60

    def __init__(self, icon=None, clock=time.monotonic):
        self.icon, self.clock, self.sent, self.held = icon, clock, [], 0

    def _full(self):
        now = self.clock()
        self.sent = [t for t in self.sent if now - t < self.WINDOW]
        return len(self.sent) >= self.LIMIT

    def _show(self, title, text):
        self.sent.append(self.clock())
        try:
            self.icon.notify(text, title)
        except Exception:  # noqa: BLE001 아이콘이 없거나 알림을 못 띄워도 앱은 돈다
            pass

    def send(self, title, text):
        if self._full():
            self.held += 1
        elif self.held:  # 묶어 둔 것과 이번 것을 1건으로
            self.held += 1
            self.flush()
        else:
            self._show(title, text)

    def flush(self):
        """묶어 둔 알림이 있고 자리가 났으면 1건으로 보낸다. 대기 스레드가 바퀴마다 부른다."""
        if self.held and not self._full():
            n, self.held = self.held, 0
            self._show("벗", f"새 알림 {n}건\n벗 아이콘을 누르면 앱이 열린다")


def _auto_update_loop(ctl, done, first=120):
    """켠 뒤 2분(창 · 프로젝트가 먼저 뜨게), 그 뒤 AUTO_EVERY마다 자동 업데이트. 설치를 시작했거나 앱이 끝나면 멈춘다."""
    delay = first
    while not done.wait(delay):
        try:
            if ctl.auto_update():
                return
        except (OSError, SystemExit):  # 확인 · 설치 실패가 앱을 끝내면 안 된다. 다음 간격에 다시 한다
            pass
        delay = ctl.AUTO_EVERY


def serve(home, timeout=None, open_url=None, tray=False, cleanup=False, first_show=True):
    """화면을 열고 트레이 아이콘의 [종료](또는 timeout초)까지 기다린다. 창을 닫아도 서버는 남는다. 이미 떠 있으면 그 화면만 다시 연다.
    cleanup: 켤 때 고아 터널을 정리한다(실제 앱만. 시험은 이 PC의 프로세스를 건드리지 않게 끈다).
    first_show: 거짓이면 창을 열지 않고 트레이로만 켠다(로그인 때 자동 실행). 이미 떠 있으면 아무것도 하지 않는다."""
    open_url = open_url or paths.open_app_window
    lock = Path(home) / "app.port"
    if port := _running(lock):
        if first_show:
            open_url(f"http://127.0.0.1:{port}/")
        return 0
    nonce, done, ctl = secrets.token_urlsafe(16), threading.Event(), Controller(home)
    ctl.refresh_owner_rules()
    ctl.migrate_tokens()
    if cleanup:  # 토큰 대리를 켠다(설계 S17b-T). 실제 앱만: 시험은 이 PC에 프로세스를 남기지 않는다
        from . import proxy
        threading.Thread(target=lambda: (err := proxy.ensure_proxy()) and setattr(ctl, "notice", err), daemon=True).start()
    page = with_help(Path(paths.data_file("ui", "app-shell.html")).read_text(encoding="utf-8"))
    font_dir = Path(paths.data_file("ui", "fonts"))
    app_fonts = {n: ("font/woff2" if n.endswith(".woff2") else "text/css; charset=utf-8")
                 for n in (os.listdir(font_dir) if font_dir.is_dir() else []) if n.endswith((".woff2", ".css"))}
    logo_dir = Path(paths.data_file("ui", "logo"))
    app_logos = {n: t for n, t in (("beot-icon.svg", "image/svg+xml"), ("beot-mark-light.svg", "image/svg+xml"), ("beot.ico", "image/x-icon"))
                 if (logo_dir / n).is_file()}

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body=b"", ctype="text/html; charset=utf-8", csp=None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", csp or _APP_STATIC_CSP)
            self.end_headers()
            self.wfile.write(body)

        def _ok_origin(self):
            host = f"127.0.0.1:{self.server.server_address[1]}"
            return self.headers.get("Host") == host and self.headers.get("Origin") in (None, f"http://{host}")

        def do_GET(self):
            if not self._ok_origin():
                return self._send(404)
            if self.path == "/":
                csp_nonce = secrets.token_urlsafe(16)
                html = page.replace("__NONCE__", nonce).replace("<script>", f'<script nonce="{csp_nonce}">').replace("<style>", f'<style nonce="{csp_nonce}">')
                return self._send(200, html.encode("utf-8"), "text/html; charset=utf-8", csp=_app_html_csp(csp_nonce))
            if self.path in APP_UI_FILES:
                fname, ctype = APP_UI_FILES[self.path]
                p = Path(paths.data_file("ui", fname))
                if not p.is_file():
                    return self._send(404)
                return self._send(200, p.read_bytes(), ctype)
            if self.path.startswith("/ui/fonts/"):
                name = self.path[len("/ui/fonts/"):]
                if name not in app_fonts:
                    return self._send(404)
                return self._send(200, (font_dir / name).read_bytes(), app_fonts[name])
            if self.path.startswith("/ui/logo/"):
                name = self.path[len("/ui/logo/"):]
                if name not in app_logos:
                    return self._send(404)
                return self._send(200, (logo_dir / name).read_bytes(), app_logos[name])
            if self.path == "/favicon.ico":
                if "beot.ico" in app_logos:
                    return self._send(200, (logo_dir / "beot.ico").read_bytes(), app_logos["beot.ico"])
                return self._send(204, b"", "image/x-icon")
            return self._send(404)

        def do_POST(self):
            try:
                raw = self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 8192))  # 거부할 때도 본문을 먼저 읽는다(안 읽으면 연결이 끊겨 응답이 안 간다)
            except (ValueError, TypeError):
                return self._send(400, b'{"error":"bad request"}', "application/json")
            if self.path != "/api" or not self._ok_origin():
                return self._send(403)
            try:
                b = json.loads(raw)
            except ValueError:
                return self._send(400, b'{"error":"bad request"}', "application/json")
            if not isinstance(b, dict) or b.get("nonce") != nonce:
                return self._send(403)
            if not isinstance(b.get("action"), str):  # 숫자 · 목록 · null이면 ctl.call이 던져 응답 없이 연결이 끊긴다
                return self._send(400, b'{"error":"bad request"}', "application/json")
            if b.get("action") == "close":
                r = {"ok": True}
                done.set()
            else:
                r = ctl.call(b.get("action"), b)
            self._send(200, json.dumps(r, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text(str(srv.server_address[1]), encoding="utf-8")
    ctl.app_url = f"http://127.0.0.1:{srv.server_address[1]}/"
    ctl.quit_app = done.set
    icon = None
    if cleanup:  # 프로세스 목록 조회가 1초쯤 걸려서 창을 연 뒤 따로 돌린다
        threading.Thread(target=ctl.cleanup_orphans, daemon=True).start()
        threading.Thread(target=_auto_update_loop, args=(ctl, done), daemon=True).start()  # 창이 닫혀 트레이만 남아도 확인한다
    try:
        print("벗 앱 화면을 연다. 창에서 진행한다.", flush=True)
        show = lambda: open_url(f"http://127.0.0.1:{srv.server_address[1]}/")  # noqa: E731
        if first_show:
            show()
        icon = _tray(show, done.set, ctl) if tray else None
        if tray:  # 창이 없어도(--tray-only) 결정 요청 · 검토 대기 등을 트레이로 알린다(M5a)
            ctl.notifier.icon = icon
            ctl.start_watch(done)
        done.wait(timeout)
    finally:
        if icon:
            icon._beot_stop = True
            icon.stop()
        srv.shutdown()
        ctl.token = None
        lock.unlink(missing_ok=True)
    return 0


def main(argv=None):
    import argparse
    p = argparse.ArgumentParser(prog="beot app", description="벗 앱 화면(입구 연결·계정·내 프로젝트)을 연다")
    p.add_argument("--home", default=str(paths.beot_home() / "app"), help="입구 주소를 기억하는 폴더를 지정한다(비밀값은 저장하지 않는다)")
    p.add_argument("--tray-only", action="store_true", help="창을 열지 않고 트레이로만 켠다(Windows 로그인 때 자동 실행이 쓴다)")
    a = p.parse_args(argv)
    if a.tray_only and os.name == "nt" and paths.FROZEN:
        start.show_console(False)  # beot-cli.exe는 콘솔 프로그램이라 로그인 때 검은 창이 뜬다(start --ask와 같은 처리)
    return serve(a.home, tray=True, cleanup=True, first_show=not a.tray_only)
