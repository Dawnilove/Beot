"""ROOM_GIT=local 프로젝트 서버 + join 검사: 진짜 uvicorn·진짜 git(http-backend)·임시 폴더·가짜 토큰. 실행: python test_files_local.py
흐름: 서버 기동 → 초대·join(clone) → 가지 push 허용 → main·남의 가지·50MB 초과 push 거부 → [완료] 제출 → 병합 → 사본 pull.
실제 Cloudflare 터널은 쓰지 않는다(127.0.0.1)."""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)
import base64
import os
import socket
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

tmp = tempfile.mkdtemp()
with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    PORT = s.getsockname()[1]
URL = f"http://127.0.0.1:{PORT}"
os.environ.update(ROOM_DB=os.path.join(tmp, "data", "room.db"), ROOM_GIT="local", ROOM_PUBLIC_URL=URL,
                  HOME=os.path.join(tmp, "home"), USERPROFILE=os.path.join(tmp, "home"))  # 진짜 ~/Beot를 건드리지 않는다
os.makedirs(os.environ["HOME"])
os.makedirs(os.path.join(tmp, "data"))

import uvicorn

from beot import join, server
from _human import human

g = server.git
g.ensure_base()
tok_o = server.room.init("alice")
me_o = server.room.auth(tok_o)
me_h, tok_h = human(server.room, "alice", token=True)  # 사람 전용 동작은 사람 세션으로
server.room.room_limits_set(me_h, first_gate=0)  # S17a (g) 1차 관문은 test_review_first가 본다: 여기서는 1차 없이 승인한다


def check(name, ok):
    server.room._fail.clear()
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


cfg = uvicorn.Config(server.Bearer(server.mcp.streamable_http_app()), host="127.0.0.1", port=PORT, log_level="warning")
srv = uvicorn.Server(cfg)
threading.Thread(target=srv.run, daemon=True).start()
for _ in range(100):
    try:
        socket.create_connection(("127.0.0.1", PORT), timeout=0.2).close()
        break
    except OSError:
        time.sleep(0.1)


def http(method, path, tok=None, body=None, basic=None):
    h = {"User-Agent": "t"}
    if tok:
        h["Authorization"] = "Bearer " + tok
    if basic:
        h["Authorization"] = "Basic " + base64.b64encode(basic.encode()).decode()
    req = urllib.request.Request(URL + path, data=body, method=method, headers=h)
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


# --- 인증 ---
check("git 경로는 인증 없으면 401", http("GET", "/git/room/origin.git/info/refs?service=git-upload-pack")[0] == 401)
check("프로젝트(Bearer) 토큰으로는 git 경로를 못 연다", http("GET", "/git/room/origin.git/info/refs?service=git-upload-pack", tok=tok_o)[0] == 401)
check("git 경로는 허용 목록 밖(work 폴더 등)을 404로 막는다", http("GET", "/git/room/work/.git/config", basic="x:y")[0] == 404)


def invite(name):
    out = server.member_add(me_h, name)
    inv = join.redeem(URL, out["code"], name + "-first-1")
    return inv


inv_b, inv_c = invite("bob"), invite("carol")
check("초대 정보에 provider=local과 git 토큰", inv_b["git_provider"] == "local" and inv_b["git_token"] and inv_b["git_url"] == URL + "/git")
check("git 토큰은 해시만 저장된다", inv_b["git_token"] not in Path(g.state_path).read_text(encoding="utf-8"))
check("잘못된 git 토큰은 401", http("GET", "/git/room/origin.git/info/refs?service=git-upload-pack", basic="bob:nope")[0] == 401)
check("올바른 git 토큰은 200", http("GET", "/git/room/origin.git/info/refs?service=git-upload-pack", basic=f"bob:{inv_b['git_token']}")[0] == 200)

# --- 리더가 파일을 올린다 ---
check("리더 파일 올리기", http("POST", "/api/files?path=docs/a.txt", tok_h, "안녕\n".encode())[0] == 200)
check("리더 파일 목록", [f["path"] for f in __import__("json").loads(http("GET", "/api/files", tok_o)[1])["files"]] == ["docs/a.txt"])
check("팀원은 파일 목록을 본다", [f["path"] for f in __import__("json").loads(http("GET", "/api/files", inv_b["room_token"])[1])["files"]] == ["docs/a.txt"])
check("팀원은 파일을 올리거나 지우지 못한다", http("POST", "/api/files?path=x.txt", inv_b["room_token"], b"x")[0] in (401, 403)
      and http("DELETE", "/api/files?path=docs/a.txt", inv_b["room_token"])[0] in (401, 403))
