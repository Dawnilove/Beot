"""beot watch: 프로젝트 서버의 대기 요청(/api/events/wait)을 반복해 새 사건을 한 줄씩 출력한다(설계 R 5.2).
에이전트의 백그라운드 모니터가 이 출력을 읽어 쉬는 에이전트를 깨운다. 표준 라이브러리만 쓴다.

  beot watch [--room 이름|작업 폴더] [--once] [--mine] [--app claude|codex|agy [--touch [--accept-terms]]] [--unlink]
"""
import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from beot import join
from beot.untrusted import as_data, mask, unwrap

WAIT = 25                   # 초. 서버 WAIT_MAX와 같게(터널 제한보다 짧다)
BACKOFF_MIN, BACKOFF_MAX = 1, 30   # 끊겼을 때 다시 붙는 간격(초): 1, 2, 4 … 30
LINE_MAX = 80
SHOWN = ("chat", "task_assign", "task_submit", "review_decide", "task_note")  # 에이전트가 알아야 할 사건만 한 줄로 낸다
SECRETISH = re.compile(r"[A-Za-z0-9_+/=-]{32,}")  # 토큰·키처럼 보이는 긴 덩어리
AUTO_WAKE = ("task_unblocked", "plan_sync", "task_create", "review_decide")  # 자동 분배 프로젝트에서 팀원 쪽이 task_next를 부르는 사건(S17a 2.2)
# 앱 세션 연결(S17b 2.3)
APPS = ("claude", "codex", "agy")
WATCH_LIFE = 30 * 60  # --once --app: 줄 없이 이만큼 지나면 끝난다. 앱을 다시 켜 남은 고아 watch가 표지를 계속 고치지 않게 한다(D12). 시험이 바꾼다
REARM_LINE = "초인종 다시 걸기: `벗 확인`을 하고 초인종을 다시 건다"
PICK_LINE = "일 확인: `task_next`"
OWNER_MSG = "리더 폴더는 무인 도우미가 맡는다. 앱 세션은 팀원 폴더에서 연결한다"
BUSY, CONSENT = 3, 4  # --touch의 종료 코드: 같은 폴더 도우미가 실행 중 · 구독 동의가 필요하다
BUSY_MSG = "무인 도우미가 실행 중이다. 끝나면 앱 세션이 이어받는다"
CONSENT_MSG = "구독 동의가 필요하다. 사람에게 주의를 보여 주고 답을 받는다"


def asks_me(ev, me):
    """나를 부른 글이면 True(설계 R-2 = M3-6, K6): DM ask, 나를 @로 부른 ask(`chat_post` kind=ask, `@이름`), 내 글에 달린 answer(내 질문의 답 · 내 결정 요청의 사람 답).
    일반 메모(note)는 @가 있어도 깨우지 않는다: 깨우기는 답을 기다리는 글에만 한다. 무인 도우미(agent.asks_me)와 앱 세션(--mine)이 같이 쓴다."""
    if ev["kind"] != "chat" or ev["actor"] == me:
        return False
    d = json.loads(ev["data"]) if isinstance(ev["data"], str) else ev["data"]
    if d.get("msg_kind") == "answer":
        return d.get("reply_to_actor") == me
    return d.get("msg_kind") == "ask" and (me in d.get("mentions", []) or str(d.get("channel", "")).startswith("dm:") and me in d["channel"].split(":")[1:])


def _data(ev):
    return json.loads(ev["data"]) if isinstance(ev["data"], str) else ev["data"] or {}


