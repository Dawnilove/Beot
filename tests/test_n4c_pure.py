"""N4c 새 화면(팀원 · 접속 기록 · 관리)의 순수 함수를 파일에서 떼어 node로 돌린다(node가 없으면 건너뛴다).
memSteps(권한 사다리 4칸) · memLimitError(한도 검사) · memLogRows(접속 실패 · IP를 한 목록으로) · memLogByAddr(주소마다 7일 눈금). 실행: python test_n4c_pure.py"""
import _path  # noqa: F401
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from _js import grab, ui_source


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


if not shutil.which("node"):
    print("SKIP node가 없어 화면 함수 시험을 건너뛴다")
    raise SystemExit(0)
app = ui_source()
limits = app[app.index("const memLimits"):app.index("\n];", app.index("const memLimits")) + 3]
js = "\n".join([limits, grab(app, "memSteps"), grab(app, "memLimitError"), grab(app, "memLogRows"), grab(app, "memLogByAddr"), r"""
const spec = (k) => memLimits.find((l) => l.key === k);
const WHY = { unknown: "올바르지 않은 토큰", pw_wrong: "올바르지 않은 비밀번호" };
const fails = [
  { ts: "2026-12-03T02:10:00", member: "?", source: "198.51.100.23", why: "unknown", via: "room" },
  { ts: "2026-12-03T03:11:00", member: "?", source: "198.51.100.23", why: "unknown", via: "room" },
  { ts: "2026-12-03T13:40:00", member: "kim", source: "203.0.113.7", why: "pw_wrong", via: "none" },
  { ts: "2026-12-02T13:40:00", member: "kim", source: "203.0.113.7", why: "pw_wrong", via: "none" },
];
const ips = [
  { ts: "2026-12-03T14:58:00", member: "demo", ip: "203.0.113.10", first: true, via: "session" },
  { ts: "2026-12-03T09:00:00", member: "miseong", client: "codex 0.9", first: false, via: "agent" },
];
const days = ["11-27", "11-28", "11-29", "11-30", "12-01", "12-02", "12-03"];
const rows = memLogRows(fails, ips, WHY);
const addr = memLogByAddr(rows, days);
const by = (w) => addr.find((a) => a.where === w);
console.log(JSON.stringify({
  owner: memSteps({ role: "owner" }), viewer: memSteps({ role: "viewer" }), plain: memSteps({ role: "member" }),
  rev: memSteps({ role: "member", can_review: true }), prot: memSteps({ role: "member", can_review: true, can_review_protected: true }),
  off: memSteps({ role: "member", can_review: true, revoked: true }),
  c1: memLimitError(spec("chain_max"), "1"), c0: memLimitError(spec("chain_max"), "0"), c2: memLimitError(spec("chain_max"), "2"), c101: memLimitError(spec("chain_max"), "101"),
  t19: memLimitError(spec("thread_day_posts"), "19"), t20: memLimitError(spec("thread_day_posts"), "20"), blank: memLimitError(spec("runaway_posts"), ""), dec: memLimitError(spec("runaway_posts"), "12.5"),
  n: rows.length, failRows: rows.filter((r) => r.kind === "fail").map((r) => [r.where, r.n, r.who, r.text]),
  kinds: rows.map((r) => r.kind + (r.client ? "!" : "")),
  a23: { fails: by("198.51.100.23").fails, who: by("198.51.100.23").who, last7: by("198.51.100.23").cnt[6] },
  k7: { f: by("203.0.113.7").cnt.map((c) => c.f), fails: by("203.0.113.7").fails },
  s10: by("203.0.113.10").cnt[6], codex: by("codex 0.9").client,
  order: addr.map((a) => a.where),
}));
"""])
f = Path(tempfile.mkdtemp()) / "t.js"
f.write_text(js, encoding="utf-8")
o = json.loads(subprocess.run(["node", str(f)], capture_output=True, text=True, encoding="utf-8", check=True).stdout)
check("권한 사다리: 리더 4칸 · 보기 전용 1칸 · 팀원 2칸", o["owner"] == [True] * 4 and o["viewer"] == [True, False, False, False] and o["plain"] == [True, True, False, False])
check("권한 사다리: 검토 → 보호 경로 승인 순으로 한 칸씩 늘고, 내보낸 팀원은 0칸", o["rev"] == [True, True, True, False] and o["prot"] == [True] * 4 and o["off"] == [False] * 4)
check("한도 검사: 연쇄 한도는 0 또는 2~100(1은 안 된다)", o["c1"] and not o["c0"] and not o["c2"] and o["c101"])
check("한도 검사: 범위 밖 · 빈 칸 · 소수는 거부, 범위 안은 통과", o["t19"] and not o["t20"] and o["blank"] and o["dec"])
check("접속 기록: 같은 주소 · 이유 · 이름 · 날의 실패는 1줄로 묶고 횟수를 센다", ["198.51.100.23", 2, "", "올바르지 않은 토큰"] in o["failRows"] and o["n"] == 5)
check("접속 기록: 새 IP · 새 프로그램 · 접속을 가른다", sorted(o["kinds"]) == ["fail", "fail", "fail", "ip", "new!"])
check("주소 묶음: 실패 횟수 · 쓴 사람 · 오늘 칸", o["a23"]["fails"] == 2 and o["a23"]["who"] == [] and o["a23"]["last7"]["f"] == 2)
check("주소 묶음: 날마다 칸에 센다(어제 1 · 오늘 1)", o["k7"]["f"] == [0, 0, 0, 0, 0, 1, 1] and o["k7"]["fails"] == 2)
check("주소 묶음: 접속 칸 · 프로그램 구분 · 마지막 시각 순", o["s10"]["s"] == 1 and o["codex"] is True and o["order"][0] == "203.0.113.10")
print("ALL PASS")
