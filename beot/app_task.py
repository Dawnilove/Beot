"""앱 Controller가 이 PC의 프로젝트 서버를 리더로 부르는 부분: 로그인 · [파일] 탭 · 검토. app.py의 Controller가 이 섞기 클래스를 물려받는다(⑨ 분리: 동작은 그대로).
시험이 바꿔 끼우는 app.local_http는 _app.로 부를 때마다 읽는다."""
import json
from pathlib import Path
from urllib.parse import quote

from . import app as _app
from . import paths, start
from .app import MAX_FILE_BYTES, _fail


def confirm_decide(task_id, approve):
    """승인 · 반려 전에 이 PC의 확인 창을 띄운다. 같은 PC의 프로그램(에이전트)이 앱 화면의 nonce를 읽어 사람 세션으로 결정을 보내지 못하게 한다.
    shortcut: 입력을 흉내 내는 프로그램은 막지 못한다, 그런 일이 생기면 프로젝트 화면의 비밀번호 재확인으로 올린다"""
    try:
        return start._box(f"#{task_id} 일을 {'승인' if approve else '반려'}할까?\n\n벗 앱의 확인 창이다. 내가 누르지 않았으면 [아니요]를 누른다.", "벗", 0x24)
    except (AttributeError, OSError):
        return False


