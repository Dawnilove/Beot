"""TF 사전 검사. 새 항목 0, 건너뜀 1, 오류 2를 낸다. 토큰과 글 본문을 저장하지 않는다."""
import argparse
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import sys
import tempfile
import time

from . import join, orca_roles
from .untrusted import mask

CHECKS = {spec["duty"]["precheck"]: tf for tf, spec in orca_roles.TFS.items()}


def stamp(value):
    return datetime.fromisoformat(value).replace(tzinfo=None)


def candidates(check, server, now):
    """서버 본문을 버리고 번호 · 작성자 · 시각만 이번 목록에 남긴다."""
    out = []
    def add(key, kind, row, task=0, sha=""):
        out.append({"key": key, "kind": kind, "seq": int(row.get("seq") or 0), "task": int(task), "sha": sha,
                    "by": mask(str(row.get("actor") or row.get("assignee") or ""))[:80],
                    "ts": row.get("ts") or row.get("submitted_at") or ""})
    if check == "studypc_open":
        rows = server["chat"]
        owner = server["owner"]
        handled = {r.get("reply_to") for r in rows if r["actor"] == owner}
        for row in rows:
            if (row["actor"] != owner and not row.get("reply_to") and row["seq"] not in handled
                    and now - timedelta(hours=72) <= stamp(row["ts"]) <= now):
                add("s" + str(row["seq"]), "studypc", row)
    else:
        if check == "intake":
            for kind, prefix, rows in (("decide", "d", server["decides"]), ("ask", "q", server["asks"])):
                for row in rows:
                    add(prefix + str(row["seq"]), kind, row)
        for row in server["reviews"]:
            sha = row.get("sha")
            if not isinstance(sha, str) or not sha:
                continue
            # 짧은 커밋 번호 충돌로 새 제출을 놓치지 않게 열쇠에는 전체 번호를 쓴다.
            add(f'r{row["id"]}-{sha}', "review", row, row["id"], sha)
    return out


def pick(check, server, state, now, limits=None, eager_done=False):
    """입출력 없는 판정. eager_done은 H8b 실패 시 사람이 선택할 예비안이다(기본 꺼짐)."""
    spec = orca_roles.TFS[CHECKS[check]]["duty"]
    limits = {**spec, **(limits or {})}
    state = deepcopy(state)
    rows = candidates(check, server, now)
    live = {row["key"] for row in rows}
    state["done"] = {k: v for k, v in state.get("done", {}).items() if k in live}
    state["failed"] = [k for k in state.get("failed", []) if k in live]
    previous = {row["key"]: row for row in state.get("batch", [])}
    if state.get("day") != now.date().isoformat():
        state.update(day=now.date().isoformat(), runs=0)
    batch = []
    for row in rows:
        key = row["key"]
        done = state["done"].get(key, [])
        if key in state["failed"]:
            continue
        if done and (check != "intake" or len(done) >= 3 or now - stamp(done[-1]) < timedelta(minutes=60)):
            continue
        old = previous.get(key, {})
        # 완료 기록 뒤의 다시 알림은 새 시도다. 실패한 실행만 재시도 횟수를 잇는다.
        tries = old.get("tries", 0) + 1 if old and len(done) == old.get("sent", 0) else 1
        if tries >= 3:
            state["failed"].append(key)
            continue
        batch.append({**row, "tries": tries, "sent": len(done)})
    batch = batch[:limits["batch"]]
    capped = state.get("runs", 0) >= limits["tf_runs_day"]
    if capped:
        batch = []
    code = 0 if batch else 1
    reason = "오늘 상한" if capped else "실행함" if batch else "할 일 없음"
    state.update(batch=batch, last={"code": code, "reason": reason, "at": now.isoformat(timespec="seconds")})
    if code == 0:
        state["runs"] = state.get("runs", 0) + 1
        if eager_done:
            for row in batch:
                state["done"].setdefault(row["key"], []).append(now.isoformat(timespec="seconds"))
    return code, batch, state


def state_path(dest, check):
    tf = CHECKS[check]
    return Path(dest) / ".git" / "beot" / "tf" / f'{tf}-{orca_roles.TFS[tf]["duty"]["id"]}.json'


def read_state(path):
    if not path.exists():
        return {}
    state = json.loads(path.read_text(encoding="utf-8"))
    if (not isinstance(state, dict) or state.get("corrupt") or not isinstance(state.get("done", {}), dict)
            or not isinstance(state.get("batch", []), list) or not isinstance(state.get("failed", []), list)
            or not isinstance(state.get("runs", 0), int) or state.get("runs", 0) < 0):
        raise ValueError("TF 상태 파일의 형식이 틀리다")
    for times in state.get("done", {}).values():
        if not isinstance(times, list) or not all(isinstance(item, str) for item in times):
            raise ValueError("TF 처리 기록의 형식이 틀리다")
        for item in times:
            stamp(item)
    for row in state.get("batch", []):
        if not isinstance(row, dict) or not isinstance(row.get("key"), str) or not isinstance(row.get("tries", 0), int):
            raise ValueError("TF 목록의 형식이 틀리다")
    return state


