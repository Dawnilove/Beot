"""계획서 `마감:` 항목 검사(해석·미리보기·가져오기). 실행: python tests\\test_plan_due.py"""
import _path  # noqa: F401
from _human import human  # noqa: E402
import json
import os
import tempfile

from beot import plan
from beot.room import Room


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


DOC = """# 계획서: 시험
인원: 2
- [a] 기획서 쓰기 | 담당: 팀원1 | 마감: 2026-11-30
  - [b] 화면 시안 | 담당: 팀원2
    설명 한 줄
    마감: 2026-12-05
- [c] 정리 | 마감：2026-12-31
- [d] 마감 없음
"""
r = plan.parse(DOC)
it = {x["key"]: x for x in r["items"]}
check("오류 없이 해석한다", not r["errors"])
check("`| 마감:` 항목을 읽는다(전각 콜론도)", it["a"]["due"] == "2026-11-30" and it["c"]["due"] == "2026-12-31")
check("들여쓴 `마감: 날짜` 줄을 읽고 설명에는 넣지 않는다", it["b"]["due"] == "2026-12-05" and it["b"]["body"] == "설명 한 줄")
check("마감이 없으면 None", it["d"]["due"] is None)

bad = plan.parse("인원: 1\n- [a] 일 | 마감: 2026-02-30\n- [b] 일2 | 마감: 내일\n- [c] 일3 | 마감: 2026-11-01 | 마감: 2026-11-02\n")
msgs = [e["msg"] for e in bad["errors"]]
check("없는 날짜·형식 틀림·중복은 오류(가져올 수 없다)", len(msgs) == 3 and all("마감" in m for m in msgs) and "두 번" in msgs[2])
check("알 수 없는 항목 안내에 마감이 들어간다", "마감" in plan.parse("인원: 1\n- [a] 일 | 기한: 3\n")["errors"][0]["msg"])

# 가져오기: 마감일이 일에 들어가고 기록에도 남는다
room = Room(os.path.join(tempfile.mkdtemp(), "room.db"))
room.init("alice")
O = human(room, "alice")
room.admin_add("bob", "member")
STRICT = DOC.replace("팀원1", "alice").replace("팀원2", "bob").replace("- 마감 없음", "- [d] 마감 없음")
STRICT = "\n".join(ln for ln in STRICT.splitlines() if not ln.startswith("인원"))
check("엄격 해석(M6)에서도 마감을 읽는다", [x["due"] for x in plan.parse(STRICT, strict=True)["items"]] == ["2026-11-30", "2026-12-05", "2026-12-31", None])
room.plan_sync(STRICT, "c1", "upload")  # 가져오기 대신 계획서 갱신(M6-13)
tasks = {t["title"]: t for t in room.task_list(O)}
check("가져온 일에 마감일이 들어간다", tasks["기획서 쓰기"]["due"] == "2026-11-30" and tasks["화면 시안"]["due"] == "2026-12-05" and tasks["정리"]["due"] == "2026-12-31" and not tasks["마감 없음"].get("due"))
ev = [json.loads(e["data"]) for e in room.events_since(O, 0) if e["kind"] == "task_create"]
check("task_create 기록에 due가 남는다", {d["title"]: d.get("due") for d in ev}["기획서 쓰기"] == "2026-11-30")
print("ALL PASS")
