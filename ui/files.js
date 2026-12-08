"use strict";

// 이 파일이 주인인 보기의 정적 뼈대를 맨 위에서 붙인다(설계 4.6.2). 싣는 순서: qr → core → tasks → files → members → app → talk → help.

$('.view[data-v="files"]').append(...skelFiles());
$('.view[data-v="connect"]').append(...skelConnect());

// ---- 파일 탭(ROOM_GIT=local): 원본 파일을 트리로 보고 내용을 확인한다. 올리기·지우기는 리더만 한다 ----
const DOCBOX = "문서함";
const myBox = () => state && state.me.role === "member" ? `${DOCBOX}/${state.me.name}/` : "";  // 팀원이 승인 없이 쓰는 폴더
const hasFiles = () => !state || (!!state.git && state.git.provider === "local" && state.me.role !== "viewer");
const TEXT_EXT = new Set("md txt json csv tsv log py js ts tsx jsx html htm css yml yaml toml ini cfg xml sql sh bat ps1 c h cpp hpp java kt go rs rb php ipynb gitignore".split(" "));
const IMG_EXT = new Set("png jpg jpeg gif webp svg bmp".split(" "));
const IMG_MIME = { png: "image/png", jpg: "image/jpeg", jpeg: "image/jpeg", gif: "image/gif", webp: "image/webp", svg: "image/svg+xml", bmp: "image/bmp" };
let fileList = [], fileSel = "", fileDirSel = "", fileOpen = null, fileUrl = "", fileDup = new Set();
const fmtSize = (n) => n < 1024 ? n + " B" : n < 1048576 ? (n / 1024).toFixed(1) + " KB" : (n / 1048576).toFixed(1) + " MB";
const fileMsg = (t, fail = false) => { const m = $("#files-msg"); m.textContent = t || ""; m.classList.toggle("fail", fail); $("#files-prog").hidden = true; };
function fileProg(label, done, total, upload = false) {  // 올리기 · 내려받기 진행 막대. 전체 크기를 모르면 움직이는 막대만 보인다. 올리기 전송 100% 뒤에만 서버 반영 문구(U-120)
  const p = $("#files-prog"), m = $("#files-msg");
  const fin = upload && total && done >= total;
  const t = label + (fin ? " · 서버가 반영하는 중..." : total ? ` ${Math.floor(done * 100 / total)}% (${fmtSize(total)})` : "");
  if (m.textContent !== t) m.textContent = t;  // 상태 칸(role=status)은 읽어 주므로 1%가 바뀔 때만 고친다
  m.classList.remove("fail");
  p.hidden = false; if (total && !fin) { p.max = total; p.value = done; } else p.removeAttribute("value");
}
const fileExt = (p) => (p.split("/").pop().split(".").pop() || "").toLowerCase();
function fileTree(list) {
  const root = { dirs: new Map(), files: [] };
  for (const f of list) {
    const parts = f.path.split("/"); let n = root;
    for (const d of parts.slice(0, -1)) { if (!n.dirs.has(d)) n.dirs.set(d, { dirs: new Map(), files: [] }); n = n.dirs.get(d); }
    n.files.push({ name: parts[parts.length - 1], path: f.path, size: f.size });
  }
  return root;
}
const countFiles = (n) => n.files.length + [...n.dirs.values()].reduce((s, d) => s + countFiles(d), 0);
const byName = (a, b) => a.localeCompare(b, "ko");
function markFileSel() {
  for (const e of document.querySelectorAll("#files-tree .ffile")) {
    if (e.title === fileSel && fileSel) e.setAttribute("aria-current", "true");
    else e.removeAttribute("aria-current");
  }
  for (const e of document.querySelectorAll("#files-tree .fdir > summary")) {
    if (e.dataset.dir === fileDirSel && fileDirSel) e.setAttribute("aria-current", "true");
    else e.removeAttribute("aria-current");
  }
}
function closeFileView() {
  fileSel = ""; fileDirSel = "";
  if (fileUrl) { URL.revokeObjectURL(fileUrl); fileUrl = ""; }
  $("#files-view").replaceChildren();
  markFileSel();
}
function showFolder(path, count) {
  fileSel = ""; fileDirSel = path;
  if (fileUrl) { URL.revokeObjectURL(fileUrl); fileUrl = ""; }
  markFileSel();
  const view = $("#files-view");
  const head = el("div", { class: "fhead" }, el("b", { class: "mono" }, path), el("span", { class: "dim mono sm" }, count + "개"), el("span", { class: "grow" }),
    canDelete(path) ? el("button", { class: "btn sm-b", type: "button", "aria-label": path + " 폴더 지우기", onclick: () => folderDelete(path) }, "지우기") : "",
    el("button", { class: "btn sm-b", type: "button", onclick: closeFileView }, "닫기"));
  const why = !canDelete(path) ? el("p", { class: "dim sm fwhy" }, "내 문서함 밖의 폴더는 리더만 지운다.") : "";
  view.replaceChildren(head, why, el("p", { class: "dim sm" }, `${path} 폴더 아래에 파일 ${count}개가 있다.`));
}
function drawNode(n, base) {
  const out = [];
  for (const [name, sub] of [...n.dirs].sort((a, b) => byName(a[0], b[0]))) {
    const path = base + name + "/", cnt = countFiles(sub);
    out.push(el("details", { class: "fdir", role: "treeitem", open: fileOpen.has(path), ontoggle: (ev) => { if (ev.target.open) fileOpen.add(path); else fileOpen.delete(path); } },
      el("summary", { "data-dir": path, "aria-current": path === fileDirSel ? "true" : false, onclick: (ev) => { if (!ev.currentTarget.parentElement.open) showFolder(path, cnt); } }, name + "/", el("span", { class: "mono dim sm" }, " " + cnt)),
      el("div", { class: "fkids", role: "group" }, drawNode(sub, path))));
  }
  for (const f of [...n.files].sort((a, b) => byName(a.name, b.name))) {
    out.push(el("button", { type: "button", class: "ffile", role: "treeitem", title: f.path, "aria-current": f.path === fileSel ? "true" : false, onclick: () => showFile(f) },
      el("span", {}, f.name, fileDup.has(f.name) ? el("span", { class: "dim sm" }, " · " + (base || "맨 위")) : ""), el("span", { class: "mono dim sm" }, fmtSize(f.size))));  // 같은 이름이 여러 폴더에 있으면 폴더를 붙여 구분한다
  }
  return out;
}
function drawTree() {
  const root = fileTree(fileList), box = $("#files-tree"), seen = new Set();
  fileDup = new Set();
  for (const f of fileList) { const n = f.path.split("/").pop(); if (seen.has(n)) fileDup.add(n); else seen.add(n); }
  if (fileDirSel && !fileList.some((x) => x.path.startsWith(fileDirSel))) { fileDirSel = ""; $("#files-view").replaceChildren(); }
  $("#files-n").textContent = fileList.length ? fileList.length + "개" : "";
  if (!fileList.length) { box.replaceChildren(el("p", { class: "none" }, state && state.me.role === "owner" ? "아직 올린 파일이 없다. 위에서 올린다." : "아직 올린 파일이 없다.")); return; }
  box.replaceChildren(...drawNode(root, ""));
}
async function loadFiles() {  // 실패하면 이유 문구를 돌려준다: 부른 쪽이 자기 문구(을 지웠다 등)로 덮지 않고 뒤에 붙인다
  if (!hasFiles()) return "";
  fileMsg("불러오는 중...");
  try {
    const j = await api("/api/files"); fileList = j.files || [];
    if (!fileOpen) fileOpen = new Set(fileList.filter((f) => f.path.includes("/")).map((f) => f.path.split("/")[0] + "/"));  // 처음에는 맨 위 폴더를 펼친다
    if (fileSel && !fileList.some((f) => f.path === fileSel)) { fileSel = ""; $("#files-view").replaceChildren(); }
    drawTree(); fileMsg(""); return "";
  } catch (e) { const m = "목록을 다시 읽지 못했다: " + e.message + ". [새로 고침]을 누른다."; if (!fileList.length && typeof el === "function") $("#files-tree").replaceChildren(el("p", { class: "none" }, "목록을 읽지 못했다")); fileMsg(m, true); return m; }
}
async function fileBytes(path, onprog) {  // 내용을 그대로 받는다. 서버는 항상 octet-stream으로 보내서 화면에서 실행되지 않는다
  const r = await fetch("/api/files/raw?path=" + encodeURIComponent(path), { cache: "no-store", headers: { Authorization: "Bearer " + token } });
  if (!r.ok) { const j = await r.json().catch(() => ({})); if (r.status === 401) logout(j.error || ""); throw new Error(j.error || "오류 " + r.status); }
  if (!onprog || !r.body) return r.blob();
  const total = Number(r.headers.get("Content-Length")) || 0, parts = [], rd = r.body.getReader();
  for (let got = 0; ;) { const { done, value } = await rd.read(); if (done) break; parts.push(value); got += value.length; onprog(got, total); }
  return new Blob(parts);
}
async function fileDownload(f) {
  const name = f.path.split("/").pop();
  try {
    const url = URL.createObjectURL(await fileBytes(f.path, (d, t) => fileProg("내려받는 중... " + name, d, t))), a = el("a", { href: url, download: name });
    document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 10000);
    fileMsg(name + " 파일을 내려받았다. 브라우저의 다운로드 목록에서 연다.");
  } catch (e) { fileMsg(name + ": 내려받지 못했다. " + e.message, true); }
}
function fileSend(url, body, onprog) {  // fetch는 올리기 진행을 알리지 않아서 XHR로 보낸다. withHuman이 그대로 쓰도록 Response로 돌려준다
  return new Promise((done, fail) => {
    const x = new XMLHttpRequest(); x.open("POST", url); x.setRequestHeader("Authorization", "Bearer " + token);
    x.upload.onprogress = (e) => onprog(e.loaded, e.lengthComputable ? e.total : 0);
    x.onload = () => done(new Response(x.responseText, { status: x.status }));
    x.onerror = () => fail(new Error("연결이 끊겼다"));
    x.send(body);
  });
}
const canDelete = (path) => (state && state.me.role === "owner") || (!!myBox() && path.startsWith(myBox()));  // 서버 규칙과 같다: 리더는 어디든, 팀원은 내 문서함 아래만
async function showFile(f) {
  fileDirSel = ""; fileSel = f.path; drawTree();
  if (fileUrl) { URL.revokeObjectURL(fileUrl); fileUrl = ""; }
  const view = $("#files-view"), ext = fileExt(f.path);
  const head = el("div", { class: "fhead" }, el("b", { class: "mono" }, f.path), el("span", { class: "dim mono sm" }, fmtSize(f.size)), el("span", { class: "grow" }),
    el("button", { class: "btn sm-b", type: "button", onclick: () => fileDownload(f) }, "내려받기"),
    el("button", { class: "btn sm-b", type: "button", onclick: () => fileHistory(f, hist) }, "판 기록"),
    canDelete(f.path) ? el("button", { class: "btn sm-b", type: "button", onclick: () => fileDelete(f) }, "지우기") : "",
    el("button", { class: "btn sm-b", type: "button", onclick: closeFileView }, "닫기"));
  const why = !canDelete(f.path) ? el("p", { class: "dim sm fwhy" }, "내 문서함 밖의 파일은 리더만 지운다.") : "";
  const body = el("div", {}, el("p", { class: "dim" }, "불러오는 중...")), hist = el("div", {});
  view.replaceChildren(head, why, hist, body);
  const textOk = TEXT_EXT.has(ext) && f.size <= 1048576, imgOk = IMG_EXT.has(ext) && f.size <= 5242880;
  if (!textOk && !imgOk) { body.replaceChildren(el("p", { class: "dim" }, TEXT_EXT.has(ext) || IMG_EXT.has(ext) ? "크기가 커서 미리 보지 않는다. [내려받기]를 누른다." : "이 형식은 미리 보지 않는다. [내려받기]를 누른다.")); return; }
  try {
    const blob = await fileBytes(f.path);
    if (fileSel !== f.path) return;  // 그 사이 다른 파일을 눌렀다
    if (textOk) body.replaceChildren(el("pre", { class: "fpre" }, new TextDecoder("utf-8").decode(await blob.arrayBuffer())));
    else { fileUrl = URL.createObjectURL(new Blob([blob], { type: IMG_MIME[ext] })); body.replaceChildren(el("img", { src: fileUrl, alt: f.path })); }
  } catch (e) { body.replaceChildren(el("p", { class: "dim" }, e.message)); }
}
// C2 판 기록: main에서 이 파일을 바꾼 커밋. 맨 위(지금 판)를 뺀 줄에 되돌리기. 권한은 서버가 다시 본다(사람 세션 · 올리기와 같은 검사)
async function fileHistory(f, box) {
  box.replaceChildren(el("p", { class: "dim" }, "판 기록을 읽는 중..."));
  let log;
  try { log = (await api("/api/files/log?path=" + encodeURIComponent(f.path))).log || []; }
  catch (e) { if (!quiet(e)) box.replaceChildren(el("p", { class: "dim" }, e.message)); return; }
  if (fileSel !== f.path) return;  // 그 사이 다른 파일을 눌렀다
  box.replaceChildren(el("h3", { class: "gh" }, "판 기록", el("span", { class: "mono" }, String(log.length))),
    ...log.map((v, i) => el("div", { class: "vrow" + (i ? "" : " cur") }, el("i"),  // 판 줄: 세로 한 줄. 지금 판에 고리 점, 지난 판에 되돌리기
      el("span", { class: "vt" }, el("b", { class: "mono" }, v.sha.slice(0, 7)), ` ${time(v.ts)} ${v.by ? v.by + whoTag(v.via) : "알 수 없음"} · ${v.msg} `),
      i && canDelete(f.path) ? el("button", { class: "btn sm-b", type: "button", onclick: () => fileRevert(f, v) }, "이 판으로 되돌리기") : "")));
}
async function fileRevert(f, v) {
  if (!await ask("판 되돌리기", [{ type: "note", label: `${f.path} 파일을 ${v.sha.slice(0, 7)} 판의 내용으로 되돌린다. 새 커밋을 만들고 지금까지의 기록은 남는다.` }], "되돌리기", true)) return;
  try { await api("/api/files/revert?path=" + encodeURIComponent(f.path) + "&sha=" + v.sha, { method: "POST" }); }
  catch (e) { if (!quiet(e)) fileMsg(f.path + ": 되돌리지 못했다. " + e.message, true); return; }
  const err = await loadFiles();
  fileMsg([`${f.path} 파일을 ${v.sha.slice(0, 7)} 판으로 되돌렸다.`, err].filter(Boolean).join(" "), !!err);
  const cur = fileList.find((x) => x.path === f.path);
  if (cur) await showFile(cur);  // 새 내용 · 크기로 다시 그린다
}
async function fileDelete(f) {
  // 기본 confirm()은 앱 창(웹뷰)에서 대화상자 없이 false가 되어 지우기가 조용히 취소됐다: 프로젝트 화면의 모달로 묻는다
  // 트리는 이름만 보여서 다른 폴더의 같은 이름 파일을 지운 파일로 착각했다(1.1.5 실서버 보고): 남는 쪽의 경로를 알린다
  const twins = sameName(fileList, f.path), keep = twins.length ? "같은 이름의 다른 파일은 남는다: " + twins.join(", ") : "";
  if (!await ask("파일 지우기", [{ type: "note", label: [f.path + " 파일을 원본에서 지운다. 팀원이 이미 받은 사본은 남는다.", keep].filter(Boolean).join(" ") }], "지우기", true)) return;
  try { await api("/api/files?path=" + encodeURIComponent(f.path), { method: "DELETE" }); }
  catch (e) { if (!quiet(e)) fileMsg(e.message, true); return; }
  // 서버는 이미 지웠다: 다시 읽기가 실패해도 목록에서 빼서 옛 목록이 남지 않게 한다
  fileList = fileList.filter((x) => x.path !== f.path); fileSel = ""; $("#files-view").replaceChildren(); drawTree();
  const err = await loadFiles();
  fileMsg([f.path + " 파일을 지웠다.", keep, err].filter(Boolean).join(" "), !!err);
}
async function folderDelete(dir) {  // dir은 "a/b/" 꼴. 그 아래 파일을 서버가 커밋 1개로 지운다(계획 · 보호 파일이 있으면 서버가 거부한다)
  const files = fileList.filter((x) => x.path.startsWith(dir)).map((x) => x.path);
  if (!await ask("폴더 지우기", [{ type: "note", label: `${dir} 폴더의 파일 ${files.length}개를 원본에서 지운다. 팀원이 이미 받은 사본은 남는다: ` + files.join(", ") }], "지우기", true)) return;
  try { await api("/api/files?dir=" + encodeURIComponent(dir.slice(0, -1)), { method: "DELETE" }); }
  catch (e) { if (!quiet(e)) fileMsg(e.message, true); return; }
  fileList = fileList.filter((x) => !x.path.startsWith(dir)); if (fileSel.startsWith(dir)) { fileSel = ""; $("#files-view").replaceChildren(); } drawTree();
  const err = await loadFiles();
  fileMsg([`${dir} 폴더(파일 ${files.length}개)를 지웠다.`, err].filter(Boolean).join(" "), !!err);
}
function sameName(list, path) {  // 다른 폴더에 있는 같은 이름 파일의 경로
  const name = path.split("/").pop();
  return list.filter((x) => x.path !== path && x.path.split("/").pop() === name).map((x) => x.path);
}
$("#files-reload").addEventListener("click", loadFiles);
let fileBusy = false;
async function uploadFiles(files) {  // 파일을 하나씩 올린다. 실패하면 거기서 멈추고 이유를 남긴다(앞의 파일은 이미 올라갔다)
  if (fileBusy) return fileMsg("올리는 중이다. 끝난 뒤에 다시 한다.", true);
  const dir = $("#files-dir").value.trim().replace(/\\/g, "/").replace(/^\/+|\/+$/g, "");
  if (!files.length) return fileMsg("올릴 파일을 고른다.");
  let ok = 0, err = ""; const notes = [];
  fileBusy = true; $("#files-up").setAttribute("aria-busy", "true");
  try {
    for (const [i, f] of files.entries()) {
      if (f.size > 52428800) { notes.push(f.name + ": 50MB를 넘어서 올리지 않았다. 큰 파일은 구글 드라이브로 나눈다."); continue; }
      const label = `올리는 중 (${i + 1}/${files.length}) ${f.name}`;
      fileProg(label, 0, f.size, true);
      let r;
      try { r = await withHuman(() => fileSend("/api/files?path=" + encodeURIComponent(myBox() + (dir ? dir + "/" + f.name : f.name)), f, (d, t) => fileProg(label, d, t, true))); }
      catch (e) { err = e.message === "취소" ? "비밀번호 확인을 취소해서 " + f.name + "부터 올리지 않았다." : f.name + ": 올리지 못했다. " + e.message; break; }
      const j = await r.json().catch(() => ({}));
      if (r.status === 401) return logout(j.error || "");
      if (!r.ok) { err = f.name + ": 올리지 못했다. " + (j.error || "오류 " + r.status); break; }
      ok++;
      if (j.plan) notes.push(`계획서를 반영했다: 새 일 ${j.plan.new} · 바뀐 일 ${j.plan.changed} · 없어진 일 ${j.plan.gone}`);
      if (j.note) notes.push(f.name + ": " + j.note);
    }
  } finally { fileBusy = false; $("#files-up").removeAttribute("aria-busy"); }
  $("#files-pick").value = ""; pickedText(); const lerr = await loadFiles();
  const dest = myBox() + (dir ? dir + "/" : "");
  const doneMsg = ok ? (dest ? `${dest}에 ${ok}개를 올렸다.` : `${ok}개를 올렸다.`) : "";
  fileMsg([doneMsg, err, ...notes, lerr].filter(Boolean).join(" "), !!err || !!lerr || notes.some((n) => n.includes("올리지 않았다")));
  if (ok && dir.split("/")[0] === "벗") { refresh(); if (docCur && docCur.content !== undefined) loadDoc(docCur.name); }  // 벗/에 올렸으면 일 목록 · 기준 문서 보기를 새로 읽는다
}
const pickedText = () => { const n = $("#files-pick").files.length; $("#files-picked").textContent = n ? `${n}개 골랐다` : ""; };
$("#files-pick").addEventListener("change", pickedText);
$("#files-up").addEventListener("submit", (ev) => { ev.preventDefault(); uploadFiles([...$("#files-pick").files]); });
// 끌어 놓기: 파일 탭에 놓으면 폴더 칸의 위치로 올린다. 그 밖에 놓은 파일은 창이 그 파일로 이동하지 않게 막는다
const hasDragFiles = (ev) => !!ev.dataTransfer && [...ev.dataTransfer.types].includes("Files");
for (const k of ["dragover", "drop"]) window.addEventListener(k, (ev) => { if (hasDragFiles(ev)) ev.preventDefault(); });
const fileZone = $("#files-tree").closest("section");
let dragDepth = 0;
const canDrop = (ev) => hasDragFiles(ev) && !$("#files-up").hidden;
const dropOff = () => { dragDepth = 0; fileZone.classList.remove("fdrop"); };
fileZone.addEventListener("dragenter", (ev) => { if (canDrop(ev)) { dragDepth++; fileZone.classList.add("fdrop"); } });
fileZone.addEventListener("dragleave", (ev) => { if (canDrop(ev) && --dragDepth <= 0) dropOff(); });
fileZone.addEventListener("drop", (ev) => {
  if (!canDrop(ev)) return;
  dropOff();
  const items = [...ev.dataTransfer.items].filter((i) => i.kind === "file");
  const dirs = items.filter((i) => i.webkitGetAsEntry && i.webkitGetAsEntry()?.isDirectory).length;
  const files = items.filter((i) => !(i.webkitGetAsEntry && i.webkitGetAsEntry()?.isDirectory)).map((i) => i.getAsFile()).filter(Boolean);
  if (dirs && !files.length) return fileMsg("폴더는 끌어 놓아 올리지 않는다. 폴더 안의 파일을 골라 놓는다.", true);
  uploadFiles(files);
});

