"""K11-2(설계 U-E 4.2): Codex 도우미의 충돌 반려 병합. 진짜 git 저장소 · 가짜 Codex 실행 · 가짜 프로젝트 호출.
실행: python test_agent_merge.py"""
import _path  # noqa: F401
import subprocess
import tempfile
from pathlib import Path

from beot import agent, join


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


IDENT = ["-c", "user.name=T", "-c", "user.email=t@t"]
REASON = "충돌: main과 합쳐지지 않는다(파일 f.txt). main을 받아 내 가지에 병합하고, 충돌을 고치고, 검사를 다시 돌린 뒤 다시 제출한다(1/3회째)."


def git(cwd, *a):
    return subprocess.run(["git", *IDENT, *a], cwd=cwd, check=True, capture_output=True, text=True, encoding="utf-8")


def write(d, name, text):
    Path(d, name).write_text(text, encoding="utf-8", newline="\n")


def scene(main_file="f.txt"):
    """원본(bare) · 팀원 작업 폴더(member/bob/x 가지, f.txt를 고침) · main은 main_file을 고친다. (작업 폴더, 도우미 폴더)"""
    tmp = Path(tempfile.mkdtemp())
    origin, other, work = tmp / "origin.git", tmp / "other", tmp / "work"
    subprocess.run(["git", "init", "-q", "--bare", "--initial-branch=main", str(origin)], check=True)
    subprocess.run(["git", "clone", "-q", str(origin), str(other)], check=True, capture_output=True)
    git(other, "checkout", "-q", "-B", "main")
    write(other, "f.txt", "기준\n"); write(other, "g.txt", "g\n")
    git(other, "add", "-A"); git(other, "commit", "-q", "-m", "기준"); git(other, "push", "-q", "origin", "main")
    subprocess.run(["git", "clone", "-q", str(origin), str(work)], check=True, capture_output=True)
    git(work, "config", "user.name", "bob"); git(work, "config", "user.email", "bob@local.invalid")  # 입장(join)이 작업 폴더에 넣는 신원. 없으면 전역 설정 없는 CI에서 도우미의 merge가 실패한다
    git(work, "checkout", "-q", "-b", "member/bob/x")
    write(work, "f.txt", "bob이 고친 줄\n"); git(work, "commit", "-qam", "bob")
    write(other, main_file, "main이 고친 줄\n"); git(other, "commit", "-qam", "main"); git(other, "push", "-q", "origin", "main")
    helper = tmp / "helper"
    (helper / ".git" / "beot").mkdir(parents=True)
    return work, helper


calls, fin, notes = [], [], []
agent.api_call = lambda info, token, name, args=None: notes.append((name, args))


def finish(dest, tid, summary, path=None):  # 진짜 finish_task처럼 add · commit만 한다(push · 제출은 뺀다)
    git(path, "add", "-A")
    git(path, "commit", "-q", "-m", f"#{tid}")
    fin.append((tid, summary))


def run_turn(work, helper, key, codex, more=lambda: True, extra=()):
    calls.clear(); fin.clear(); notes.clear()
    join.start_task = lambda d, i: {"path": str(work)}
    join.finish_task = lambda d, i, s: finish(d, i, s, path=work)

    def fake(path, cmd, env=None, timeout=None):
        calls.append(cmd)
        return codex(Path(path), cmd)
    return agent.task_turn(helper, {"room_url": "http://127.0.0.1:1"}, "tok_" + "z" * 20, {key, *extra}, False, "codex", fake, more=more)


def resolve(path, cmd):
    write(path, "f.txt", "둘을 합친 줄\n")
    Path(cmd[cmd.index("-o") + 1]).write_text("f.txt의 충돌을 풀었다", encoding="utf-8")
    return 0, []


def parents(work):
    return len(git(work, "rev-list", "--parents", "-n", "1", "HEAD").stdout.split()) - 1


work, helper = scene()
run_turn(work, helper, (30, "rejected", REASON), resolve)
check("① 충돌 반려 → 병합 → Codex가 표시를 푼다 → 제출(병합 커밋)", len(calls) == 1 and "충돌 표시" in calls[0][-1] and fin == [(30, "f.txt의 충돌을 풀었다")] and parents(work) == 2)
check("① 병합 결과에 표시가 없다", Path(work, "f.txt").read_text(encoding="utf-8") == "둘을 합친 줄\n")

