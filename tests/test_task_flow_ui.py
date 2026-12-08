"""전체 일 흐름 보기(갈래별 줄): 배치 순수 함수(ui/flow-layout.js)와 앞 일 · 뒤 일 묶음 계산.
중복 선 생략의 예외 · 연결 요소 · 순환 · 없는 선행 번호 · 거를 때의 단계 · 붙는 점 · 갈래 이름 · 일 0개 · 일 200개를 본다.
화면 함수를 파일에서 읽어 node로 돌린다(node가 없으면 건너뛴다). 실행: python test_task_flow_ui.py"""
import _path  # noqa: F401
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from _js import UI, grab, ui_source

ROOT = Path(__file__).resolve().parent.parent


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


if not shutil.which("node"):
    print("SKIP node가 없어 화면 함수 시험을 건너뛴다")
    raise SystemExit(0)
app = ui_source()
layout = (UI / "flow-layout.js").read_text(encoding="utf-8")  # DOM 없이 파일 통째로 돈다: 순수 함수만 있다는 뜻이다
js = "\n".join([layout] + [grab(app, n) for n in ("flowNear", "lendTargets", "fitZoom")] + [r"""
const ZOOM_MIN = 0.3;
const T = (id, deps = [], state = "open") => ({id, deps, state});
const red = (tasks) => flowReduce(flowGraph(tasks).deps, new Set(tasks.filter((t) => t.state === "approved").map((t) => t.id)));
const plain = red([T(1), T(2, [1]), T(3, [1, 2])]);
// 1 → 2, 1 → 3, 2·3 → 4(마름모), 5는 따로
const dia = [T(1), T(2, [1]), T(3, [1]), T(4, [2, 3]), T(5)];
const cyc = [T(1, [3]), T(2, [1]), T(3, [2]), T(4)];  // 1 → 2 → 3 → 1 고리
const miss = [T(1, [99]), T(2, [1, 77])];  // 없는 번호 99 · 77
const placed = (r) => [...r.bands.flatMap((b) => b.nodes.map((n) => n.id).filter((i) => i !== null)), ...r.loose].sort((a, b) => a - b);
const chain = [T(1, [], "approved"), T(2, [1], "approved"), T(3, [2]), T(4, [3])];
const filtered = flowBands(chain, new Set([3, 4]));
const sym = flowBands([T(1), T(2, [1]), T(3, [2]), T(4, [2]), T(5, [3, 4])]).bands[0];
const row = Object.fromEntries(sym.nodes.map((n) => [n.id, n.row]));
const big = [];
for (let i = 1; i <= 200; i++) big.push(T(i, i === 1 ? [] : [i - 1, Math.max(1, i - 7), (i * 37) % 200 + 1].filter((d) => d !== i)));
const t0 = Date.now(), bigR = flowBands(big), bigNear = flowNear(big, 100), ms = Date.now() - t0;
// 선 좌표: 1 → 2(곧은 선), 1 → 3(꺾인 선). 2는 거름 · 검색으로 자리가 없을 수 있다
const fork = flowBands([T(1), T(2, [1]), T(3, [1])]).bands[0];
const box = {1: {l: 0, r: 208, t: 0, h: 80}, 2: {l: 248, r: 456, t: 0, h: 80}, 3: {l: 248, r: 456, t: 100, h: 80}};
const at = new Map(Object.entries(box)), routed = flowRoute(fork, at, [], null);
const noTwo = flowRoute(fork, new Map([...at].filter(([k]) => k !== "2")), [], null);
const cut = flowRoute(fork, at, [[1, 3]], 3), cutOther = flowRoute(fork, at, [[1, 3]], 2);
// 생략 점선: 4 → 5 · 6 · 7 → 8 + 4 → 8, 8을 고르면 점선 끝점이 8의 왼쪽 변에서 일반 선과 떨어진다
const lad = flowBands([T(4), T(5, [4]), T(6, [4]), T(7, [4]), T(8, [5, 6, 7, 4])]), ladB = lad.bands[0];
const ladAt = new Map(ladB.nodes.map((n) => [n.key, {l: n.col * 248, r: n.col * 248 + 208, t: n.row * 43, h: 80}]));
const ladEnds = flowRoute(ladB, ladAt, lad.omitted, 8).filter((l) => l.to === 8).map((l) => l.pts[l.pts.length - 1][1]).sort((a, b) => a - b);
// 고른 일 1개에 생략 선 5개: 가로 길이 모두 다른 높이
const many = flowBands([T(1), T(2, [1]), ...[3, 4, 5, 6, 7].map((i) => T(i, [1, 2]))]), manyB = many.bands[0];
const manyAt = new Map(manyB.nodes.map((n) => [n.key, {l: n.col * 248, r: n.col * 248 + 208, t: n.row * 43, h: 80}]));
const cutYs = flowRoute(manyB, manyAt, many.omitted, 1).filter((l) => l.cut).map((l) => l.pts[3][1]);
// 큰 자료: 긴 사슬 · 완전 이분 · 역순 사슬(재귀 없음)
const chain2k = Array.from({length: 2000}, (_, i) => T(i + 1, i ? [i] : [], i % 3 ? "open" : "approved"));
const bip = [...Array.from({length: 50}, (_, i) => T(i + 1)), ...Array.from({length: 50}, (_, i) => T(51 + i, Array.from({length: 50}, (_, j) => j + 1)))];
const rev = Array.from({length: 12000}, (_, i) => T(i + 1, i + 1 < 12000 ? [i + 2] : []));
const lap = (f) => { const a = Date.now(); f(); return Date.now() - a; };
const msChain = lap(() => flowBands(chain2k)), msBip = lap(() => flowBands(bip));
let revOk = true; try { flowBands(rev); } catch (e) { revOk = e.message; }
console.log(JSON.stringify({
  ladEnds, cutYs, msChain, msBip, revOk,
  noSlot: flowRoute(flowBands([T(1), T(2, [1]), T(3, [2]), T(4, [1, 3], "open")]).bands[0], new Map([["1", box[1]], ["2", box[2]], ["3", box[3]], ["4", {l: 744, r: 952, t: 0, h: 80}]]), [], null).map((l) => [l.from, l.to]),
  emptyPath: roundPath([]), thin: portYs(100, 10, [105, 105, 105]),
  plain: [plain.deps.get(3), plain.omitted],
  keepBlocker: red([T(1), T(2, [1], "approved"), T(3, [1, 2])]).deps.get(3),
  bothDone: red([T(1, [], "approved"), T(2, [1], "approved"), T(3, [1, 2])]).deps.get(3),
  twoSteps: red([T(1), T(2, [1], "approved"), T(3, [2]), T(4, [1, 3])]).deps.get(4),
  // 비트 자리가 갈래 안 번호여도 결과가 같다: 앞에 외딴 일 40개(전체 번호가 32를 넘는다)
  farComp: (() => { const r = red([...Array.from({length: 40}, (_, i) => T(i + 1)), T(41), T(42, [41], "approved"), T(43, [41, 42]), T(44), T(45, [44]), T(46, [44, 45])]); return [r.deps.get(43), r.deps.get(46), r.omitted]; })(),
  comps: flowComponents(flowGraph([T(1), T(2, [1]), T(3), T(4, [3]), T(5)]).deps),
  near2: [...flowNear(dia, 2)].sort(), near5: [...flowNear(dia, 5)],
  cycEdges: [1, 2, 3].reduce((n, i) => n + flowGraph(cyc).deps.get(i).length, 0), cycOnce: placed(flowBands(cyc)), cycNear: flowNear(cyc, 1).size,
  miss: [flowGraph(miss).deps.get(1), flowGraph(miss).deps.get(2)], self: flowGraph([T(3, [99, 3, 3])]).deps.get(3), missNear: [...flowNear(miss, 2)].sort(), gone: [...flowNear(miss, 42)],
  zero: flowBands([]),
  filteredCols: [filtered.bands[0].nodes.map((n) => n.col), filtered.cols], cutOff: flowBands(chain, new Set([1, 3])).loose,
  sym: [row[1] === row[2] && row[2] === row[5], row[3] + row[4] === 2 * row[2]], name: [sym.first, sym.last, sym.moreStarts, sym.moreEnds], forkEnds: fork.moreEnds,
  skip: flowBands([T(1), T(2, [1]), T(3, [2], "approved"), T(4, [1, 3])]).bands[0].nodes.filter((n) => n.id === null).map((n) => n.key),
  ports: portYs(100, 60, [130, 130, 130, 130]), straight: portYs(0, 80, [20, 66]), clamp: portYs(0, 80, [0, 100]),
  lanes: laneOrder([{key: "a", ins: [0], outs: [50]}, {key: "b", ins: [50], outs: [90]}]).map((g) => g.key),
  routed: routed.map((l) => [l.from, l.to, l.pts.every((p, i) => !i || p[0] === l.pts[i - 1][0] || Math.abs(p[1] - l.pts[i - 1][1]) < 0.01 || i === l.pts.length - 1), l.cut]),
  noTwo: noTwo.map((l) => l.to), cut: cut.filter((l) => l.cut).map((l) => [l.from, l.to]), cutOther: cutOther.filter((l) => l.cut).length,
  path: [roundPath([[0, 0], [10, 0], [10, 0], [20, 0]]).startsWith("M0,0L"), roundPath([[0, 0], [20, 0], [20, 20]])],
  bigOnce: placed(bigR).length === 200 && new Set(placed(bigR)).size === 200, bigCols: bigR.cols, bigNear: bigNear.size, ms,
  lend: lendTargets([{name: "a", role: "owner"}, {name: "b", role: "member"}, {name: "c", role: "member"}, {name: "d", role: "member", revoked: true},
    {name: "e", role: "member", agent_paused: true}, {name: "f", role: "member"}, {name: "g", role: "viewer"}], {assignee: "c", temp_from: "b"}),
  fit: [fitZoom(2000, 500, 1000, 800), fitZoom(800, 2000, 1000, 800), fitZoom(500, 400, 1000, 800), fitZoom(20000, 500, 1000, 800), fitZoom(0, 0, 1000, 800)],
}));
"""])
with tempfile.TemporaryDirectory() as d:
    f = Path(d) / "t.js"
    f.write_text(js, encoding="utf-8")
    out = json.loads(subprocess.run(["node", str(f)], capture_output=True, text=True, encoding="utf-8", check=True).stdout)