// ---- 외부 연결: 방장이 등록한 연결의 페이지(규약 beot.view/1)를 그린다. 글은 textContent, 곡선은 SVG 속성으로만 넣는다 ----
const CONN_PATH = /^[A-Za-z0-9_-]{1,120}(\/[A-Za-z0-9_-]{1,120})*$/;
const connOk = (p) => typeof p === "string" && p.length <= 200 && CONN_PATH.test(p);  // 브라우저는 fetch 전에 ..·%2e%2e를 풀어 버리므로 서버보다 먼저 검사한다
let connName = "", connPath = "", connSeq = 0, connPending = 0, connCache = {};  // connCache: "이름 경로" -> {page, at(받은 시각)}. 메모리에만 둔다
const cpLen = (s) => Array.from(s).length;
const cnStr = (s, max) => typeof s === "string" && cpLen(s) >= 1 && cpLen(s) <= max;
const cnTime = (s) => typeof s === "string" && /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:\d{2})$/.test(s) && !isNaN(Date.parse(s));
const cnNum = (n) => typeof n === "number" && Number.isFinite(n);
const isArr = Array.isArray;
const isObj = (o) => !!o && typeof o === "object" && !isArr(o);
const connPageOk = (p) => isObj(p) && p.schema === "beot.view/1" && cnStr(p.title, 200) && cnTime(p.now) && typeof p.partial === "boolean" && isArr(p.blocks) && p.blocks.length <= 20;
const CN_OK = {
  table: (b) => cnStr(b.title, 200) && isArr(b.columns) && b.columns.length >= 1 && b.columns.length <= 20 && b.columns.every((c) => cnStr(c, 200))
    && isArr(b.rows) && b.rows.length <= 500 && b.rows.every((r) => isArr(r) && r.length === b.columns.length && r.every((c) => typeof c === "string" && cpLen(c) <= 500))
    && (b.links === undefined || (isArr(b.links) && b.links.length === b.rows.length)),
  series: (b) => cnStr(b.title, 200) && cnStr(b.x, 200) && cnStr(b.y, 200) && isArr(b.lines) && b.lines.length >= 1 && b.lines.length <= 5
    && b.lines.every((l) => isObj(l) && cnStr(l.name, 200) && isArr(l.points) && l.points.length <= 2000 && l.points.every((p) => isArr(p) && p.length === 2 && cnNum(p[0]) && cnNum(p[1])))
    && (b.refs === undefined || (isArr(b.refs) && b.refs.length <= 3 && b.refs.every((r) => isObj(r) && cnStr(r.name, 200) && cnNum(r.y)))),
  list: (b) => cnStr(b.title, 200) && isArr(b.items) && b.items.length <= 200 && b.items.every((i) => isObj(i) && cnStr(i.text, 1000) && (i.time == null || cnTime(i.time))),
};
const cnShow = (ts) => { const d = new Date(ts); return isNaN(d) ? "" : `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`; };  // 보는 사람의 시간대
const cnLink = (to, text) => connOk(to) ? el("button", { type: "button", class: "cn-go", onclick: () => connGo(to) }, text) : el("span", { class: to == null ? "" : "cn-nolink" }, text);
const sig4 = (n) => String(Number(n.toPrecision(4)));
const axisRange = (a) => { if (!a.length) return [0, 1]; let lo = Math.min(...a), hi = Math.max(...a); if (lo === hi) { lo -= 1; hi += 1; } return [lo, hi]; };  // 같으면 넓힌다: 0으로 나누지 않게
function cnSeries(b) {
  const lines = b.lines.filter((l) => l.points.length), refs = b.refs || [];
  if (!lines.length && !refs.length) return [el("p", { class: "dim" }, "그릴 점이 없다")];
  const [x0, x1] = axisRange(lines.flatMap((l) => l.points.map((p) => p[0])));
  const [y0, y1] = axisRange([...lines.flatMap((l) => l.points.map((p) => p[1])), ...refs.map((r) => r.y)]);
  const L = 60, R = 510, T = 16, B = 208;
  const X = (x) => (L + (x - x0) / (x1 - x0) * (R - L)).toFixed(1), Y = (y) => (B - (y - y0) / (y1 - y0) * (B - T)).toFixed(1);
  const g = sv("svg", { viewBox: "0 0 600 240", class: "cn-chart", role: "img", "aria-label": b.title });
  g.append(sv("line", { x1: L, y1: B, x2: R, y2: B, class: "cn-axis" }), sv("line", { x1: L, y1: T, x2: L, y2: B, class: "cn-axis" }),
    sv("text", { x: L - 6, y: B, "text-anchor": "end", class: "cn-tick" }, sig4(y0)), sv("text", { x: L - 6, y: T + 8, "text-anchor": "end", class: "cn-tick" }, sig4(y1)),
    sv("text", { x: L, y: B + 16, "text-anchor": "middle", class: "cn-tick" }, sig4(x0)), sv("text", { x: R, y: B + 16, "text-anchor": "middle", class: "cn-tick" }, sig4(x1)),
    sv("text", { x: 4, y: 10, class: "cn-tick" }, b.y), sv("text", { x: (L + R) / 2, y: B + 30, "text-anchor": "middle", class: "cn-tick" }, b.x));
  for (const r of refs) g.append(sv("line", { x1: L, y1: Y(r.y), x2: R, y2: Y(r.y), class: "cn-ref" }), sv("text", { x: R + 4, y: Y(r.y), class: "cn-tick" }, r.name));
  b.lines.forEach((l, i) => {
    if (!l.points.length) return;
    const cls = `cn-line cn-line-${i + 1}`;
    g.append(l.points.length === 1 ? sv("circle", { cx: X(l.points[0][0]), cy: Y(l.points[0][1]), r: 3, class: cls }) : sv("polyline", { points: l.points.map((p) => X(p[0]) + "," + Y(p[1])).join(" "), class: cls }));
  });
  const out = [g];
  if (b.lines.length >= 2) out.push(el("div", { class: "cn-keys" }, b.lines.map((l, i) => el("span", { class: "cn-key" }, el("span", { class: `cn-sw cn-line-${i + 1}` }), l.name))));
  return out;
}
const CN_DRAW = {
  table: (b) => [el("div", { class: "cn-scroll" }, el("table", { class: "cn-table" },
    el("thead", {}, el("tr", {}, b.columns.map((c) => el("th", { scope: "col" }, c)))),
    el("tbody", {}, b.rows.map((r, i) => el("tr", {}, r.map((c, j) => el("td", {}, j === 0 && b.links ? cnLink(b.links[i], c) : c)))))))],
  series: cnSeries,
  list: (b) => [el("ul", { class: "cn-list" }, b.items.map((i) => el("li", {}, i.time ? el("span", { class: "dim mono sm" }, cnShow(i.time)) : "", cnLink(i.link, i.text))))],
};
function cnBlock(b) {
  const ok = isObj(b) && Object.hasOwn(CN_OK, b.type) && CN_OK[b.type](b);
  if (!ok) return el("section", { class: "cn-block cn-bad" }, el("p", { class: "dim" }, "그리지 못한 블록"));
  return el("section", { class: "cn-block" }, el("h4", {}, b.title), CN_DRAW[b.type](b));
}
// 규칙을 지킨 페이지를 그린다. 페이지가 같으면 본문은 다시 그리지 않는다(시각·알림 줄만 바꾼다)
function drawConnect(key, entry, note) {
  const p = entry.page;
  $("#cn-meta").textContent = `자료 시각 ${cnShow(p.now)} · 받은 시각 ${cnShow(entry.at)}`;
  $("#cn-note").textContent = [p.partial ? "일부 자료를 읽지 못했다" : "", note].filter(Boolean).join(" · ");
  setIf("cn-body", [key, p], () => [el("h3", { class: "cn-title" }, p.title), ...p.blocks.map(cnBlock)]);
}
function connMsg(msg) {
  $("#cn-meta").textContent = ""; $("#cn-note").textContent = "";
  setIf("cn-body", ["msg", msg], () => empty(msg));
}
async function connFetch(name, path) {  // {status, body}. fetch가 실패하면 status 0. 본문이 JSON이 아니면 body null
  let r;
  try { r = await fetch(`/api/connect/${name}/${path}`, { cache: "no-store", headers: { Authorization: "Bearer " + token } }); } catch (e) { return { status: 0, body: null }; }
  const body = await r.json().catch(() => null);
  if (r.status === 401) { logout((body && body.error) || "로그인이 끝났거나 올바르지 않다. 닉네임과 비밀번호로 다시 들어간다(프로젝트 코드는 비밀번호가 아니다)"); throw new Error("401"); }
  return { status: r.status, body };
}
function connShowResult(name, path, res) {
  const key = name + " " + path, last = connCache[key], err = res.body && typeof res.body.error === "string" ? res.body.error : "";
  const stale = () => drawConnect(key, last, `${ago(last.at)} 자료, 지금은 받지 못했다`);
  if (res.status === 200 && connPageOk(res.body)) { connCache[key] = { page: res.body, at: new Date().toISOString() }; return drawConnect(key, connCache[key], ""); }
  if (res.status === 200) return last ? stale() : connMsg("그리지 못한 페이지");
  if (res.status === 404) return connMsg(err || "없는 페이지");  // 시작 경로로 저절로 돌아가지 않는다. "처음으로"를 누른다
  if (res.status === 503) return last ? drawConnect(key, last, "잠시 뒤 다시 읽는다") : connMsg("잠시 뒤 다시 읽는다");
  return last ? stale() : connMsg(res.status === 0 ? "프로젝트 서버에 접속하지 못했다" : err || "연결 자료를 받지 못했다");
}
function connTabs() {
  const conns = (state && state.connections) || [];
  if (!conns.some((c) => c.name === connName)) { connName = conns.length ? conns[0].name : ""; connPath = ""; }
  setIf("cn-tabs", [conns, connName], () => conns.map((c) => el("button", { type: "button", role: "tab", "aria-selected": String(c.name === connName), class: "cn-tab",
    onclick: () => { if (c.name === connName) return; connName = c.name; connPath = c.start; loadConnect(true); } }, c.title)));
  const cur = conns.find((c) => c.name === connName);
  if (cur && !connPath) connPath = cur.start;
  return cur;
}
// user: 사람의 이동(연결 탭·링크·처음으로·보기 열기)은 걸린 요청이 있어도 바로 보낸다. 5초 갱신은 걸린 요청이 있으면 건너뛴다
async function loadConnect(user = false) {
  if (view !== "connect" || !state) return;
  if (!connTabs() || (!user && connPending)) return;
  const seq = ++connSeq, name = connName, path = connPath, key = name + " " + path;
  if (!connCache[key]) connMsg("불러오는 중...");
  else if (user) $("#cn-note").textContent = "불러오는 중...";
  connPending++;
  let res;
  try { res = await connFetch(name, path); } catch (e) { return; } finally { connPending--; }
  if (seq === connSeq && name === connName && path === connPath) connShowResult(name, path, res);  // 늦은 응답은 버린다
}
function connGo(path) { if (connOk(path)) { connPath = path; loadConnect(true); } }
$("#cn-home").addEventListener("click", () => { const c = ((state && state.connections) || []).find((x) => x.name === connName); if (c) { connPath = c.start; loadConnect(true); } });

