"""앱 Controller의 [결정] 목록: 리더에게 온 decide 글을 받고 답한다. app.py의 Controller가 이 섞기 클래스를 물려받는다(⑨ 분리: 동작은 그대로)."""
from datetime import datetime, timedelta
import json
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import join, orca_roles, start, tf_check, watch
from .app import DECIDE_WAIT, OPT_RE, _fail
from .app_alerts import alerts_due, alerts_for, body, ctx_of, decide_for, tf_alerts

WATCH_IDLE = 5     # 초. 기다릴 프로젝트가 없을 때 다시 보는 간격
WATCH_SKIP = 60    # 초. 실패한 프로젝트(429 · 연결 실패 등)를 건너뛰는 시간
CTX_EVERY = 600    # 초. 알림 판정용 /api/state를 다시 읽는 간격
DOWN_GRACE = 30    # 초. 감시가 곧 다시 켜므로 이보다 짧은 꺼짐은 알리지 않는다(재시작 알림과 겹치지 않게)
TF_EVERY = 60      # 초. "TF 문제" 판정 간격(설계 3.4)
SEEN_MAX = 5000   # 보낸 알림 열쇠를 이만큼 넘게 쌓지 않는다(트레이만 켜 두고 며칠 돌 때)


def state_of(url, token):
    """팀원 토큰으로 프로젝트의 /api/state를 읽는다. 401은 PermissionError, 그 밖의 실패는 OSError/ValueError. 시험이 바꿔 끼운다."""
    req = urllib.request.Request(f"{url.rstrip('/')}/api/state", headers={"Authorization": f"Bearer {token}", "User-Agent": join.UA})
    try:
        with join.http_open(req, timeout=15) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        e.close()
        if e.code == 401:
            raise PermissionError from None
        raise