def mine_lines(events, me, wrapped, my_ids, pick):
    """--mine: 나를 깨워야 하는 사건의 줄(S17b 2.3). my_ids: 내 일 번호를 돌려주는 함수(review_decide · task_note가 있을 때만 1번 부른다).
    pick: 자동 분배 프로젝트면 새 일이 생길 수 있는 사건에 고정 줄 PICK_LINE 1개를 더한다."""
    ids, out = None, []
    for e in events:
        if e["actor"] == me:
            continue
        d = _data(e)
        hit = asks_me(e, me) or e["kind"] == "task_assign" and d.get("member") == me
        if not hit and e["kind"] in ("review_decide", "task_note"):
            ids = my_ids() if ids is None else ids
            hit = d.get("task") in ids
        line = format_event(e, me, wrapped) if hit else None
        if line:
            out.append(line)
    if pick and any(e["kind"] in AUTO_WAKE for e in events):
        out.append(PICK_LINE)
    return out


def clean(text):
    """줄바꿈을 공백으로 바꾸고, 비밀값처럼 보이는 긴 토큰은 앞 4자만 남기고 …로 자른 뒤 앞 80자만 둔다."""
    t = SECRETISH.sub(lambda m: m.group(0)[:4] + "…", mask(" ".join(str(text).split())))  # 알려진 토큰 모양은 통째로 ***(A14)
    return t[:LINE_MAX] + ("…" if len(t) > LINE_MAX else "")


def format_event(ev, me, wrapped=False):
    """사건 하나를 한 줄로. 내가 한 일이거나 알릴 필요 없는 종류면 None.
    wrapped: 서버가 글 칸을 이미 표식으로 감쌌다(대기 응답의 wrapped). 본문을 꺼내 자른 뒤 다시 감싼다(자르면 닫는 표식이 잘린다)."""
    if ev["kind"] not in SHOWN or ev["actor"] == me:  # 자기 말에 자기가 깨지 않게 한다
        return None
    d = json.loads(ev["data"]) if isinstance(ev["data"], str) else ev["data"]
    if wrapped:
        d = {k: unwrap(v) for k, v in d.items()}
    if ev["kind"] == "chat":
        ch = d.get("channel") or ""
        if ch.startswith("dm:"):
            where = "dm " + next((n for n in ch.split(":")[1:] if n != me), ch)
        else:
            where = ch or (f"일 {d['task']}" if d.get("task") else "대화")
        return f"[{where}] {ev['actor']}({d.get('msg_kind', 'note')}): {as_data(clean(d.get('text', '')), ev['actor'], ev.get('via'))}"  # A10: 글은 데이터 표식 안에
    tag = f"[일 {d.get('task')}]"
    if ev["kind"] == "task_assign":
        how = (f" · 임시 담당(원래 {clean(str(d.get('temp_from')))}, 계획서 담당 그대로)" if d.get("temp")  # 에이전트가 영구 배정으로 알고 계획서와 다르다며 묻지 않게
               else " · 반납(원래 담당)" if d.get("returned") else "")
        return f"{tag} 배정: {clean(d.get('member') or '해제')}{how} ({ev['actor']})"
    if ev["kind"] == "task_submit":
        return f"{tag} 제출: {ev['actor']}"
    if ev["kind"] == "review_decide":
        return f"{tag} 검토 {clean(d.get('state', ''))}" + (f": {as_data(clean(d['reason']), ev['actor'], ev.get('via'))}" if d.get("reason") else "")
    return f"{tag} 메모: {ev['actor']}: {as_data(clean(d.get('note', '')), ev['actor'], ev.get('via'))}"


def fetch(url, token, seq, wait, ua=join.UA, client=None):
    """대기 요청 한 번. 응답 JSON을 돌려준다. 401은 PermissionError, 그 밖의 실패는 OSError/ValueError.
    ua: 앱 세션은 끝에 " app-<앱>"을 붙인다. 프로젝트의 에이전트 칸에 도우미와 따로 보인다(S17b 2.4).
    client: "tray"면 앱 알림의 대기다(에이전트 자리와 따로 센다, M5a-11)."""
    req = urllib.request.Request(f"{url.rstrip('/')}/api/events/wait?seq={seq}&timeout={wait}" + (f"&client={client}" if client else ""),
                                 headers={"Authorization": f"Bearer {token}", "User-Agent": ua})
    try:
        with join.http_open(req, timeout=wait + 15) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        e.close()  # 오류 응답도 연결을 쥐고 있다: 긴 대기를 되풀이하는 동안 소켓이 쌓이지 않게 닫는다
        if e.code == 401:
            raise PermissionError from None
        raise


