"""TF 의견 모드 · 규칙 문서의 서버 경계를 확인한다."""
from test_orca_mode import room, O, RA, B, submitted, row, fails, check, first_pass
from beot import app_alerts

room.review_settings_set(O, agent="orca", mode="note")
t = submitted()
for verdict in ("pass", "reject"):
    check("의견 모드는 에이전트의 1차 판정을 막는다", "의견 모드" in fails(room.review_first, RA, t, verdict, "의견"))
check("의견 모드는 최종 검토를 막는다", "의견 모드" in fails(room.review_final, RA, t, "human", "이유", row(t)["sha"], "", ""))
check("의견 모드는 사람의 최종 검토 허가도 막는다", "의견 모드" in fails(room.agent_final_grant, O, t, row(t)["sha"]))
check("의견 모드는 1차 관문을 뺀다", not row(t)["first_needed"] and row(t)["review_mode"] == "note")
room.review_decide(O, t, True)
check("사람은 skip_first 없이 승인한다", t not in [r["id"] for r in room.review_list(O)])
check("에이전트는 설정을 못 바꾼다", "사람" in fails(room.review_settings_set, RA, mode=""))
check("팀원은 설정을 못 바꾼다", bool(fails(room.review_settings_set, B, doc_paths=[])))
check("모르는 모드를 거부한다", bool(fails(room.review_settings_set, O, mode="full")))
room.review_settings_set(O, agent="helper")
check("도우미는 저장된 note를 무시한다", row(submitted())["first_needed"])
first_pass(submitted(), model=room.review_settings_get(O)["model"], effort=room.review_settings_get(O)["effort"])
for agent, mode, expected in (("orca", "note", False), ("helper", "note", True), ("orca", "", True)):
    check("알림 관문도 서버와 같다", app_alerts.ctx_of("p", {"limits": {"first_gate": 1}, "review_settings": {"agent": agent, "mode": mode}})["first_gate"] == expected)

for paths in (["../a.md"], ["/a.md"], ["C:/a.md"], ["a\\b.md"], ["a.txt"], ["a/*.md"], ["a.md"] * 11, "a.md", [1]):
    check("틀린 문서 경로를 거부한다", bool(fails(room.review_settings_set, O, doc_paths=paths)))
settings = room.review_settings_set(O, doc_paths=["docs/규칙.md"])
check("허용 문서는 자동 보호한다", "docs/규칙.md" in settings["protect_paths"])
check("보호 경로 변경으로 허용 문서를 빼지 못한다", "docs/규칙.md" in room.review_settings_set(O, protect_paths=[])["protect_paths"])
check("옛 프로젝트는 경로 읽기를 거부한다", "옮긴 프로젝트" in fails(room.doc_read, RA, "docs/규칙.md"))
room.migrated = lambda: True
room._main = lambda: "main"
room.git.read_file = lambda path, head: b"rules" if path == "docs/규칙.md" else b"x" * 65537
check("허용 문서는 main에서 읽는다", room.doc_read(RA, "docs/규칙.md")["content"] == "rules")
check("목록 밖 문서는 거부한다", "허용된 문서" in fails(room.doc_read, RA, "docs/다른.md"))
check("계획서 별칭은 옛 허용 목록에 없으므로 자동으로 열지 않는다", "허용된 문서" in fails(room.doc_read, RA, "계획서"))
room.review_settings_set(O, doc_paths=["docs/큰.md"])
check("64KB 초과 문서를 거부한다", "64KB" in fails(room.doc_read, RA, "docs/큰.md"))
print("OK")
