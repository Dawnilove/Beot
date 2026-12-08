"""ux-c: 프로젝트 화면 UX 지적 6건(U9~U13 · U15). 순수 함수는 node로, 나머지는 소스 글자로 확인한다(node가 없으면 순수 함수만 건너뛴다)."""
import _path  # noqa: F401
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from _js import UI, ui_source


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


src = ui_source()


def const_line(name):
    """const name = ...; 한 줄(화살표 함수)을 떼어 낸다."""
    i = src.index(f"const {name} = ")
    return src[i:src.index("\n", i)]


check("N5: 검토 설명은 '제출은 …'(0건에서 '제출 1건'으로 읽히지 않는다)", "제출은 1차 검토(리더 에이전트) → 최종 검토(사람) → 병합 순서로 간다." in src and "제출 1건은 1차 검토" not in src)
check("N5: help.json에 옛 글이 없다", "제출 1건은 1차 검토" not in (UI / "help.json").read_text(encoding="utf-8"))

files = src[src.index("function skelFiles("):src.index("function skelConnect(")]
css = {n: (UI / n).read_text(encoding="utf-8") for n in ("files.css", "tasks.css", "talk.css", "members.css")}

# U9 파일 보기
check("U9 올리기 줄: 기본 [파일 선택] 입력은 숨기고 앱 단추 모양 라벨로 연다", 'type: "file"' in files and "files-pick-btn" in files and ".up .pick" in css["files.css"].replace('input[type=file]', ""))
check("U9 올리기 줄: 입력 안내가 잘리지 않게 짧다", 'placeholder: "폴더(비우면 맨 위)"' in files)
check("U9 설명 5줄 → 짧은 1줄이고 용어(git pull · main)가 본문에 없다", "git pull" not in files and "(main)" not in files)
check("U9 자세한 설명은 data-help(files · files_up)로 간다", 'data-help": "files"' in files and 'data-help": "files_up"' in files)
check("U9 끌어 놓기 안내가 올리기 줄 앞에 있다", "파일을 끌어 놓거나" in files)

# U10 검토 보기
review = src[src.index("function skelReview("):]
check("U10 검토: 줄이 없으면 단계 머리글을 숨긴다", 'classList.toggle("empty"' in src and ".gates.empty .gates-head" in css["tasks.css"])
check("U10 검토: 빈 상태 글은 다음 행동 1줄이다", "검토할 제출이 없다. 다음: 팀원이 제출하면 여기서 승인한다" in src and "검토할 제출이 없다. 팀원이나" not in src)  # U-84: 옆 패널은 숨긴다

# U11 프로젝트 관리
manage = src[src.index("function skelManage("):src.index("function skelLog(")]
check("U11 관리: 페이지 제목(h1)이 상태 카드 · 설정 격자보다 앞에 있다", manage.index('el("h1"') < manage.index('"mg-grid"'))
check("U11 관리: '눈금의 점이 지금 값' 설명을 지웠다", "눈금의 점이" not in src)

# U12 대화형 보기
check("U12 대화: 접힌 새 일 상자에 눌러서 일 보기 글이 있다", "눌러서 일 보기" in src)
check("U12 대화: 일 목록 이름은 1줄 말줄임이고 전체 이름 툴팁(title)이 있다", ".tk-i .t { flex:1; min-width:0; overflow:hidden; white-space:nowrap; text-overflow:ellipsis;" in css["talk.css"] and "-webkit-line-clamp" not in css["talk.css"] and 'title: `#${t.id} ${t.title}`' in src)

# U13 일 상세
check("U13 상세: [임시 담당]은 조건이 안 맞아도 보이고 비활성 + 이유 글이다", "계획서 담당이 있는 일만 된다" in src and "lendOff" in src)

# U15 프로젝트 대시보드
check("U15 대시보드: 활동 없는 팀원 줄은 요일 칸을 접고 한 줄 요약이다", "memberQuiet(r)" in src and "이 기간 완료한 일이 없다" in src and ".member .quiet" in css["tasks.css"])
check("U15 대시보드: 모든 팀원이 조용하면 요일 눈금과 오늘 틀도 접는다", ".ledger.quiet" in css["tasks.css"])

# bal-fix: 배치 균형 P1 ~ P8
tokens = (UI / "tokens.css").read_text(encoding="utf-8")
check("P1 옆 패널 규격: tokens.css에 폭 · 간격 변수가 있다", "--split-side: 360px" in tokens and "--split-gap: 24px" in tokens)
split_rules = [(n, k) for n, ks in (("members.css", ('.mem-grid, .mg-grid, .log-grid {',)), ("files.css", ('.ftwo {',)),
               ("tasks.css", ('.view[data-v="tasks"].has-panel {', '.view[data-v="record"] .rec {', '.view[data-v="mine"] .rv {', '.view[data-v="review"] .rv {'))) for k in ks]
