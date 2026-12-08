"""에이전트용 파일·작업 MCP 도구와 `beot file` 명령 검사(진짜 uvicorn·진짜 git). 실행: python test_agent_tools.py"""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)
from _human import human
import contextlib
import io
import json
import os
import socket
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace as NS

tmp = tempfile.mkdtemp()
with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    PORT = s.getsockname()[1]
URL = f"http://127.0.0.1:{PORT}"
os.environ.update(ROOM_DB=os.path.join(tmp, "data", "room.db"), ROOM_GIT="local", ROOM_PUBLIC_URL=URL,
                  HOME=os.path.join(tmp, "home"), USERPROFILE=os.path.join(tmp, "home"))
os.makedirs(os.environ["HOME"])
os.makedirs(os.path.join(tmp, "data"))

import uvicorn

from beot import file as beot_file
from beot import join, server

server.git.ensure_base()
tok_o = server.room.init("alice")
me_o, tok_h = human(server.room, "alice", token=True)  # 사람 전용 동작(멤버 초대·일 만들기)은 사람 세션으로
srv = uvicorn.Server(uvicorn.Config(server.Bearer(server.mcp.streamable_http_app()), host="127.0.0.1", port=PORT, log_level="warning"))
threading.Thread(target=srv.run, daemon=True).start()
for _ in range(100):
    try:
        socket.create_connection(("127.0.0.1", PORT), timeout=0.2).close()
        break
    except OSError:
        time.sleep(0.1)


def check(name, ok):
    server.room._fail.clear()
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


def ctx_of(tok):
    return NS(request_context=NS(request=NS(headers={"authorization": "Bearer " + tok}, client=NS(host="127.0.0.1"))))


def raises(f):
    try:
        f()
    except ValueError:
        return True
    return False


tok_b = join.redeem(URL, server.member_add(me_o, "bob")["code"], "bob-first-1")["room_token"]
O, B, H = ctx_of(tok_o), ctx_of(tok_b), ctx_of(tok_h)  # H: 사람 세션


def workdir(name, tok):
    d = Path(tmp) / name
    t = d / ".git" / "beot"
    t.mkdir(parents=True)
    (t / "room.json").write_text(json.dumps({"room_url": URL, "name": name}), encoding="utf-8")
    (t / "env.sh").write_text(f"export ROOM_TOKEN='{tok}'\n", encoding="utf-8")
    return d