class TaskMixin:
    """프로젝트 서버 부르기 · 파일 · 검토. self._cli · self.profile_pw 등은 Controller(app.py)에 있다."""
    confirm_decide = staticmethod(confirm_decide)  # 시험이 바꿔 끼운다

    # ---- 프로젝트 서버를 리더로 부르기: [파일] 탭·[결정] 목록. 이 PC(127.0.0.1)의 프로젝트 서버만 부른다 ----
    def _room_up(self, b):
        """(프로젝트 이름, 설정) 또는 (None, 오류). 켜져 있는 프로젝트여야 한다."""
        name = str(b.get("name", ""))
        f = self.host_home / name / start.CONFIG if start.NAME_RE.fullmatch(name) else None
        if not self.token:
            return None, {"error": "로그인한다", "expired": True}
        if not f or not f.exists():
            return None, {"error": "없는 프로젝트다"}
        if not start.room_running(f.parent):
            return None, {"error": "프로젝트가 꺼져 있다. 먼저 프로젝트를 켠다"}
        return name, json.loads(f.read_text(encoding="utf-8"))

    def _ensure_owner_pw(self, name):
        """리더의 프로젝트 비밀번호가 없으면 프로필 비밀번호로 정한다(새 프로젝트·기존 프로젝트 모두 이 경로). 성공한 프로젝트는 이 앱 실행에서 다시 하지 않는다."""
        if not self.profile_pw or name in self._owner_pw_ok:
            return
        if self._cli("--room", name, "--owner-password", input=self.profile_pw + "\n").get("ok"):
            self._owner_pw_ok.add(name)

    def _room_login(self, name):
        """프로필 비밀번호로 이 PC의 프로젝트 서버에 리더로 로그인해서 사람 세션을 메모리에 둔다. (세션, 오류)"""
        self._ensure_owner_pw(name)
        if not self.profile_pw:
            return None, {"error": "프로필에 로그인한다", "need_profile": True}
        return self._room_pw_login(name, self.profile_pw)

    def _room_pw_login(self, name, pw):
        owner = json.loads((self.host_home / name / start.CONFIG).read_text(encoding="utf-8")).get("owner", "")
        st, j = _app.local_http("POST", "/api/login", None, {"name": owner, "password": pw}, port=start.dir_port(self.host_home / name))
        if st == 401:
            return None, {"error": "프로젝트 비밀번호가 프로필 비밀번호와 다르다", "need_password": True}
        if st != 200 or not j.get("token"):
            return None, {"error": j.get("error") or f"프로젝트 서버에 로그인하지 못했다({st})"}
        self._rs[name] = j["token"]
        return j["token"], None

    def do_room_password(self, b):
        """리더가 넣은 프로젝트 비밀번호로 로그인한다(프로필 비밀번호는 바꾸지 않는다). 또 틀리면 프로젝트 서버 PC의 복구 명령을 알려 준다."""
        name, cfg = self._room_up(b)
        if name is None:
            return cfg
        _tok, err = self._room_pw_login(name, str(b.get("password") or ""))
        if err and err.get("need_password"):
            # 관리 명령은 ROOM_DB로 프로젝트를 고른다: 폴더 밖에서 그대로 치면 다른 room.db를 열어 실패했다(M2, 2026-11-18)
            db = self.host_home / name / "room.db"
            return {"error": "프로젝트 비밀번호가 올바르지 않다",
                    "recover": f'$env:ROOM_DB = "{db}"; ' + paths.cli("server", "set-password", str(cfg.get("owner", "")))}
        if not err:  # 대기 스레드가 멈춘 이 프로젝트를 다시 기다린다(M5a 묶음 C 4)
            self._pw_bad.discard(name)
            with self._cond:
                self._dec.pop(name, None)
        return err or {"ok": True}

    def _room_call(self, name, method, path, body=None, raw=None, timeout=90):
        """(상태, JSON). 세션이 끝났으면(401) 한 번 새로 로그인한다. 로그인에 실패하면 (0, {"error"})."""
        for retry in (True, False):
            tok = self._rs.get(name)
            if not tok:
                tok, err = self._room_login(name)
                if err:
                    return 0, err
            st, j = _app.local_http(method, path, tok, body, raw, timeout, port=start.dir_port(self.host_home / name))
            if st == 401 and retry:
                self._rs.pop(name, None)
                continue
            return st, j

    def _room_ask(self, b, method, path, body=None, raw=None):
        """프로젝트가 켜져 있고 로컬 보관 방식인지 보고 프로젝트 서버를 부른다. (프로젝트 이름, 응답) 또는 (None, 오류)."""
        name, cfg = self._room_up(b)
        if name is None:
            return None, cfg
        if cfg.get("git") != "local":
            return None, {"error": "이 프로젝트는 파일을 이 PC에 보관하는 방식(로컬)이 아니다. 새 프로젝트를 만들 때 자료 공유 방식에서 로컬 보관을 고른다"}
        st, j = self._room_call(name, method, path, body, raw)
        return (name, j) if st == 200 else (None, _fail(j, f"프로젝트 서버 오류({st})"))

    def do_files(self, b):
        name, j = self._room_ask(b, "GET", "/api/files")
        return j if name is None else {"files": j.get("files", []), "limit_mb": MAX_FILE_BYTES >> 20}

    def do_file_put(self, b):
        """이 PC의 파일(src)을 원본 저장소 main의 dest 경로로 올린다. 50MB를 넘으면 읽지 않고 거절한다."""
        src = Path(str(b.get("src", "")).strip().strip('"'))
        dest = str(b.get("dest", "")).strip().replace(chr(92), "/").strip("/") or src.name
        if not src.is_file():
            return {"error": "파일을 찾지 못했다. 경로를 확인한다"}
        if src.stat().st_size > MAX_FILE_BYTES:
            return {"error": "파일 하나는 50MB 이하여야 한다. 큰 파일은 구글 드라이브로 나눈다"}
        if ".." in dest.split("/") or ":" in dest:
            return {"error": "올릴 경로가 올바르지 않다(예: docs/a.txt)"}
        name, j = self._room_ask(b, "POST", "/api/files?path=" + quote(dest, safe="/"), raw=src.read_bytes())
        return j if name is None else {"saved": j.get("saved", dest), "size": j.get("size")}

    def do_file_delete(self, b):
        path = str(b.get("path", "")).strip()
        if not path:
            return {"error": "지울 파일을 고른다"}
        name, j = self._room_ask(b, "DELETE", "/api/files?path=" + quote(path, safe="/"))
        return j if name is None else {"deleted": j.get("deleted", path)}

    def do_reviews(self, b):
        """검토 대기 제출 목록과 제출마다 바뀐 파일(BEU-02: review_list의 files/files_preview로 N+1 제거, 구형 서버 폴백 유지)."""
        name, j = self._room_ask(b, "POST", "/api/call/review_list", {"include_files": True})
        if name is None and isinstance(j, dict) and "include_files" in str(j.get("error", "")):
            name, j = self._room_ask(b, "POST", "/api/call/review_list", {})
        if name is None:
            return j
        out = j if isinstance(j, list) else j.get("data", [])
        for r in out:
            if isinstance(r.get("files"), list):
                continue
            preview = r.get("files_preview")
            dstats = r.get("diff_stats")
            if isinstance(preview, list) and isinstance(dstats, dict) and dstats.get("files", 0) <= len(preview):  # diff_stats가 없으면 서버가 목록을 못 얻은 것이다: 미리보기를 확정으로 쓰지 않는다
                r["files"] = list(preview)
                continue
            st, fj = self._room_call(name, "GET", f"/api/review/files?task={int(r['id'])}")
            r["files"] = fj.get("files", []) if st == 200 else []
        return {"reviews": out}

    def do_review_decide(self, b):
        """승인·반려. 보호 파일 확인(confirm_protected)은 서버 규칙 그대로: 화면이 확인을 받은 뒤에만 true로 보낸다."""
        try:
            tid = int(b.get("task_id"))
        except (TypeError, ValueError):
            return {"error": "일 번호가 올바르지 않다"}
        args = {"task_id": tid, "approve": b.get("approve") is True, "reason": str(b.get("reason") or "")}
        if b.get("confirm_protected") is True:
            args["confirm_protected"] = True
        if b.get("sha"):
            args["sha"] = str(b["sha"])  # 화면 목록에서 본 커밋: 그 사이 다시 제출됐으면 서버가 거부한다
        if not self.confirm_decide(tid, args["approve"]):
            return {"error": "확인 창에서 취소했다. 결정을 보내지 않았다"}
        args["password"] = self.profile_pw or ""  # 서버가 결정마다 비밀번호를 다시 본다. 앱은 로그인한 프로필 비밀번호(= 리더의 프로젝트 비밀번호)를 메모리에만 갖는다
        name, j = self._room_ask(b, "POST", "/api/call/review_decide", args)
        if name is None and "keyword argument 'sha'" in str(j.get("error", "")):  # 앱을 올린 뒤에도 켜져 있던 옛 프로젝트 서버
            args.pop("sha")
            name, j = self._room_ask(b, "POST", "/api/call/review_decide", args)
        if name is None:
            return j
        out = {"state": j.get("state")}
        if "votes" in j:
            out["votes"] = j["votes"]
        if "need" in j:
            out["need"] = j["need"]
        return out
