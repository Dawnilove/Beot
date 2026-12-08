"use strict";

// 전체 일 흐름 보기의 배치 계산(갈래별 줄, 2026-12-05). 순수 함수만 둔다: DOM · state를 읽지 않는다. 그리는 쪽은 tasks.js

// 앞 일 목록 정리(없는 번호 · 자기 자신 · 중복 · 순환을 닫는 선 제외)와 단계. 늘 전체 일로 부른다
// 깊이 우선을 반복으로 돈다(사슬이 수천 개여도 호출 스택이 넘치지 않게)
function flowGraph(tasks) {
  const byId = new Map(tasks.map((t) => [t.id, t])), deps = new Map(), lv = new Map(), busy = new Set();
  const open = (id) => { busy.add(id); return { id, ps: [...new Set(byId.get(id).deps)], i: 0, ok: [], d: 0 }; };
  for (const t of tasks) {
    if (lv.has(t.id)) continue;
    const stack = [open(t.id)];
    while (stack.length) {
      const f = stack[stack.length - 1];
      if (f.i < f.ps.length) {
        const p = f.ps[f.i++];
        if (!byId.has(p) || busy.has(p)) continue;
        if (lv.has(p)) { f.ok.push(p); f.d = Math.max(f.d, lv.get(p) + 1); } else { f.i--; stack.push(open(p)); }  // 다 돈 뒤 같은 p를 다시 보면 lv가 있다
        continue;
      }
      stack.pop(); busy.delete(f.id); deps.set(f.id, f.ok); lv.set(f.id, f.d);
    }
  }
  return { deps, lv };
}

// 이행 중복 선 생략. 예외: 앞 일이 미승인인데 사이에 낀 일이 승인됐으면 남긴다(무엇이 막는지 선에서 사라지지 않게)
// 조상 집합을 비트 배열로 들고 위상 순서로 한 번씩 만든다: anc(x) = 모든 조상, via(x) = 승인된 사이 일을 거쳐 x에 닿는 조상
function flowReduce(deps, approved) {
  // 비트 자리는 갈래(연결 요소) 안의 번호다. 조상은 늘 같은 갈래라서 비트 폭을 갈래 크기로 줄인다(메모리 Σ갈래²/32)
  const ids = [...deps.keys()], at = new Map(), width = new Map();
  for (const c of flowComponents(deps)) { const W = (c.length + 31) >> 5; c.forEach((id, i) => { at.set(id, i); width.set(id, W); }); }
  const has = (bits, i) => (bits[i >> 5] >>> (i & 31)) & 1;
  const kids = new Map(ids.map((id) => [id, []])), wait = new Map();
  for (const [id, ps] of deps) { wait.set(id, ps.length); for (const p of ps) (kids.get(p) || []).push(id); }
  const order = ids.filter((id) => !wait.get(id));
  for (let k = 0; k < order.length; k++) for (const c of kids.get(order[k])) { wait.set(c, wait.get(c) - 1); if (!wait.get(c)) order.push(c); }
  const anc = new Map(), via = new Map();
  for (const id of order) {
    const W = width.get(id), a = new Uint32Array(W), v = new Uint32Array(W);
    for (const p of deps.get(id)) {
      const pa = anc.get(p), pv = via.get(p), ok = approved.has(p), j = at.get(p);
      if (!pa) continue;
      for (let w = 0; w < W; w++) { a[w] |= pa[w]; v[w] |= pv[w] | (ok ? pa[w] : 0); }
      a[j >> 5] |= 1 << (j & 31);
    }
    anc.set(id, a); via.set(id, v);
  }
  const keep = new Map(), omitted = [];
  for (const [id, ps] of deps) keep.set(id, ps.filter((p) => {
    const j = at.get(p), through = ps.some((q) => q !== p && anc.has(q) && has(anc.get(q), j));  // 다른 앞 일을 거쳐서도 닿는다 = 사이 일이 있다
    if (!through || (!approved.has(p) && has(via.get(id), j))) return true;
    omitted.push([p, id]);
    return false;
  }));
  return { deps: keep, omitted };
}

