"""계획서(마크다운) 해석. 규칙은 docs/설계/설계_P_계획서.md. 파일·DB를 건드리지 않는 순수 함수다.

형식:  인원: 3
       - [키] 제목 | 담당: 팀원1 | 선행: 키, 키
         - 들여쓰기(2칸)한 목록은 위 업무가 승인돼야 시작하는 후행 업무
검사:   업무 줄에 `| 검사: python tools/run_tests.py` 를 쓰면 제출할 때 이 명령의 결과를 첨부한다(서버는 실행하지 않는다)
마감일: 업무 줄에 `| 마감: 2026-11-30` 을 쓰거나, 업무 아래 들여쓴 줄에 `마감: 2026-11-30` 만 쓴다.
"""
import json
import re
from datetime import date

MAX_DEPTH, MAX_TITLE, MAX_BODY, MAX_BYTES, MAX_HEAD, MAX_CHECK = 6, 200, 2000, 200_000, 20, 200
MAX_DONE, MAX_SCOPE, MAX_SCOPE_N = 200, 200, 10  # 완료 · 범위(S17b 3.3)
VAGUE = ("잘", "적절히", "깔끔", "충분히", "개선", "최적화", "등")  # 흐린 완료 기준의 낱말(S17b 4.5). shortcut: 한국어 일부만, 경고만 한다
WARN_MAX = 10  # 미리보기 경고 키 목록의 길이
OVERLAP_MAX = 500  # 승인 전 일이 이보다 많으면 범위 겹침 검사를 건너뛴다(overlap_skipped)
WARNS = ("no_done", "vague", "overlap")  # plan_diff의 경고 키
KEY_RE = re.compile(r"[A-Za-z0-9가-힣_-]{1,24}")
ITEM_RE = re.compile(r"^(\s*)[-*]\s+(.*)$")
SLOT_RE = re.compile(r"^팀원\s*(\d+)$")
# 옮긴 프로젝트(M6)의 계획 파일: 저장소 main의 이 경로가 원본이다. 이름은 doc_read의 name과 짝이다
PLAN_FILES = {"계획서": "벗/계획서.md", "작업문서": "벗/작업문서.md", "지시서": "벗/지시서.md"}
PLAN_SOURCE = "벗/PLAN.md"  # 리더가 쓰는 자유 형식 계획(S17a (a)). 리더 에이전트가 읽고 계획서 초안(plan_draft)을 낸다


def branch_name(name, task_id, title):
    """member/<이름>/<번호>-<제목 요약>. 요약은 영문자·숫자만 남긴다(한글 제목이면 번호만 쓴다).
    join.branch_name과 같은 규칙이다(join.py는 혼자 배포되어 따로 둔다. 시험이 둘을 비교한다)."""
    s = re.sub(r"[^a-z0-9]+", "-", (title or "").lower()).strip("-")[:30].strip("-")
    return f"member/{name}/{task_id}" + (f"-{s}" if s else "")


def _slug(title):
    return re.sub(r"[^\w가-힣-]", "", re.sub(r"\s+", "-", title.strip().lower()))[:40] or "x"


def _due(v, no, err):
    """YYYY-MM-DD 실제 날짜면 그 글을, 아니면 오류를 남기고 None."""
    v = (v or "").strip()
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
            raise ValueError(v)
        return date.fromisoformat(v).isoformat()
    except ValueError:
        err(no, f"마감일은 YYYY-MM-DD 형식의 실제 날짜여야 한다(예: 2026-11-30): {v[:20]}")
        return None


