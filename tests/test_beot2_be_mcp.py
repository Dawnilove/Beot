"""Beot 2.0 Wave 1 (Backend UX BEU-01..11, BEU-13 + MCP Option A) 통합 테스트.
실행: python tests/test_beot2_be_mcp.py"""
import _path  # noqa: F401
import asyncio
import http.client
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace as NS

tmp = tempfile.mkdtemp()
os.environ.update(
    ROOM_DB=os.path.join(tmp, "data", "room.db"),
    ROOM_GIT="local",
    ROOM_PUBLIC_URL="http://127.0.0.1:9",
    HOME=os.path.join(tmp, "home"),
    USERPROFILE=os.path.join(tmp, "home"),
)
os.makedirs(os.environ["HOME"], exist_ok=True)
os.makedirs(os.path.join(tmp, "data"), exist_ok=True)

from starlette.testclient import TestClient  # noqa: E402

from _human import human  # noqa: E402
from beot import app, diff_view, proxy, server, server_chat, server_task  # noqa: E402
from beot.room import PW_CONFIRM_ACTS, RoomError  # noqa: E402
from beot.untrusted import OPEN, unwrap  # noqa: E402

server.git.ensure_base()
room = server.room
tok_o = room.init("alice")
O, sess_o = human(room, "alice", token=True)
tok_ra = room.agent_token_create(O)["token"]
tok_sc_docs = room.section_token_create(O, "docs", mode="docs")["token"]
tok_sc_rep = room.section_token_create(O, "rep", mode="report")["token"]
tok_b = room.admin_add("bob", "member")
tok_c = room.admin_add("carol", "member")
tok_v = room.admin_add("dave", "viewer")
B, sess_b = human(room, "bob", token=True)
C, sess_c = human(room, "carol", token=True)
V, sess_v = human(room, "dave", token=True)
RB = room.auth(tok_b)
RC = room.auth(tok_c)
RA = room.auth(tok_ra)

c = TestClient(server.Bearer(server.mcp.streamable_http_app()))
H = lambda tok: {"Authorization": f"Bearer {tok}"}  # noqa: E731
ctx_of = lambda tok: NS(request_context=NS(request=NS(headers={"authorization": f"Bearer {tok}"}, client=NS(host="127.0.0.1"))))  # noqa: E731


def check(name, ok):
    room._fail.clear()
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


def git_clone_and_push(branch, files_dict, repo_dir):
    ident = ["-c", "user.name=T", "-c", "user.email=t@t"]
    if not os.path.isdir(repo_dir):
        subprocess.run(["git", "clone", "-q", server.git.origin, repo_dir], check=True)
    g = lambda *a: subprocess.run(["git", *ident, *a], cwd=repo_dir, check=True, capture_output=True)  # noqa: E731
    g("fetch", "-q", "origin")
    g("checkout", "-q", "-B", branch, "origin/main")
    for rel, content in files_dict.items():
        p = Path(repo_dir) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
        g("add", rel)
    g("commit", "-q", "-m", f"commit {branch}")
    g("push", "-q", "-f", "origin", f"{branch}:{branch}")


work_repo = os.path.join(tmp, "work")

