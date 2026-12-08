"""화면용 JSON API 검사(서버 프로세스 없이). 실행: python test_api.py"""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)
import json
import os
import time
import tempfile

os.environ["ROOM_DB"] = os.path.join(tempfile.mkdtemp(), "room.db")  # server.py가 읽기 전에 정한다
import secrets
import socket
_s = socket.socket()
_s.bind(("127.0.0.1", 0))
CONN_URL = f"http://127.0.0.1:{_s.getsockname()[1]}/api"  # 닫힌 빈 포트: 접속 실패(502)
_s.close()
CONN_TOKEN = secrets.token_urlsafe(24)
os.environ["ROOM_CONNECTIONS"] = json.dumps({"fake": {"title": "가짜", "url": CONN_URL, "start": "loops", "token": CONN_TOKEN},
                                              "bad": {"url": "http://10.0.0.1:1", "start": "loops", "token": CONN_TOKEN}})

from starlette.testclient import TestClient

from beot.untrusted import unwrap
from beot import server
from _human import human
from _js import served_source, ui_source

tok_o = server.room.init("alice")
tok_b = server.room.admin_add("bob", "member")
tok_v = server.room.admin_add("dave", "viewer")
tok_oh, tok_bh, tok_vh = (human(server.room, n, token=True)[1] for n in ("alice", "bob", "dave"))  # 사람 전용 동작은 사람 세션으로 보낸다
c = TestClient(server.Bearer(server.mcp.streamable_http_app()))
H =lambda t: {"Authorization": f"Bearer {t}"}


def check(name, ok):
    server.room._fail.clear()  # 시험끼리 서로 영향을 주지 않게 접속 실패 횟수를 비운다(잠금 시험은 아래에서 따로 한다)
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


check("토큰 없이 state는 401", c.get("/api/state").status_code == 401)
server.PROJECT = "capstone-robot"
check("공개 정보(/api/info)는 토큰 없이 프로젝트 이름을 준다", c.get("/api/info").status_code == 200 and c.get("/api/info").json()["project"] == "capstone-robot")
server.PROJECT = ""
check("프로젝트 주소만(/)이나 /ui/로 열면 프로젝트 화면(/ui)으로 보낸다", all(c.get(p, follow_redirects=False).headers.get("location") == "/ui" for p in ("/", "/ui/")))
check("그 밖의 경로는 여전히 토큰이 필요하다", c.get("/mcp").status_code == 401 and c.get("/nope").status_code == 401)
check("틀린 토큰은 401", c.get("/api/state", headers=H("nope")).status_code == 401)

r = c.post("/api/call/task_create", headers=H(tok_oh), json={"title": "첫 일"})
check("리더가 일 만들기", r.status_code == 200 and r.json()["id"] == 1)
check("멤버의 일 만들기는 400(권한)", c.post("/api/call/task_create", headers=H(tok_bh), json={"title": "x"}).status_code == 400)
check("배정", c.post("/api/call/task_assign", headers=H(tok_oh), json={"task_id": 1, "member": "bob"}).status_code == 200)
_a = c.post("/api/call/agent_token_create", headers=H(tok_oh), json={}).json()["token"]
check("리더 에이전트 토큰: 팀원은 못 만들고, 만든 토큰은 리더로 API를 통과한다",
      c.post("/api/call/agent_token_create", headers=H(tok_bh), json={}).status_code == 400 and _a.startswith("ra_")
      and c.get("/api/state", headers=H(_a)).json()["me"]["role"] == "owner"
      and c.post("/api/call/agent_token_info", headers=H(tok_o), json={}).json()["exists"] is True)
check("끊으면 그 토큰은 401", c.post("/api/call/agent_token_revoke", headers=H(tok_oh), json={}).json() == {"revoked": True} and c.get("/api/state", headers=H(_a)).status_code == 401)
server.PUBLIC_URL = "https://r-0123456789.example.com"
_r = c.post("/api/call/my_token_new", headers=H(tok_bh), json={})
_nb = _r.json().get("token", "")
check("내 토큰 새로 받기: 새 토큰은 되고 옛 토큰은 401, 연결 링크에 프로젝트 주소와 토큰이 있다",
      _r.status_code == 200 and c.get("/api/state", headers=H(_nb)).status_code == 200 and c.get("/api/state", headers=H(tok_b)).status_code == 401
      and _r.json()["link"] == f"https://r-0123456789.example.com/ui#t={_nb}" and _r.json()["name"] == "bob")
tok_b = _nb
tok_bh = human(server.room, "bob", token=True)[1]  # 토큰을 새로 받으면 그 멤버의 세션도 끝난다
server.PUBLIC_URL = ""
_r2 = c.post("/api/call/my_token_new", headers=H(tok_bh), json={}).json()
check("프로젝트 주소가 없으면 링크 없이 토큰만 준다", _r2["link"] is None and _r2["token"] != tok_b)
tok_b = _r2["token"]
tok_bh = human(server.room, "bob", token=True)[1]
_tmp = c.post("/api/call/task_create", headers=H(tok_oh), json={"title": "지울 일"}).json()["id"]
check("일 삭제: 멤버는 400, 리더는 지운다", c.post("/api/call/task_delete", headers=H(tok_bh), json={"task_id": _tmp}).status_code == 400
      and c.post("/api/call/task_delete", headers=H(tok_oh), json={"task_id": _tmp}).json()["deleted"]
      and _tmp not in [t["id"] for t in c.get("/api/state", headers=H(tok_o)).json()["tasks"]])
check("접속 실패는 주소·이유별로 묶고 한국어 이유를 보인다", all(x in served_source(c) for x in ("올바르지 않은 토큰", "groups[k]")))
_js0 = served_source(c)
from beot import server as _srv
check("버전 비교: 높은 숫자만 새 버전, 읽을 수 없으면 알리지 않는다", _srv.newer("0.2.0", "0.1.0") and _srv.newer("0.1.10", "0.1.9") and _srv.newer("1.0.0", "0.9.9")
      and not _srv.newer("0.1.0", "0.1.0") and not _srv.newer("0.0.9", "0.1.0") and not _srv.newer("x", "0.1.0") and not _srv.newer(None, "0.1.0") and not _srv.newer("0.2.0", "unknown"))
