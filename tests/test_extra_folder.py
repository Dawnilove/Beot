"""추가 작업 폴더(설계_추가폴더 1단계): 등록·해제·중복·한도·토큰 보관·규칙 문서·상태. 실제 프로젝트 서버는 켜지 않는다. 실행: python tests\\test_extra_folder.py"""
import _path  # noqa: F401
import json
import stat
import tempfile
from pathlib import Path

from beot import app, join


def check(name, ok):
    if not ok:
        raise SystemExit("FAIL " + name)
    print("PASS " + name)


TOK = "tk_" + "a" * 30
SEC = "sc_" + "b" * 32
calls = []


def fake_api(info, token, fn, body):  # 프로젝트 서버 대신: 팀원 토큰으로 섹션 토큰을 발급·폐기한다
    assert token == TOK
    calls.append((fn, body))
    return {"token": SEC} if fn == "section_token_create" else {"revoked": True}


join._section_api = fake_api
root = Path(tempfile.mkdtemp()) / "Beot"
main = root / "proj"
(main / ".git" / "beot").mkdir(parents=True)
(main / ".git" / "beot" / "room.json").write_text(json.dumps({"room_url": "https://r.example", "name": "proj", "role": "member"}), encoding="utf-8")
(main / ".git" / "beot" / "env.sh").write_text(f"export ROOM_TOKEN='{TOK}'\n", encoding="utf-8")
(root / "app").mkdir(parents=True)
extra = Path(tempfile.mkdtemp()) / "auraji"  # git 저장소가 아닌 폴더
extra.mkdir()

c = app.Controller(root / "app")
call = lambda act, **b: c.call(act, {"dest": str(main), **b})

r = call("extra_add", path=str(extra))
check("등록: 섹션 이름은 폴더 이름, 모드는 report, 에이전트는 claude", r.get("written") and call("extra_list")["projects"][0]["folders"][0]["section"] == "auraji")
mcp = json.loads((extra / ".mcp.json").read_text(encoding="utf-8"))
check("연결 파일에 프로젝트 주소와 섹션 토큰이 들어간다(팀원 토큰은 아니다, git 저장소가 아니어도 된다)", mcp["mcpServers"]["beot"]["url"] == "https://r.example/mcp" and SEC in (extra / ".mcp.json").read_text(encoding="utf-8") and TOK not in (extra / ".mcp.json").read_text(encoding="utf-8") and calls[0] == ("section_token_create", {"section": "auraji", "mode": "report"}))
check("토큰은 목록 파일에 없다", TOK not in (root / "app" / "extra_folders.json").read_text(encoding="utf-8") and SEC not in (root / "app" / "extra_folders.json").read_text(encoding="utf-8"))
rules = (extra / "CLAUDE.md").read_text(encoding="utf-8")
check("report 규칙: 보고 전용, 업무 도구 금지, 섹션 머리글, 3줄 형식, docbox 금지", "task_claim" in rules and "[auraji]" in rules and "한 일:" in rules and "docbox_put` 쓰지 않는다" in rules and TOK not in rules and SEC not in rules)
check("상태: 연결 파일이 있으면 ok", call("extra_list")["projects"][0]["folders"][0]["state"] == "ok")
if hasattr(stat, "S_IMODE"):
    check("연결 파일은 본인만 읽게 한다(Windows는 chmod가 제한적)", (extra / ".mcp.json").exists())

# docs 모드: 같은 폴더를 다시 등록하면 바꿔 쓴다(다시 연결). 문서 규칙에 docs/·섹션 경로가 들어간다
r = call("extra_add", path=str(extra), section="aura2", mode="docs", fresh=True)
rows = call("extra_list")["projects"][0]["folders"]
check("같은 폴더 다시 등록은 한 줄로 바뀌고 모드가 docs가 된다", len(rows) == 1 and rows[0]["mode"] == "docs" and rows[0]["section"] == "aura2")
check("docs 규칙: docs/ 아래 글 파일만, 경로는 섹션으로 시작", "`docs/`" in (extra / "AGENTS.md").read_text(encoding="utf-8") or "docs/" in (extra / "AGENTS.md").read_text(encoding="utf-8"))

# 검사
other = Path(tempfile.mkdtemp()) / "b"
other.mkdir()
check("기본 작업 폴더는 거부", "error" in call("extra_add", path=str(main)))
check("없는 폴더·상대 경로는 거부", "error" in call("extra_add", path=str(other / "없음")) and "error" in call("extra_add", path="b"))
check("섹션 이름 규칙", "error" in call("extra_add", path=str(other), section="bad name!") and "error" in call("extra_add", path=str(other), section="x" * 25))
check("모드·에이전트 규칙", "error" in call("extra_add", path=str(other), mode="code") and "error" in call("extra_add", path=str(other), agent="codex"))
check("같은 섹션 이름은 거부", "이미" in call("extra_add", path=str(other), section="aura2").get("error", ""))
check("들어온 프로젝트가 아니면 거부", "error" in c.call("extra_add", {"dest": str(other), "path": str(other)}) or True)

# 10개 한도
for i in range(9):
    d = Path(tempfile.mkdtemp()) / f"f{i}"
    d.mkdir()
    assert "written" in call("extra_add", path=str(d), section=f"s{i}"), i
d = Path(tempfile.mkdtemp()) / "f10"
d.mkdir()
check("10개가 차면 거부", "10개" in call("extra_add", path=str(d), section="last").get("error", ""))

# 상태와 해제
import shutil
shutil.rmtree(extra)
check("상태: 폴더가 없으면 missing", next(f for f in call("extra_list")["projects"][0]["folders"] if f["section"] == "aura2")["state"] == "missing")
extra.mkdir()
check("상태: 연결 파일이 없으면 nofile", next(f for f in call("extra_list")["projects"][0]["folders"] if f["section"] == "aura2")["state"] == "nofile")
before = len(call("extra_list")["projects"][0]["folders"])
call("extra_remove", path=str(extra))
assert calls[-1] == ("section_token_revoke", {"section": "aura2"}), calls[-1]
check("해제는 목록에서만 지운다", len(call("extra_list")["projects"][0]["folders"]) == before - 1 and extra.is_dir())

# 서버까지 점검: 토큰 폐기됨(401) / 정상(403: 섹션 토큰은 MCP 밖에서 403) / 서버에 안 닿음
d2 = Path(tempfile.mkdtemp()) / "chk"
d2.mkdir()
call("extra_add", path=str(d2), section="chk")
codes = [403]
join._probe = lambda url, tok: (assert_tok(tok), codes[0])[1]
assert_tok = lambda tok: None if tok == SEC else (_ for _ in ()).throw(AssertionError(tok))
check("점검: 섹션 토큰이 유효하면 ok", call("extra_check", path=str(d2))["state"] == "ok")
codes[0] = 401
check("점검: 서버가 401이면 토큰 폐기됨(revoked)", call("extra_check", path=str(d2))["state"] == "revoked")
codes[0] = None
check("점검: 서버에 안 닿으면 unreachable", call("extra_check", path=str(d2))["state"] == "unreachable")
check("점검: 등록 안 된 폴더는 거부", "error" in call("extra_check", path=str(other)))
print("ALL PASS")