work, helper = scene()
run_turn(work, helper, (31, "rejected", REASON), lambda p, c: (0, []))
merging = subprocess.run(["git", "rev-parse", "-q", "--verify", "MERGE_HEAD"], cwd=work, capture_output=True).returncode == 0
check("② 표시가 남으면 merge --abort · task_note · 제출 안 함", not fin and not merging and notes and notes[0][0] == "task_note" and "f.txt" in notes[0][1]["note"]
      and Path(work, "f.txt").read_text(encoding="utf-8") == "bob이 고친 줄\n")
work, helper = scene()
run_turn(work, helper, (32, "rejected", REASON), lambda p, c: (1, ["boom"]))
check("② Codex가 실패해도 abort · task_note · 제출 안 함", not fin and notes and notes[0][0] == "task_note")

work, helper = scene()
run_turn(work, helper, (33, "rejected", "충돌: main과 합쳐지지 않는다(파일 CLAUDE.md). 에이전트 설정 같은 보호 파일이 끼어 있다. 에이전트는 고치지 말고 task_note로 리더에게 알린다."), resolve)
check("③ '리더에게 알린다' 사유는 건너뛴다", not calls and not fin)
work, helper = scene()
run_turn(work, helper, (34, "rejected", "충돌: main과 합쳐지지 않는다(파일 CLAUDE.md). 충돌 재제출이 3회를 넘었다. 에이전트는 더 시도하지 말고 task_note로 방장에게 알린다."), resolve)
check("③ 1.1.5 서버의 '방장에게 알린다' 사유도 건너뛴다", not calls and not fin)

work, helper = scene(main_file="g.txt")
run_turn(work, helper, (34, "rejected", REASON), resolve)
check("④ 지금은 충돌이 없으면 Codex를 부르지 않고 병합 커밋으로 제출(요약은 기본 문장)", not calls and fin == [(34, "#34 기본 가지 병합 · 충돌 해결")] and parents(work) == 2)

work, helper = scene()
write(work, "dirty.txt", "남은 파일\n")
run_turn(work, helper, (35, "rejected", REASON), resolve)
check("⑤ 작업 폴더가 더러우면 병합하지 않는다", not calls and not fin and "고친 파일이 남아" in (helper / ".git" / "beot" / "agent.log").read_text(encoding="utf-8"))

work, helper = scene()
git(work, "remote", "set-url", "origin", str(work.parent / "없음.git"))
git(work, "update-ref", "-d", "refs/remotes/origin/main")
subprocess.run(["git", "update-ref", "-d", "refs/remotes/origin/HEAD"], cwd=work, capture_output=True)
run_turn(work, helper, (36, "rejected", REASON), resolve)
check("⑥ 기본 가지를 받지 못하면(fetch 실패) 병합 · Codex · 제출 없이 멈추고 task_note를 남긴다(검토 4)", not calls and not fin and "fetch 실패" in (helper / ".git" / "beot" / "agent.log").read_text(encoding="utf-8")
      and notes and notes[0][0] == "task_note")

work, helper = scene()
write(work.parent / "other", "doc.txt", "<<<<<<< 예시 줄\n")  # 기본 가지에 충돌 표시처럼 보이는 정상 파일을 더한다(충돌 없이 들어온다)
subprocess.run(["git", *IDENT, "add", "doc.txt"], cwd=work.parent / "other", check=True); subprocess.run(["git", *IDENT, "commit", "-qm", "doc"], cwd=work.parent / "other", check=True)
subprocess.run(["git", "push", "-q", "origin", "main"], cwd=work.parent / "other", check=True, capture_output=True)
run_turn(work, helper, (40, "rejected", REASON), resolve)
check("검토 5: 충돌 없이 들어온 파일의 표시 같은 줄은 보지 않는다(충돌 파일만 검사)", fin and fin[0][0] == 40 and parents(work) == 2)

work, helper = scene()
run_turn(work, helper, (37, "assigned", REASON), resolve)
check("⑦ assigned 상태 · 충돌 사유(인계 전 옛 데이터)는 병합 경로를 쓰지 않는다", len(calls) == 1 and "충돌 표시" not in calls[0][-1] and parents(work) == 1)

work, helper = scene(main_file="g.txt")
left, _ = run_turn(work, helper, (38, "rejected", REASON), resolve, more=lambda: False, extra=[(39, "assigned", "")])
check("⑧ 병합만 해도 실행 1회로 센다: 한도에 닿으면 다음 일은 left", fin == [(38, "#38 기본 가지 병합 · 충돌 해결")] and left == {(39, "assigned", "")})
check("계획 표지(\\x1f 뒤)는 사유로 보지 않는다", agent.unwrap((REASON + "\x1fchanged:5").split("\x1f")[0]).startswith("충돌:"))
print("ALL PASS")