check("입구가 없는 프로젝트는 최신 버전을 묻지 않는다", _srv.latest_version() is None and c.get("/api/state", headers=H(tok_o)).json()["latest"] is None)
check("화면에 새 버전 알림(리더만, 닫으면 그 버전은 다시 안 띄운다)", all(x in served_source(c) for x in ("ver-banner", "tr_ver_seen")) and 'id="ver-banner"' in c.get("/ui").text)
check("화면에 접속 기록 한 구역(실패·새 IP 필터, 요약)", all(x in _js0 for x in ("drawLog", "logView", "lg-row")) and 'id: "log-sum"' in _js0 and 'id="ips"' not in c.get("/ui").text and 'id: "ips"' not in _js0)
check("화면에 리더 전용 삭제 버튼", 'askDelete' in served_source(c))
import re as _re
check("프로젝트 화면은 기본 대화상자(confirm·alert·prompt)를 쓰지 않는다: 앱 창(웹뷰)에서 바로 false가 되어 파일 지우기가 안 됐다",
      not _re.search(r"(?<![\w.])(confirm|alert|prompt)\(\s*[^)\s]", _js0))  # 인자가 있는 호출만(주석의 "prompt()"는 뺀다)
check("좁은 창의 일 상세 모달에도 답글 입력칸이 있다(D13)", all(x in served_source(c) for x in ("dm-text", "task: t.id")) and ".dm-form" in c.get("/ui/tasks.css").text)
check("state의 일에 전체 선행 목록(deps)이 있다", all("deps" in t for t in c.get("/api/state", headers=H(tok_o)).json()["tasks"]))
_js = served_source(c)
check("화면에 선후관계 흐름 보기와 선행 일 고르기", all(x in _js for x in ("flowView","depsPicker", "지금 시작할 수 있는 일")) and 'id: "view-tree"' in _js)
check("첫 화면 = 프로젝트 대시보드 팀원 카드(주간 · 일간 · 팀 지표 · 팀원별 실적 · 지금 볼 일 · 최근 완료 · 내 차례), 사람 입력 · 최근 활동은 기록 화면",
      all(x in _js for x in ('id: "per-week"', 'id: "per-day"', 'id: "home-kpi"', 'id: "home-who"', 'id: "home-watch"', 'id: "home-past"', 'id: "my-turn"')) and 'data-v="record"' in c.get("/ui").text
      and all(x in _js for x in ("teamData", "memberCards", "watchRows", "recentRows", "myTurn")) and "home-todo" not in c.get("/ui").text + _js and "metricNodes" not in _js
      and "tr_dash" not in _js and "home-flow" not in c.get("/ui").text + _js)  # 시안 선택기와 옛 구역은 지웠다(2026-11-19 결정)
check("멤버가 대화 쓰기", c.post("/api/call/chat_post", headers=H(tok_b), json={"text": "안녕"}).status_code == 200)
check("viewer 대화 쓰기는 400", c.post("/api/call/chat_post", headers=H(tok_v), json={"text": "x"}).status_code == 400)
check("주간 요약: 모두 읽고 markdown이 있다, 화면에 버튼", (lambda r: r.status_code == 200 and __import__("beot.untrusted", fromlist=["unwrap"]).unwrap(r.json()["markdown"]).startswith("# 주간 요약"))(c.post("/api/call/weekly_report", headers=H(tok_v), json={"days": 14}))
      and "showWeekly" in served_source(c) and 'id: "weekly-btn"' in served_source(c))
check("타임라인 보기가 있고 마일스톤 호출은 없다", "milestones" not in c.get("/api/state", headers=H(tok_b)).json()
      and "timelineView" in served_source(c) and "milestone" not in served_source(c) and 'id: "view-timeline"' in served_source(c))
check("마감일: 리더만 정하고 잘못된 날짜는 400, 목록에 보인다", c.post("/api/call/task_create", headers=H(tok_oh), json={"title": "마감 일", "due": "2026-13-40"}).status_code == 400
      and (lambda r: r.status_code == 200 and r.json()["due"] == "2026-12-24")(c.post("/api/call/task_create", headers=H(tok_oh), json={"title": "마감 일", "due": "2026-12-24"}))
      and any(x["due"] == "2026-12-24" for x in c.get("/api/state", headers=H(tok_b)).json()["tasks"])
      and c.post("/api/call/task_due", headers=H(tok_bh), json={"task_id": 1, "due": "2026-12-25"}).status_code == 400)
check("화면에 칸반 보기와 마감 표시", all(x in served_source(c) for x in ("KANBAN", "dueFlag", "task_due")) and 'id: "view-kanban"' in served_source(c))
check("첨부 링크: https만 받고 담당자 아닌 팀원은 못 붙이고 모두 읽는다, 화면에 링크 블록",
      c.post("/api/call/task_attach", headers=H(tok_b), json={"task_id": c.post("/api/call/task_create", headers=H(tok_oh), json={"title": "첨부 시험 일"}).json()["id"], "name": "남의 일", "url": "https://x.com/a"}).status_code == 400
      and c.post("/api/call/task_attach", headers=H(tok_v), json={"task_id": 1, "name": "관찰자", "url": "https://x.com/a"}).status_code == 400
      and c.post("/api/call/task_attach", headers=H(tok_o), json={"task_id": 1, "name": "x", "url": "http://x.com/a"}).status_code == 400
      and c.post("/api/call/task_attach", headers=H(tok_o), json={"task_id": 1, "name": "시안", "url": "https://x.com/a"}).status_code == 200
      and c.post("/api/call/task_attach", headers=H(tok_b), json={"task_id": 1, "name": "담당자 것", "url": "https://x.com/b"}).status_code == 200
      and [__import__("beot.untrusted", fromlist=["unwrap"]).unwrap(a["name"]) for a in c.post("/api/call/task_attachments", headers=H(tok_v), json={"task_id": 1}).json()] == ["시안", "담당자 것"]
      and all(x in served_source(c) for x in ("attachBlock", "task_attach", "task_detach", "noopener noreferrer")))
exits = []
server._exit_later = exits.append  # 시험이 서버를 끝내지 않게 바꿔 끼운다(실제로는 1초 뒤 프로세스가 끝난다)
check("프로젝트 관리: 리더만 끄기(종료 코드 0)·닫기(코드 3)를 요청하고, 화면에 프로젝트 관리가 있다",
      c.post("/api/call/server_stop", headers=H(tok_bh), json={}).status_code == 400 and c.post("/api/call/room_close", headers=H(tok_vh), json={}).status_code == 400 and exits == []
      and c.post("/api/call/server_stop", headers=H(tok_oh), json={}).json() == {"stopping": True, "close": False}
      and c.post("/api/call/room_close", headers=H(tok_oh), json={}).json() == {"stopping": True, "close": True} and exits == [0, 3]
      and c.get("/api/state", headers=H(tok_o)).json()["started"] and c.get("/api/state", headers=H(tok_b)).json()["started"] is None
      and all(x in served_source(c) for x in ("drawManage", "askStop", "askCloseRoom", "server_stop", "room_close")) and 'data-v="manage"' in c.get("/ui").text)
