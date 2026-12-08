"""M3 묶음 6 (M3-3, B3) + MCP Option A: 역할·토큰별 최소 권한 도구 목록. 실행: python test_member_tools.py"""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)
import asyncio
import json
import os
import tempfile
from types import SimpleNamespace as NS

tmp = tempfile.mkdtemp()
os.environ.update(ROOM_DB=os.path.join(tmp, "data", "room.db"), ROOM_GIT="local", ROOM_PUBLIC_URL="http://127.0.0.1:9",
                  HOME=os.path.join(tmp, "home"), USERPROFILE=os.path.join(tmp, "home"))  # 진짜 ~/Beot를 건드리지 않는다
os.makedirs(os.environ["HOME"])
os.makedirs(os.path.join(tmp, "data"))

from mcp import types as mcp_types
from mcp.server.lowlevel.server import request_ctx
from starlette.testclient import TestClient

from _human import human
from beot import server

room = server.room
tok_o = room.init("alice")
O = human(room, "alice")
tok_ra = room.agent_token_create(O)["token"]
tok_sc_docs = room.section_token_create(O, "docs", mode="docs")["token"]
tok_sc_rep = room.section_token_create(O, "rep", mode="report")["token"]
tok_b, tok_c, tok_v = room.admin_add("bob", "member"), room.admin_add("carol", "member"), room.admin_add("dave", "viewer")
room.member_set_review(O, "carol", True)
low = server.mcp._mcp_server
ALL = {t.name for t in asyncio.run(server.mcp.list_tools())}


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


def listed(tok):
    """MCP tools/list를 그 토큰의 요청으로 부른다(저수준 처리기, HTTP 없이)."""
    req = NS(headers={"authorization": f"Bearer {tok}"}, client=NS(host="127.0.0.1"))
    mark = request_ctx.set(NS(request=req))
    try:
        res = asyncio.run(low.request_handlers[mcp_types.ListToolsRequest](mcp_types.ListToolsRequest(method="tools/list")))
    finally:
        request_ctx.reset(mark)
    return {t.name for t in res.root.tools}


check("표의 도구는 모두 등록된 도구다", (server.MEMBER_TOOLS | server.REVIEW_TOOLS | server.VIEWER_TOOLS | server.SECTION_TOOLS["docs"]) <= ALL)
check("① 팀원 토큰의 목록 = 표", listed(tok_b) == server.MEMBER_TOOLS)
check("① 팀원에게 task_assign · members_list · file_delete가 보이지 않는다", not {"task_assign", "members_list", "file_delete"} & listed(tok_b))
check("② 검토 권한이 있는 팀원은 표 + review_list · review_diff", listed(tok_c) == server.MEMBER_TOOLS | server.REVIEW_TOOLS)
check("③ helper 모드에서 리더 에이전트·프로젝트 토큰은 review_final을 숨긴다",
      listed(tok_ra) == ALL - {"review_final"} and listed(tok_o) == ALL - {"review_final"})
room.review_settings_set(O, agent="orca")
check("③-b orca 모드에서 리더 에이전트·프로젝트 토큰은 review_final 포함 전체다",
      listed(tok_ra) == ALL and listed(tok_o) == ALL)
room.review_settings_set(O, agent="helper")
check("④ 추가 폴더 토큰은 모드별 최소 권한 집합(report 6개 / docs 7개)",
      listed(tok_sc_rep) == server.SECTION_TOOLS["report"] and listed(tok_sc_docs) == server.SECTION_TOOLS["docs"])
check("④-b 관람자(viewer)는 읽기 전용 11개 도구만 보인다",
      listed(tok_v) == server.VIEWER_TOOLS and len(server.VIEWER_TOOLS) == 11)
listed(tok_b)
check("⑤ 팀원이 목록을 받은 뒤에도 서버의 도구 캐시는 전체다(출력 검증 유지)", set(low._tool_cache) == ALL)


def http_listed(c, tok):
    """실제 streamable HTTP 앱(Bearer 미들웨어 포함)으로 tools/list를 부른다."""
    r = c.post("/mcp", headers={"Authorization": f"Bearer {tok}", "Accept": "application/json, text/event-stream",
                                "Content-Type": "application/json"}, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    body = r.text
    data = next(json.loads(ln[5:]) for ln in body.splitlines() if ln.startswith("data:")) if "data:" in body else r.json()
    return {t["name"] for t in data["result"]["tools"]}


with TestClient(server.Bearer(server.mcp.streamable_http_app()), base_url="http://127.0.0.1") as _c:  # 세션 관리자는 한 번만 켤 수 있다
    check("HTTP 경로: 팀원 · 관람자 · 추가폴더 · 리더(helper) 최소 권한",
          http_listed(_c, tok_b) == server.MEMBER_TOOLS
          and http_listed(_c, tok_v) == server.VIEWER_TOOLS
          and http_listed(_c, tok_sc_docs) == server.SECTION_TOOLS["docs"]
          and http_listed(_c, tok_ra) == ALL - {"review_final"})
try:
    listed("bad-token")
    raise SystemExit("FAIL 틀린 토큰은 오류여야 한다")
except ValueError:
    print("PASS 틀린 토큰은 오류")
print("OK: 최소 권한 도구 숨김")