check("P1 옆 패널 규격: 5개 화면이 토큰을 쓰고 옛 고정 폭이 없다",
      all("var(--split-side)" in next(l for l in css[n].splitlines() if l.startswith(k)) and "var(--split-gap)" in next(l for l in css[n].splitlines() if l.startswith(k)) for n, k in split_rules))
members_js = src[src.index("function skelMembers("):src.index("function skelManage(")]
log_js = src[src.index("function skelLog("):]
check("P2 멤버 · 접속 기록: 머리글이 격자(mem-grid · log-grid) 앞에 있다", members_js.index('class: "head"') < members_js.index('"mem-grid"') and log_js.index('class: "head"') < log_js.index('"log-grid"'))
check("P3 홈 숫자 줄: 격자이고 항목 폭 상한이 없다", "grid-template-columns:repeat(auto-fit,minmax(150px,1fr))" in css["tasks.css"] and "max-width:220px" not in css["tasks.css"])
check("P4 팀원 실적: 안내 글은 왼쪽 맞춤, 제목은 다른 제목과 같은 선", ".member .quiet { grid-column:2 / -1; font-size:var(--fs-xs); color:var(--dim); text-align:left; }" in css["tasks.css"] and "margin:0 0 0 -17px" in css["tasks.css"])
check("P5 기록 표: 머리글 · 날짜 칸은 줄을 바꾸지 않는다", ".itab th, .itab td:first-child { white-space:nowrap; }" in css["tasks.css"])
check("P6 타임라인: 그림 폭이 영역 폭을 따르고 오른쪽 끝 눈금은 오른쪽 맞춤이다", "CW = Math.max(620, Math.min(1500," in src and '"text-anchor": "end"' in src)
check("P7 흐름: 맞춤 배율은 85% 아래로 줄지 않고 그림은 가운데에 선다", "FIT_MIN = 0.85" in src and "Math.max(FIT_MIN, fitZoom(" in src and ".fl-size { position:relative; margin:0 auto; }" in css["tasks.css"])
check("P8 내 일: 첫 블록도 왼쪽 기준선이 같고 막대는 밖에 그린다", ".lane.me { position:relative; }" in css["tasks.css"] and "left:-12px" in css["tasks.css"])
check("검토 지적: 타임라인은 상세 패널을 뺀 본문 폭 · '오늘' 글자도 끝 보정 · 숨은 흐름은 맞춤 건너뜀",
      'querySelector("#tasks-box")' in src and "tick(X(now), 26" in src and "sc.clientWidth > 0 ?" in src)
check("검토 지적: 좁은 폭(760)에서 제목 당김과 내 차례 안쪽 여백을 풀었다", ".ledger-head .t { margin-left:0; }" in css["tasks.css"] and ".lane.me { padding-left:12px; }" not in css["tasks.css"])

if not shutil.which("node"):
    print("SKIP node가 없어 순수 함수 시험을 건너뛴다")
    raise SystemExit(0)
lim = src[src.index("const memLimits"):src.index("\n];", src.index("const memLimits")) + 3]
js = "\n".join([lim, *(const_line(n) for n in ("memLimitText", "memLimitNote", "memberQuiet")), r"""
const spec = (k) => memLimits.find((l) => l.key === k);
console.log(JSON.stringify({
  a: memLimitNote(spec("chain_max"), 0), b: memLimitNote(spec("runaway_posts"), 55),
  q0: memberQuiet({ by: [0, 0, 0] }), q1: memberQuiet({ by: [0, 2, 0] }), qe: memberQuiet({ by: [] }),
}));
"""])
with tempfile.TemporaryDirectory() as d:
    f = Path(d) / "t.js"
    f.write_text(js, encoding="utf-8")
    out = json.loads(subprocess.run(["node", str(f)], capture_output=True, text=True, encoding="utf-8", check=True).stdout)
check("U11 슬라이더 설명: 지금 값 N · 기본 M 꼴(0은 해제)", out["a"] == "지금 값 해제 · 기본 해제" and out["b"] == "지금 값 55개 · 기본 40개")
check("U15 memberQuiet: 완료가 하나라도 있으면 접지 않는다", out["q0"] is True and out["q1"] is False and out["qe"] is True)