def write_state(path, state):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=path.stem + "-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump(state, out, ensure_ascii=False)
        try:
            os.replace(temp, path)
        except PermissionError:  # Windows: 앱이 60초마다 읽는 순간과 겹치면 실패한다(설계 3.7)
            time.sleep(0.2)
            os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


@contextmanager
def locked(path):
    """수동 · 예약 검사와 처리 기록이 서로 덮어쓰지 않게 한다. 잠금 실패는 건너뜀이 아닌 오류다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = path.with_suffix(".lock")
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        try:
            if time.time() - lock.stat().st_mtime <= 300:
                raise OSError("다른 TF 검사가 잠금을 사용 중이다")
            lock.unlink()
        except FileNotFoundError:
            pass
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    try:
        yield
    finally:
        os.close(fd)
        lock.unlink(missing_ok=True)  # 다른 프로세스가 5분 회수로 이미 지웠을 수 있다


def fetch(dest, check, channel):
    info, token = join.load_local(Path(dest))
    def call(name, body=None):
        try:
            return join.room_api(info["room_url"], token, "/api/call/" + name, body or {})
        except SystemExit as exc:
            raise ValueError(str(exc).replace(token, "***")) from None
    if check == "studypc_open":
        return {"owner": info["name"], "chat": call("chat_read", {"channel": channel, "limit": 200})}
    reviews = call("review_list")
    if check == "review_waiting":
        return {"reviews": reviews}
    return {"reviews": reviews, "decides": call("decides_for"), "asks": call("briefing")["asks"]}


def execute(dest, check, channel="학습PC", show=False, done=None, now=None):
    path = state_path(dest, check)
    now = now or datetime.now()
    fetching = False
    try:
        with locked(path):
            state = read_state(path)
            if show:
                if state.get("last", {}).get("code") != 0:
                    raise ValueError("실행 가능한 TF 목록이 없다")
                print(json.dumps(state.get("batch", []), ensure_ascii=False))
                return 0
            if done is not None:
                batch = {row["key"]: row for row in state.get("batch", [])}
                if not done or any(key not in batch for key in done):
                    raise ValueError("처리 기록은 이번 목록의 열쇠만 받는다")
                for key in set(done):
                    times = state.setdefault("done", {}).setdefault(key, [])
                    if len(times) == batch[key].get("sent", 0):
                        times.append(now.isoformat(timespec="seconds"))
                write_state(path, state)
                return 0
            # 예약과 [지금 실행]이 잇달아 같은 목록을 내보내지 않게 한다.
            # 전제(미확인): 실행이 15분을 넘는 경우의 Orca 동시 실행은 H7에서 확인한다.
            last = state.get("last", {})
            pending = [row for row in state.get("batch", [])
                       if len(state.get("done", {}).get(row["key"], [])) == row.get("sent", 0)]
            if (pending and last.get("code") == 0 and last.get("at")
                    and now - stamp(last["at"]) < timedelta(minutes=15)):
                return 1  # 이전 목록과 --done의 유효성을 그대로 둔다.
            fetching = True
            server = fetch(dest, check, channel)
            fetching = False
            code, batch, state = pick(check, server, state, now)
            write_state(path, state)
            return code
    except (SystemExit, OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        reason = mask(str(exc))[:300] or "TF 사전 검사에 실패했다"
        # 오류 원문에는 연결 주소가 있을 수 있어 비밀값 표식으로 가린다.
        print("오류: " + reason, file=sys.stderr)
        if show or done is not None:
            return 2
        try:
            with locked(path):
                try:
                    state = read_state(path)
                except (ValueError, TypeError):
                    state = {"corrupt": True}  # 손상된 파일은 정상 빈 상태로 다시 실행하지 않는다.
                state.update(last={"code": 2, "reason": reason, "at": now.isoformat(timespec="seconds")})
                if fetching:
                    state["batch"] = []
                write_state(path, state)
        except (OSError, ValueError, TypeError):
            pass  # 표준 오류와 종료 코드 2는 상태 파일 실패 때에도 남는다.
        return 2


def main(argv=None):
    parser = argparse.ArgumentParser(description="새 항목이 있을 때만 TF 모델 실행을 허용한다")
    parser.add_argument("check", choices=CHECKS)
    parser.add_argument("--room", required=True, type=Path)
    parser.add_argument("--channel", default="학습PC")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--show", action="store_true")
    group.add_argument("--done", nargs="+")
    args = parser.parse_args(argv)
    return execute(args.room, args.check, args.channel, args.show, args.done)


if __name__ == "__main__":
    sys.exit(main())