// 연결 요소. 가장 작은 번호 순서
function flowComponents(deps) {
  const root = new Map([...deps.keys()].map((id) => [id, id]));
  const find = (x) => {
    let r = x;
    while (root.get(r) !== r) r = root.get(r);
    while (x !== r) { const n = root.get(x); root.set(x, r); x = n; }
    return r;
  };
  for (const [id, ps] of deps) for (const p of ps) root.set(find(id), find(p));
  const out = new Map();
  for (const id of [...deps.keys()].sort((a, b) => a - b)) { const r = find(id); if (!out.has(r)) out.set(r, []); out.get(r).push(id); }
  return [...out.values()];
}

// 이웃 열 사이 선의 교차 수 = (출발 위치, 도착 위치)로 정렬한 뒤 도착 위치의 역순 쌍 수(펜윅 나무)
function colCrossings(cols, segs) {
  let n = 0;
  const pos = new Map(cols.flatMap((c) => c.map((k, i) => [k, i]))), col = new Map(cols.flatMap((c, x) => c.map((k) => [k, x])));
  const byCol = cols.map(() => []);
  for (const [a, b] of segs) byCol[col.get(a)].push([pos.get(a), pos.get(b)]);
  byCol.forEach((s, c) => {
    if (s.length < 2 || c + 1 >= cols.length) return;
    s.sort((x, y) => x[0] - y[0] || x[1] - y[1]);
    const tree = new Array(cols[c + 1].length + 1).fill(0);
    s.forEach(([, b], seen) => {
      let le = 0;
      for (let i = b + 1; i > 0; i -= i & -i) le += tree[i];
      n += seen - le;  // 앞서 본 것 가운데 도착이 더 아래인 선
      for (let i = b + 1; i < tree.length; i += i & -i) tree[i]++;
    });
  });
  return n;
}

// 열 안 순서: 평균 위치 정렬 + 이웃 맞바꿈으로 교차를 줄인다
// shortcut: 근사다(최소 교차 보장 없음). 갈래 하나가 수백 개면 교차 세기가 느려진다(그때는 결과를 기억해 둔다)
function orderCols(cols, segs, left, right) {
  let best = cols.map((c) => [...c]), bestN = colCrossings(cols, segs);
  const keep = () => { const n = colCrossings(cols, segs); if (n < bestN) { bestN = n; best = cols.map((c) => [...c]); } };
  const sortBy = (c, other, near) => {
    const key = new Map(c.map((k, i) => { const ns = near.get(k) || []; return [k, ns.length ? ns.reduce((a, n) => a + other.indexOf(n), 0) / ns.length : i]; }));
    c.sort((a, b) => key.get(a) - key.get(b));
  };
  for (let round = 0; round < 4 && bestN; round++) {
    for (let i = 1; i < cols.length; i++) sortBy(cols[i], cols[i - 1], left);
    keep();
    for (let i = cols.length - 2; i >= 0; i--) sortBy(cols[i], cols[i + 1], right);
    keep();
    cols.forEach((c, x) => {
      const sides = [[left, cols[x - 1]], [right, cols[x + 1]]].map(([near, other]) => [near, new Map((other || []).map((k, i) => [k, i]))]);
      const cost = (a, b) => sides.reduce((sum, [near, pos]) => sum + (near.get(a) || []).reduce((s, m) => s + (near.get(b) || []).filter((n) => pos.get(m) > pos.get(n)).length, 0), 0);
      for (let i = 0; i + 1 < c.length; i++) if (cost(c[i + 1], c[i]) < cost(c[i], c[i + 1])) [c[i], c[i + 1]] = [c[i + 1], c[i]];
    });
    keep();
  }
  return best;
}

// 순서를 지키고 gap 이상 띄우면서 바라는 자리에 가장 가깝게(겹치는 것끼리 묶어 평균). 갈라짐이 대칭이 된다
function spread(want, gap) {
  const blocks = [];
  want.forEach((w, i) => {
    let b = { sum: w - gap * i, n: 1 };
    while (blocks.length && blocks[blocks.length - 1].sum / blocks[blocks.length - 1].n >= b.sum / b.n) { const a = blocks.pop(); b = { sum: a.sum + b.sum, n: a.n + b.n }; }
    blocks.push(b);
  });
  return blocks.flatMap((b) => Array(b.n).fill(b.sum / b.n)).map((u, i) => u + gap * i);
}

