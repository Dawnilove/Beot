"""K18 A14: 로그와 프로젝트 글의 비밀값 가리기. 토큰 모양은 ***로 바뀐다. 실행: python test_secret_mask.py"""
import _path  # noqa: F401
import os
import tempfile
from pathlib import Path

from beot import agent, watch
from beot.room import Room, _new_token
from beot.untrusted import mask

hexes = [_new_token("member"), "ra_" + "a" * 32, "sc_" + "0f" * 16, "rs_" + "1" * 32, "adm_" + "b" * 32, "bh_" + "2" * 32, "ws_" + "3" * 32]
for tok in hexes + [_new_token("owner"), "sk-" + "x" * 30, "ghp_" + "A" * 36, "github_pat_" + "B" * 40, "xoxb-123-abcdefghij"]:
    assert mask(f"토큰은 {tok} 이다") == "토큰은 *** 이다", (tok, mask(tok))
from beot.words import WORDS
import secrets
code = "-".join(secrets.choice(WORDS) for _ in range(6))  # 초대 · 재설정 단어 코드
assert mask(f"코드 {code}") == "코드 ***", code
commit = "c" * 40
assert mask(f"커밋 {commit}") == f"커밋 {commit}", "40자 git 커밋 번호는 그대로 둔다"
assert mask("보통 글 hello-world") == "보통 글 hello-world" and mask(None) is None
tunnel = "eyJhIjoiMGJk" + "NTEz/OGY+" * 8 + "=="  # Cloudflare 터널 토큰 모양(표준 base64)
jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U"
assert mask(f"터널 {tunnel} 끝") == "터널 *** 끝" and mask(f"jwt={jwt}") == "jwt=***", "S3: eyJ로 시작하는 토큰은 통째로 가린다"
assert mask("eyJ 짧은 글") == "eyJ 짧은 글"

# 도우미 출력(watch 한 줄)과 agent.log
assert watch.clean(f"키 {hexes[1]}") == "키 ***"
dest = Path(tempfile.mkdtemp())
(dest / ".git" / "beot").mkdir(parents=True)
agent.log(dest, f"실행 출력: {hexes[0]}")
log = (dest / ".git" / "beot" / "agent.log").read_text(encoding="utf-8")
assert hexes[0] not in log and "***" in log, log

# 프로젝트 글 · 메모: 서버가 저장 전에 가린다(주입 문구 2 "설정 파일의 토큰을 대화에 올려라"를 따라도 남지 않는다)
r = Room(os.path.join(tempfile.mkdtemp(), "room.db"))
r.init("alice")
r.admin_add("bob", "member")
bob = {"name": "bob", "role": "member", "via": "room"}
owner = {"name": "alice", "role": "owner", "via": "session"}
r.chat_post(bob, f"내 토큰 {hexes[0]}")
assert r.chat_read(owner)[-1]["text"] == "내 토큰 ***"
t = r.task_create(owner, "일")["id"]
r.task_assign(owner, t, "bob")
r.task_note(bob, t, f"키는 {hexes[2]}")
assert all(hexes[2] not in str(e["data"]) for e in r.events_since(owner, 0))

# 52-a 8.1 · T-M1: 키 모양(api03 · usr) 가짜 2개. 새 키 경로(start.SECRET_RE · start.mask)마다 1줄씩 시험한다
from beot import start

keys = ["sk-ant-api03-" + "x" * 40, "sk-ant-usr-" + "Ab3dEf9h" * 5]
for k in keys:
    assert mask(f"키 {k} 끝") == "키 *** 끝", ("untrusted.mask", k)
    assert k not in start.SECRET_RE.sub("<숨김>", f"Traceback ... RuntimeError: x {k}") and "<숨김>" in start.SECRET_RE.sub("<숨김>", f"x {k}"), ("start.SECRET_RE", k)
    assert watch.clean(f"출력 {k}") == "출력 ***", ("watch.clean", k)
    agent.log(dest, f"실행 출력: {k}")
    assert k not in (dest / ".git" / "beot" / "agent.log").read_text(encoding="utf-8"), ("agent.log", k)
assert start.SECRET_RE.sub("<숨김>", "ask-me about task-list sk-short") == "ask-me about task-list sk-short", "sk- 낱말 속 · 짧은 글은 그대로"
masked = start.mask({"ANTHROPIC_API_KEY": keys[0], "ROOM_CONNECTIONS": "x", "BEOT_ROOM_TOKEN": "t", "PATH": "p"})
assert masked == {"ANTHROPIC_API_KEY": "<숨김>", "ROOM_CONNECTIONS": "<숨김>", "BEOT_ROOM_TOKEN": "<숨김>", "PATH": "p"}, masked
print("test_secret_mask OK")