_cf = os.path.join(tempfile.mkdtemp(), "close.request"); os.environ["ROOM_CLOSE_FILE"] = _cf  # start.py가 정하는 닫기 표지 경로
c.post("/api/call/room_close", headers=H(tok_bh), json={}); c.post("/api/call/server_stop", headers=H(tok_oh), json={})
no_marker = not os.path.exists(_cf)  # 리더가 아니거나 끄기만 눌렀으면 표지가 없다
c.post("/api/call/room_close", headers=H(tok_oh), json={})
_m = json.load(open(_cf, encoding="utf-8")); del os.environ["ROOM_CLOSE_FILE"]
check("프로젝트 닫기 표지: 리더가 프로젝트 닫기를 누를 때만 ROOM_CLOSE_FILE에 쓴다(끄기·리더 아님은 쓰지 않는다)", no_marker and _m["by"] == "server" and abs(_m["ts"] - time.time()) < 60)
check("D: 리더만 채널을 만든다", c.post("/api/call/channel_create", headers=H(tok_b), json={"name": "dev"}).status_code == 400
      and c.post("/api/call/channel_create", headers=H(tok_o), json={"name": "dev"}).status_code == 200)
check("D: 채널 글은 채널에만, 기본 읽기에는 없다", c.post("/api/call/chat_post", headers=H(tok_b), json={"text": "채널글", "channel": "dev"}).status_code == 200
      and [unwrap(m["text"]) for m in c.post("/api/call/chat_read", headers=H(tok_b), json={"channel": "dev"}).json()] == ["채널글"]
      and "채널글" not in str(c.get("/api/state", headers=H(tok_b)).json()["chat"]))
check("D: 대화형 보기 파일을 낸다(허용 목록, 인라인 스타일 없음)", "talk" in c.get("/ui/talk.js").text and c.get("/ui/talk.css").status_code == 200
      and "style=" not in c.get("/ui/talk.js").text.replace('"style"', ""))

s = c.get("/api/state", headers=H(tok_b)).json()
check("멤버 state: 내 일 1개, 검토 목록 비어 있음", [t["id"] for t in s["my_tasks"]] == [1] and s["reviews"] == [])
check("state에 대화 포함(사람 세션이 아닌 토큰이라 표식 안에)", [unwrap(m["text"]) for m in s["chat"]] == ["안녕"] and s["chat"][0]["text"] != "안녕" and s["me"] == {"name": "bob", "role": "member", "via": "room", "can_review": False, "can_review_protected": False})
check("멘션: 프로젝트 멤버만 인정하고 화면이 나를 부른 글을 강조한다", c.post("/api/call/chat_post", headers=H(tok_o), json={"text": "@bob 확인, @없는사람"}).json().get("mentions") == ["bob"]
      and c.get("/api/state", headers=H(tok_b)).json()["chat"][-1]["mentions"] == ["bob"] and all(x in served_source(c) for x in ("mention", "@나")))
check("리더 state는 검토 목록 키가 있음", c.get("/api/state", headers=H(tok_o)).json()["reviews"] == [])

# A1: 닉네임·비밀번호 로그인(공개 경로 /api/login, /api/reset), 세션으로 화면 API 사용, 로그아웃
r = c.post("/api/call/password_set", headers=H(tok_b), json={"new_password": "bob-pass-1"})
check("비밀번호 정하기: 프로젝트 토큰으로는 403(사람 전용)", r.status_code == 403 and r.json()["need"] == "human")
check("비밀번호 정하기: 짧으면 400", c.post("/api/call/password_set", headers=H(tok_bh), json={"new_password": "x"}).status_code == 400)
server.room.admin_set_password("bob", "bob-pass-1")
tok_bh = human(server.room, "bob", pw="bob-pass-1", token=True)[1]  # 비밀번호를 정하면 세션이 지워진다
r = c.post("/api/login", json={"name": "bob", "password": "bob-pass-1"})
sess_b = r.json().get("token", "")
check("로그인은 토큰 없이 된다", r.status_code == 200 and sess_b.startswith("rs_") and r.json()["role"] == "member")
check("세션으로 state를 읽는다", c.get("/api/state", headers=H(sess_b)).json()["me"] == {"name": "bob", "role": "member", "via": "session", "can_review": False, "can_review_protected": False})
check("틀린 비밀번호는 401, 이름이 있는지 알려 주지 않는다", {c.post("/api/login", json=j).json().get("error") for j in (
    {"name": "bob", "password": "nope-nope-1"}, {"name": "ghost", "password": "nope-nope-1"})} == {"닉네임 또는 비밀번호가 올바르지 않다"})
check("로그인 본문 형식 오류는 400", c.post("/api/login", json={"name": 1, "password": "x"}).status_code == 400
      and c.post("/api/login", content=b"x" * 2000, headers={"content-type": "application/json"}).status_code == 400)
check("로그아웃하면 세션이 끝난다", c.post("/api/logout", headers=H(sess_b)).status_code == 200 and c.get("/api/state", headers=H(sess_b)).status_code == 401)
rc = c.post("/api/call/reset_code_create", headers=H(tok_oh), json={"name": "bob"}).json()
check("재설정 코드는 리더만 만든다", c.post("/api/call/reset_code_create", headers=H(tok_bh), json={"name": "bob"}).status_code == 400 and len(rc["code"].split("-")) == 6)
check("보기 전용 대상의 재설정 코드는 거부", c.post("/api/call/reset_code_create", headers=H(tok_oh), json={"name": "dave"}).status_code == 400)
with server.room._db() as _d: _d.execute("UPDATE members SET reset_hash=(SELECT reset_hash FROM members WHERE name='bob'), reset_expires=(SELECT reset_expires FROM members WHERE name='bob') WHERE name='dave'")  # 이전 판이 남긴 보기 전용 재설정 코드
check("보기 전용 계정은 남은 재설정 코드로도 비밀번호를 정하지 못한다", c.post("/api/reset", json={"name": "dave", "code": rc["code"], "password": "dave-pass-1"}).status_code == 400)
r = c.post("/api/reset", json={"name": "bob", "code": rc["code"], "password": "bob-pass-2"})
check("재설정 코드로 새 비밀번호를 정하고 세션을 받는다(한 번만)", r.status_code == 200 and r.json()["token"].startswith("rs_")
      and c.post("/api/reset", json={"name": "bob", "code": rc["code"], "password": "bob-pass-3"}).status_code == 400
      and c.post("/api/login", json={"name": "bob", "password": "bob-pass-2"}).status_code == 200)
