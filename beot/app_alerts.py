"""앱 알림의 판정(M5a 묶음 B). 계산만 한다: 입출력 없이 사건 목록에서 보낼 알림을 고른다.
알림 1건 = (종류, 제목, 본문, 열쇠). 종류: decide · review · due · outside · stuck. 열쇠 = (프로젝트 이름, seq)."""
from datetime import datetime, timedelta
import json

from .untrusted import unwrap

BODY_MAX = 120
CLICK_HINT = "벗 아이콘을 누르면 앱이 열린다"  # pystray가 알림 클릭을 주지 않을 수 있다(설계 7절 판단 5)
FIRST_LATE = 60 * 60  # 초. 1차 관문 대상인데 이만큼 1차 통과가 없으면 1건 알린다(근거 없는 값, 설계 7절 판단 10)


def decide_for(ev, d, me):
    """이 decide 글이 me(사람)에게 온 것인가. 프로젝트 서버가 정한 to를 본다. to가 없는 옛 사건만 1.0.12 판정을 쓴다."""
    if "to" in d:
        return me in d["to"]
    ch = d.get("channel") or ""
    if ch.startswith("dm:"):
        return next((n for n in ch.split(":")[1:] if n != ev["actor"]), "") == me
    return me in (d.get("mentions") or []) or ev["actor"] == me


def gate_skips(d, git):
    """1차 관문에서 빠지는 제출인가. room_task._first_needed와 같게 둔다: git이 없거나 PR이 없는 제출."""
    return not (git and d.get("pr"))


def ctx_of(room, state):
    """프로젝트 서버의 /api/state 응답에서 판정에 쓰는 ctx를 만든다. state가 없으면(읽기 실패) 보수적인 기본값."""
    s = state or {}
    me = s.get("me") or {}
    rs = s.get("review_settings") or {}
    return {"room": room, "owner": me.get("role") == "owner", "can_review": bool(me.get("can_review")),
            "my_tasks": {t["id"] for t in s.get("my_tasks") or [] if isinstance(t, dict) and "id" in t},
            "voted": {r["id"] for r in s.get("reviews") or [] if isinstance(r, dict) and me.get("name") in (r.get("votes") or [])},
            "first_gate": bool((s.get("limits") or {}).get("first_gate")) and not (rs.get("agent") == "orca" and rs.get("mode") == "note"), "git": bool((s.get("git") or {}).get("provider"))}


def body(text):
    """사건 글을 한 줄로 120자까지 자르고 클릭 안내를 붙인다."""
    t = " ".join(str(text or "").split())
    t = t[:BODY_MAX] + ("…" if len(t) > BODY_MAX else "")
    return f"{t}\n{CLICK_HINT}" if t else CLICK_HINT


def _data(ev, wrapped):
    d = json.loads(ev["data"]) if isinstance(ev["data"], str) else ev["data"]
    return {k: unwrap(v) for k, v in d.items()} if wrapped else d


def alerts_for(events, me, ctx, wrapped=False, seen=None, pending=None, now=0.0):
    """events에서 me에게 보낼 알림 목록.
    ctx: {"room", "owner": bool, "can_review": bool, "my_tasks": set, "first_gate": bool, "git": bool}.
    seen: 이미 보낸 열쇠 집합(같은 열쇠는 다시 보내지 않는다. 보낸 열쇠를 더한다).
    pending: 일 번호 -> 제출 시각. 1차 통과를 기다리는 제출을 더하고, 그 일의 1차 · 최종 결과가 오면 지운다(alerts_due가 읽는다)."""
    seen = set() if seen is None else seen
    pending = {} if pending is None else pending
    room, owner, reviewer = ctx["room"], ctx.get("owner"), ctx.get("owner") or ctx.get("can_review")
    mine = ctx.get("my_tasks") or set()
    rows = [(ev, _data(ev, wrapped)) for ev in events]
    answered = {d.get("reply_to") for ev, d in rows if ev["kind"] == "chat" and d.get("msg_kind") == "answer"}
    voted = set(ctx.get("voted") or ())
    out = []

    def add(kind, title, text, ev):
        key = (room, ev["seq"])
        if key not in seen:
            seen.add(key)
            out.append((kind, f"{room} · {title}", body(text), key))

    for ev, d in rows:
        k, task = ev["kind"], d.get("task")
        if k == "chat" and d.get("msg_kind") == "decide" and ev["seq"] not in answered and decide_for(ev, d, me):
            add("decide", f"결정 요청 ({ev['actor']})", d.get("text"), ev)
        elif k == "review_vote":
            if ev["actor"] == me:
                voted.add(task)
        elif k in ("review_first", "review_decide"):
            pending.pop(task, None)
            if k == "review_decide":
                voted.discard(task)
            if k == "review_first" and d.get("verdict") == "pass" and reviewer and ctx.get("first_gate") and task not in mine and task not in voted:
                add("review", f"#{task} 1차 통과 — 최종 승인 대기", "프로젝트 화면 → 내 차례", ev)
            elif k == "review_decide" and d.get("outside") and owner:
                add("outside", f"#{task} 일이 프로젝트 밖에서 병합됐다", "프로젝트 화면에서 확인한다", ev)
        elif k == "task_submit":
            voted.discard(task)
            if reviewer and task not in mine:
                if not ctx.get("first_gate") or gate_skips(d, ctx.get("git")):
                    add("review", f"#{task} 제출 — 검토 대기", "프로젝트 화면 → 내 차례", ev)
                else:
                    pending[task] = now
        elif k == "due_notice" and (owner or mine & set(d.get("tasks") or [])):
            add("due", "마감 알림", d.get("text"), ev)
        elif k == "plan_wait" and owner:
            add("outside", f"#{task} 프로젝트 밖의 계획 변경 — 승인 대기", "프로젝트 화면 → 내 차례", ev)
    return out


