"""내 일 · 전체 일의 선행 일 번호 클릭(depLinks · openDepTask · depRow · mineRow)을 검사한다.
실행: python test_ui_dep_links.py"""
import _path  # noqa: F401
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from _js import UI, grab, ui_source


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


tasks_js = (UI / "tasks.js").read_text(encoding="utf-8")
app_js = (UI / "app.js").read_text(encoding="utf-8")
tasks_css = (UI / "tasks.css").read_text(encoding="utf-8")

check("내 일 목록 줄(.why)과 오른쪽 패널(.warn)이 depLinks를 쓴다",
      '["선행 일 ", ...depLinks(t.blocked_by), " 승인 뒤에 맡을 수 있다"]' in tasks_js
      and '"먼저 승인돼야 하는 일: ", ...depLinks(t.blocked_by), "."' in tasks_js)
check("내 일 목록 줄이 <button> 안에 <button>을 중첩하지 않는다",
      'el("div", { class: "it"' in tasks_js
      and 'el("button", { type: "button", class: "ttl it-pick"' in tasks_js
      and 'el("button", { type: "button", class: "it"' not in tasks_js)
check("전체 일 목록 · 흐름 · 칸반 · 오른쪽 패널 · 모달이 depLinks/depRow를 쓴다",
      'flag(["선행 대기 ", ...depLinks(t.blocked_by)], "wait")' in tasks_js
      and '"← ", ...depLinks(t.blocked_by, " · "), " 기다림"' in tasks_js
      and 'flag(["선행 대기 ", ...depLinks(t.blocked_by)])' in app_js
      and 'dep.length ? dep.map(depRow) : "없음"' in tasks_js
      and 'nextOf(t).length ? nextOf(t).map(depRow) : "없음"' in tasks_js
      and '"선행 일: ", ...depLinks(full.deps, ", ", true)' in tasks_js
      and '"후행 일: ", ...depLinks(nextOf(full).map((d) => d.id), ", ", true)' in tasks_js)
check("tasks.css에 .dep-link · .dialog button.dep-link · .dep-row · .it-pick 규칙이 있다",
      all(s in tasks_css for s in (".dep-link, .dialog button.dep-link", ".dep-row", ".it .it-pick")))

if not shutil.which("node"):
    print("SKIP node가 없어 선행 일 링크 실행 시험을 건너뛴다")
    raise SystemExit(0)

src = ui_source()
js = "\n".join([
    grab(src, "openDepTask"),
    grab(src, "depLinks"),
    r"""
const STATE = { open: "접수", assigned: "배정됨", claimed: "진행 중", rejected: "반려됨", submitted: "검토 대기", approved: "완료" };
function el(tag, attrs, ...kids) {
  return { tag, attrs: attrs || {}, kids: kids.flat() };
}
const state = {
  tasks: [
    { id: 259, title: "nova_gateway 특성시험", state: "assigned" },
    { id: 266, title: "제어기 통합", state: "claimed" },
    { id: 251, title: "최종 봉인", state: "assigned", blocked_by: [259, 266, 999] },
  ],
};
const opened = [], infos = [];
function showDetail(t) { opened.push(t.id); return t.id; }
function info(title, body) { infos.push(title); return title; }

const nodes = depLinks([259, 266, 999]);
const btns = nodes.filter((n) => n && n.tag === "button");
const miss = nodes.filter((n) => n && n.tag === "span");
let stopped = 0;
btns[0].attrs.onclick({ stopPropagation: () => { stopped++; } });
btns[1].attrs.onclick({ stopPropagation: () => { stopped++; } });
openDepTask(999);

const withSt = depLinks([259, 266], " · ", true);
const texts = withSt.map((x) => (typeof x === "string" ? x : x.kids.join("")));
console.log(JSON.stringify({
  btnCount: btns.length,
  btnLabels: btns.map((b) => b.kids.join("")),
  btnTitles: btns.map((b) => b.attrs.title),
  missText: miss.map((m) => m.kids.join("")),
  stopped,
  opened,
  infos,
  texts,
}));
""",
])

with tempfile.TemporaryDirectory() as d:
    f = Path(d) / "dep_links.js"
    f.write_text(js, encoding="utf-8")
    out = json.loads(subprocess.run(["node", str(f)], capture_output=True, text=True, encoding="utf-8", check=True).stdout)

check("있는 선행 일만 버튼으로 만들고 없는 번호는 span으로 남긴다",
      out["btnCount"] == 2 and out["btnLabels"] == ["#259", "#266"] and out["missText"] == ["#999"])
check("버튼 title에 선행 일 제목과 상태가 들어간다",
      out["btnTitles"] == ["#259 nova_gateway 특성시험 (배정됨)", "#266 제어기 통합 (진행 중)"])
check("버튼 클릭 시 전파를 막고 showDetail(t)을 호출한다",
      out["stopped"] == 2 and out["opened"] == [259, 266])
check("목록에 없는 번호를 열면 오류 안내를 띄운다",
      out["infos"] == ["일을 찾지 못했다"])
check("withState 옵션은 번호 버튼 뒤에 상태 글자와 구분자를 붙인다",
      out["texts"] == ["#259", " 배정됨", " · ", "#266", " 진행 중"])
print("모두 통과")