def _seqfile(dest):
    return dest / ".git" / "beot" / "watch_seq"  # 번호만 든다. 비밀값 없음


def _app_ua(app):
    return join.UA + (f" app-{app}" if app else "")


def watch(dest, once=False, out=print, mine=False, app=None, life=None, clock=time.monotonic):
    """0 = 정상 종료(--once 또는 Ctrl-C), 1 = 로그인 끝남.
    mine: 나를 깨워야 하는 사건만 줄로 낸다. app: 앱 세션 연결(대기 바퀴마다 표지를 고친다). --once --app은 life초 동안 줄이 없으면 REARM_LINE으로 끝난다."""
    info, token = join.load_local(dest)
    seqfile = _seqfile(dest)
    try:
        seq = int(seqfile.read_text().strip())
        first = False
    except (OSError, ValueError):
        seq, first = 0, True
    delay = BACKOFF_MIN
    life = WATCH_LIFE if life is None else life
    t0, ua = clock(), _app_ua(app)
    if app:
        from beot import agent  # 늦게 가져온다: agent가 watch를 가져온다(순환)
    my_ids = lambda: {t["id"] for t in join.room_api(info["room_url"], token, "/api/call/my_tasks", {})}  # noqa: E731
    try:
        while True:
            if app:
                agent.link_write(dest, app)
                if once and clock() - t0 >= life:
                    out(REARM_LINE)
                    return 0
            try:
                # 처음 켤 때는 지난 글을 되풀이하지 않도록 기다리지 않고 현재 위치까지 건너뛴다
                resp = fetch(info["room_url"], token, seq, 0 if first else WAIT, ua)
                delay = BACKOFF_MIN
            except PermissionError:
                out("로그아웃됐다. join을 다시 한다")
                return 1
            except (OSError, ValueError, urllib.error.HTTPError):  # 네트워크 오류·429·5xx: 늘려 가며 다시 붙는다
                time.sleep(delay)
                delay = min(delay * 2, BACKOFF_MAX)
                continue
            wrapped, events = resp.get("wrapped") is True, resp.get("events", [])
            if first:
                lines = []
            elif mine:
                try:
                    lines = mine_lines(events, info["name"], wrapped, my_ids, _auto_pick(resp) and app != "agy")  # Antigravity는 task_next를 쓰지 않는다(4.4)
                except (OSError, ValueError, SystemExit):  # 내 일 목록을 못 읽었다: 위치를 옮기지 않고 다시 받는다
                    time.sleep(delay)
                    delay = min(delay * 2, BACKOFF_MAX)
                    continue
            else:
                lines = [x for x in (format_event(e, info["name"], wrapped) for e in events) if x]
            if first and not resp.get("events"):
                first = False
            for x in lines:
                out(x)
            new = resp.get("seq", seq)
            if new != seq:
                seq = new
                seqfile.write_text(str(seq))
            if lines and once:
                return 0
    except KeyboardInterrupt:
        return 0


def _auto_pick(resp):
    lim = resp.get("limits")
    return isinstance(lim, dict) and lim.get("auto_pick") == 1