tok_bh = human(server.room, "bob", pw="bob-pass-2", token=True)[1]  # 재설정이 세션을 지웠다
_ui = c.get("/ui").text + served_source(c)
check("화면에 닉네임·비밀번호 폼, 토큰·재설정 대체 경로, 비밀번호 정하기·재설정 코드", all(x in _ui for x in ('id="pw-form"', 'id="reset-form"', 'id="login-form"', "askPassword", "showReset", "/api/login", "/api/reset")))
check("화면의 접속 실패 이유에 비밀번호 로그인 이유", all(x in _ui for x in ("pw_wrong", "pw_unset", "reset_bad")))
check("M6-13: 옛 가져오기 · 기준 문서 편집 경로가 없다(API 404, 화면에 doc_update 글자 없음)",
      all(c.post(f"/api/call/{n}", headers=H(tok_oh), json={}).status_code == 404 for n in ("plan_list", "plan_preview", "plan_import", "doc_update"))
      and "doc_update" not in served_source(c) and 'id: "plan-btn"' in served_source(c))
check("멤버 목록에 비밀번호 설정 여부", {m["name"]: m["has_password"] for m in c.get("/api/state", headers=H(tok_o)).json()["members"]}["bob"] is True)

check("알 수 없는 동작은 404", c.post("/api/call/auth", headers=H(tok_o), json={}).status_code == 404)
check("관리자 동작(admin_add)은 API에 없다", c.post("/api/call/admin_add", headers=H(tok_o), json={}).status_code == 404)
check("잘못된 인자는 400", c.post("/api/call/task_claim", headers=H(tok_b), json={"bogus": 1}).status_code == 400)
check("객체가 아닌 본문은 400", c.post("/api/call/task_claim", headers=H(tok_b), json=[1]).status_code == 400)
check("MCP 경로도 토큰 없으면 401", c.post("/mcp").status_code == 401)
for path, ctype in (("/ui", "text/html"), ("/ui/app.js", "text/javascript"), ("/ui/app.css", "text/css")):
    r = c.get(path)  # 화면 파일은 토큰 없이 받는다(비밀이 없다)
    check(f"{path} 토큰 없이 200", r.status_code == 200 and r.headers["content-type"].startswith(ctype))
check("CSP 헤더", "script-src 'self'" in c.get("/ui").headers["content-security-policy"])
check("화면 허용 목록 밖은 401", c.get("/ui/../server.py").status_code == 401 and c.get("/ui/other").status_code == 401)
n0 = len(server.room.auth_fails(server.room.auth(tok_o), 100))
fav = c.get("/favicon.ico").status_code
check("favicon은 토큰 없이 로고(ico)를 주고, 접속 실패 기록은 늘지 않는다", fav == 200 and c.get("/favicon.ico").headers["content-type"] == "image/x-icon" and len(server.room.auth_fails(server.room.auth(tok_o), 100)) == n0)
check("로고 파일은 허용한 이름만 토큰 없이 준다, 화면이 favicon을 건다",
      c.get("/ui/logo/beot-icon.svg").headers["content-type"] == "image/svg+xml" and c.get("/ui/logo/../room.db").status_code != 200 and c.get("/ui/logo/nope.png").status_code == 404
      and "/ui/logo/beot-icon.svg" in c.get("/ui").text)
check("state의 entry는 입구가 정해지지 않으면 null", c.get("/api/state", headers=H(tok_o)).json()["entry"] is None)
server.ENTRY.update(server="beot.space", code="amber-river-moss-123")
check("state의 entry에 입구와 프로젝트 코드", c.get("/api/state", headers=H(tok_b)).json()["entry"] == {"server": "beot.space", "code": "amber-river-moss-123"})
server.ENTRY.update(server="", code="")
check("화면이 #t= 자동 로그인과 #invite 바로가기를 처리하고 주소에서 지운다", all(x in served_source(c) for x in ('hp.get("t")', 'hp.has("invite")', "history.replaceState")))
# 입구의 리더 열쇠(bh_)을 서버장 Worker에 묻는다: 맞으면 10분 동안 다시 묻지 않는다, 거부·연결 실패는 False
import urllib.request as _ur
calls_h = []
class _Resp:
    status = 200
def _fake_open(req, timeout=None):
    calls_h.append((req.full_url, req.get_header("Authorization"), req.get_header("User-agent")))
    if req.get_header("Authorization").endswith("a" * 32):
        return _Resp()
    raise OSError("401")
real_open = _ur.urlopen
_ur.urlopen = _fake_open
server.ENTRY.update(server="beot.space", code="amber-river-moss-123")
okk = server.host_check("bh_" + "a" * 32) and server.host_check("bh_" + "a" * 32)
bad = server.host_check("bh_" + "c" * 32)
_ur.urlopen = real_open
server.ENTRY.update(server="", code="")
check("리더 열쇠 확인: 맞으면 True(두 번째는 묻지 않음), 거부면 False, User-Agent 지정", okk and not bad and len(calls_h) == 2
      and calls_h[0][0] == "https://beot.space/api/rooms/amber-river-moss-123/owner" and calls_h[0][2].startswith("beot-room/"))
check("로그인 칸에 프로젝트 코드 모양을 넣으면 서버에 보내지 않고 알려 준다", "그건 프로젝트 코드다" in served_source(c))
check("화면 초대 안내문이 입구와 프로젝트 코드를 쓴다", "state.entry" in served_source(c) and "beot join --server" in served_source(c) and "기존 입구로 들어가기" in served_source(c))
check("state에 버전이 있다(VERSION 파일)", c.get("/api/state", headers=H(tok_o)).json()["version"] == open(os.path.join(server.HERE, "VERSION")).read().strip())
check("화면에 버전 칸이 있다", 'id="ver"' in c.get("/ui").text and "s.version" in served_source(c))
# H3: 백업 내려받기(리더만). zip에는 room.db가 있고 기록이 남는다
import io, sqlite3, zipfile
check("토큰 없이 백업은 401", c.get("/api/backup").status_code == 401)
check("멤버·viewer의 백업은 403", all(c.get("/api/backup", headers=H(t)).status_code == 403 for t in (tok_b, tok_v)))
rb = c.get("/api/backup", headers=H(tok_oh))
check("리더 백업은 zip 200, 저장 금지 헤더", rb.status_code == 200 and rb.headers["content-type"] == "application/zip"
      and "attachment" in rb.headers["content-disposition"] and rb.headers["cache-control"] == "no-store")
