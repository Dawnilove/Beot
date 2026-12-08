"""1.2.4 3차 E: 2차 보안 검토 낮음 지적 고치기(E1 ~ E3, E5, E6). E4는 test_stability_124b.py.
실행: python tests\\test_e_124.py. 임시 폴더의 ROOM_GIT=local 저장소만 쓴다."""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)
import os
import tempfile

tmp = tempfile.mkdtemp()
os.environ.update(ROOM_DB=os.path.join(tmp, "data", "room.db"), ROOM_GIT="local", ROOM_PUBLIC_URL="http://127.0.0.1:9",
                  HOME=os.path.join(tmp, "home"), USERPROFILE=os.path.join(tmp, "home"))
os.makedirs(os.environ["HOME"])
os.makedirs(os.path.join(tmp, "data"))

from beot import agent, server
from beot.local_client import GIT_IDENT, GitError

g = server.git
g.ensure_base()
fails = []


def check(name, fn):
    try:
        ok = fn()
    except Exception as e:  # noqa: BLE001  시험은 어떤 예외든 실패로 센다
        ok, name = False, f"{name} ({type(e).__name__}: {e})"
    print("PASS" if ok else "FAIL", name)
    if not ok:
        fails.append(name)


def raises(fn):
    try:
        fn()
    except GitError:
        return True
    return False


# E1: 제어 문자 경로 거부 + \x1e 든 커밋 제목이 판 기록을 멈추지 않는다
check("E1 제어 문자 경로(\\x1f \\x1e \\n \\x7f)는 거부", lambda: all(raises(lambda p=p: g._rel(p)) for p in ("a/b\x1fc", "a/b\x1ec", "a/b\nc", "a/b\x7fc")))
g.put_file("docs/e1.md", b"1", by="alice session")
g.put_file("docs/e1.md", b"2", by="alice session", msg="병합: [#1] 제목\x1e끝")
g.put_file("docs/e1.md", b"3", by="alice session")


def e1_log():
    L = g.file_log("docs/e1.md")
    return len(L) == 3 and L[1]["msg"].startswith("병합: [#1] 제목") and all(x["by"] == "alice" and x["via"] == "session" for x in L)


check("E1 \\x1e 든 제목도 판 기록 3줄", e1_log)

# E2: 긴 경로 · 긴 이름에서도 Beot-By 줄이 남는다
name = "n" * 39
p2 = f"문서함/{name}/a.txt"  # 긴 경로는 윈도우 경로 한계에 걸려, 같은 효과를 긴 제목으로 낸다
g.put_file(p2, b"1", by=f"{name} session", msg="m" * 190)
g.put_file(p2, b"2", by=f"{name} session", msg="m" * 190)
check("E2 긴 경로의 by · via", lambda: (lambda r: r["by"] == name and r["via"] == "session")(g.file_log(p2)[0]))

# E3: 폴더 경로는 파일이 아니다
g.put_file("docs/sub/a.md", b"in")
check("E3 폴더는 read_file이 None", lambda: g.read_file("docs/sub") is None and g.read_file("docs/sub/a.md") == b"in")

# E5: 되돌린 계획서도 도우미를 깨운다
ev = lambda kind: {"kind": kind, "via": "session", "data": {"path": agent.PLAN_SOURCE}}
check("E5 file_revert도 plan_source_put", lambda: agent.plan_source_put(ev("file_revert")) and agent.plan_source_put(ev("file_put")) and not agent.plan_source_put(ev("file_x")))

# E6: 병합된 가지의 중간 커밋은 되돌리기 대상이 아니다
tree = g._git("rev-parse", "refs/heads/main^{tree}").stdout.strip()
main0 = g._git("rev-parse", "refs/heads/main").stdout.strip()
mid1 = g._git(*GIT_IDENT, "commit-tree", tree, "-p", main0, "-m", "중간1").stdout.strip()
mid2 = g._git(*GIT_IDENT, "commit-tree", tree, "-p", mid1, "-m", "중간2").stdout.strip()
merge = g._git(*GIT_IDENT, "commit-tree", tree, "-p", main0, "-p", mid2, "-m", "병합").stdout.strip()
g._git("update-ref", "refs/heads/main", merge)
check("E6 병합 줄 · 이전 main 커밋은 되돌린다", lambda: g.on_main(merge) and g.on_main(main0))
check("E6 병합된 가지의 중간 커밋은 거부", lambda: not g.on_main(mid1) and not g.on_main(mid2))

if fails:
    raise SystemExit(f"{len(fails)}개 실패: {fails}")
print("OK: 1.2.4 3차 E 시험 통과")