def parse(text, strict=False):
    """-> {title, headcount, items, errors:[{line,msg}], warnings:[{line,msg}]}. 오류가 하나라도 있으면 가져올 수 없다.
    strict(옮긴 프로젝트, M6 결정 3): 모든 항목에 [키], 팀원N 칸 금지, 인원 줄 · 항목은 없어도 된다."""
    errors, warnings, items, stack = [], [], [], []
    title = headcount = None

    def err(no, msg):
        errors.append({"line": no, "msg": msg})

    for no, raw in enumerate(text.splitlines(), 1):
        line = raw.replace("\t", "  ").rstrip()
        s = line.strip()
        if not s or s.startswith("<!--"):
            continue
        im = ITEM_RE.match(line)
        if not im:
            m = re.match(r"^#\s*(?:계획서\s*[:：]\s*)?(.+)$", s)
            if m and title is None and not items and not line.startswith(" "):
                title = m.group(1).strip()[:100]
                continue
            m = re.match(r"^인원\s*[:：]\s*(\d+)\s*명?$", s)
            if m and not items:
                headcount = int(m.group(1))
                continue
            if items and len(line) - len(line.lstrip()) > items[-1]["indent"]:  # 업무 아래에 더 들여쓴 줄 = 설명(`마감: 날짜`만 있는 줄은 마감일)
                dm = re.match(r"^마감\s*[:：]\s*(.+)$", s)
                if dm:
                    if items[-1]["due"]:
                        err(no, "마감일이 두 번 있다")
                    items[-1]["due"] = _due(dm.group(1), no, err) or items[-1]["due"]
                else:
                    items[-1]["body"] = (items[-1]["body"] + "\n" + s).strip()
            continue  # 그 밖의 줄(머리말 글 등)은 무시한다
        indent = len(im.group(1))
        if indent % 2:
            err(no, "들여쓰기는 2칸 단위로 쓴다")
        depth = indent // 2
        if depth > (items[-1]["depth"] + 1 if items else 0):
            err(no, "들여쓰기가 윗줄보다 한 단계 넘게 깊다")
            depth = items[-1]["depth"] + 1 if items else 0
        while stack and stack[-1]["depth"] >= depth:
            stack.pop()
        parent = stack[-1] if stack else None
        parts = [p.strip() for p in im.group(2).split("|")]
        km = re.match(r"^\[([^\]]*)\]\s*(.*)$", parts[0])
        key, ttl = (km.group(1).strip(), km.group(2).strip()) if km else (None, parts[0])
        if key is not None and not KEY_RE.fullmatch(key):
            err(no, f"키 '{key}'는 영문자·숫자·한글·_·- 24자까지")
            key = None
        if strict and key is None:
            err(no, "모든 항목에 [키]가 필요하다(예: - [로그인] 제목)")
        if not ttl:
            err(no, "제목이 비어 있다")
        if len(ttl) > MAX_TITLE:
            err(no, f"제목은 {MAX_TITLE}자까지")
        who = slot = due = check = done = scope = None
        after = []
        for p in parts[1:]:
            m = re.match(r"^담당\s*[:：]\s*(.+)$", p)
            if m:
                who = m.group(1).strip()
                sm = SLOT_RE.match(who)
                if sm:
                    slot, who = int(sm.group(1)), None
                    if strict:
                        err(no, "담당에는 멤버 이름이나 없음을 쓴다(팀원N 칸은 쓰지 않는다)")
                elif who in ("없음", "-"):
                    who = None
                continue
            m = re.match(r"^마감\s*[:：]\s*(.+)$", p)
            if m:
                if due:
                    err(no, "마감일이 두 번 있다")
                due = _due(m.group(1), no, err) or due
                continue
            m = re.match(r"^검사\s*[:：]\s*(.+)$", p)
            if m:
                if check:
                    err(no, "검사 명령이 두 번 있다")
                check = m.group(1).strip()
                if len(check) > MAX_CHECK:
                    err(no, f"검사 명령은 {MAX_CHECK}자까지")
                continue
            m = re.match(r"^선행\s*[:：]\s*(.+)$", p)
            if m:
                after += [k.strip() for k in re.split(r"[,，]", m.group(1)) if k.strip()]
                continue
            m = re.match(r"^완료\s*[:：]\s*(.+)$", p)
            if m:
                if done:
                    err(no, "완료가 두 번 있다")
                done = m.group(1).strip()
                if len(done) > MAX_DONE:
                    err(no, f"완료는 {MAX_DONE}자까지")
                continue
            m = re.match(r"^범위\s*[:：]\s*(.+)$", p)
            if m:
                if scope:
                    err(no, "범위가 두 번 있다")
                paths = [x.strip() for x in re.split(r"[,，]", m.group(1)) if x.strip()]
                if len(paths) > MAX_SCOPE_N or len(m.group(1).strip()) > MAX_SCOPE:
                    err(no, f"범위는 {MAX_SCOPE_N}개 · {MAX_SCOPE}자까지")
                scope = ", ".join(paths) or None
                continue
            if p:
                err(no, f"알 수 없는 항목: {p[:30]} (담당·선행·마감·검사·완료·범위만 쓴다)")
        item = {"key": key, "title": ttl, "body": "", "slot": slot, "who": who, "parent": parent["key"] if parent else None,
                "after": after, "due": due, "check": check, "done": done, "scope": scope, "depth": depth, "line": no, "indent": indent}
        if item["key"] is None:  # 키가 없으면 부모 키와 제목으로 만든다(문서를 고쳐 다시 가져와도 같은 일을 알아보게)
            item["key"] = (f"{parent['key']}/" if parent else "") + _slug(ttl)
        items.append(item)
        stack.append(item)
    # 전체 검사
    if not strict and headcount is None:
        err(0, "'인원: N' 줄이 필요하다")
    elif headcount is not None and not 1 <= headcount <= MAX_HEAD:
        err(0, f"인원은 1~{MAX_HEAD}명")
    if not items and not strict:
        err(0, "일 목록(- 로 시작하는 줄)이 없다")
    seen = {}
    for it in items:
        if it["key"] in seen:
            err(it["line"], f"키 '{it['key']}'가 {seen[it['key']]}줄과 겹친다. [키]를 직접 정한다")
        seen[it["key"]] = it["line"]
        if it["depth"] >= MAX_DEPTH:
            err(it["line"], f"깊이는 {MAX_DEPTH}단계까지")
        if headcount and it["slot"] and not 1 <= it["slot"] <= headcount:
            err(it["line"], f"인원({headcount}명) 밖의 담당이다: 팀원{it['slot']}")
        if len(it["body"]) > MAX_BODY:
            warnings.append({"line": it["line"], "msg": f"설명이 {MAX_BODY}자를 넘어 잘린다"})
            it["body"] = it["body"][:MAX_BODY]
        for k in it["after"]:
            if k not in seen and k not in {x["key"] for x in items}:
                err(it["line"], f"선행 키 '{k}'가 문서에 없다")
            if k == it["key"]:
                err(it["line"], "자기 자신을 선행으로 쓸 수 없다")
    # 순환: 부모·선행 간선 전체로 위상 정렬이 끝나는지 본다
    keys = {it["key"] for it in items}
    deps = {it["key"]: ([it["parent"]] if it["parent"] else []) + [k for k in it["after"] if k in keys and k != it["key"]] for it in items}
    done, order, left = set(), [], list(items)
    while left:
        ready = [it for it in left if all(d in done for d in deps[it["key"]])]
        if not ready:
            err(left[0]["line"], "선행 관계가 순환한다: " + ", ".join(it["key"] for it in left[:5]))
            break
        for it in ready:
            done.add(it["key"]); order.append(it["key"])
        left = [it for it in left if it["key"] not in done]
    for it in items:
        it["deps"] = deps[it["key"]]
        it.pop("indent")
    return {"title": title, "headcount": headcount, "items": items, "order": order, "errors": errors, "warnings": warnings}