class ChatMixin:
    """[결정] 목록. self._room_call은 TaskMixin(app_task.py)에 있다."""

    # ---- [결정] 목록 (설계 R4). 프로젝트 서버의 /api/events/wait 로 리더에게 온 decide 글을 받는다. 판정 decide_for는 앱 알림과 같이 쓴다 ----

    def _running_rooms(self):
        """이 PC에서 켜져 있는 프로젝트 모두: [(이름, 설정)]. 프로젝트마다 포트가 달라 여럿이 함께 켜질 수 있다."""
        out = []
        for f in sorted(self.host_home.glob(f"*/{start.CONFIG}")):
            try:
                cfg = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if start.room_running(f.parent):
                out.append((f.parent.name, cfg))
        return out

    def _running_names(self):
        return ", ".join(n for n, _ in self._running_rooms()) or None

    # ---- 대기 스레드(M5a 묶음 C). 창이 없어도(--tray-only) 리더의 사건을 받아 트레이로 알린다. 창은 그 결과(_dec)를 읽는다 ----
    def start_watch(self, done):
        """대기 스레드 1개를 켠다. done이 서면 멈춘다. serve()가 트레이와 함께 부른다."""
        def loop():
            while not done.is_set():
                try:
                    waited = self._watch_pass()
                except Exception:  # noqa: BLE001 한 바퀴의 실패가 알림을 영영 멈추면 안 된다
                    waited = False
                self.notifier.flush()
                if not waited:
                    done.wait(WATCH_IDLE)
        self._watch_thread = threading.Thread(target=loop, daemon=True)
        self._watch_thread.start()

    def login_needed(self):
        """켜진 프로젝트가 있는데 프로필 로그인 전이다(M5a-2, 트레이의 "로그인 필요")."""
        return not self.profile_pw and bool(self._running_rooms())

    def _watch_pass(self):
        """켜진 리더 프로젝트와 팀원 작업 폴더마다 대기 1번. 실제로 기다렸으면 참(아니면 부른 쪽이 쉰다)."""
        now, running = time.monotonic(), self._running_rooms()
        self._tf_alert_pass({n for n, _ in running})
        if self.profile_pw:
            live = [(n, c) for n, c in running if n not in self._pw_bad and self._skip.get(n, 0) <= now]
        else:  # 로그인 전 · 프로필 지움: 리더 대기를 멈추고 세션을 버린다. 팀원 대기는 로그인이 필요 없다(PLAN S11)
            live = []
            with self._cond:
                if self._dec or self._rs:
                    self._dec, self._rs = {}, {}
                    self._bump()
        if self.profile_pw:
            self._life_check(now, {n for n, _ in running})
        team = [t for t in self._team_targets(running) if self._skip.get(t[0], 0) <= now]
        if not live and not team:
            return False
        wait = max(1, DECIDE_WAIT // (len(live) + len(team)))  # 프로젝트가 여럿이면 20초를 나눈다
        for name, cfg in live:
            self._watch_room(name, cfg, wait)
        for key, label, url, token in team:
            self._watch_team(key, label, url, token, wait)
        return True

    # ---- 봇 TF "TF 문제" 알림(52-b 설계 3.4). 로컬 파일만 읽어 로그인이 필요 없다. 상태는 Controller를 고치지 않게 여기에 둔다 ----
    def _tf_alert_pass(self, running):
        """running: 켜진 프로젝트 이름 집합. 기능이 꺼져 있으면 아무것도 읽지 않는다(1.2.0과 같은 출력)."""
        if not getattr(self, "orca_tf_enabled", False):
            return
        now = datetime.now()  # 상태 파일의 last.at과 같은 시계
        memo = getattr(self, "_tf_memo", None)
        if memo is None:
            memo = self._tf_memo = {}
        if memo.get("pass") and timedelta(0) <= now - memo["pass"] < timedelta(seconds=TF_EVERY):
            return
        # 대기 고리의 넓은 except로 새면 그 바퀴의 결정 대기가 빠진다
        # API 쪽은 이 잠금을 쥔 채 orca를 부른다(최대 수 분). 기다리지 않고 그 판을 건너뛴다(pass를 고치지 않아 다음 바퀴에 다시 본다)
        if not self._orca_lock.acquire(blocking=False):
            return
        try:
            # _orca_saved는 읽기 실패를 {}로 바꿔 memo가 지워진다. 실패(SystemExit)면 이 판은 memo를 건드리지 않는다
            saved = self._orca_tf_saved()
        except SystemExit:
            return
        finally:
            self._orca_lock.release()
        try:
            rows = []
            for key, project in saved.items():
                if not key.startswith("owner:") or not isinstance(project, dict):
                    continue
                room = key[len("owner:"):]
                tfs = project.get("tf") or {}
                if not isinstance(tfs, dict):
                    continue
                for tf, row in tfs.items():
                    spec = orca_roles.TFS.get(tf)
                    autos = row.get("autos") if isinstance(row, dict) else None
                    if not spec or not isinstance(autos, dict):
                        continue
                    on = any(isinstance(a, dict) and a.get("on") for a in autos.values())
                    state = None
                    if room in running and (on or row.get("error")):
                        state = self._tf_read(tf_check.state_path(self._agent_dest(room), spec["duty"]["precheck"]))
                    rows.append({"room": room, "tf": tf, "tf_name": spec["name"], "on": on, "error": row.get("error"), "state": state})
            alerts = tf_alerts(rows, running, now, memo)
        except (OSError, ValueError, TypeError, KeyError, AttributeError, SystemExit):
            return
        for title, text in alerts:
            self.notifier.send(title, text)

    @staticmethod
    def _tf_read(path):
        """상태 파일: 사전 · "corrupt" · None(두 번 다 못 읽음. 사전 검사가 os.replace 하는 순간일 수 있어 깨짐으로 보지 않는다)."""
        for retry in (True, False):
            try:
                return tf_check.read_state(path)
            except OSError:
                if retry:
                    time.sleep(0.2)
            except (ValueError, TypeError, RecursionError):
                return "corrupt"
        return None

    # ---- 꺼짐 · 재시작(M5a 묶음 E). 감시 프로세스가 살아 있는데 서버가 응답하지 않으면 예기치 않은 꺼짐이다(의도한 종료는 감시도 끝난다) ----
    def _life_check(self, now, running):
        """running: 이번 바퀴에 켜져 있는 프로젝트 이름(_watch_pass가 이미 잰 것. 다시 재지 않는다)."""
        for f in sorted(self.host_home.glob(f"*/{start.CONFIG}")):
            name, d = f.parent.name, f.parent
            st = self._life.setdefault(name, {"started": None, "down": None, "told": False, "check": True})
            if name in running:
                st["down"], st["told"] = None, False
                # 꺼짐을 봤거나 대기가 끊겼을 때만 /api/state를 읽는다(바퀴마다 읽으면 무겁다).
                # 비밀번호가 다른 프로젝트는 읽지 않는다: 읽을 때마다 다시 로그인해 auth_fail이 쌓인다
                if st["check"] and name not in self._pw_bad:
                    r, j = self._room_call(name, "GET", "/api/state")
                    if r == 200:
                        s, st["check"] = j.get("started"), False
                        if st["started"] and s and s != st["started"]:
                            self.notifier.send(f"{name} · 프로젝트 서버가 다시 켜졌다", body("프로젝트 화면에서 상태를 확인한다"))
                        st["started"] = s
                continue
            st["check"] = True
            if not start.supervisor_alive(d):  # 의도한 종료: 알리지 않고, 다음에 켜는 것도 재시작으로 보지 않는다
                st["down"], st["started"] = None, None
            elif st["down"] is None:
                st["down"] = now
            elif now - st["down"] > DOWN_GRACE and not st["told"]:
                st["told"] = True
                self.notifier.send(f"{name} · 프로젝트 서버가 꺼졌다", body("다시 켜는 중이다. 계속 꺼져 있으면 앱에서 프로젝트를 다시 켠다"))

    # ---- 팀원 대기(M5a 묶음 D). 작업 폴더의 프로젝트 토큰으로 기다린다. 결정에는 답하지 않는다(알림을 누르면 앱 창이 열린다) ----
    def _team_targets(self, running):
        """[(열쇠, 프로젝트 이름, 주소, 토큰)]. 같은 (주소, 멤버 이름)은 1개만. 이 PC에서 켠 내 프로젝트(리더)는 리더 대기가 맡는다."""
        mine = {start.public_url(cfg).rstrip("/") for _n, cfg in running if cfg.get("tunnel")}
        out, keys = [], set()
        for p in self.do_join_list({})["projects"]:
            try:
                info, token = join.load_local(Path(p["dest"]))
            except SystemExit:  # 깨진 폴더는 건너뛴다(앱이 끝나지 않게)
                continue
            key = (info["room_url"].rstrip("/"), info["name"])
            if info.get("role") == "owner" or key[0] in mine or key in keys:
                continue
            keys.add(key)
            out.append((key, p["name"], info["room_url"], token))
        return out

    def _watch_team(self, key, label, url, token, wait):
        st = self._team.setdefault(key, {"seq": 0, "init": False})
        got, wrapped = [], False
        try:
            while True:
                j = watch.fetch(url, token, st["seq"], wait if st["init"] else 0, client="tray")
                evs = j.get("events", [])
                st["seq"], wrapped = j.get("seq", st["seq"]), bool(j.get("wrapped"))
                got += evs
                if st["init"] or len(evs) < 100:
                    break
            ctx = self._team_ctx(key, label, url, token)
        except (PermissionError, OSError, ValueError):  # 401 · 429 · 연결 실패: 60초 건너뛴다
            self._skip[key] = time.monotonic() + WATCH_SKIP
            return
        first, st["init"] = not st["init"], True
        if not first:
            self._send_alerts(key, label, got, ctx["me"], ctx, wrapped)

    def _team_ctx(self, key, label, url, token):
        def read():
            s = state_of(url, token)
            return {**ctx_of(label, s), "me": (s.get("me") or {}).get("name", "")}
        return self._ctx_cached(key, read)

    def _ctx_cached(self, key, read):
        """알림 판정의 ctx를 CTX_EVERY마다 read()로 다시 읽는다(대기마다 읽으면 요청이 2배다). read가 None이면 전의 값을 쓴다."""
        at, ctx = self._ctx.get(key, (0, None))
        if ctx is None or time.monotonic() - at > CTX_EVERY:
            if (got := read()) is not None:
                ctx = got
                self._ctx[key] = (time.monotonic(), ctx)
        return ctx

    def _send_alerts(self, key, label, got, me, ctx, wrapped=False):
        """새 사건 got과 1차 결과를 오래 기다린 제출을 알림으로 보낸다(리더 · 팀원 대기가 같이 쓴다)."""
        now, pend = time.monotonic(), self._pending.setdefault(key, {})
        if len(self._seen) > SEEN_MAX:  # shortcut: 비우면 같은 사건이 다시 오는 드문 경우(서버 seq 되감기)에 1번 더 알릴 수 있다. 문제가 되면 프로젝트별 마지막 seq로 바꾼다
            self._seen.clear()
        for _k, title, text, _key in alerts_for(got, me, ctx, wrapped=wrapped, seen=self._seen, pending=pend, now=now) + alerts_due(pend, now, label):
            self.notifier.send(title, text)

    def _bump(self):
        """_dec가 바뀌었다고 창의 대기에 알린다. self._cond를 쥐고 부른다."""
        self._dec_ver += 1
        self._cond.notify_all()

    def _watch_room(self, name, cfg, wait, alert=True):
        """프로젝트 1개의 새 사건을 받아 _dec에 반영하고, alert면 알림을 보낸다. 처음 훑기의 사건은 알리지 않는다(앱을 다시 켜도 지난 일을 다시 알리지 않게)."""
        with self._cond:
            st = self._dec.setdefault(name, {"seq": 0, "init": False, "open": {}, "new": {}, "err": None})  # new: 결정 seq -> 들어온 때의 _dec_ver
        me, new, got = cfg["owner"], [], []
        while True:  # 잠금은 쥐지 않는다: 20초 대기 동안 창의 호출이 멈추지 않게
            r, j = self._room_call(name, "GET", f"/api/events/wait?seq={st['seq']}&timeout={wait if st['init'] else 0}&client=tray", timeout=wait + 15)
            if r != 200:
                if j.get("need_password"):
                    self._pw_bad.add(name)  # 바퀴마다 다시 로그인하면 auth_fail 사건이 쌓인다. 창에서 비밀번호를 정하거나 다시 로그인할 때까지 쉰다
                else:
                    self._skip[name] = time.monotonic() + WATCH_SKIP
                if name in self._life:  # 서버가 금방 다시 켜져 꺼짐을 못 봤어도 다음 확인에서 started를 비교한다
                    self._life[name]["check"] = True
                with self._cond:
                    st["err"] = {**_fail(j, f"프로젝트 서버 오류({r})"), "room": name}
                    self._bump()
                return
            evs = j.get("events", [])
            with self._cond:
                st["seq"], st["err"] = j.get("seq", st["seq"]), None
                for ev in evs:
                    d = json.loads(ev["data"]) if isinstance(ev["data"], str) else ev["data"]
                    if ev["kind"] != "chat":
                        continue
                    if d.get("msg_kind") == "decide" and decide_for(ev, d, me):
                        st["open"][ev["seq"]] = {"seq": ev["seq"], "ts": ev["ts"], "actor": ev["actor"], "text": d.get("text", ""), "channel": d.get("channel"), "task": d.get("task"),
                                                 "options": d["options"] if "options" in d else [m.group(1).strip() for m in map(OPT_RE.match, d.get("text", "").splitlines()) if m][:8]}
                        new.append(ev["seq"])
                    elif d.get("msg_kind") == "answer":
                        st["open"].pop(d.get("reply_to"), None)  # 누가 답했든 답이 있는 결정은 닫힌다
            got += evs
            if st["init"] or len(evs) < 100:  # 처음에는 지난 사건을 쪽마다 다 훑는다
                break
        with self._cond:
            first, st["init"] = not st["init"], True
            if not first:
                st["new"].update(dict.fromkeys(new, self._dec_ver + 1))  # 아래 _bump가 만드는 판 번호
            # 답이 달린 결정은 new에서도 뺀다: 창 없이(트레이만) 오래 돌아도 쌓이지 않게
            st["new"] = {s: v for s, v in st["new"].items() if s in st["open"]}
            if first or got:
                self._bump()
        if alert and not first:
            self._send_alerts(name, name, got, me, self._room_ctx(name))

    def _room_ctx(self, name):
        def read():
            r, j = self._room_call(name, "GET", "/api/state")
            return ctx_of(name, j) if r == 200 else None
        return self._ctx_cached(name, read) or ctx_of(name, {"me": {"role": "owner"}})

    def do_decide_wait(self, b):
        """새 결정이 있거나 20초가 지날 때까지 기다린 뒤 답이 없는 decide 목록을 돌려준다. 대기 스레드가 돌면 그 결과를 읽고, 없으면(창만 쓰는 앱 · 시험) 직접 받는다."""
        if not self.token:
            return {"error": "로그인한다", "expired": True}
        rooms = self._running_rooms()
        if not rooms:
            with self._cond:
                self._dec = {}
            return {"room": None, "items": [], "new": []}
        # since: 이 창이 마지막으로 받은 판(ver). 창마다 따로 보내므로 창이 여럿이어도 새 결정을 각자 받는다. 없으면(옛 창 · 시험) 앱 하나의 _win_ver
        since = b.get("since")
        with self._cond:
            base = since if isinstance(since, int) and 0 <= since <= self._dec_ver else self._win_ver
        if self._watch_thread and self._watch_thread.is_alive():
            if not self.profile_pw:
                return {"error": "프로필에 로그인한다", "need_profile": True, "room": rooms[0][0]}
            with self._cond:
                self._cond.wait_for(lambda: self._dec_ver != base, timeout=DECIDE_WAIT)
        else:
            wait = max(1, DECIDE_WAIT // len(rooms))
            for name, cfg in rooms:
                self._watch_room(name, cfg, wait, alert=False)
        items, newall, err = [], [], None
        with self._cond:
            self._win_ver = self._dec_ver
            for name, _ in rooms:
                st = self._dec.get(name)
                if not st:
                    continue
                if st["err"]:
                    # 비밀번호 · 복구 명령이 필요한 오류만 창에 올린다(사람이 풀어야 한다). 잠깐의 서버 오류는 그 프로젝트만 빼고 다른 프로젝트의 결정을 보인다
                    if err is None and (st["err"].get("need_password") or st["err"].get("recover")):
                        err = dict(st["err"])
                    continue
                items += [{**st["open"][k], "room": name} for k in sorted(st["open"])]
                newall += [s for s, v in st["new"].items() if v > base]
            ver = self._dec_ver
        return err or {"room": ", ".join(n for n, _ in rooms), "items": items, "new": newall, "ver": ver}

    def do_decide_answer(self, b):
        running = [n for n, _ in self._running_rooms()]
        name = str(b.get("room") or "") or (running[0] if len(running) == 1 else None)  # 프로젝트가 여럿이면 어느 프로젝트의 결정인지 받는다
        if name and name not in running:
            return {"error": "켜져 있지 않은 프로젝트다"}
        try:
            seq = int(b.get("seq"))
        except (TypeError, ValueError):
            seq = None
        item = self._dec.get(name, {}).get("open", {}).get(seq) if name else None
        text = str(b.get("text", "")).strip()
        if not item:
            return {"error": "이미 답했거나 없는 결정이다"}
        if not text:
            return {"error": "답을 고르거나 적는다"}
        # 사람 계정의 /api/call 로만 올린다(에이전트 표지 없음). 원글과 같은 채널·일 스레드에 달아야 요청자가 본다
        body = {"text": text, "kind": "answer", "reply_to": seq, **({"channel": item["channel"]} if item["channel"] else {}), **({"task": item["task"]} if item["task"] is not None else {})}
        r, j = self._room_call(name, "POST", "/api/call/chat_post", body)
        if r != 200:
            return _fail(j, f"답을 올리지 못했다({r})")
        self._dec[name]["open"].pop(seq, None)
        return {"ok": True}