def touch(dest, app, accept, out=print):
    """--touch: 연결 표지를 고치고 대기 0초 요청 1번(앱 UA)으로 칩 신호를 남긴다. watch_seq는 읽기만 한다(처리 중에 온 사건을 다음 --once가 받는다).
    0 = 됨, BUSY = 같은 폴더 도우미가 일 · 질문 실행 중, CONSENT = 새 연결인데 구독 동의(--accept-terms)가 없다, 1 = 로그인 끝남."""
    from beot import agent  # 순환 방지(위와 같다)
    info, token = join.load_local(dest)
    if agent.helper_busy(dest):
        out(BUSY_MSG)
        return BUSY
    if not agent.link_alive(dest):  # 새 연결: 구독 동의를 새로 받는다(결재 3, U1과 같다. 동의는 저장하지 않는다)
        if agent.may_use_subscription(app) and not accept:
            out(agent.notice_for(app))
            out(CONSENT_MSG)
            return CONSENT
        if accept:
            agent.record_terms(dest)
    agent.link_write(dest, app)
    try:
        seq = int(_seqfile(dest).read_text().strip())
    except (OSError, ValueError):
        seq = 0
    try:
        fetch(info["room_url"], token, seq, 0, _app_ua(app))
    except PermissionError:
        out("로그아웃됐다. join을 다시 한다")
        return 1
    except (OSError, ValueError, urllib.error.HTTPError):  # 칩 신호만 못 남긴다. 표지는 썼다
        pass
    return 0


def main(argv):
    ap = argparse.ArgumentParser(prog="beot watch", description="프로젝트의 새 소식을 한 줄씩 출력한다")
    ap.add_argument("--room", "--project", help="프로젝트 이름(~/Beot/<이름>) 또는 join으로 만든 작업 폴더 경로를 지정한다(없으면 지금 폴더가 속한 프로젝트, 그다음 들어온 프로젝트를 찾는다)")
    ap.add_argument("--once", action="store_true", help="새 소식이 있으면 한 번 출력하고 끝낸다")
    ap.add_argument("--mine", action="store_true", help="나를 깨워야 하는 소식만 낸다(앱 세션 초인종)")
    ap.add_argument("--app", choices=APPS, help="이 앱 세션을 프로젝트에 연결한다. 같은 폴더의 무인 도우미는 쉰다(팀원 폴더만)")
    ap.add_argument("--touch", action="store_true", help="--app과 함께: 연결 표지만 고치고 끝낸다")
    ap.add_argument("--accept-terms", action="store_true", help="--touch와 함께: 사람이 이 연결의 구독 주의에 동의했다고 알린다(저장하지 않는다)")
    ap.add_argument("--unlink", action="store_true", help="연결 표지를 지우고 끝낸다(/벗 끊기)")
    ap.add_argument("--poll", action="store_true", help=argparse.SUPPRESS)  # 옛 join --hooks가 설치한 훅이 오류를 내지 않게 남긴다(A5)
    a = ap.parse_args(argv)
    if a.poll:
        return 0
    if not a.room:
        dest = join.join_dir()
    else:
        dest = Path(a.room) if Path(a.room).exists() else join.beot_home() / a.room
    dest = dest.resolve()
    if a.unlink:
        from beot import agent
        agent.link_file(dest).unlink(missing_ok=True)
        return 0
    if (a.touch or a.accept_terms) and not a.app:
        ap.error("--touch · --accept-terms는 --app과 함께 쓴다")
    if a.app and join.load_local(dest)[0].get("role") == "owner":  # 리더 역할 폴더의 도우미는 늘 1차 검토를 한다(origin 유무와 관계없이, S17b 2.5)
        print(OWNER_MSG, file=sys.stderr)
        return 2
    if a.app and (err := join.ensure_link(dest)):  # 앱 세션의 프로젝트 MCP는 토큰 대리를 거친다(설계 S17b-T)
        print("주의:", err, file=sys.stderr)
    if a.touch:
        return touch(dest, a.app, a.accept_terms, lambda s: print(s, flush=True))
    if a.app:
        from beot import agent
        if not agent.link_alive(dest):  # 표지는 --touch(동의 검사)만 새로 쓴다. 초인종은 살아 있는 연결만 고친다
            print(CONSENT_MSG + " 먼저 `beot watch --app " + a.app + " --touch`", file=sys.stderr)
            return CONSENT
    return watch(dest, a.once, lambda s: print(s, flush=True), mine=a.mine, app=a.app)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