check("중복 선: 1→3을 생략하고 생략 목록에 남긴다", out["plain"] == [[2], [[1, 3]]])
check("중복 선 예외: 앞 일이 미승인인데 사이 일이 승인이면 남긴다(두 칸 뒤도 본다)", out["keepBlocker"] == [1, 2] and out["twoSteps"] == [1, 3])
check("중복 선: 둘 다 승인이면 생략한다", out["bothDone"] == [2])
check("중복 선: 갈래별 비트 자리(앞에 다른 갈래 40개)에서도 예외 · 생략이 같다", out["farComp"] == [[41, 42], [45], [[44, 46]]])
check("연결 요소: 이어진 일끼리 한 갈래", out["comps"] == [[1, 2], [3, 4], [5]])
check("고르면 선: #2의 앞 일(#1) · 뒤 일(#4)만 모은다", out["near2"] == [1, 2, 4] and out["near5"] == [5])
check("순환: 고리를 닫는 선만 빼고 일마다 한 번씩 놓는다", out["cycEdges"] == 2 and out["cycOnce"] == [1, 2, 3, 4] and out["cycNear"] == 3)
check("없는 선행 번호 · 자기 자신 · 중복 번호는 건너뛴다", out["miss"] == [[], [1]] and out["self"] == [] and out["missNear"] == [1, 2])
check("없는 일을 고르면 그 번호만 남는다(깨지지 않는다)", out["gone"] == [42])
check("일 0개: 빈 배치", out["zero"]["cols"] == 0 and out["zero"]["bands"] == [] and out["zero"]["loose"] == [])
check("거르기: 단계는 전체 일 기준이다", out["filteredCols"] == [[2, 3], 4])
check("거르기: 사이 일이 가려지면 선 없는 일로 둔다", out["cutOff"] == [1, 3])
check("갈라짐은 위아래 대칭이다", out["sym"] == [True, True])
check("갈래 이름: 첫 일 → 끝 일, 끝이 둘이면 외 1개", out["name"] == [1, 5, 0, 0] and out["forkEnds"] == 1)
check("단계를 건너뛰는 선은 중간 열에 빈 자리를 둔다", out["skip"] == ["1@1", "1@2"])
ys = out["ports"]
check("붙는 점: 한 변에서 서로 떨어뜨린다", ys[0] >= 109.9 and ys[3] <= 150.1 and all(b - a > 7 for a, b in zip(ys, ys[1:])))
check("붙는 점: 바라는 자리가 떨어져 있으면 그대로(곧은 선), 변 밖으로 나가지 않는다", out["straight"] == [20, 66] and out["clamp"] == [10, 70])
check("통로 순서: 가로 구간이 포개지지 않게 놓는다", out["lanes"] == ["b", "a"])
check("선 좌표: 직각선 2개", out["routed"] == [[1, 2, True, False], [1, 3, True, False]])
check("선 좌표: 자리가 없는 카드(거름 · 검색)에 붙는 선은 뺀다", out["noTwo"] == [3])
check("생략한 선: 고른 일에 직접 붙은 것만 점선으로 긋는다", out["cut"] == [[1, 3]] and out["cutOther"] == 0)
ends = out["ladEnds"]
check(f"생략 점선의 끝점이 일반 선 화살촉과 7px 넘게 떨어진다 {ends}", len(ends) == 4 and all(b - a > 7 for a, b in zip(ends, ends[1:])))
check(f"생략 점선 5개의 가로 길이 서로 다른 높이 {out['cutYs']}", len(out["cutYs"]) == 5 and len(set(out["cutYs"])) == 5)
check(f"큰 자료: 사슬 2000개 {out['msChain']}ms < 500 · 완전 이분 50×50 {out['msBip']}ms < 1000", out["msChain"] < 500 and out["msBip"] < 1000)  # 목표 200 · 300ms, 여유를 둔 상한
check(f"역순 사슬 12000개: 호출 스택이 넘치지 않는다 {out['revOk']}", out["revOk"] is True)
check("경계: 빈 칸 자리가 없는 선(1 → 4)은 빼고 나머지는 긋는다", out["noSlot"] == [[1, 2], [2, 3], [3, 4]])
check("경계: 빈 점 목록은 빈 경로", out["emptyPath"] == "")
check("경계: 높이 20 아래 카드는 붙는 점이 역전하지 않는다", out["thin"] == sorted(out["thin"]) and all(100 <= y <= 110 for y in out["thin"]))
check("둥근 모서리 경로", out["path"][0] and out["path"][1] == "M0,0L14,0Q20,0 20,6L20,20")
check("일 200개: 모든 일이 한 번씩", out["bigOnce"] and out["bigCols"] > 1 and out["bigNear"] > 1)  # 앞으로 가는 선이 고리를 만들어 열 수는 200보다 적다
check(f"일 200개: 2초 안에 계산한다({out['ms']}ms)", out["ms"] < 2000)
check("임시 담당 후보: 팀원만, 내보냄 · 멈춤 · 지금 담당 · 원래 담당은 뺀다(1.1.8 묶음 검토)", out["lend"] == ["f"])
check("화면에 맞춤: 넘치면 폭 · 높이 중 좁은 쪽에 맞추고, 들어가면 100%, 30% 아래로는 줄이지 않는다, 크기 0은 100%", out["fit"] == [0.5, 0.4, 1, 0.3, 1])