# --- M6: 계획서와 프로젝트 DB의 비교 · 내보내기 (순수 함수) ---
def _dep_ids(t):
    b = t["blocked_by"]
    return b if isinstance(b, list) else json.loads(b or "[]")


def _task_keys(tasks):
    return {t["id"]: t["plan_key"] for t in tasks if t.get("plan_key") and t.get("kind") != "plan"}


def plan_content(it):
    """계획서 항목의 계획 내용(M6 결정 5). deps는 키 집합이다."""
    return {"title": it["title"], "body": it["body"] or "", "who": it["who"], "deps": frozenset(it["deps"]), "due": it["due"], "check": it["check"],
            "done": it.get("done"), "scope": it.get("scope")}


def task_content(t, keys):
    """프로젝트 DB 일의 계획 내용. 계획서 밖의 선행 일(키 없음)은 뺀다."""
    return {"title": t["title"], "body": t["body"] or "", "who": t.get("plan_who"), "deps": frozenset(keys[i] for i in _dep_ids(t) if i in keys),
            "due": t.get("due"), "check": t.get("check_cmd"), "done": t.get("done_how"), "scope": t.get("scope")}


def _vague(it):
    """완료 글에 흐린 말이 있고 숫자 · 경로 · 검사 명령이 모두 없다(S17b 4.5)."""
    d = it.get("done") or ""
    words = re.findall(r"[가-힣A-Za-z]+", d)
    hit = any(w in d for w in VAGUE if len(w) > 1) or any(w in words for w in VAGUE if len(w) == 1)  # 한 글자 말(잘 · 등)은 낱말로만: '등록' · '잘라'가 걸리지 않게
    return (hit and not it.get("check")
            and not re.search(r"\d|/|\.[A-Za-z0-9]{1,5}\b", d))


def _scope_hit(a, b):
    """두 범위(쉼표 글)가 겹치는가: 같은 경로이거나 한쪽이 '/'로 끝나는 폴더 접두어다."""
    pa, pb = (set(filter(None, (x.strip() for x in s.split(",")))) for s in (a, b))
    return any(x == y or (x.endswith("/") and y.startswith(x)) or (y.endswith("/") and x.startswith(y)) for x in pa for y in pb)


