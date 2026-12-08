"""프로젝트 주소가 바뀐 뒤(리더가 닫았다 다시 켬) 앱 [토큰 등록]이 기존 작업 폴더를 새 주소로 다시 잇는가. 실행: python tests\\test_relink.py
가짜 값 · 임시 집 폴더 · 임시 토큰 저장소(_path)만 쓴다. 프로젝트 서버 호출(check_room · room_info)은 바꿔 끼운다."""
import _path  # noqa: F401
import json
import socket
import subprocess
import tempfile
from pathlib import Path

from beot import agent, app, join, proxy, secret_store


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


def git(*a, cwd=None):
    return subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


OLD = "https://r-0000000000.a.example.com"
NEW = "https://r-1111111111.a.example.com"
OLD_TOK, NEW_TOK = "o1d" * 11, "n3w" * 11
root = Path(tempfile.mkdtemp()) / "Beot"
(root / "app").mkdir(parents=True)
join.beot_home = lambda: root  # 도우미 커서(~/Beot/.agent)도 임시 집 폴더에


def member_folder(name, origin, room_url=OLD, user="bob"):
    """join이 만든 팀원 작업 폴더를 흉내 낸다(clone 대신 init + origin, 토큰은 저장소에, 일 worktree 1개)."""
    dest = root / name
    git("init", "-q", str(dest))
    git("-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "--allow-empty", "-m", "a", cwd=dest)
    git("remote", "add", "origin", origin, cwd=dest)
    tdir = dest / ".git" / "beot"
    tdir.mkdir()
    inv = {"room_url": room_url, "name": user, "room_token": OLD_TOK}
    ainv = join.secure(dest, inv)
    (tdir / "env.ps1").write_text(join.env_script(ainv), encoding="utf-8")
    (tdir / "env.sh").write_text(join.env_sh(ainv), encoding="utf-8", newline="\n")
    (tdir / "room.json").write_text(json.dumps({"room_url": room_url, "name": user}), encoding="utf-8")
    written, _ = join.write_files(dest, join.plan_files(ainv, ("cursor",)))
    join.install_hooks(dest, written)
    return dest


def snapshot(dest):
    tdir = dest / ".git" / "beot"
    return (secret_store.get(dest), (tdir / "room.json").read_bytes(), (tdir / "env.ps1").read_bytes(), (tdir / "env.sh").read_bytes(),
            (dest / ".mcp.json").read_bytes(), git("config", "--get", "remote.origin.url", cwd=dest))


dest = member_folder("amber", "https://bob@r-0000000000.a.example.com/git/room/origin.git")
wt = root / "tasks" / "1"
git("worktree", "add", "-q", "-b", "member/bob/1", str(wt), cwd=dest)
key = secret_store.get(dest)["key"]
agent._write(agent.cursor_file(dest), {"room_url": OLD, "seq": 7, "doing": [[3, "2026-12-01"]]})
before = snapshot(dest)

c = app.Controller(root / "app")
join.check_room = lambda inv: {"name": "bob", "role": "member"}
join.room_info = lambda url: {"project": "amber"}
LINK = f"{NEW}/ui#t={NEW_TOK}"
REAL_DEAD = join.address_dead
join.address_dead = lambda url: True  # 옛 주소는 죽었다(오늘 같은 경우). 살아 있는 경우는 따로 본다


def register(link=LINK):
    """[토큰 등록] → 확인 카드에서 [확인](같은 링크 · 같은 폴더)."""
    r = c.do_token_register({"link": link})
    return c.do_token_register({"link": link, "confirm_dest": r["dest"]}) if r.get("confirm") else r


# 1. 중간 실패(git origin 바꾸기 실패): 바꾼 것을 모두 되돌린다
real_run = join.run


def fail_set_url(*cmd, **kw):
    if "set-url" in cmd and NEW.split("//")[1] in cmd[-1]:
        raise SystemExit("실패: git remote set-url … 가짜 실패")
    return real_run(*cmd, **kw)


join.run = fail_set_url
r = register()
check("중간 실패: 오류를 돌려주고 바꾼 것을 모두 되돌린다(저장소 · room.json · env · 연결 파일 · origin)",
      "다시 잇지 못했다" in r.get("error", "") and "모두 되돌렸다" in r["error"] and snapshot(dest) == before)
check("중간 실패: 응답에 토큰이 없다", NEW_TOK not in json.dumps(r, ensure_ascii=False) and OLD_TOK not in json.dumps(r, ensure_ascii=False))
real_put = secret_store.put
calls = []


def put_once(*a, **kw):  # 처음(새 주소 쓰기)은 되고, 되돌리기에서는 실패한다
    calls.append(1)
    if len(calls) > 1:
        raise OSError("가짜 저장소 실패")
    return real_put(*a, **kw)


secret_store.put = put_once
r = register()
secret_store.put = real_put
check("되돌리지 못하면 무엇이 남았는지 정확히 알린다", "되돌리지 못한 것: 토큰 저장소 항목" in r.get("error", "")
      and secret_store.get(dest)["room_url"] == NEW and (dest / ".git" / "beot" / "room.json").read_bytes() == before[1])
real_put(dest, before[0]["room_url"], before[0]["token"], before[0]["key"])  # 다음 시험을 위해 손으로 되돌린다
join.run = real_run
check("손으로 되돌린 상태가 처음과 같다", snapshot(dest) == before)

# F2: 옛 주소가 살아 있으면 · 확인 없이는 바꾸지 않는다
join.address_dead = lambda url: False
r = c.do_token_register({"link": LINK})
check("F2 옛 주소가 살아 있으면 다시 잇지 않는다(확인 카드도 없다)", "아직 살아 있다" in r.get("error", "") and not r.get("confirm") and snapshot(dest) == before)
r = c.do_token_register({"link": LINK, "confirm_dest": str(dest)})
check("F2 확인 요청이어도 옛 주소가 살아 있으면 바꾸지 않는다", "error" in r and snapshot(dest) == before)
join.address_dead = lambda url: True
r = c.do_token_register({"link": LINK})
check("F2 첫 요청은 옛 주소 → 새 주소 · 폴더만 돌려주고 아무것도 바꾸지 않는다", r.get("confirm") and r["dest"] == str(dest) and r["old_url"] == OLD
      and r["new_url"] == NEW and snapshot(dest) == before and NEW_TOK not in json.dumps(r, ensure_ascii=False))
r = c.do_token_register({"link": f"{NEW}/ui#t={'x9z' * 11}", "confirm_dest": str(dest)})
check("F2 다른 링크로 온 확인은 바꾸지 않는다(확인 카드를 다시 준다)", r.get("confirm") and snapshot(dest) == before)
c._relink_wait = None
r = c.do_token_register({"link": LINK, "confirm_dest": str(dest)})
check("F2 앞선 확인 카드 없이 온 확인은 바꾸지 않는다", r.get("confirm") and snapshot(dest) == before)
c._relink_wait = None

# F3: https 폴더를 http로 내리지 않는다
r = register("http://r-1111111111.a.example.com/ui#t=" + NEW_TOK)
check("F3 https 폴더를 http 링크로 다시 잇지 않는다", "방식" in r.get("error", "") and snapshot(dest) == before)

# F6: 저장소에 쓴 뒤 다시 읽기 확인만 실패해도 되돌린다
calls.clear()


def put_bad_once(d, u, t, k=None):
    calls.append(1)
    return real_put(d, u, t + "x" if len(calls) == 1 else t, k)


secret_store.put = put_bad_once
r = register()
secret_store.put = real_put
check("F6 다시 읽기 확인만 실패해도 옛 항목으로 되돌린다('모두 되돌렸다'가 참)", "모두 되돌렸다" in r.get("error", "") and snapshot(dest) == before)

# 2. 후보 1개: 다시 잇는다
r = register()
e = secret_store.get(dest)
check("다시 잇기: 성공 응답에 기존 폴더 경로와 relinked", r.get("ok") and r.get("relinked") is True and r["dest"] == str(dest) and r["kept"] == [])
check("다시 잇기: 저장소 항목은 새 주소 + 새 토큰, 대리 열쇠는 그대로", e["room_url"] == NEW and e["token"] == NEW_TOK and e["key"] == key)
check("다시 잇기: room.json은 새 주소(토큰 없음, 다른 칸 그대로)", json.loads((dest / ".git" / "beot" / "room.json").read_text(encoding="utf-8")) == {"room_url": NEW, "name": "bob"})
check("다시 잇기: origin은 호스트만 새 주소(사용자 정보 · 경로 그대로)", git("config", "--get", "remote.origin.url", cwd=dest) == "https://bob@r-1111111111.a.example.com/git/room/origin.git")
check("일 worktree도 같은 origin을 본다(설정을 같이 쓴다)", git("config", "--get", "remote.origin.url", cwd=wt) == "https://bob@r-1111111111.a.example.com/git/room/origin.git")
mcp = json.loads((dest / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]["beot"]
check("연결 파일은 대리 주소 · 같은 열쇠(대리가 저장소의 새 주소로 보낸다)", mcp == {"type": "http", "url": proxy.proxy_url(dest), "headers": {"Authorization": f"Bearer {key}"}}
      and (dest / ".git" / "beot" / "env.ps1").read_bytes() == before[2])
check("load_local이 새 주소 · 새 토큰을 준다", join.load_local(dest) == ({"room_url": NEW, "name": "bob"}, NEW_TOK))
cur = agent._read(agent.cursor_file(dest))
check("도우미 커서는 주소만 바뀌고 실행 표지가 남는다", cur["room_url"] == NEW and cur["seq"] == 7 and agent.load_doing(dest, NEW) == {3: "2026-12-01"})
files = [p for p in (dest, wt) for p in p.rglob("*") if p.is_file() and "objects" not in p.parts]
check("작업 폴더 어디에도 옛 주소 · 토큰 평문이 없다(git 기록 제외)", not [str(p) for p in files if any(s in p.read_text(encoding="utf-8", errors="replace") for s in (OLD.split("//")[1], OLD_TOK, NEW_TOK))])
check("응답에 토큰이 없고 -agent 폴더를 만들지 않는다", NEW_TOK not in json.dumps(r, ensure_ascii=False) and not (root / "amber-agent").exists())
check("두 번 해도 같다", register().get("relinked") and secret_store.get(dest)["key"] == key
      and git("config", "--get", "remote.origin.url", cwd=dest) == "https://bob@r-1111111111.a.example.com/git/room/origin.git")

# 3. 후보 고르기의 근거
gh = member_folder("room", "https://github.com/acme/repo.git", room_url=OLD)  # 옛 서버(프로젝트 이름 없음)가 만든 폴더 이름
other = member_folder("zeta", "https://x.example/git/room/origin.git")
far = member_folder("amber-owner", OLD + "/git/room/origin.git")
check("후보: 같은 이름(amber) · 같은 멤버 · 같은 입구 도메인만(-owner · 다른 프로젝트 폴더는 빼다)",
      join.relink_targets(root, NEW, "bob", "amber") == [dest] and join.relink_targets(root, NEW, "carol", "amber") == []
      and join.relink_targets(root, "https://r-1111111111.b.example.com", "bob", "amber") == [])
check("F1 room 폴더는 새 서버가 프로젝트 이름을 주지 않을 때만 후보다",
      join.relink_targets(root, NEW, "bob", "nova") == [] and join.relink_targets(root, NEW, "bob", "") == [gh])
before_gh = snapshot(gh)
join.room_info = lambda url: {"project": "nova"}
r = register()
join.room_info = lambda url: {"project": "amber"}
check("F1 다른 프로젝트(nova)의 링크는 room 폴더를 다시 잇지 않고 nova-agent를 만든다", r.get("ok") and not r.get("relinked")
      and r["dest"] == str(root / "nova-agent") and snapshot(gh) == before_gh)

# 4. 후보 2개(대소문자만 다른 폴더 등): 아무것도 바꾸지 않고 경로 목록
before2 = (snapshot(dest), snapshot(gh))
real_targets, join.relink_targets = join.relink_targets, lambda *a: [dest, gh]
r = c.do_token_register({"link": LINK})
join.relink_targets = real_targets
check("후보 2개: 정할 수 없다는 오류와 두 경로, 아무것도 바뀌지 않는다", "정할 수 없다" in r.get("error", "") and str(dest) in r["error"] and str(gh) in r["error"]
      and (snapshot(dest), snapshot(gh)) == before2 and not (root / "amber-agent").exists())

# 5. GitHub 방식 origin은 그대로 둔다
r = join.relink(gh, NEW, NEW_TOK)
check("GitHub origin은 바꾸지 않고 room.json · 저장소만 새 주소", git("config", "--get", "remote.origin.url", cwd=gh) == "https://github.com/acme/repo.git"
      and secret_store.get(gh)["room_url"] == NEW and json.loads((gh / ".git" / "beot" / "room.json").read_text(encoding="utf-8"))["room_url"] == NEW)

# 6. 후보 0개: 지금처럼 -agent 폴더
join.check_room = lambda inv: {"name": "carol", "role": "member"}
r = c.do_token_register({"link": LINK})
check("후보 0개: 지금처럼 <프로젝트>-agent 폴더를 만든다", r.get("ok") and not r.get("relinked") and r["dest"] == str(root / "amber-agent")
      and secret_store.get(root / "amber-agent")["room_url"] == NEW)

# 7. 옛 주소가 죽었는지 실제로 본다: 듣는 주소는 살아 있고, 연결 거부 · 이름 풀이 실패는 죽었다
srv = socket.socket()
srv.bind(("127.0.0.1", 0))
srv.listen()
port = srv.getsockname()[1]
alive = REAL_DEAD(f"http://127.0.0.1:{port}")
srv.close()
check("address_dead: 듣는 주소는 살아 있고, 닫힌 포트(거부) · 없는 이름은 죽었다", alive is False and REAL_DEAD(f"http://127.0.0.1:{port}") is True
      and REAL_DEAD("https://r-0000000000.beot.invalid") is True)

# 8. 오늘 같은 실제 경우: 옛 주소 이름 풀이 실패 + 같은 입구 + https + 확인 → 다시 잇는다
join.address_dead = REAL_DEAD
join.check_room = lambda inv: {"name": "bob", "role": "member"}
join.room_info = lambda url: {"project": "beta"}
beta = member_folder("beta", "https://bob@r-0000000000.beot.invalid/git/room/origin.git", room_url="https://r-0000000000.beot.invalid")
first = c.do_token_register({"link": f"https://r-1111111111.beot.invalid/ui#t={NEW_TOK}"})
r = register(f"https://r-1111111111.beot.invalid/ui#t={NEW_TOK}")
check("실제 경우: 확인 카드 → 확인 뒤 다시 잇는다(origin · 저장소가 새 주소)", first.get("confirm") and first["old_url"] == "https://r-0000000000.beot.invalid"
      and r.get("relinked") and git("config", "--get", "remote.origin.url", cwd=beta) == "https://bob@r-1111111111.beot.invalid/git/room/origin.git"
      and secret_store.get(beta)["room_url"] == "https://r-1111111111.beot.invalid")
print("OK")