// 반 줄 번호(카드 1장 = 2칸). 이웃의 평균으로 여러 번 당긴 뒤 정수로 맞춘다
function flowRows(cols, left, right) {
  const row = new Map(cols.flatMap((c) => c.map((k, i) => [k, i * 2])));
  const avg = (ns) => ns.reduce((a, n) => a + row.get(n), 0) / ns.length;
  const near = (nears) => cols.map((c) => c.map((k) => nears.flatMap((m) => m.get(k) || [])));  // 이웃 목록은 한 번만 만든다(되풀이마다 만들면 긴 사슬에서 느리다)
  const toRight = near([right]), toLeft = near([left]), both = near([left, right]);
  const sweep = (x, ns) => {
    const c = cols[x], want = c.map((k, i) => (ns[x][i].length ? avg(ns[x][i]) : row.get(k)));
    const r = want.length === 1 ? want : spread(want, 2);
    c.forEach((k, i) => row.set(k, r[i]));
  };
  for (let round = 0; round < 12; round++) {
    for (let i = cols.length - 1; i >= 0; i--) sweep(i, toRight);
    for (let i = 0; i < cols.length; i++) sweep(i, toLeft);
  }
  for (let i = 0; i < cols.length; i++) sweep(i, both);
  const min = Math.min(...row.values());
  for (const c of cols) { let next = 0; for (const k of c) { const r = Math.max(next, Math.round(row.get(k) - min)); row.set(k, r); next = r + 2; } }
  return row;
}

// 갈래 1개. 단계를 건너뛰는 선은 중간 열에 빈 자리("앞일@열")를 둔다. 같은 앞 일은 자리를 같이 쓴다
function flowBand(ids, deps, lv) {
  let cols = Array.from({ length: Math.max(...ids.map((i) => lv.get(i))) + 1 }, () => []);
  for (const id of ids) cols[lv.get(id)].push(String(id));
  const segs = new Map(), edges = [];
  for (const id of ids) for (const p of deps.get(id)) {
    const path = [String(p)];
    for (let l = lv.get(p) + 1; l < lv.get(id); l++) {
      const k = `${p}@${l}`;
      if (!cols[l].includes(k)) cols[l].push(k);
      path.push(k);
    }
    path.push(String(id));
    for (let i = 1; i < path.length; i++) segs.set(path[i - 1] + ">" + path[i], [path[i - 1], path[i]]);
    edges.push({ from: p, to: id, path });
  }
  const left = new Map(), right = new Map(), add = (m, k, v) => (m.get(k) || m.set(k, []).get(k)).push(v);
  for (const [a, b] of segs.values()) { add(right, a, b); add(left, b, a); }
  cols = orderCols(cols, [...segs.values()], left, right);
  const row = flowRows(cols, left, right);
  const nodes = cols.flatMap((c, col) => c.map((k) => ({ key: k, id: k.includes("@") ? null : Number(k), col, row: row.get(k) })));
  // 이름: 가장 앞 단계의 시작 일 → 가장 뒤 단계의 끝 일. 나머지 시작 · 끝은 개수로
  const used = new Set(edges.map((e) => e.from)), starts = ids.filter((i) => !deps.get(i).length), ends = ids.filter((i) => !used.has(i));
  starts.sort((a, b) => lv.get(a) - lv.get(b) || a - b); ends.sort((a, b) => lv.get(b) - lv.get(a) || a - b);
  return { ids, nodes, edges, first: starts[0], moreStarts: starts.length - 1, last: ends[0], moreEnds: ends.length - 1 };
}

// 전체 일 + 보이는 번호. 단계는 전체 기준, 선과 갈래는 보이는 일끼리
function flowBands(all, visible = new Set(all.map((t) => t.id))) {
  const { deps, lv } = flowGraph(all);
  const seen = new Map([...deps].filter(([id]) => visible.has(id)).map(([id, ps]) => [id, ps.filter((p) => visible.has(p))]));
  const { deps: kept, omitted } = flowReduce(seen, new Set(all.filter((t) => t.state === "approved").map((t) => t.id)));
  const comps = flowComponents(kept);
  return {
    lv, omitted, cols: all.length ? Math.max(...lv.values()) + 1 : 0,
    bands: comps.filter((c) => c.length > 1).map((c) => flowBand(c, kept, lv)),
    loose: comps.filter((c) => c.length === 1).map((c) => c[0]),
  };
}