def plan_warns(items, frozen):
    """미리보기 경고 키(거부하지 않는다, S17b 4.5): no_done(검사 · 완료 없음) · vague(흐린 완료) · overlap(승인되지 않은 업무끼리 범위 겹침)."""
    live = [it for it in items if it["key"] not in frozen]
    w = {"no_done": [it["key"] for it in live if not it.get("check") and not it.get("done")],
         "vague": [it["key"] for it in live if _vague(it)],
         "overlap": [], "overlap_skipped": len(live) > OVERLAP_MAX}
    if not w["overlap_skipped"]:  # 쌍 수가 N²이라 1000개에서 2.4초, 2000개에서 9.7초(2026-12-03 측정)
        w["overlap"] = [a["key"] for a in live if a.get("scope") and any(b is not a and b.get("scope") and _scope_hit(a["scope"], b["scope"]) for b in live)]
    return w


def plan_diff(items, tasks, members):
    """해석한 항목과 프로젝트 DB의 일을 키로 비교한다(M6 결정 4). DB를 바꾸지 않는다.
    tasks: [{id, plan_key, kind, state, title, body, plan_who, blocked_by, due, check_cmd, plan_flag}], members: 담당이 될 수 있는 이름 집합.
    -> {new, changed, gone, reassigned, frozen(승인된 일이라 반영 안 함), unassigned, no_done, vague, overlap, violations:[{line,msg}]} (키 목록)"""
    keys = _task_keys(tasks)
    by_key = {t["plan_key"]: t for t in tasks if t["id"] in keys}
    out = {"new": [], "changed": [], "gone": [], "reassigned": [], "frozen": [], "unassigned": [], "violations": []}
    bad_who = lambda it: out["violations"].append({"line": it["line"], "msg": f"담당 '{it['who']}'가 프로젝트의 멤버가 아니다"})  # noqa: E731
    for it in items:  # 없는 멤버는 새로 정하는 담당만 본다: 내보낸 멤버가 그대로 남은 항목이 다른 변경을 막지 않게 한다
        t = by_key.get(it["key"])
        if it["who"] and it["who"] not in members and (t is None or it["who"] != t.get("plan_who")):
            bad_who(it)
        if t is None:
            out["new"].append(it["key"])
            if not it["who"]:
                out["unassigned"].append(it["key"])
            continue
        a, b = plan_content(it), task_content(t, keys)
        if a == b:
            continue
        if t["state"] == "approved":
            out["frozen"].append(it["key"])
            continue
        if a["who"] != b["who"]:
            if t["state"] == "submitted":
                out["violations"].append({"line": it["line"], "msg": f"제출된 일 '{it['key']}'의 담당은 바꾸지 못한다(검토가 끝난 뒤에 바꾼다)"})
            out["reassigned"].append(it["key"])
        out["changed"].append(it["key"])
        if not it["who"]:
            out["unassigned"].append(it["key"])
    have = {it["key"] for it in items}
    out["gone"] = [k for k, t in by_key.items() if k not in have and t.get("plan_flag") != "gone"]
    out.update(plan_warns(items, {k for k, t in by_key.items() if t["state"] == "approved"}))
    return out


def plan_export(tasks, members, title="계획서"):
    """프로젝트 DB의 계획서 일로 엄격 형식의 계획서를 만든다(M6 5절 3). 부모는 선행으로 쓴다(DB가 둘을 구분하지 않는다, F4).
    키가 KEY_RE에 맞아야 한다(호출자가 고친다). -> (글, 경고 목록)"""
    keys = _task_keys(tasks)
    lines, warns = [f"# {title}", ""], []
    for t in sorted((t for t in tasks if t["id"] in keys), key=lambda t: t["id"]):
        c = task_content(t, keys)
        if any(i not in keys for i in _dep_ids(t)):
            warns.append(f"#{t['id']}의 선행 일 중 계획서 밖의 일은 계획서에 쓰지 않는다")
        who = c["who"] if c["who"] in members else None
        parts = [f"- [{t['plan_key']}] {c['title']}", f"담당: {who or '없음'}"]
        if c["deps"]:
            parts.append("선행: " + ", ".join(sorted(c["deps"])))
        if c["due"]:
            parts.append(f"마감: {c['due']}")
        if c["check"]:
            parts.append(f"검사: {c['check']}")
        if c["done"]:
            parts.append(f"완료: {c['done']}")
        if c["scope"]:
            parts.append(f"범위: {c['scope']}")
        lines.append(" | ".join(parts))
        lines += ["  " + ln for ln in c["body"].splitlines() if ln.strip()]
    return "\n".join(lines) + "\n", warns