check("내려받기(리더)는 내용 그대로", http("GET", "/api/files/raw?path=docs/a.txt", tok_o)[1] == "안녕\n".encode())
# --- 문서함: 팀원은 문서함/<내 이름>/ 아래만 승인 없이 올린다 ---
tok_b, tok_c = inv_b["room_token"], inv_c["room_token"]
check("팀원은 자기 문서함에 올린다", http("POST", "/api/files?path=" + "%EB%AC%B8%EC%84%9C%ED%95%A8/bob/memo.md", tok_b, b"hi")[0] == 200)
check("팀원이 올린 파일이 목록·내려받기에 보인다", "문서함/bob/memo.md" in [f["path"] for f in __import__("json").loads(http("GET", "/api/files", tok_c)[1])["files"]]
      and http("GET", "/api/files/raw?path=" + "%EB%AC%B8%EC%84%9C%ED%95%A8/bob/memo.md", tok_c)[1] == b"hi")
check("팀원은 남의 문서함에 못 올린다", http("POST", "/api/files?path=" + "%EB%AC%B8%EC%84%9C%ED%95%A8/carol/x.md", tok_b, b"x")[0] == 403)
check("팀원은 문서함 밖에 못 올린다", http("POST", "/api/files?path=docs/b.md", tok_b, b"x")[0] == 403 and http("POST", "/api/files?path=" + "%EB%AC%B8%EC%84%9C%ED%95%A8/x.md", tok_b, b"x")[0] == 403)
check("팀원은 보호 파일(CLAUDE.md·.mcp.json)을 문서함에도 못 올린다", http("POST", "/api/files?path=" + "%EB%AC%B8%EC%84%9C%ED%95%A8/bob/CLAUDE.md", tok_b, b"x")[0] == 403
      and http("POST", "/api/files?path=" + "%EB%AC%B8%EC%84%9C%ED%95%A8/bob/.claude/a.md", tok_b, b"x")[0] == 403)
check("문서함 경로에 ..은 400", http("POST", "/api/files?path=" + "%EB%AC%B8%EC%84%9C%ED%95%A8/bob/../carol/x.md", tok_b, b"x")[0] == 400)
check("팀원은 남의 파일을 못 지우고 자기 파일은 지운다", http("DELETE", "/api/files?path=docs/a.txt", tok_b)[0] == 403
      and http("DELETE", "/api/files?path=" + "%EB%AC%B8%EC%84%9C%ED%95%A8/bob/memo.md", tok_b)[0] == 200)
# 에이전트용 MCP 도구 docbox_put (가짜 요청 문맥으로 직접 부른다)
from types import SimpleNamespace as NS


def ctx_of(tok):
    return NS(request_context=NS(request=NS(headers={"authorization": "Bearer " + tok}, client=NS(host="127.0.0.1"))))


r = server.docbox_put(ctx_of(tok_b), "정리/요약.md", "# 요약")
check("MCP docbox_put: 내 문서함에 올린다", r["saved"] == "문서함/bob/정리/요약.md" and http("GET", "/api/files/raw?path=" + "%EB%AC%B8%EC%84%9C%ED%95%A8/bob/%EC%A0%95%EB%A6%AC/%EC%9A%94%EC%95%BD.md", tok_c)[1] == "# 요약".encode())


def raises(fn):
    try:
        fn()
    except ValueError:
        return True
    return False


check("MCP docbox_put: 남의 폴더(..)·보호 파일은 거부", raises(lambda: server.docbox_put(ctx_of(tok_b), "../carol/x.md", "x")) and raises(lambda: server.docbox_put(ctx_of(tok_b), "CLAUDE.md", "x")))
http("DELETE", "/api/files?path=" + "%EB%AC%B8%EC%84%9C%ED%95%A8/bob/%EC%A0%95%EB%A6%AC/%EC%9A%94%EC%95%BD.md", tok_b)
server.DOCBOX_MAX = 10
check("문서함 용량 한도를 넘으면 400", http("POST", "/api/files?path=" + "%EB%AC%B8%EC%84%9C%ED%95%A8/bob/big.md", tok_b, b"0" * 11)[0] == 400)
server.DOCBOX_MAX = 200 * 1024 * 1024
check("리더는 어디든 쓰고 지울 수 있다", http("POST", "/api/files?path=" + "%EB%AC%B8%EC%84%9C%ED%95%A8/carol/o.md", tok_h, b"x")[0] == 200
      and http("DELETE", "/api/files?path=" + "%EB%AC%B8%EC%84%9C%ED%95%A8/carol/o.md", tok_h)[0] == 200)