function drawFilesBox(s) {
  const me = s.me, owner = me.role === "owner", worker = owner || me.role === "member";
  $("#files-up").hidden = !worker;  // 리더는 어디든, 팀원은 문서함/<내 이름>/ 아래만 올린다
  $("#files-box").hidden = owner || !worker;
  if (!owner && worker) { $("#files-box").textContent = `내 문서함은 ${DOCBOX}/${me.name}/ 이다. 여기에는 승인 없이 올린다. 다른 곳은 일을 제출해 승인받는다.`; $("#files-dir").placeholder = "폴더(비우면 내 문서함)"; }
  else $("#files-dir").placeholder = "폴더(비우면 맨 위)";
}

// ---- 정적 뼈대 ----

function skelFiles() {
  return [
    el("section", { "aria-labelledby": "files-h" },
      el("div", { class: "head" },
        el("div", {}, el("h1", { id: "files-h", "data-help": "files" }, "파일"), el("span", { id: "files-n", class: "range mono dim" }),
          el("p", { class: "lede" }, "리더가 올리거나 승인한 프로젝트 파일이다. 파일 하나는 50MB 이하다. 자세한 설명은 [도움말]에 있다.")),
        el("div", { class: "tools" }, el("button", { id: "files-reload", "data-help": "files_reload", class: "btn sm-b", type: "button" }, "새로 고침"))),
      el("p", { id: "files-box", class: "dim fnote", hidden: true }),
      el("form", { id: "files-up", "data-help": "files_up", class: "up", hidden: true },
        el("span", { class: "up-say" }, "파일을 끌어 놓거나"),
        el("input", { id: "files-pick", class: "sr", type: "file", multiple: true, "aria-label": "올릴 파일" }),
        el("label", { id: "files-pick-btn", class: "btn pick", for: "files-pick" }, "파일 고르기"),
        el("span", { id: "files-picked", class: "dim sm", "aria-live": "polite" }),
        el("input", { id: "files-dir", type: "text", placeholder: "폴더(비우면 맨 위)", autocomplete: "off", spellcheck: "false", "aria-label": "올릴 폴더" }),
        el("button", { class: "btn primary", type: "submit" }, "올리기")),
      el("p", { id: "files-msg", class: "dim", role: "status" }),
      el("progress", { id: "files-prog", class: "fprog", "aria-label": "진행", hidden: true }),
      el("div", { class: "ftwo", "data-help": "files_tree" },
        el("div", { id: "files-tree", class: "ftree insp", role: "tree", "aria-label": "파일 트리" }, el("p", { class: "none" }, "불러오는 중...")),
        el("div", { id: "files-view", class: "fview insp", "aria-live": "polite" }))),
  ];
}

function skelConnect() {
  return [
    el("section", { "aria-labelledby": "cn-h" },
      el("div", { class: "head" },
        el("div", {}, el("h1", { id: "cn-h" }, "외부 연결"), el("p", { class: "lede" }, "리더가 이은 외부 프로그램의 상태다. 보기만 한다.")),
        el("div", { class: "tools" }, el("button", { id: "cn-home", class: "btn sm-b", type: "button" }, "처음으로"))),
      el("div", { id: "cn-tabs", class: "cn-tabs", role: "tablist", "aria-label": "연결" }),
      el("p", { id: "cn-meta", class: "dim sm mono" }),
      el("p", { id: "cn-note", class: "cn-note", role: "status" }),
      el("div", { id: "cn-body" })),
  ];
}