zf = zipfile.ZipFile(io.BytesIO(rb.content))
check("zip에는 room.db와 복원 안내만 있다(git 연동 없음)", sorted(zf.namelist()) == ["README_복원.txt", "room.db"])
dbp = os.path.join(tempfile.mkdtemp(), "x.db"); open(dbp, "wb").write(zf.read("room.db"))
check("백업 room.db를 열 수 있고 멤버가 있다", sqlite3.connect(dbp).execute("select count(*) from members").fetchone()[0] == 3)
check("백업 내려받기가 기록에 남는다", any(e["kind"] == "backup_export" for e in server.room.events_since(server.room.auth(tok_o, "127.0.0.1"), 0)))
check("백업 코드에 토큰 값이 없다", tok_o.encode() not in rb.content and tok_b.encode() not in rb.content)

r = c.get("/ui/fonts/fonts.css")  # 글꼴: 토큰 없이 받고, 목록에 없는 이름은 404, 보안 규칙에 font-src가 있다
check("글꼴 css는 토큰 없이 200", r.status_code == 200 and "Noto Sans KR Variable" in r.text and "http" not in r.text.replace("http-equiv", ""))
check("글꼴 woff2는 토큰 없이 200", c.get("/ui/fonts/geist-latin-wght-normal.woff2").status_code == 200)
check("목록에 없는 글꼴 이름은 404", all(c.get("/ui/fonts/" + n).status_code in (404, 401) for n in ("x.woff2", "..%2Fapp.js", "%2e%2e%2fserver.py")))
check("보안 규칙: font-src 'self', 외부 주소 없음", "font-src 'self'" in c.get("/ui").headers["content-security-policy"] and "googleapis" not in open("ui/index.html", encoding="utf-8").read())
# C5: 사용자가 쓴 글은 가공 없이 저장·반환되고, 화면 코드는 HTML로 해석하는 방법을 쓰지 않는다
EVIL = "<b>태그</b> & <script>alert(1)</script> <img src=x onerror=alert(1)>"
c.post("/api/call/chat_post", headers=H(tok_o), json={"text": EVIL})
check("글은 그대로 돌아온다(서버는 글자로만 다룬다)", EVIL in [m["text"] for m in c.get("/api/state", headers=H(tok_bh)).json()["chat"]])  # 사람 세션(화면)은 원문 그대로
js = ui_source()
check("화면 코드에 HTML 해석 방법이 없다", not any(w in js for w in ("insertAdjacentHTML", "outerHTML", "document.write", "eval(", "new Function", "dangerouslySetInnerHTML")))
# 권한 표: 보기 전용(viewer)은 읽기만, 팀원은 리더 동작을 못 한다(HTTP 수준)
post = lambda tok, name, **kw: c.post("/api/call/" + name, headers=H(tok), json=kw).status_code
check("viewer: 대화·일 만들기·배정·맡기·승인 모두 거부", all(post(tok_vh, n, **a) == 400 for n, a in (
    ("chat_post", {"text": "x"}), ("task_create", {"title": "x"}), ("task_assign", {"task_id": 1, "member": "bob"}),
    ("task_claim", {"task_id": 1}), ("review_decide", {"task_id": 1, "approve": True}), ("auth_fails", {}), ("review_list", {}))))
check("member: 긴급 공지·일 만들기·승인·검토 목록·접속 실패 거부", all(post(tok_bh, n, **a) == 400 for n, a in (
    ("chat_post", {"text": "x", "urgent": True}), ("task_create", {"title": "x"}), ("review_decide", {"task_id": 1, "approve": True}),
    ("review_list", {}), ("auth_fails", {}), ("task_assign", {"task_id": 1, "member": "bob"}))))
sv = c.get("/api/state", headers=H(tok_v)).json()
check("viewer state: 검토 목록은 비어 있고 일·대화는 보인다", sv["reviews"] == [] and sv["tasks"] and sv["me"]["role"] == "viewer")
# S단계: 터널 모드. 로컬 연결(터널 프로그램)로 온 요청만 접속자 IP 헤더를 믿는다
tc = TestClient(server.Bearer(server.mcp.streamable_http_app()), client=("127.0.0.1", 5000))
server.TUNNEL = True
try:
    hdr = lambda tok, ip: {**H(tok), "cf-connecting-ip": ip}
    for _ in range(5):
        tc.get("/api/state", headers=hdr("nope", "5.5.5.5"))
    locked = server.room._locked("5.5.5.5")  # 401 본문은 미들웨어가 정해 잠금 문구가 보이지 않는다
    code_right = tc.get("/api/state", headers=hdr(tok_o, "5.5.5.5")).status_code
    code_other = tc.get("/api/state", headers=hdr(tok_o, "6.6.6.6")).status_code
    server.room._fail.clear()
    check("터널: 같은 접속자 IP에서 5번 틀리면 틀린 토큰은 잠기고, 맞는 토큰과 다른 IP는 200(M3 묶음 2)",
          locked and (code_right, code_other) == (200, 200))
    for _ in range(5):
        tc.get("/api/state", headers=hdr("nope", "not-an-ip"))
    check("터널: IP가 아닌 헤더 값도 같은 이름으로 횟수가 쌓여 잠긴다", server.room._locked("invalid"))
    server.room._fail.clear()
    check("터널: 헤더가 없으면 로컬 접속으로 본다", tc.get("/api/state", headers=H(tok_o)).status_code == 200)
    check("터널: 화면 응답에 HSTS가 붙는다", "max-age" in tc.get("/ui").headers.get("strict-transport-security", ""))
    check("터널: 요청 주소가 로컬이 아니면 헤더를 믿지 않는다", server._real_ip("203.0.113.9", {"cf-connecting-ip": "1.2.3.4"}) == "203.0.113.9")
finally:
    server.TUNNEL = False
check("터널 모드가 아니면 헤더를 무시한다", server._real_ip("127.0.0.1", {"cf-connecting-ip": "1.2.3.4"}) == "127.0.0.1")
check("터널 모드가 아니면 HSTS를 붙이지 않는다", "strict-transport-security" not in c.get("/ui").headers)
def stops(fn, *a):
    try:
        fn(*a)
    except SystemExit:
        return True
    return False
check("터널 모드 시작 조건: 외부 바인딩이면 거부", stops(server.check_tunnel, "0.0.0.0") and not stops(server.check_tunnel, "127.0.0.1"))
check("M3 A8: 결합 환경 변수 · 결합 값이 남은 멤버가 있으면 시작하지 않는다",
      stops(server.check_binds, {"ROOM_BIND_IP": "1"}, []) and stops(server.check_binds, {"ROOM_REQUIRE_TS": "1"}, [])
      and stops(server.check_binds, {}, ["bob"]) and not stops(server.check_binds, {"ROOM_BIND_IP": "0"}, []))