check("내려받기(팀원)도 된다", http("GET", "/api/files/raw?path=docs/a.txt", inv_b["room_token"])[1] == "안녕\n".encode())
check("없는 파일·경로 ..은 400", http("GET", "/api/files/raw?path=none.txt", tok_o)[0] == 400 and http("GET", "/api/files/raw?path=../x", tok_o)[0] == 400)
check("로그인 없이는 내려받지 못한다", http("GET", "/api/files/raw?path=docs/a.txt", "")[0] in (401, 403))
check("경로에 ..은 거부", http("POST", "/api/files?path=../x.txt", tok_h, b"x")[0] == 400)
check(".env 이름은 거부", http("POST", "/api/files?path=.env", tok_h, b"x")[0] == 400)
check("50MB 초과 올리기는 413", http("POST", "/api/files?path=big.bin", tok_h, b"0" * (50 * 1024 * 1024 + 1))[0] == 413)
check("리더 파일 지우기와 목록", http("POST", "/api/files?path=tmp.txt", tok_h, b"1")[0] == 200
      and http("DELETE", "/api/files?path=tmp.txt", tok_h)[0] == 200
      and [f["path"] for f in __import__("json").loads(http("GET", "/api/files", tok_o)[1])["files"]] == ["docs/a.txt"])

# --- 팀원 bob: join(clone) ---
dest = Path(tmp) / "bob" / "proj"
res = join.join(inv_b, dest)
check("join이 http로 clone했다(리더가 올린 파일이 있다)", (dest / "docs" / "a.txt").read_text(encoding="utf-8").strip() == "안녕")
check("pre-push 훅이 깔렸다", (dest / ".git" / "hooks" / "pre-push").exists())

tid = server.room.task_create(me_h, "첫 일")["id"]
st = join.start_task(dest, tid)
wt, branch = Path(st["path"]), st["branch"]
check("가지 이름은 member/bob/…", branch.startswith("member/bob/"))
_plain = [str(p) for root_ in (dest, wt) for p in root_.rglob("*") if p.is_file() and "objects" not in p.parts
          and inv_b["room_token"] in p.read_text(encoding="utf-8", errors="replace")]
check("토큰 대리(설계 S17b-T): 작업 폴더 · .git/beot · template · 일 worktree 어디에도 프로젝트 토큰 평문이 없다", not _plain and (wt / ".mcp.json").is_file())
check("일 worktree의 .mcp.json은 대리 주소", "127.0.0.1:47811/r/" in (wt / ".mcp.json").read_text(encoding="utf-8")
      and "room_token" not in st["inv"] and st["inv"]["proxy_key"].startswith("bp_"))
check("벗 자신(load_local)은 저장소의 프로젝트 토큰을 쓴다", join.load_local(dest)[1] == inv_b["room_token"])


def push(refspec, cwd=wt, extra=()):
    return subprocess.run(["git", "push", *extra, "origin", refspec], cwd=cwd, capture_output=True, text=True, encoding="utf-8", env=join.net_env())  # 빈 GIT_ASKPASS 환경에서도(C5)


def commit(text, name="b.txt", cwd=wt):
    (cwd / name).write_text(text, encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=cwd, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "x"], cwd=cwd, check=True)


commit("작업\n")
r = push(f"HEAD:refs/heads/{branch}")
check("내 가지 push 허용", r.returncode == 0)
r = push("HEAD:refs/heads/main")
check("main push 거부(훅 메시지가 클라이언트에 보인다)", r.returncode != 0 and "member/bob/" in r.stderr)
check("원본 main은 그대로", g.branch_sha("main") == subprocess.run(["git", "rev-parse", "main"], cwd=g.origin, capture_output=True, text=True).stdout.strip()
      and not (subprocess.run(["git", "cat-file", "-e", "main:b.txt"], cwd=g.origin).returncode == 0))
r = push("HEAD:refs/heads/member/carol/x")
check("다른 팀원의 가지 push 거부", r.returncode != 0 and g.branch_sha("member/carol/x") is None)
r = push("HEAD:refs/tags/v1")
check("태그 push 거부", r.returncode != 0)
big = wt / "big.bin"
big.write_bytes(os.urandom(51 * 1024 * 1024))  # 압축되지 않는 51MB
subprocess.run(["git", "add", "-A"], cwd=wt, check=True)
subprocess.run(["git", "commit", "-q", "-m", "big"], cwd=wt, check=True)
r = push(f"HEAD:refs/heads/{branch}", extra=("--no-verify",))  # 클라이언트 훅을 건너뛰어도 서버가 막아야 한다
check("서버가 50MB 초과 파일 push를 거부(--no-verify)", r.returncode != 0 and "50MB" in r.stderr)
r = push(f"HEAD:refs/heads/{branch}")
check("클라이언트 pre-push 훅도 50MB 초과를 막는다", r.returncode != 0 and "50MB" in r.stderr)
subprocess.run(["git", "reset", "-q", "--hard", "HEAD~1"], cwd=wt, check=True)