// 카드 변에 붙는 점. want(위→아래 순서의 바라는 y)에 가깝게, 서로 12px(좁으면 있는 만큼) 띄우고 변 안에 둔다
function portYs(top, height, want) {
  const lo = top + Math.min(10, height / 2), hi = top + height - Math.min(10, height / 2), n = want.length, gap = n > 1 ? Math.min(12, (hi - lo) / (n - 1)) : 0;
  return spread(want, gap).map((y, i) => Math.min(hi - (n - 1 - i) * gap, Math.max(lo + i * gap, y)));
}

// 통로 하나의 세로 구간 순서(왼→오). 묶음 = 같은 앞 일 {ins: 왼쪽에서 오는 y, outs: 오른쪽으로 나가는 y}
function laneOrder(groups) {
  const span = (g) => [Math.min(...g.ins, ...g.outs), Math.max(...g.ins, ...g.outs)];
  const cost = (a, b) => {  // a가 b보다 왼쪽일 때: 교차 수 + 가로 구간이 포개지는 경우의 큰 벌점
    const [a0, a1] = span(a), [b0, b1] = span(b);
    return a.outs.filter((y) => y > b0 && y < b1).length + b.ins.filter((y) => y > a0 && y < a1).length
      + 100 * a.outs.filter((y) => b.ins.some((z) => Math.abs(y - z) < 3)).length;
  };
  const out = [...groups];
  for (let pass = 0; pass < out.length; pass++) for (let i = 0; i + 1 < out.length; i++) if (cost(out[i + 1], out[i]) < cost(out[i], out[i + 1])) [out[i], out[i + 1]] = [out[i + 1], out[i]];
  return out;
}