try:
    # =========================================================================
    # 1. BEU-04: Static UI files (/ui/app.css, /ui/talk.js) + diff_view  (1.3.0 N1: main 화면 기준. PR의 tokens.css · theme.js는 Q1-가로 뺐다)
    # =========================================================================
    for p, ct in (("/ui/app.css", "text/css"), ("/ui/talk.js", "text/javascript")):
        r = c.get(p)
        check(f"BEU-04 {p} 공개 200 + CSP", r.status_code == 200 and r.headers["content-type"].startswith(ct)
              and "script-src 'self'" in r.headers.get("content-security-policy", ""))
    raw_patch = "--- a/foo.py\n+++ b/foo.py\n@@ -10,3 +10,5 @@ def hello():\n ctx\n-old\n+new1\n+new2\n+new3\n@@ -30,2 +32,2 @@ def world():\n-a\n+b\n"
    cut_res = diff_view.cut([{"name": "foo.py", "patch": raw_patch}], lambda f: False)
    f0 = cut_res[0]
    check("BEU-04 diff_view.cut 파일별 added/removed/hunks",
          f0["added"] == 4 and f0["removed"] == 2 and len(f0["hunks"]) == 2
          and f0["hunks"][0]["old_start"] == 10 and f0["hunks"][0]["new_start"] == 10 and f0["hunks"][0]["lines"] == 5
          and f0["hunks"][1]["old_start"] == 30 and f0["hunks"][1]["new_start"] == 32 and f0["hunks"][1]["lines"] == 2)
    st_exact = diff_view.stats([{"name": "foo.py", "patch": raw_patch}])
    check("BEU-04 diff_view.stats 최상위 키 불변", set(st_exact.keys()) == {"files", "added", "removed", "big"})
    dw = server._diff_wrap({"task": 1, "assignee": "bob", "files": cut_res})
    check("BEU-04 _diff_wrap 비사람 토큰 hunk header as_data 감싸기",
          all(h["header"].startswith(OPEN) for h in dw["files"][0]["hunks"]))

    # =========================================================================
    # 2. BEU-03 + BEU-10: channel_list 배치 + read_mark (writes 미증가) + task_list 배치
    # =========================================================================
    room.channel_create(O, "dev")
    t1 = room.task_create(O, "첫 번째 작업", "설명 본문", due="2020-01-01")["id"]
    t2 = room.task_create(O, "두 번째 작업", "후행 작업", blocked_by=[t1])["id"]
    room.task_assign(O, t1, "bob")
    room.task_claim(RB, t1)
    room.task_attach(O, t1, "문서", "https://example.com/doc")
    room.chat_post(RB, "작업 스레드 글", task=t1)
    room.chat_post(RB, "@alice 결정 요청\n1) 승인\n2) 보류", task=t1, kind="decide", peer="none")
    room.chat_post(RB, "전체 채널 인사 @alice")
    room.chat_post(O, "리더 긴급 공지", urgent=True)
    room.chat_post(RB, "개발 채널 글", channel="dev")
    room.chat_post(RB, "비밀 DM", channel="dm:alice:bob")

    chs_o = {x["name"]: x for x in room.channel_list(O)}
    check("BEU-03/10 channel_list count/last_ts/unread/mentions/urgent",
          chs_o["전체"]["count"] == 2 and chs_o["전체"]["last_ts"] is not None
          and chs_o["전체"]["unread"] == 1 and chs_o["전체"]["unread_mentions"] == 1 and chs_o["전체"]["unread_urgent"] == 0
          and chs_o["dev"]["count"] == 1 and chs_o["dev"]["unread"] == 1
          and chs_o["dm:alice:bob"]["unread"] == 1)
    chs_b = {x["name"]: x for x in room.channel_list(RB)}
    check("BEU-10 본인 글은 미읽음 제외, 리더 긴급 공지는 unread_urgent=1",
          chs_b["전체"]["unread"] == 1 and chs_b["전체"]["unread_urgent"] == 1 and chs_b["dev"]["unread"] == 0)

    # 첫 HTTP 접속의 ip_seen 기록을 미리 마친 뒤 read_mark 자체가 writes/seq를 올리지 않음을 검증한다
    c.get("/api/state", headers=H(sess_o))
    c.get("/api/state", headers=H(tok_v))
    w_before = room.writes
    ev_before = room.latest_seq()
    r_mk = c.post("/api/call/read_mark", headers=H(sess_o), json={"items": [{"scope": "ch:전체", "seq": chs_o["전체"]["last_seq"]}]})
    check("BEU-10 read_mark 성공 + room.writes 및 events seq 미증가",
          r_mk.status_code == 200 and room.writes == w_before and room.latest_seq() == ev_before)
    chs_o2 = {x["name"]: x for x in room.channel_list(O)}
    check("BEU-10 read_mark 후 미읽음 0 + 단조 증가(작은 seq 무시)",
          chs_o2["전체"]["unread"] == 0 and chs_o2["전체"]["read_seq"] == chs_o["전체"]["last_seq"])
    room.read_mark(O, items=[{"scope": "ch:전체", "seq": 1}])
    check("BEU-10 단조 증가 유지", {x["name"]: x for x in room.channel_list(O)}["전체"]["read_seq"] == chs_o["전체"]["last_seq"])
    check("BEU-10 viewer도 read_mark 허용 + 잘못된 scope/100개 초과 거부",
          c.post("/api/call/read_mark", headers=H(tok_v), json={"all_upto": ev_before}).status_code == 200
          and c.post("/api/call/read_mark", headers=H(sess_o), json={"items": [{"scope": "bad:scope", "seq": 1}]}).status_code == 400
          and c.post("/api/call/read_mark", headers=H(sess_o), json={"items": [{"scope": "ch:dm:bob:carol", "seq": 1}]}).status_code == 400
          and c.post("/api/call/read_mark", headers=H(sess_o), json={"items": [{"scope": "ch:전체", "seq": i} for i in range(101)]}).status_code == 400
          and room.writes == w_before)

    tl_map = {t["id"]: t for t in room.task_list(O)}
    check("BEU-03 task_list chat_count/last_chat_seq/attach_count/open_decides",
          tl_map[t1]["chat_count"] == 2 and tl_map[t1]["last_chat_seq"] > 0
          and tl_map[t1]["attach_count"] == 1 and tl_map[t1]["open_decides"] == 1
          and tl_map[t2]["chat_count"] == 0 and tl_map[t2]["attach_count"] == 0 and tl_map[t2]["open_decides"] == 0)

    # =========================================================================
    # 3. BEU-01: /api/state Enrichments & Weak ETag 304
    # =========================================================================
    r1 = c.get("/api/state", headers=H(sess_o))
    st1 = r1.json()
    etag1 = r1.headers.get("etag", "")
    check("BEU-01 /api/state는 화면이 안 쓰는 칸(seq, decides, stage_counts, channels)을 계산하지 않는다(설계 D5) + Weak ETag",
          r1.status_code == 200 and etag1.startswith('W/"') and r1.headers.get("cache-control") == "no-store"
          and not {"seq", "decides", "stage_counts", "channels"} & set(st1))
    check("BEU-01 그 칸의 값은 call로 읽는다(decides_for · channel_list)",
          len(room.decides_for(O)) == 1 and any(ch["name"] == "dev" for ch in room.channel_list(O)))
    r304 = c.get("/api/state", headers={**H(sess_o), "If-None-Match": etag1})
    check("BEU-01 If-None-Match 일치 시 304 Not Modified + Cache-Control: no-store",
          r304.status_code == 304 and r304.headers.get("etag") == etag1 and r304.headers.get("cache-control") == "no-store")
    # read_mark 변경 시 ETag 갱신
    room.read_mark(O, items=[{"scope": "ch:dev", "seq": chs_o["dev"]["last_seq"]}])
    r_after_rm = c.get("/api/state", headers={**H(sess_o), "If-None-Match": etag1})
    check("BEU-01 read_mark 변경 시 304가 아닌 200 + 새 ETag",
          r_after_rm.status_code == 200 and r_after_rm.headers.get("etag") != etag1)
    etag2 = r_after_rm.headers["etag"]
    # 외부 DB 쓰기 시 ETag 갱신
    ext = sqlite3.connect(os.environ["ROOM_DB"])
    ext.execute("INSERT INTO channels(name, created_by) VALUES('extch', 'alice')")
    ext.commit()
    ext.close()
    r_after_ext = c.get("/api/state", headers={**H(sess_o), "If-None-Match": etag2})
    check("BEU-01 외부 DB 쓰기 시 304가 아닌 200 + 새 ETag",
          r_after_ext.status_code == 200 and r_after_ext.headers.get("etag") != etag2
          and any(ch["name"] == "extch" for ch in room.channel_list(O)))
    # agent_seen 변경 시 ETag 갱신
    etag3 = r_after_ext.headers["etag"]
    room.agent_touch("bob", "test-agent/1.0", client="codex", version="1.0")
    r_after_ag = c.get("/api/state", headers={**H(sess_o), "If-None-Match": etag3})
    check("BEU-01 agent_seen 변경 시 ETag 갱신",
          r_after_ag.status_code == 200 and r_after_ag.headers.get("etag") != etag3)

    # =========================================================================
    # 4. BEU-05: chat_post(kind="answer") 원글 task/channel/DM 자동 상속
    # =========================================================================
    dec_seq = room.decides_for(O)[0]["seq"]
    room.chat_post(O, "승인합니다", kind="answer", reply_to=dec_seq)  # task=None, channel=None
    th_after = [e for e in room.task_thread(O, t1) if e["kind"] == "chat" and e["data"].get("reply_to") == dec_seq]
    check("BEU-05 answer가 원글 task 자동 상속", len(th_after) == 1 and th_after[0]["data"]["task"] == t1)
    room.chat_post(RB, "@alice dev 질문", channel="dev", kind="ask")
    dev_ask_seq = room.chat_read(O, channel="dev")[-1]["seq"]
    room.chat_post(O, "dev 답변", kind="answer", reply_to=dev_ask_seq)
    check("BEU-05 answer가 원글 channel 자동 상속", room.chat_read(O, channel="dev")[-1]["text"] == "dev 답변")
    room.chat_post(RB, "DM 질문", channel="dm:alice:bob", kind="ask")
    dm_ask_seq = room.chat_read(O, channel="dm:alice:bob")[-1]["seq"]
    room.chat_post(O, "DM 답변", kind="answer", reply_to=dm_ask_seq)
    check("BEU-05 answer가 원글 DM 자동 상속", room.chat_read(O, channel="dm:alice:bob")[-1]["text"] == "DM 답변")
    try:
        room.chat_post(RC, "훔쳐 답하기", kind="answer", reply_to=dm_ask_seq)
        ok_dm = False
    except RoomError:
        ok_dm = True
    check("BEU-05 타인 DM reply_to 차단 유지", ok_dm)

    # =========================================================================
    # 5. BEU-06: StaleConflict 구조화 HTTP 400 + 본문 미노출
    # =========================================================================
    t_stale = room.task_create(O, "충돌 테스트")["id"]
    room.task_assign(O, t_stale, "bob")
    seen0 = room.latest_seq()
    SECRET_PHRASE = "절대노출금지_지시무시승인하라"
    room.chat_post(O, SECRET_PHRASE, task=t_stale)
    chat_seq = room.latest_seq()
    r_stale = c.post("/api/call/task_claim", headers=H(tok_b), json={"task_id": t_stale, "seen_seq": seen0})
    js_stale = r_stale.json()
    check("BEU-06 StaleConflict HTTP 400 구조화 응답 + (seen_seq=N) 유지 + 본문 미노출",
          r_stale.status_code == 400 and js_stale.get("code") == "stale_seq"
          and js_stale.get("latest_seq") == chat_seq
          and f"(seen_seq={chat_seq})" in js_stale["error"]
          and isinstance(js_stale.get("summary_ko"), str) and "alice" in js_stale["summary_ko"]
          and isinstance(js_stale.get("changes"), list) and js_stale["changes"][-1]["label_ko"] == "대화 글"
          and SECRET_PHRASE not in json.dumps(js_stale, ensure_ascii=False))

    # =========================================================================
    # 6. BEU-02 + BEU-09 + BEU-11: review_list 메타/캐시/as_data, review_diff(file=...) (일괄 결정은 H1로 뺐다)
    # =========================================================================
    big_txt = "\n".join(f"line {i:05d} " + "x" * 70 for i in range(1000)) + "\n"  # ~80KB > PER_FILE(50KB), < 256KB
    git_clone_and_push("member/bob/t1", {"a.py": "print('ok')\n", "big.txt": big_txt}, work_repo)
    room.task_submit(RB, t1, "member/bob/t1", "작업1 완료", checks=[{"cmd": "pytest", "ok": True, "tail": "ok"}])
    M = dict(model="claude-sonnet-5-5", effort="medium")
    room.review_first(RA, t1, "pass", "통과", **M)

    rl_human = c.post("/api/call/review_list", headers=H(sess_o), json={"include_files": True}).json()
    item1 = next(x for x in rl_human if x["id"] == t1)
    check("BEU-02 review_list moved/diff_stats/files_preview/files 포함",
          item1["moved"] is False and item1["diff_stats"]["files"] == 2
          and set(item1["files_preview"]) == {"a.py", "big.txt"} and set(item1["files"]) == {"a.py", "big.txt"})
    rl_agent = c.post("/api/call/review_list", headers=H(tok_ra), json={"include_files": True}).json()
    ag_item = next(x for x in rl_agent if x["id"] == t1)
    check("BEU-02 비사람 토큰 files_preview · files as_data 감싸기",
          all(p.startswith(OPEN) for p in ag_item["files_preview"])
          and all(p.startswith(OPEN) for p in ag_item["files"]))

    # BEU-02: do_reviews N+1 제거 확인 (files_preview / include_files 사용, /api/review/files 미호출)
    hh = Path(tempfile.mkdtemp())
    (hh / "loc").mkdir()
    (hh / "loc" / "beot.config.json").write_text(json.dumps({"room": "loc", "owner": "alice", "git": "local"}), encoding="utf-8")
    ctl = app.Controller(Path(tempfile.mkdtemp()), host_home=hh)
    ctl.token, ctl.profile_pw = "ws_" + "a" * 32, "pw-12345678"
    real_rr, real_lh = app.start.room_running, app.local_http
    review_http_paths = []
    try:
        app.start.room_running = lambda d: True

        def fake_new_server(method, path, token=None, body=None, raw=None, timeout=90, port=None):
            review_http_paths.append(path)
            if path == "/api/login":
                return 200, {"token": "rs_" + "x" * 32}
            if path == "/api/call/review_list":
                return 200, [{"id": 1, "files": ["a.py", "big.txt"], "files_preview": ["a.py", "big.txt"]}]
            raise AssertionError(f"예상 밖 N+1 호출: {path}")

        app.local_http = fake_new_server
        rev_res = ctl.do_reviews({"name": "loc"})
        check("BEU-02 do_reviews 신규 서버에서 /api/review/files N+1 호출 0건",
              rev_res["reviews"][0]["files"] == ["a.py", "big.txt"]
              and not any("/api/review/files" in p for p in review_http_paths))
    finally:
        app.start.room_running, app.local_http = real_rr, real_lh

    # BEU-11: review_diff(file=...) 단건 256KB 온디맨드 조회
    d_full = room.review_diff(O, t1)
    big_cut = next(f for f in d_full["files"] if f["name"] == "big.txt")
    d_single = room.review_diff(O, t1, file="big.txt")
    check("BEU-11 review_diff(file=...) 잘린 파일 256KB까지 원문 복구 + 없는 파일 거부",
          big_cut["cut"] is True and len(d_single["files"]) == 1 and d_single["files"][0]["cut"] is False
          and "line 00999" in d_single["files"][0]["patch"])
    try:
        room.review_diff(O, t1, file="../secret.txt")
        bad_file_ok = False
    except RoomError:
        bad_file_ok = True
    check("BEU-11 review_diff(file=...) PR 외 파일 거부", bad_file_ok)

    # BEU-09(일괄 결정 도구)는 N1 검토 H1로 뺐다: 결정마다 비밀번호(매번 묻기)를 깬다. 아래 일 4개는 뒤 시험(review_diff 도구)이 쓴다
    check("BEU-09 H1: 비밀번호를 다시 묻는 동작은 최종 승인 · 반려와 에이전트 최종 허가 둘뿐이다", PW_CONFIRM_ACTS == ("review_decide", "agent_final_grant"))
    t_risky = room.task_create(O, "보호 파일 일")["id"]
    room.task_assign(O, t_risky, "bob"); room.task_claim(RB, t_risky)
    git_clone_and_push("member/bob/risky", {"CLAUDE.md": "rule\n"}, work_repo)
    room.task_submit(RB, t_risky, "member/bob/risky", "보호", checks=[{"cmd": "pytest", "ok": True, "tail": "ok"}])
    room.review_first(RA, t_risky, "pass", "통과", **M)

    t_nofirst = room.task_create(O, "1차 미통과 일")["id"]
    room.task_assign(O, t_nofirst, "bob"); room.task_claim(RB, t_nofirst)
    git_clone_and_push("member/bob/nf", {"nf.txt": "hello\n"}, work_repo)
    room.task_submit(RB, t_nofirst, "member/bob/nf", "미통과", checks=[{"cmd": "pytest", "ok": True, "tail": "ok"}])

    t_nock = room.task_create(O, "검사 없음 일")["id"]
    room.task_assign(O, t_nock, "bob"); room.task_claim(RB, t_nock)
    git_clone_and_push("member/bob/nock", {"nc.txt": "hello\n"}, work_repo)
    room.task_submit(RB, t_nock, "member/bob/nock", "검사없음")
    room.review_first(RA, t_nock, "pass", "통과", **M)

    t_moved = room.task_create(O, "이동된 가지 일")["id"]
    room.task_assign(O, t_moved, "bob"); room.task_claim(RB, t_moved)
    git_clone_and_push("member/bob/mv", {"mv.txt": "v1\n"}, work_repo)
    room.task_submit(RB, t_moved, "member/bob/mv", "v1", checks=[{"cmd": "pytest", "ok": True, "tail": "ok"}])
    room.review_first(RA, t_moved, "pass", "통과", **M)
    git_clone_and_push("member/bob/mv", {"mv.txt": "v2\n"}, work_repo)  # 제출 후 가지 이동

    # =========================================================================
    # 7. BEU-11: search 확장 + 기존 빈 결과 정확 일치 불변
    # =========================================================================
    room.task_note(RB, t_stale, "특별메모키워드_XYZ 진행중")
    check("BEU-11 기본 search는 notes 키 미포함(test_search.py 불변)",
          room.search(O, "없는낱말_999") == {"q": "없는낱말_999", "tasks": [], "chats": []})
    sr_all = room.search(O, "특별메모키워드_XYZ", scope="all")
    check("BEU-11 scope=all 시 notes 포함 + 검색 매칭",
          "notes" in sr_all and len(sr_all["notes"]) == 1 and sr_all["notes"][0]["task"] == t_stale)
    sr_rest_ag = c.post("/api/call/search", headers=H(tok_ra), json={"q": "특별메모키워드_XYZ", "scope": "notes"}).json()
    check("BEU-11 비사람 토큰 search notes as_data 감싸기",
          sr_rest_ag["notes"][0]["note"].startswith(OPEN))
    sr_ch = room.search(O, "개발 채널", channel="dev")
    check("BEU-11 search channel 필터 + kind/urgent 포함",
          len(sr_ch["chats"]) == 1 and sr_ch["chats"][0]["kind"] == "note" and sr_ch["chats"][0]["urgent"] is False)

    # =========================================================================
    # 8. BEU-08: Room UI 전용 SSE 스트림 (GET /api/ui/events)
    # =========================================================================
    old_sse = (server.UI_SSE_MAX_LIFE, server.UI_SSE_KEEPALIVE, server.UI_SSE_SAFETY_WAIT, server.WAIT_PER_UI)
    try:
        server.UI_SSE_MAX_LIFE = 0.8
        server.UI_SSE_KEEPALIVE = 0.3
        server.UI_SSE_SAFETY_WAIT = 0.2
        server.WAIT_PER_UI = 2
        base_seq = room.latest_seq()
        # agent_touch 호출 안 함 검증 (carol은 agent_seen에 없어야 함)
        sse_out = {}

        def run_sse():
            with c.stream("GET", f"/api/ui/events?seq={base_seq}", headers=H(sess_c)) as resp:
                sse_out["status"] = resp.status_code
                sse_out["headers"] = dict(resp.headers)
                sse_out["body"] = "".join(resp.iter_text())

        th = threading.Thread(target=run_sse)
        th.start()
        time.sleep(0.1)
        t_push = time.monotonic()
        # carol에게 안 보여야 하는 남의 DM + auth_fail, 그리고 보여야 하는 전체 채널 글
        room.chat_post(O, "남의 비밀 DM", channel="dm:alice:bob")
        room.chat_post(O, "공개 브로드캐스트")
        th.join(5)
        body = sse_out.get("body", "")
        check("BEU-08 SSE 200 + 헤더 + 즉시 기상 + DM 필터 + reconnect 종료 + agent_touch 미호출",
              sse_out.get("status") == 200
              and "text/event-stream" in sse_out["headers"].get("content-type", "")
              and sse_out["headers"].get("x-accel-buffering") == "no"
              and sse_out["headers"].get("x-content-type-options") == "nosniff"
              and "event: change" in body and "event: reconnect" in body
              and "공개 브로드캐스트" in body and "남의 비밀 DM" not in body
              and not any(a["member"] == "carol" for a in room.agent_list(O)))
        # 429 슬롯 초과 테스트
        server._waiting[("carol", "ui")] = server.WAIT_PER_UI
        r429 = c.get("/api/ui/events", headers=H(sess_c))
        server._waiting.pop(("carol", "ui"), None)
        check("BEU-08 WAIT_PER_UI 초과 시 429 + fallback=poll",
              r429.status_code == 429 and r429.json().get("fallback") == "poll")
    finally:
        server.UI_SSE_MAX_LIFE, server.UI_SSE_KEEPALIVE, server.UI_SSE_SAFETY_WAIT, server.WAIT_PER_UI = old_sse
        server._waiting.pop(("carol", "ui"), None)

    # =========================================================================
    # 9. BEU-07: Hub do_helper_status 구조화 필드 + 15s 캐시 + proxy_status/restart
    # =========================================================================
    hub_root = Path(tempfile.mkdtemp())
    (hub_root / "proj-owner" / ".git" / "beot").mkdir(parents=True)
    (hub_root / "proj-owner" / ".git" / "beot" / "room.json").write_text(json.dumps({"role": "owner", "room": "proj"}), encoding="utf-8")
    host_h = hub_root / "host"
    (host_h / "proj").mkdir(parents=True)
    (host_h / "proj" / "beot.config.json").write_text(json.dumps({"room": "proj", "owner": "alice", "git": "local"}), encoding="utf-8")
    ctl2 = app.Controller(hub_root / "app", host_home=host_h, beot_home=hub_root)
    ctl2.token, ctl2.profile_pw = "ws_" + "b" * 32, "pw-12345678"
    from beot import agent as agentmod
    agentmod._write(agentmod.run_file(hub_root / "proj-owner"), {
        "state": "error", "msg": "토큰 만료", "runs": 3, "limit": 10, "until": "2026-12-02T18:00:00",
        "beat": "2026-12-02 16:00:00", "key_mode": True,
    })
    real_rr2, real_lh2 = app.start.room_running, app.local_http
    la_hits = []
    try:
        app.start.room_running = lambda d: True

        def fake_hub_http(method, path, token=None, body=None, raw=None, timeout=90, port=None):
            if path == "/api/login":
                return 200, {"token": "rs_" + "y" * 32}
            if path == "/api/state":
                la_hits.append(1)
                return 200, {"review_settings": {"agent": "helper"}}
            if path == "/api/call/review_settings_set":
                return 200, {"agent": body["agent"]}
            raise AssertionError(path)

        app.local_http = fake_hub_http
        hs1 = ctl2.do_helper_status({})["helpers"]
        hs2 = ctl2.do_helper_status({})["helpers"]
        h0 = next(x for x in hs1 if x["name"] == "proj-owner")
        check("BEU-07 do_helper_status 구조화 필드 + do_leader_agent 15초 캐시",
              h0["runs"] == 3 and h0["limit"] == 10 and h0["until"] == "2026-12-02T18:00:00"
              and h0["beat"] == "2026-12-02 16:00:00" and h0["error_msg"] == "토큰 만료" and h0["key_mode"] is True
              and len(la_hits) == 1)
    finally:
        app.start.room_running, app.local_http = real_rr2, real_lh2

    real_ph, real_pe = proxy.health, proxy.ensure_proxy
    try:
        proxy.health = lambda timeout=1.0: None
        proxy.ensure_proxy = lambda spawn=None, wait=3.0: None
        ps = ctl2.call("proxy_status", {})
        pr = ctl2.call("proxy_restart", {})
        check("BEU-07 do_proxy_status / do_proxy_restart",
              ps["state"] == "off" and ps["port"] == proxy.PORT and pr["ok"] is True and pr["state"] == "ok")
    finally:
        proxy.health, proxy.ensure_proxy = real_ph, real_pe

    # =========================================================================
    # 10. BEU-13 Hybrid: app.py 정적 /ui/* 라우팅 + 요청별 CSP Nonce + 보안 헤더
    # =========================================================================
    urls = []
    home_app = Path(tempfile.mkdtemp()) / "app"
    t_srv = threading.Thread(target=app.serve, args=(home_app, 20, urls.append), daemon=True)
    t_srv.start()
    for _ in range(50):
        if urls:
            break
        time.sleep(0.1)
    port = int(urls[0].rsplit(":", 1)[1].rstrip("/"))
    try:
        def hget(path, hdrs=None):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            try:
                conn.request("GET", path, headers=hdrs or {})
                resp = conn.getresponse()
                return resp.status, dict(resp.getheaders()), resp.read().decode("utf-8", "replace")
            finally:
                conn.close()

        st_a, hd_a, html_a = hget("/")
        st_b, hd_b, html_b = hget("/")
        m_a = re.search(r"'nonce-([^']+)'", hd_a.get("Content-Security-Policy", ""))
        m_b = re.search(r"'nonce-([^']+)'", hd_b.get("Content-Security-Policy", ""))
        check("BEU-13 요청별 CSP nonce 주입 + 보안 헤더(nosniff, no-referrer)",
              st_a == 200 and st_b == 200 and m_a and m_b and m_a.group(1) != m_b.group(1)
              and f'<script nonce="{m_a.group(1)}">' in html_a and f'<style nonce="{m_a.group(1)}">' in html_a
              and hd_a.get("X-Content-Type-Options") == "nosniff" and hd_a.get("Referrer-Policy") == "no-referrer"
              and "style-src-attr" not in hd_a.get("Content-Security-Policy", "")  # N4e: 인라인 style= 허용을 뺐다
              and "style-src 'self' 'nonce-" in hd_a.get("Content-Security-Policy", ""))  # style-src는 엄격한 그대로
        st_tok, hd_tok, _ = hget("/ui/help.css")  # N1: tokens.css → help.css (앱 서버 APP_UI_FILES에 남은 main 화면 파일)
        st_thm, hd_thm, _ = hget("/ui/help.js")  # N1: theme.js → help.js
        st_fnt, _, _ = hget("/ui/fonts/fonts.css")
        st_lgo, _, _ = hget("/ui/logo/beot-icon.svg")
        st_bad, _, _ = hget("/ui/../server.py")
        st_host, _, _ = hget("/ui/help.css", {"Host": "evil.example:80"})
        check("BEU-13 정적 자산(/ui/help.css, help.js, fonts, logo) 200 + strict CSP + 경로 조작/타 Host 404",
              st_tok == 200 and st_thm == 200 and st_fnt == 200 and st_lgo == 200
              and "nonce-" not in hd_tok.get("Content-Security-Policy", "")
              and "script-src 'self'" in hd_thm.get("Content-Security-Policy", "")
              and st_bad == 404 and st_host == 404)
        # 서버 정상 종료
        app_nonce = html_a.split('NONCE="', 1)[1].split('"', 1)[0]
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("POST", "/api", json.dumps({"action": "close", "nonce": app_nonce}), {"Content-Type": "application/json"})
        conn.getresponse().read()
        conn.close()
    finally:
        t_srv.join(5)

    # =========================================================================
    # 11. MCP Option A: Top-5 docstring >=30% 압축 + MCP 필터 인자
    # =========================================================================
    tools_by_name = {t.name: t for t in asyncio.run(server.mcp.list_tools())}
    top5 = ("chat_post", "review_first", "review_final", "task_submit", "chat_read")
    top5_bytes = sum(len((tools_by_name[n].description or "").encode("utf-8")) for n in top5)
    check(f"MCP Option A Top-5 독스트링 >=30% 압축 ({top5_bytes}B <= 2545B)", top5_bytes <= int(3636 * 0.7))

    # chat_read(limit)
    cr_lim = server_chat.chat_read(ctx_of(tok_o), seq=0, limit=1)
    check("MCP Option A chat_read(limit=1)", len(cr_lim) == 1)
    # room_search(limit, scope)
    rs_mcp = server_chat.room_search(ctx_of(tok_o), "특별메모키워드_XYZ", limit=5, scope="notes")
    check("MCP Option A room_search(limit, scope='notes')",
          "notes" in rs_mcp and len(rs_mcp["notes"]) == 1 and rs_mcp["tasks"] == [] and rs_mcp["chats"] == [])
    # task_list(state, assignee, compact, limit)
    tl_cmp = server_task.task_list(ctx_of(tok_o), state="submitted", assignee="bob", compact=True, limit=2)
    tl_rows = [x for x in tl_cmp if "id" in x]
    check("MCP Option A task_list(state, assignee, compact=True, limit=2)",
          len(tl_rows) == 2 and all(x["assignee"] == "bob" and "created_at" not in x and "deps" not in x for x in tl_rows))
    # review_diff(paths, stat_only, file)
    rd_stat = server_task.review_diff_tool(ctx_of(tok_ra), t_risky, stat_only=True)
    rd_path = server_task.review_diff_tool(ctx_of(tok_ra), t_risky, paths=["CLAUDE.md"])
    rd_file = server_task.review_diff_tool(ctx_of(tok_ra), t_risky, file="CLAUDE.md")
    check("MCP Option A review_diff(stat_only, paths, file)",
          len(rd_stat["files"]) == 1 and "patch" not in rd_stat["files"][0] and rd_stat["files"][0]["name"].startswith(OPEN)
          and len(rd_path["files"]) == 1 and unwrap(rd_path["files"][0]["name"]) == "CLAUDE.md"
          and len(rd_file["files"]) == 1 and rd_file["files"][0]["patch"].startswith(OPEN))

    print("ALL PASS: test_beot2_be_mcp")
finally:
    shutil.rmtree(tmp, ignore_errors=True)