# 리더 전용 접속 IP 목록
mi = c.post("/api/call/member_ips", headers=H(tok_o), json={}).json()
check("member_ips: 리더만, 멤버는 400", isinstance(mi, list) and c.post("/api/call/member_ips", headers=H(tok_b), json={}).status_code == 400)
# I단계: 리더 전용 초대·재초대·내보내기. git은 대역으로 바꾼다(local 방식: 프로젝트 서버가 git 토큰을 준다)
class _Git:
    def __init__(self):
        self.ensured, self.removed, self.users = [], [], {}
    def ensure_member(self, n, git_user=None):
        self.ensured.append(n); self.users[n] = git_user; return "G-" + n
    def remove_member(self, n, git_user=None): self.removed.append(n)
_fg = _Git()
_old = (server.git, server.room.git, server.PUBLIC_URL, server.GIT_URL, server.GIT_PROVIDER)
server.git = server.room.git = _fg; server.GIT_PROVIDER = "local"
server.PUBLIC_URL, server.GIT_URL = "https://room.example", "https://git.example"
try:
    callm = lambda tok, fn, **kw: c.post("/api/call/" + fn, headers=H(tok), json=kw)
    check("화면에서 만드는 닉네임은 10자 이내", callm(tok_oh, "member_add", name="elevenchars").status_code == 400 and callm(tok_oh, "member_add", name="tenchars10").status_code == 200)
    r = callm(tok_oh, "member_add", name="erin")
    j = r.json()
    check("리더가 팀원을 추가하면 단어 코드와 프로젝트 주소를 받는다", r.status_code == 200 and j["code"].count("-") == 5 and j["room_url"] == "https://room.example" and "token" not in j)
    red = c.post("/api/redeem", json={"code": j["code"], "password": "first-pass-1"}).json()
    check("코드로 연결 정보를 받고, 프로젝트 토큰이 실제로 인증된다", red["name"] == "erin" and red["git_token"] == "G-erin"
          and c.get("/api/state", headers=H(red["room_token"])).json()["me"] == {"name": "erin", "role": "member", "via": "room", "can_review": False, "can_review_protected": False})
    check("git에 쓰기 권한을 준다", "erin" in _fg.ensured)
    check("같은 코드는 한 번만", c.post("/api/redeem", json={"code": j["code"], "password": "first-pass-1"}).status_code == 400)
    check("팀원은 추가·재초대·내보내기를 못 한다", all(callm(tok_bh, n, name="erin").status_code == 400 for n in ("member_add", "member_reinvite", "member_revoke")))
    check("보기 전용은 못 한다", all(callm(tok_vh, n, name="erin").status_code == 400 for n in ("member_add", "member_reinvite", "member_revoke")))
    check("이름 중복·잘못된 이름·잘못된 역할 거부", callm(tok_oh, "member_add", name="erin").status_code == 400
          and callm(tok_oh, "member_add", name="a b").status_code == 400 and callm(tok_oh, "member_add", name="x1", role="owner").status_code == 400)
    check("리더는 대상이 아니다", callm(tok_oh, "member_revoke", name="alice").status_code == 400 and callm(tok_oh, "member_reinvite", name="alice").status_code == 400)
    check("없는 멤버는 400", callm(tok_oh, "member_revoke", name="nobody").status_code == 400)
    old_tok = red["room_token"]
    j2 = callm(tok_oh, "member_reinvite", name="erin").json()
    red2 = c.post("/api/redeem", json={"code": j2["code"], "password": "first-pass-1"}).json()
    check("재초대하면 옛 프로젝트 토큰은 무효, 새 토큰은 유효", c.get("/api/state", headers=H(old_tok)).status_code == 401 and c.get("/api/state", headers=H(red2["room_token"])).status_code == 200)
    server.room._fail.clear()
    check("내보내면 토큰이 즉시 무효이고 git 권한을 거둔다", callm(tok_oh, "member_revoke", name="erin").status_code == 200
          and c.get("/api/state", headers=H(red2["room_token"])).status_code == 401 and "erin" in _fg.removed)
    server.room._fail.clear()
    n_ens = _fg.ensured.count("erin")
    j3 = callm(tok_oh, "member_reinvite", name="erin").json()
    check("내보냈던 사람을 다시 초대하면 쓰기 권한이 돌아온다", _fg.ensured.count("erin") > n_ens and "code" in j3
          and any(m["name"] == "erin" and m["revoked"] is False for m in c.get("/api/state", headers=H(tok_oh)).json()["members"]))
    vj = callm(tok_oh, "member_add", name="vera", role="viewer").json()
    check("보기 전용은 코드 대신 프로젝트 토큰을 받고 읽기만 된다", "token" in vj and "code" not in vj and c.get("/api/state", headers=H(vj["token"])).status_code == 200
          and c.post("/api/call/chat_post", headers=H(vj["token"]), json={"text": "x"}).status_code == 400)
    server.PUBLIC_URL = ""
    check("프로젝트 주소가 없으면 초대를 거부한다", callm(tok_oh, "member_add", name="noaddr").status_code == 400)
    server.PUBLIC_URL = "https://room.example"; server.git = server.room.git = None
    check("git 연동이 없으면 팀원 초대를 거부한다", callm(tok_oh, "member_add", name="nogit").status_code == 400)
finally:
    server.git, server.room.git, server.PUBLIC_URL, server.GIT_URL, server.GIT_PROVIDER = _old