def cli(d, *args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = beot_file.main(["--room", str(d), *args])
    return rc, out.getvalue(), err.getvalue()


# --- 파일: beot file ---
bob = workdir("bob", tok_b)
img = Path(tmp) / "pic.bin"
img.write_bytes(bytes(range(256)) * 40)  # 글이 아닌 바이트
rc, out, _ = cli(bob, "put", str(img))
check("beot file put: 바이너리를 내 문서함에 올린다", rc == 0 and "문서함/bob/pic.bin" in out)
dst = Path(tmp) / "got.bin"
check("beot file get: 내려받은 바이트가 같다", cli(bob, "get", "문서함/bob/pic.bin", "--to", str(dst))[0] == 0 and dst.read_bytes() == img.read_bytes())
_hook = Path(tmp) / ".git" / "hooks" / "pre-commit"
check("beot file get: .git 안에는 저장하지 않는다(M0b 검토)", cli(bob, "get", "문서함/bob/pic.bin", "--to", str(_hook))[0] == 1 and not _hook.exists())
try:
    cli(bob, "get", "문서함/bob/pic.bin", "--t", str(Path(tmp) / "abbr.bin"))
    _abbr = False
except SystemExit:
    _abbr = True
check("beot file get: --to의 줄임(--t)은 받지 않는다(M0b 검토)", _abbr and not (Path(tmp) / "abbr.bin").exists())
check("beot file ls: 올린 파일이 보인다", "문서함/bob/pic.bin" in cli(bob, "ls")[1])
rc, _, err = cli(bob, "put", str(img), "--as", "docs/x.bin")
check("beot file put: 팀원이 문서함 밖에 올리면 거부(권한 오류 문장)", rc == 1 and "권한" in err)
check("beot file: 비밀값이 출력에 없다", tok_b not in cli(bob, "ls")[1] + err)
check("beot file rm: 내 파일을 지운다", cli(bob, "rm", "문서함/bob/pic.bin")[0] == 0 and "pic.bin" not in cli(bob, "ls")[1])
check("beot file put: .env 같은 비밀 파일 이름은 거부", cli(bob, "put", str((Path(tmp) / ".env").write_text("x") and Path(tmp) / ".env"))[0] == 1)

# --- 파일: MCP 도구 ---
server.docbox_put(B, "메모.md", "# 메모\n내용")
check("files_list: 팀원이 목록을 본다", any(f["path"] == "문서함/bob/메모.md" for f in server.files_list(B)))
check("file_read: 글 파일을 읽는다", server.file_read(O, "문서함/bob/메모.md")["content"] == "# 메모\n내용")
cli(bob, "put", str(img))
check("file_read: 글이 아닌 파일은 beot file get 안내와 함께 거부", raises(lambda: server.file_read(B, "문서함/bob/pic.bin")))
server.git.put_file("문서함/bob/big.txt", b"a" * (256 * 1024 + 1))
check("file_read: 256KB 초과는 거부", raises(lambda: server.file_read(B, "문서함/bob/big.txt")))
server.git.put_file("docs/a.txt", b"x")
check("file_delete: 팀원은 남의 파일·문서함 밖을 못 지운다", raises(lambda: server.file_delete(B, "docs/a.txt")))
check("file_delete: 팀원이 내 파일을 지운다", server.file_delete(B, "문서함/bob/메모.md")["deleted"] == "문서함/bob/메모.md")
check("file_delete: 프로젝트 토큰(리더)은 문서함 밖을 못 지우고, 사람 세션의 리더는 어디든 지운다", raises(lambda: server.file_delete(O, "docs/a.txt"))
      and server.file_delete(H, "docs/a.txt")["deleted"] == "docs/a.txt")
check("잘못된 토큰은 파일 도구에서 거부", raises(lambda: server.files_list(ctx_of("nope"))))

# --- 작업 도구: 리더 전용은 팀원이 거부당한다 ---
import asyncio
GONE = {"review_decide", "member_review", "doc_update", "task_create", "task_edit", "task_due", "task_depend", "task_delete", "plan_import", "channel_delete"}
check("M0a-5: 사람 전용 MCP 도구 10개가 list_tools에 없다", not GONE & {t.name for t in asyncio.run(server.mcp.list_tools())})
server.room.task_create(me_o, "첫 일")
tid = server.task_list(O)[0]["id"]
check("task_thread: 팀원도 본다", isinstance(server.task_thread(B, tid), (list, dict)))
check("A3: MCP 도구 이름에 milestone이 없다", not any("milestone" in t.name for t in asyncio.run(server.mcp.list_tools())))
server.channel_create(O, "잡담")
check("channel: 팀원은 만들기 거부, 사람은 지운다", raises(lambda: server.channel_create(B, "x")) and server.room.channel_delete(me_o, "잡담") is not None)
check("activity: 팀원도 본다", isinstance(server.activity(B, 5), list))
check("M6-13 ②: 옛 계획 도구와 doc_update가 도구 목록에 없다", not {"plan_list", "plan_preview", "plan_import", "doc_update"} & {t.name for t in asyncio.run(server.mcp.list_tools())})
check("task_delete: 사람은 지운다", server.room.task_delete(me_o, tid) is not None)
check("K17-2: plan_prompt 도구가 있고 팀원은 거부, 리더는 받는다", "plan_prompt" in {t.name for t in asyncio.run(server.mcp.list_tools())}
      and raises(lambda: server.plan_prompt(B)) and "형식 규칙" in server.plan_prompt(O)["text"])
check("M6: plan_propose 도구가 있고 옮기지 않은 프로젝트에서는 거부", "plan_propose" in {t.name for t in asyncio.run(server.mcp.list_tools())}
      and raises(lambda: server.plan_propose(B, "member/bob/p", "계획")))
print("모두 통과")
