"use strict";
// 도움말 모드(설계: docs/설계/설계_도움말모드.md). 프로젝트 화면(index.html)과 앱 화면(app-shell.html)이 같이 쓴다.
// 켜면 [data-help] 요소의 원래 동작을 막고 ui/help.json의 설명을 보인다. [data-help-toggle] 단추가 켜고 끈다.
(function () {
  const DOCS = { "안내서_팀원.md": "팀원용", "안내서_리더.md": "리더용", "안내서_서버장.md": "서버장용" };
  const FOCUSABLE = "a[href],button,input,select,textarea,summary,[tabindex]";
  let data = null, on = false, want = false, bar = null, panel = null, from = null, watch = null;

  const mk = (tag, cls, text) => {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  };

  async function load() {
    if (!data) data = window.BEOT_HELP || await (await fetch("/ui/help.json")).json();
    return data;
  }

  function target(ev) {
    if (!on || !(ev.target instanceof Element) || ev.target.closest(".help-ui")) return null;
    return ev.target.closest("[data-help]");
  }

  // 표지 요소를 Tab으로 갈 수 있게 하고 화면 읽기 프로그램에 안내를 단다. 다시 그려진 요소에도 쓰려고 여러 번 부른다.
  // 안내는 초점을 받는 요소에 단다(표지 요소와 그 안의 단추 · 입력칸). 화면 읽기 프로그램은 초점 요소의 설명만 읽는다
  const hintTargets = (e) => [e, ...e.querySelectorAll(FOCUSABLE)];
  function hint(e, add) {
    const d = (e.getAttribute("aria-describedby") || "").split(" ").filter((x) => x && x !== "help-hint");
    if (add) d.push("help-hint");
    if (d.length) e.setAttribute("aria-describedby", d.join(" ")); else e.removeAttribute("aria-describedby");
  }

  function mark() {
    document.querySelectorAll("[data-help]").forEach((e) => {
      // 안에 초점 요소가 있으면 그 요소에서 Enter로 연다. 없을 때만 Tab 정지를 하나 더한다
      const inner = e.querySelector(FOCUSABLE);
      if (!e.matches(FOCUSABLE) && !inner) { e.tabIndex = 0; e.dataset.helpTi = "1"; }
      else if (e.dataset.helpTi && inner) { e.removeAttribute("tabindex"); delete e.dataset.helpTi; }  // 다시 그려져 단추가 생겼다
      hintTargets(e).forEach((x) => { if (!(x.getAttribute("aria-describedby") || "").includes("help-hint")) hint(x, true); });
    });
  }

  function unmark() {
    document.querySelectorAll("[data-help]").forEach((e) => {
      if (e.dataset.helpTi) { e.removeAttribute("tabindex"); delete e.dataset.helpTi; }
      hintTargets(e).forEach((x) => hint(x, false));
    });
  }

  function build() {
    bar = mk("div", "help-bar help-ui");
    bar.setAttribute("role", "status");
    const off = mk("button", "help-off", "도움말 끄기");
    off.type = "button";
    off.addEventListener("click", () => setOn(false));
    bar.append(mk("span", "help-msg"), off);
    panel = mk("div", "help-panel help-ui");
    panel.setAttribute("role", "dialog");
    panel.setAttribute("aria-labelledby", "help-t");
    const hint = mk("span", "help-sr", "도움말: Enter로 설명을 연다");
    hint.id = "help-hint";
    bar.hidden = panel.hidden = true;
    document.body.append(bar, panel, hint);
  }

  function row(dl, name, value) {
    dl.append(mk("dt", "", name));
    const dd = mk("dd");
    dd.append(...[].concat(value));
    dl.append(dd);
  }

  // back = 칸을 닫은 뒤 초점을 돌려줄 요소(누른 단추. 없으면 표지 요소)
  function show(el, back) {
    const h = (data || {})[el.dataset.help] || { title: "설명 없음", what: "이 요소의 설명이 아직 없다.", when: "", cmd: [] };
    from = back || el;
    const head = mk("div", "help-head"), t = mk("h2", "help-t", h.title), x = mk("button", "help-x", "닫기");
    t.id = "help-t";
    x.type = "button";
    x.addEventListener("click", close);
    head.append(t, x);
    const dl = mk("dl");
    row(dl, "하는 일", h.what);
    if (h.when) row(dl, "언제 쓰나", h.when);
    if (h.cmd && h.cmd.length) row(dl, "명령어", h.cmd.map((c) => mk("code", "", c)));
    if (h.doc) {
      const [file, sec] = h.doc.split("#");
      row(dl, "안내서", `${DOCS[file] || file} · ${sec}`);
    }
    panel.replaceChildren(head, dl);
    panel.hidden = false;
    x.focus();
  }

  function close() {
    panel.hidden = true;
    if (from && from.isConnected) from.focus();
    from = null;
  }

  async function setOn(v) {
    want = v;  // 읽는 동안 다시 누르면 마지막 뜻을 따른다
    if (!bar) build();
    const msg = bar.querySelector(".help-msg");
    if (v) {
      // 기본 대화상자(alert)는 내장 웹뷰에서 바로 닫히므로 띠에 알린다
      try { await load(); } catch (e) { want = false; msg.textContent = "도움말 설명(help.json)을 읽지 못했다. 화면을 새로 고친 뒤 다시 켠다."; bar.hidden = false; return; }
      if (!want) return;
      msg.textContent = "도움말 켬. 점선으로 표시된 곳을 누르면 설명이 나온다. 그동안 그 기능은 동작하지 않는다.";
    }
    on = v;
    document.body.classList.toggle("help-on", on);
    document.querySelectorAll("[data-help-toggle]").forEach((b) => b.setAttribute("aria-pressed", String(on)));
    bar.hidden = !on;
    if (on) {
      mark();
      if (!watch) {  // 읽는 중에 두 번 눌러도 감시는 1개만 둔다
        watch = new MutationObserver(mark);
        watch.observe(document.body, { childList: true, subtree: true });
      }
    } else {
      if (watch) watch.disconnect();
      watch = null;
      unmark();
      if (!panel.hidden) close();
    }
  }

  function block(ev) {
    const t = target(ev);
    if (!t) return;
    ev.preventDefault();
    ev.stopPropagation();
    if (ev.type === "click") show(t, ev.target.closest(FOCUSABLE) || t);
  }

  function onKey(ev) {
    if (!on) return;
    // Esc는 설명 칸이 열려 있을 때만 쓴다. 아니면 프로젝트 화면의 모달 · 메뉴 닫기가 받는다
    if (ev.key === "Escape" && panel && !panel.hidden) {
      ev.preventDefault();
      ev.stopPropagation();
      close();
      return;
    }
    const t = target(ev);
    if (!t) {
      // 표지 밖에서도 프로젝트 화면의 단축키(/ ? Ctrl+K 명령 찾기)가 실제 동작을 하지 않게 한다. 입력칸과 Space(단추 누르기)는 그대로 둔다
      const typing = ev.target instanceof Element && ev.target.closest("input,textarea,select,[contenteditable]");
      const shortcut = (ev.key.length === 1 && ev.key !== " " && !ev.ctrlKey && !ev.metaKey && !ev.altKey) || ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === "k");
      if (!typing && shortcut) ev.stopPropagation();
      return;
    }
    if (ev.key === "Tab" || ev.key === "Escape") return;
    ev.preventDefault();  // 글자 입력 · 화살표로 값이 바뀌지 않게 한다
    ev.stopPropagation();
    if (ev.key === "Enter") show(t, ev.target);
  }

  // Space는 keyup에서 연다. keydown에서 열면 keyup이 초점이 옮겨 간 [닫기]를 눌러 칸이 바로 닫히는 브라우저가 있다
  function onKeyUp(ev) {
    const t = ev.key === " " ? target(ev) : null;
    if (!t) return;
    ev.preventDefault();
    ev.stopPropagation();
    show(t, ev.target);
  }

  window.addEventListener("click", block, true);
  window.addEventListener("mousedown", block, true);  // select가 펼쳐지지 않게 한다
  window.addEventListener("submit", block, true);
  // 파일 탭의 놓기 영역은 표지 밖까지 넓다. 켜져 있으면 어디에 놓아도 올리지 않는다
  window.addEventListener("drop", (ev) => { if (on) { ev.preventDefault(); ev.stopPropagation(); } }, true);
  window.addEventListener("beforeinput", block, true);  // 한글 조합 입력은 keydown을 막아도 들어온다
  window.addEventListener("auxclick", block, true);  // 가운데 단추로 표지 링크를 새 탭에 열지 않게 한다
  window.addEventListener("keydown", onKey, true);
  window.addEventListener("keyup", onKeyUp, true);
  document.querySelectorAll("[data-help-toggle]").forEach((b) => {
    b.setAttribute("aria-pressed", "false");
    b.addEventListener("click", () => setOn(!want));
  });
})();