# G2: GitHub 방식 — GitHub 사용자 이름을 받고, 초대 정보에 git 토큰이 없다
_fh = _Git()
_old2 = (server.GIT_PROVIDER, server.GIT_REPO, server.GIT_URL, server.git, server.room.git, server.PUBLIC_URL)
server.GIT_PROVIDER, server.GIT_REPO, server.GIT_URL = "github", "o/r", "https://github.com"
server.git = server.room.git = _fh
server.PUBLIC_URL = "https://room.example"
try:
    callm = lambda tok, fn, **kw: c.post("/api/call/" + fn, headers=H(tok), json=kw)
    check("GitHub 방식: 팀원은 GitHub 사용자 이름이 없으면 거부", callm(tok_oh, "member_add", name="gina").status_code == 400
          and callm(tok_oh, "member_add", name="gina", git_user="-bad").status_code == 400 and callm(tok_oh, "member_add", name="gina", git_user="a b").status_code == 400)
    r = callm(tok_oh, "member_add", name="gina", git_user="GinaHub")
    code = r.json()["code"]
    check("GitHub 방식: 응답에 초대 수락 주소가 있다", r.json()["git_invite_url"] == "https://github.com/o/r/invitations")
    info = c.post("/api/redeem", json={"code": code, "password": "first-pass-1"}).json()
    check("GitHub 방식: 초대 정보에 git 토큰이 없고 방식·저장소·git 주소가 있다", r.status_code == 200 and "git_token" not in info
          and (info["git_provider"], info["repo"], info["git_url"]) == ("github", "o/r", "https://github.com") and info["room_token"])
    check("GitHub 방식: 사용자 이름을 git 쪽에 전달하고 프로젝트에 저장한다", _fh.users["gina"] == "GinaHub"
          and any(m["name"] == "gina" and m["git_user"] == "GinaHub" for m in c.get("/api/state", headers=H(tok_oh)).json()["members"]))
    check("GitHub 방식: 보기 전용은 GitHub 이름이 필요 없다", callm(tok_oh, "member_add", name="vic", role="viewer").status_code == 200 and "vic" not in _fh.users)
    n0 = _fh.ensured.count("gina")
    j = callm(tok_oh, "member_reinvite", name="gina").json()
    check("GitHub 방식: 다시 초대하면 GitHub 초대를 다시 보낸다", _fh.ensured.count("gina") == n0 + 1 and "code" in j
          and c.post("/api/redeem", json={"code": j["code"], "password": "first-pass-1"}).json()["room_token"])
    check("화면 상태에 git 방식과 저장소 이름이 들어 있다(M5a 묶음 8)", c.get("/api/state", headers=H(tok_oh)).json()["git"] == {"provider": "github", "repo": "o/r"})
    server.GIT_PROVIDER = "local"; server.GIT_URL = "https://git.example"
    r = callm(tok_oh, "member_add", name="hank", git_user="Ignored")
    check("local 방식: git 사용자 이름은 무시하고 저장하지 않고, git 토큰을 준다", r.status_code == 200 and _fh.users["hank"] is None
          and c.post("/api/redeem", json={"code": r.json()["code"], "password": "first-pass-1"}).json()["git_token"] == "G-hank")
finally:
    server.GIT_PROVIDER, server.GIT_REPO, server.GIT_URL, server.git, server.room.git, server.PUBLIC_URL = _old2
# G2: 서버 시작 조건(환경 변수) — 잘못된 설정은 시작하지 않는다
import subprocess, sys
def _boot(env, *args):
    e = {k: v for k, v in os.environ.items() if not k.startswith("ROOM_")}
    e.update(env, PYTHONUTF8="1", ROOM_DB=os.path.join(tempfile.mkdtemp(), "x.db"))
    return subprocess.run([sys.executable, "-m", "beot", "server", *args] if args else [sys.executable, "-c", "import beot.server"], capture_output=True, text=True, encoding="utf-8", env=e)
b = _boot({"ROOM_GIT": "github"})
check("ROOM_GIT=github 인데 저장소·토큰이 없으면 시작하지 않는다", b.returncode != 0 and "ROOM_GITHUB_REPO" in b.stderr)
b = _boot({"ROOM_GIT": "svn"})
check("알 수 없는 ROOM_GIT 값은 시작하지 않고 이유를 알린다", b.returncode != 0 and "github 또는 local" in b.stderr)
b = _boot({"ROOM_GIT": "github", "ROOM_GITHUB_REPO": "o/r", "ROOM_GITHUB_TOKEN": "t", "ROOM_GITHUB_API": "http://127.0.0.1:1"}, "init", "--owner", "alice")
check("GitHub 설정이 맞으면 시작한다(GitHub에 연결하지 않는 명령)", b.returncode == 0 and "로그인 토큰" in b.stdout)
b = _boot({"ROOM_GIT": "github", "ROOM_GITHUB_REPO": "o/r", "ROOM_GITHUB_TOKEN": "t", "ROOM_GITHUB_API": "http://127.0.0.1:1"}, "add-member", "zed", "--role", "member")
check("GitHub 방식 add-member는 GitHub 사용자 이름이 없으면 GitHub에 연결하기 전에 거부", b.returncode != 0 and "GitHub 사용자 이름" in b.stderr)
check("화면에 innerHTML을 쓰지 않는다", "innerHTML" not in ui_source())
# 초대 단어 코드: 토큰 없이 교환한다(공개 경로). 한 번만 된다
info = {"room_url": "http://x:1", "git_url": "http://x:2", "repo": "a/b", "name": "zed", "room_token": "R", "git_token": "G"}
word = server.room.invite_create("zed", info, 24)
r = c.post("/api/redeem", json={"code": word, "password": "first-pass-1"})
check("단어 코드는 토큰 없이 교환된다", r.status_code == 200 and {k: v for k, v in r.json().items() if k not in ("session", "note")} == info and r.headers["cache-control"] == "no-store")
check("같은 코드는 다시 쓸 수 없다", c.post("/api/redeem", json={"code": word, "password": "first-pass-1"}).status_code == 400)
check("본문 형식이 틀리면 400", c.post("/api/redeem", json=[1]).status_code == 400 and c.post("/api/redeem", content=b"x").status_code == 400
      and c.post("/api/redeem", json={"code": "a" * 500, "password": "first-pass-1"}).status_code == 400)
check("GET은 허용하지 않는다", c.get("/api/redeem").status_code in (401, 404, 405))
check("큰 본문은 읽지 않고 400", c.post("/api/redeem", content=b'{"code":"' + b"a" * 2000 + b'"}',
                                  headers={"Content-Type": "application/json"}).status_code == 400)
# M0a-14 · 21: /api/ticket 은 지운 입구다. 1.0.x 앱의 요청 모양({"ticket": …})에 세션을 주지 않고 410과 옛 판 문장을 준다
r = c.post("/api/ticket", json={"ticket": "tk_" + "a" * 32})
import contextlib
import io
with contextlib.redirect_stderr(io.StringIO()):
    try:
        server.main(["login-ticket", "alice"]); _lt = 0
    except SystemExit as e:
        _lt = e.code