def alerts_due(pending, now, room):
    """1차 통과를 FIRST_LATE 넘게 기다린 제출의 알림. 보낸 일은 pending에서 지운다(1번만 보낸다)."""
    late = sorted(t for t, at in pending.items() if now - at >= FIRST_LATE)
    for t in late:
        del pending[t]
    return [("stuck", f"{room} · #{t} 1차 결과 없음", body("프로젝트 화면에서 확인한다"), (room, f"late-{t}")) for t in late]


# ---- 봇 TF "TF 문제" 알림(52-b 설계 3.3). 시각은 상태 파일과 같은 이 PC의 벽시계(datetime)다 ----
TF_STALE_MIN = 45   # 분. TF 3개가 모두 15분 주기이고 15분 보류(DA4)로 정상 간격이 30분까지 벌어진다. 그보다 길게
TF_RESUME_GAP = 5   # 분. 판정 간격이 이보다 길면 잠자기에서 깬 것으로 본다
TF_ALERT_GAP = 60   # 분. 같은 TF(행)는 이 간격에 1번까지 알린다(QB3)
TF_WORDS = {"refresh": "TF 갱신에 실패해 꺼졌다", "corrupt": "상태 파일이 깨졌다", "err": "사전 검사 오류",
            "stale": f"{TF_STALE_MIN}분 넘게 사전 검사가 없다. Orca와 봇이 켜져 있는지 본다"}
_UNKNOWN = object()  # err의 "모름": 꺼짐 · 잠자기 동안 쓴 2라 told를 고치지 않는다


def _tf_at(state):
    try:
        return datetime.fromisoformat(state["last"]["at"]).replace(tzinfo=None)
    except (KeyError, TypeError, ValueError):
        return None


def _tf_causes(row, since, now, first):
    """원인 → 정체. None = 그 원인이 지금 없다. 상태 원문(이유 · 오류 글)은 정체에 넣지 않는다."""
    state = row["state"] if isinstance(row["state"], dict) else {}
    at, last = _tf_at(state), state.get("last") if isinstance(state.get("last"), dict) else {}
    err = None
    if last.get("code") == 2:
        err = "err" if first or (at and at > since) else _UNKNOWN
    # 깨진 파일은 corrupt로 이미 알린다. last가 없어 멈춤으로 다시 세지 않는다
    stale = (row["on"] and row["state"] != "corrupt" and now - max(at or since, since) > timedelta(minutes=TF_STALE_MIN))
    return {"refresh": "refresh" if row.get("error") else None,
            "corrupt": "corrupt" if row["state"] == "corrupt" else None,
            "failed": frozenset(map(str, state.get("failed") or [])) or None,
            "err": err,
            "stale": ("stale", at and at.isoformat()) if stale else None}


def tf_alerts(rows, running, now, memo):
    """보낼 "TF 문제" 알림 [(제목, 본문)]. memo(부른 쪽의 사전)를 고친다.
    rows: [{"room", "tf", "tf_name", "on", "error", "state"}]. state = 사전 · "corrupt" · None(이번 판에 못 읽음: 보류).
    running: 이 PC에서 켜진 프로젝트 이름 집합. on도 error도 없는 행은 대상이 아니다(QB4 A)."""
    for k in ("up", "seen", "told", "sent"):
        memo.setdefault(k, {})
    last_pass = memo.get("pass")
    if last_pass is None or not timedelta(0) <= now - last_pass <= timedelta(minutes=TF_RESUME_GAP):
        memo["resumed"] = now  # 앱 시작 · 잠자기에서 깸 · 시계가 뒤로 감
    memo["pass"] = now
    for room in [r for r in memo["up"] if r not in running]:
        del memo["up"][room]
    for room in running:
        memo["up"].setdefault(room, now)
    targets = [r for r in rows if r["on"] or r.get("error")]
    keys = {(r["room"], r["tf"]) for r in targets}
    for k in ("seen", "told"):
        for key in [key for key in memo[k] if key not in keys]:
            del memo[k][key]  # 끄기 · 지우기: 다시 켜면 처음부터 잰다
    out = []
    for r in targets:
        key = (r["room"], r["tf"])
        if r["room"] not in running or r["state"] is None:
            continue  # 서버가 꺼진 프로젝트 · 못 읽은 행은 보류한다(memo도 고치지 않는다)
        first = key not in memo["seen"]
        memo["seen"].setdefault(key, now)
        since = max(memo["resumed"], memo["up"][r["room"]], memo["seen"][key])
        told, fresh, fresh_told = memo["told"].setdefault(key, {}), [], {}
        for cause, ident in _tf_causes(r, since, now, first).items():
            if ident is _UNKNOWN:
                continue
            if ident is None:
                told.pop(cause, None)
                continue
            new = ident - told.get(cause, frozenset()) if cause == "failed" else ident != told.get(cause)
            if new and not first:
                # 간격에 막혀 못 보내면 told에 쓰지 않는다: 간격이 끝난 첫 판에 울린다(QB3 "재발은 놓치지 않는다")
                fresh_told[cause] = ident
                fresh.append(f"처리 실패 {len(ident)}건" if cause == "failed" else TF_WORDS[cause])
            else:
                told[cause] = ident
        sent = memo["sent"].get(key)
        if fresh and (sent is None or not timedelta(0) <= now - sent < timedelta(minutes=TF_ALERT_GAP)):
            memo["sent"][key] = now
            told.update(fresh_told)
            out.append((f"{r['room']} · 봇 TF 문제: {r['tf_name']}", body(". ".join(fresh) + ". 봇 TF 줄에서 확인한다")))
    return out