// 갈래 1개의 선 좌표. at: 자리 key → {l, r, t, h}(그려진 카드 · 빈 칸). 자리가 없는 카드 · 빈 칸(거름 · 검색)을 지나는 선은 뺀다
// omitted 가운데 고른 일(sel)에 직접 붙은 생략 선은 갈래 아래 여백으로 돌린다(cut). 그 끝점도 카드 변의 붙는 점 나누기에 넣는다
function flowRoute(band, at, omitted, sel) {
  const group = (m, k, make) => m.get(k) || m.set(k, make()).get(k);
  const col = new Map(band.nodes.map((n) => [n.key, n.col]));
  const edges = band.edges.filter((e) => e.path.every((k) => at.has(k)));
  const cuts = omitted.filter(([p, t]) => (p === sel || t === sel) && at.has(String(p)) && at.has(String(t)));
  const cutIn = new Map(), cutOut = new Map(), cutY1 = [], cutY2 = [];
  cuts.forEach(([p, t], i) => { group(cutOut, String(p), () => []).push(i); group(cutIn, String(t), () => []).push(i); });
  const hops = new Map();
  for (const e of edges) for (let i = 1; i < e.path.length; i++) hops.set(`${e.path[i - 1]}>${e.path[i]}`, { a: e.path[i - 1], b: e.path[i], from: e.from });
  const ins = new Map(), outs = new Map();
  for (const h of hops.values()) { group(ins, h.b, () => []).push(h); group(outs, h.a, () => []).push(h); }
  const lineY = new Map();  // 빈 자리의 선 높이: 칸 안에서 앞 자리의 높이를 따라가 곧게 긋는다
  const mid = (k) => lineY.get(k) ?? at.get(k).t + at.get(k).h / 2;
  for (const e of edges) for (let i = 1; i < e.path.length - 1; i++) {
    const cell = at.get(e.path[i]);
    lineY.set(e.path[i], Math.min(cell.t + cell.h - 6, Math.max(cell.t + 6, mid(e.path[i - 1]))));
  }
  const within = (r, y) => Math.min(r.t + r.h - 10, Math.max(r.t + 10, y));
  for (const k of new Set([...ins.keys(), ...cutIn.keys()])) {  // 들어오는 점: 두 카드의 높이가 겹치면 겹친 곳 가운데(곧은 선), 아니면 앞 일 쪽. 점선은 맨 아래
    const hs = ins.get(k) || [], extra = cutIn.get(k) || [];
    hs.sort((x, y) => mid(x.a) - mid(y.a));
    const r = at.get(k), want = hs.map((h) => {
      const a = at.get(h.a), lo = Math.max(a.t, r.t) + 10, hi = Math.min(a.t + a.h, r.t + r.h) - 10;
      return outs.get(h.a).length === 1 && lo <= hi ? (lo + hi) / 2 : within(r, mid(h.a));
    });
    const ys = k.includes("@") ? hs.map(() => mid(k)) : portYs(r.t, r.h, [...want, ...extra.map(() => r.t + r.h)]);
    hs.forEach((h, i) => { h.y2 = ys[i]; });
    extra.forEach((c, i) => { cutY2[c] = ys[hs.length + i]; });
  }
  for (const k of new Set([...outs.keys(), ...cutOut.keys()])) {  // 나가는 점: 하나면 도착 높이에 맞추고, 여럿이면 나눈다
    const hs = outs.get(k) || [], extra = cutOut.get(k) || [];
    hs.sort((x, y) => x.y2 - y.y2);
    const r = at.get(k), ys = k.includes("@") ? hs.map(() => mid(k)) : hs.length === 1 && !extra.length ? [within(r, hs[0].y2)]
      : portYs(r.t, r.h, [...hs.map((h) => within(r, h.y2)), ...extra.map(() => r.t + r.h)]);
    hs.forEach((h, i) => { h.y1 = Math.abs(ys[i] - h.y2) < 4 ? h.y2 : ys[i]; });
    extra.forEach((c, i) => { cutY1[c] = ys[hs.length + i]; });
  }
  const gutters = new Map();
  for (const h of hops.values()) if (Math.abs(h.y1 - h.y2) > 0.5) {
    const s = group(group(gutters, col.get(h.a), () => new Map()), h.from, () => ({ ins: [], outs: [], hops: [] }));
    s.ins.push(h.y1); s.outs.push(h.y2); s.hops.push(h);
  }
  for (const g of gutters.values()) {
    const order = laneOrder([...g.values()]);
    order.forEach((s, i) => { for (const h of s.hops) { const from = at.get(h.a).r + 8, to = at.get(h.b).l - 10; h.x = order.length === 1 ? (from + to) / 2 : from + ((to - from) * i) / (order.length - 1); } });
  }
  const lines = edges.map((e) => {
    const pts = [];
    for (let i = 1; i < e.path.length; i++) {
      const h = hops.get(`${e.path[i - 1]}>${e.path[i]}`), a = at.get(h.a), z = at.get(h.b), x = h.x ?? (a.r + z.l) / 2, y2 = h.x == null ? h.y1 : h.y2;
      pts.push([a.r, h.y1], [x, h.y1], [x, y2], [z.l, y2]);
      if (i < e.path.length - 1) pts.push([z.r, y2]);
    }
    pts[pts.length - 1][0] -= 1;
    return { from: e.from, to: e.to, pts, cut: false };
  });
  const bottom = Math.max(...[...at.values()].map((r) => r.t + r.h));
  cuts.forEach(([p, t], i) => {  // 가로 길은 선마다 4px씩 내려 포개지지 않게 한다
    const a = at.get(String(p)), z = at.get(String(t)), y = bottom + 5 + i * 4, y1 = cutY1[i], y2 = cutY2[i];
    lines.push({ from: p, to: t, pts: [[a.r, y1], [a.r + 4, y1], [a.r + 4, y], [z.l - 5, y], [z.l - 5, y2], [z.l - 1, y2]], cut: true });
  });
  return lines;
}

// 꺾은 점 목록 → 모서리가 둥근 SVG 경로
function roundPath(pts) {
  if (!pts.length) return "";
  const p = pts.filter((v, i) => !i || Math.abs(v[0] - pts[i - 1][0]) > 0.1 || Math.abs(v[1] - pts[i - 1][1]) > 0.1);
  let d = `M${p[0]}`;
  for (let i = 1; i < p.length - 1; i++) {
    const a = p[i - 1], b = p[i], c = p[i + 1], l1 = Math.hypot(b[0] - a[0], b[1] - a[1]), l2 = Math.hypot(c[0] - b[0], c[1] - b[1]);
    const r = Math.min(6, l1 / 2, l2 / 2);
    d += `L${b[0] - ((b[0] - a[0]) / l1) * r},${b[1] - ((b[1] - a[1]) / l1) * r}Q${b} ${b[0] + ((c[0] - b[0]) / l2) * r},${b[1] + ((c[1] - b[1]) / l2) * r}`;
  }
  return d + `L${p[p.length - 1]}`;
}