# --- [완료]: 비밀 파일 이름은 막고, 정상이면 제출 ---
(wt / ".env").write_text("A=1\n")
try:
    join.finish_task(dest, tid, "요약")
    blocked = False
except SystemExit as e:
    blocked = ".env" in str(e)
check("[완료]는 .env가 들어 있으면 pre-push 훅이 막는다", blocked)
subprocess.run(["git", "reset", "-q", "--hard", "HEAD~1"], cwd=wt, check=True)  # finish_task가 만든 .env 커밋을 되돌린다(사용자도 같은 방법으로 고친다)
(wt / "c.txt").write_text("끝\n", encoding="utf-8")
sub = join.finish_task(dest, tid, "요약")
check("[완료] 제출: 프로젝트가 제출 기록(PR 번호)을 만든다", sub["state"] == "submitted" and sub["pr"] == 1
      and any(t["state"] == "submitted" for t in server.room.my_tasks(server.room.auth(inv_b["room_token"]))))
with server.room._db() as db:
    sub_sha = server.room._task(db, tid)["sha"]
check("제출 파일 목록", sorted(g.pr_files(1, sub_sha)) == ["b.txt", "c.txt"])
st_f, body_f = http("GET", f"/api/review/files?task={tid}", tok_o)
check("앱 [파일] 탭용: 리더는 검토 대기 제출의 바뀐 파일을 본다", st_f == 200 and sorted(__import__("json").loads(body_f)["files"]) == ["b.txt", "c.txt"])
check("앱 [파일] 탭용: 팀원은 못 본다·없는 일은 400", http("GET", f"/api/review/files?task={tid}", inv_b["room_token"])[0] in (401, 403) and http("GET", "/api/review/files?task=999", tok_o)[0] == 400)

# --- 리더 승인 → 병합 → 팀원 사본에서 pull ---
server.room.review_decide(me_h, tid, True)
check("병합됨", g.pr_merged(1))
subprocess.run(["git", "pull", "-q", "origin", "main"], cwd=dest, check=True, env=join.net_env())
check("팀원 사본에서 pull하면 병합된 파일이 보인다", (dest / "c.txt").exists() and (dest / "docs" / "a.txt").exists())

# --- M6 묶음 6: 파일 탭의 계획 파일(4.2) ---
from urllib.parse import quote  # noqa: E402
PP = "/api/files?path=" + quote("벗/계획서.md")
check("옮기지 않은 프로젝트: 계획 파일 올리기는 400", http("POST", PP, tok_h, "# p\n".encode())[0] == 400)


def note_of(path, tok=tok_h):
    st, body = http("POST", "/api/files?path=" + quote(path), tok, b"# p\n")
    return __import__("json").loads(body).get("note", "") if st == 200 else f"오류 {st}"


check("옛 프로젝트: 맨 위 계획서.md는 저장되지만 반영되지 않는 이유를 돌려준다", "옛 프로젝트" in note_of("계획서.md") and "옛 프로젝트" in note_of("벗/PLAN.md"))
check("계획 파일이 아닌 이름에는 이유가 없다", note_of("docs/메모.md") == "")
server.room.plan_migrate(me_h)
check("옮긴 프로젝트: 벗/ 밖의 지시서.md · plan.md는 제자리를 알린다", "벗/지시서.md 경로가 아니라" in note_of("docs/지시서.md") and "벗/PLAN.md 경로가 아니라" in note_of("plan.md"))
check("옮긴 프로젝트: 벗/PLAN.md는 초안 승인이 필요함을 알리고, 벗/작업문서.md는 이유가 없다", "초안" in note_of("벗/PLAN.md") and note_of("벗/작업문서.md") == "")
check("팀원 문서함의 지시서.md는 반영되지 않음을 알린다", "문서함의 계획 파일" in note_of("문서함/bob/지시서.md", tok_b))
head = g.branch_sha("main")
st, body = http("POST", PP, tok_h, "# p\n- [m1] 첫 일 | 담당: bob\n- [m2] 둘째 | 선행: m1\n".encode())
made = {t["title"]: t for t in server.room.task_list(me_o)}
check("옮긴 프로젝트: 리더의 계획서 올리기 → 검사 통과 → main · 일 목록 갱신(응답에 4수)", st == 200 and b'"new": 2' in body.replace(b'"new":2', b'"new": 2')
      and made["첫 일"]["assignee"] == "bob" and made["둘째"]["state"] == "open")