check("관리 명령 login-ticket 은 없다(인자 오류로 끝난다)", _lt == 2)
check("/api/ticket 은 410과 옛 판 문장이고 세션이 없다", r.status_code == 410 and r.json() == {"error": "이 프로그램은 옛 버전이다. 새 버전으로 바꾼다"})
# M0a-13: 잠금은 로컬 요청(헤더 없는 127.0.0.1)을 세지 않는다. 바깥의 틀린 시도가 리더를 잠그지 못하게 한다
server.room.admin_add("frank", "member")
server.room.admin_set_password("frank", "frank-pass-1")
lc = TestClient(server.Bearer(server.mcp.streamable_http_app()), client=("127.0.0.1", 5000))
login = lambda pw, **h: lc.post("/api/login", json={"name": "frank", "password": pw}, headers=h).status_code
server.room._fail.clear()
server.TUNNEL = True
try:
    for i in range(10):
        login("wrong-pass", **{"cf-connecting-ip": f"9.9.9.{i}"})
    outside = login("frank-pass-1", **{"cf-connecting-ip": "9.9.9.99"})
    check("터널: 여러 주소의 틀린 로그인 10번이면 바깥 요청은 이름 잠금에 막히고, 로컬 로그인은 통과한다",
          outside == 401 and login("frank-pass-1") == 200)
    def _fails():
        with server.room._db() as db:
            return db.execute("SELECT COUNT(*) FROM events WHERE kind='auth_fail' AND actor='frank'").fetchone()[0]
    _n = _fails()
    login("wrong-pass")
    check("로컬의 틀린 로그인도 실패 기록(auth_fail)은 남긴다", _fails() == _n + 1)
    server.room._fail.clear()
    for _ in range(5):
        lc.get("/api/state", headers=H("nope"))
    check("터널: 로컬의 틀린 토큰은 세지 않는다(맞는 토큰이 통과한다)", lc.get("/api/state", headers=H(tok_b)).status_code == 200)
finally:
    server.TUNNEL = False
server.room._fail.clear()
for _ in range(10):  # 결합은 없어졌지만 Tailscale 머리가 붙은 요청은 로컬로 보지 않는다(_is_local)
    login("wrong-pass", **{"tailscale-user-login": "x@y"})
check("Tailscale: 헤더가 있는 틀린 로그인 10번이면 헤더 있는 요청은 막히고, 헤더 없는 로그인은 통과한다",
      login("frank-pass-1", **{"tailscale-user-login": "x@y"}) == 401 and login("frank-pass-1") == 200)
# M0a-11: 관리 명령 set-password --stdin --if-unset. 비밀번호가 없는 사람에게만 정하고, 있으면 바꾸지 않는다(종료 코드 0)
import io
server.room.admin_add("gail", "member")
_stdin = sys.stdin
try:
    for pw in ("gail-first-1", "gail-other-1"):
        sys.stdin = io.StringIO(pw + "\n")
        server.main(["set-password", "gail", "--stdin", "--if-unset"])
finally:
    sys.stdin = _stdin
check("set-password --stdin --if-unset: 처음만 정하고 이미 있으면 바꾸지 않는다",
      server.room.login("gail", "gail-first-1")["name"] == "gail" and c.post("/api/login", json={"name": "gail", "password": "gail-other-1"}).status_code == 401)
# M0a-16 · 21: 1.0.x 입장 명령의 요청 모양({"code": …})은 400과 옛 판 문장이고 코드는 남는다. 맞는 요청은 사람 세션을 준다
server.room.admin_add("ivy", "member")
_c21 = server.room.invite_create("ivy", {**info, "name": "ivy"}, 24)
r = c.post("/api/redeem", json={"code": _c21})
check("1.0.x 입장 요청(비밀번호 없음)은 400과 옛 판 문장", r.status_code == 400 and r.json() == {"error": "이 프로그램은 옛 버전이다. 새 버전으로 바꾼다"})
check("짧은 비밀번호는 400이고 코드는 남는다", c.post("/api/redeem", json={"code": _c21, "password": "short"}).status_code == 400)
r = c.post("/api/redeem", json={"code": _c21, "password": "ivy-first-1"})
check("비밀번호와 함께 내면 연결 정보와 사람 세션을 준다", r.status_code == 200 and r.json()["session"].startswith("rs_")
      and c.get("/api/state", headers=H(r.json()["session"])).json()["me"]["name"] == "ivy")
# 외부 연결: 연결 경로
check("ROOM_CONNECTIONS는 읽은 뒤 환경에서 지운다, 틀린 연결은 꺼진다", "ROOM_CONNECTIONS" not in os.environ and list(server.CONNECTIONS) == ["fake"])
check("연결 경로: 인증 없음은 401", c.get("/api/connect/fake/loops").status_code == 401)
_r = c.get("/api/connect/bad/loops", headers=H(tok_o))
check("연결 경로: 켜지지 않은 연결은 404", _r.status_code == 404 and _r.json() == {"error": "연결이 없다"})
check("연결 경로: POST는 405", c.post("/api/connect/fake/loops", headers=H(tok_o)).status_code == 405)
check("연결 경로: 요청 경로 규칙을 어기면 404", c.get("/api/connect/fake/a%20b", headers=H(tok_o)).json() == {"error": "없는 페이지"})
check("state의 connections에는 name·title·start만 있다", c.get("/api/state", headers=H(tok_v)).json()["connections"] == [{"name": "fake", "title": "가짜", "start": "loops"}])
_logs = []
_orig_log, server._log = server._log, _logs.append
_bodies = [c.get("/api/connect/fake/loops", headers=H(tok_v)) for _ in range(3)]
server._log = _orig_log
check("viewer도 연결 경로를 부른다, 실패는 502와 고정 글", all(r.status_code == 502 and r.json() == {"error": "연결 자료를 받지 못했다"} for r in _bodies))
check("연결 경로의 오류 본문에 토큰과 접속 주소가 없다", all(CONN_TOKEN not in r.text and CONN_URL not in r.text and "127.0.0.1" not in r.text for r in _bodies))
check("같은 실패가 이어져도 로그 글은 1번", len(_logs) == 1 and "fake" in _logs[0] and CONN_TOKEN not in _logs[0])
check("연결 경로 응답의 고정 헤더", _bodies[0].headers["cache-control"] == "no-store" and _bodies[0].headers["x-content-type-options"] == "nosniff")
_js = ui_source()
check("외부 연결 그리기 함수가 있다(drawConnect·connFetch)", "function drawConnect" in _js and "async function connFetch" in _js)
from pathlib import Path as _P
_hits = [str(f) for d in ("beot", "ui") for f in _P(d).rglob("*") if f.suffix in (".py", ".js", ".html", ".css") and "auraji" in f.read_text(encoding="utf-8", errors="replace").lower()]
check("벗 코드 파일에 특정 연결 프로그램 이름이 없다(성공 기준 6) " + " ".join(_hits), not _hits)
print("OK: API 검사 통과")