head = g.branch_sha("main")
check("M6-5: 오류 계획서(없는 멤버)는 400이고 main이 그대로다", http("POST", PP, tok_h, "# p\n- [m1] 첫 일 | 담당: nobody\n".encode())[0] == 400 and g.branch_sha("main") == head)
check("M6-9: 팀원 · 리더 프로젝트 토큰의 계획 파일 올리기는 403", http("POST", PP, tok_b, b"x")[0] == 403 and http("POST", PP, tok_o, b"x")[0] == 403)
check("M6-9: 팀원의 docbox_put도 계획 파일 경로에 닿지 않는다(문서함 아래로만)", raises(lambda: server.docbox_put(ctx_of(tok_b), "../../벗/계획서.md", "x")))
check("⑧ 옮긴 프로젝트에서 맨 위(벗/ 밖)의 계획서.md 올리기는 400", http("POST", "/api/files?path=" + quote("계획서.md"), tok_h, b"# p\n")[0] == 400
      and http("POST", "/api/files?path=" + quote("docs/계획서.md"), tok_h, b"# p\n")[0] == 400)
pt = server.room.plan_prompt(me_h)["text"]
st, body = http("POST", PP, tok_h, pt[pt.index("# 계획서: 쇼핑몰"):].encode())
check("④ 첫 계획 왕복(로컬): 프롬프트의 예시를 파일 탭으로 올리면 일이 생기고 담당이 멤버 이름이다", st == 200
      and {t["title"]: t for t in server.room.task_list(me_o)}["기획서 쓰기"]["assignee"] == "bob")
check("계획 파일 지우기는 400(리더도)", http("DELETE", PP, tok_h)[0] == 400 and g.read_file("벗/계획서.md") is not None)

# --- 폴더 지우기: 그 아래 파일을 커밋 1개로 지운다 ---
D = "/api/files?dir="
names = lambda: [f["path"] for f in __import__("json").loads(http("GET", "/api/files", tok_o)[1])["files"]]  # noqa: E731
for p in ("old/a.txt", "old/sub/b.txt", "older/c.txt", "keep/CLAUDE.md"):
    http("POST", "/api/files?path=" + p, tok_h, b"x")
n0 = g._git("rev-list", "--count", "refs/heads/main").stdout.strip()
st, body = http("DELETE", D + "old", tok_h)
check("폴더 지우기(리더): 그 아래만 지우고 이름이 비슷한 폴더는 남긴다", st == 200 and not any(p.startswith("old/") for p in names()) and "older/c.txt" in names()
      and sorted(__import__("json").loads(body)["files"]) == ["old/a.txt", "old/sub/b.txt"])
check("폴더 지우기는 커밋 1개", int(g._git("rev-list", "--count", "refs/heads/main").stdout) == int(n0) + 1)
st, body = http("DELETE", D + "keep", tok_h)
check("보호 파일이 든 폴더는 400과 이유, 아무것도 안 지운다", st == 400 and "CLAUDE.md" in body.decode() and "keep/CLAUDE.md" in names())
check("계획 파일이 든 폴더(벗)는 400", http("DELETE", D + quote("벗"), tok_h)[0] == 400 and g.read_file("벗/계획서.md") is not None)
check("없는 폴더 · .. 은 400", http("DELETE", D + "none", tok_h)[0] == 400 and http("DELETE", D + "old/..", tok_h)[0] == 400)
for p in ("메모/a.md", "메모/b.md"):
    http("POST", "/api/files?path=" + quote("문서함/bob/" + p), tok_b, b"x")
check("팀원은 남의 폴더를 못 지운다", http("DELETE", D + "older", tok_b)[0] == 403 and "older/c.txt" in names())
check("팀원은 자기 문서함의 폴더를 지운다", http("DELETE", D + quote("문서함/bob/메모"), tok_b)[0] == 200 and not any(p.startswith("문서함/bob/메모/") for p in names()))

# --- 내보내면 git도 막힌다 ---
server.room.revoke("bob")
check("폐기한 팀원의 git 토큰은 401", http("GET", "/git/room/origin.git/info/refs?service=git-upload-pack", basic=f"bob:{inv_b['git_token']}")[0] == 401)

srv.should_exit = True
print("ALL PASS")
