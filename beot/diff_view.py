"""검토 화면의 바뀐 줄(설계 M5a 묶음 6 · U-D 2.2): 자르기와 크기 표지. 계산만 한다(git · 파일 · 출력 없음)."""
import re

LIMIT = 200_000      # 바이트. 보호 · 계획서 밖 파일의 합(M5a 7절 판단 3)
PER_FILE = 50_000    # 바이트. 파일 1개
PER_FILE_SINGLE = 256 * 1024  # 바이트. 단건 잘린 파일 온디맨드 조회 한도(BEU-11)
KEEP_MAX = 1_000_000  # 바이트. 보호 · 계획서도 이보다 크면 자른다(화면이 멈추지 않게)
HUNKS_MAX = 100  # 파일 1개의 hunks 개수
HUNK_BYTES = 100  # hunk 1개의 JSON 크기(약). 크기 예산(LIMIT · KEEP_MAX)에 patch와 함께 센다
BIG_FILES, BIG_LINES = 20, 1000  # 큰 변경 표지(U-D 판단 3, 근거 없음)
_HUNK_RE = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@")


class Partial(list):
    """저장소가 바뀐 파일을 다 주지 않은 pr_diff 결과(GitHub compare의 300개 한도). 파일 수 · 줄 수는 그 이상이다."""


def _file_meta(f):
    """자르기 전 원본 patch 기준으로 파일별 added · removed · hunks 메타데이터를 계산한다."""
    patch = f.get("patch") or ""
    body, add, rem, hunks, cur = False, 0, 0, [], None
    for line in patch.splitlines():
        if line.startswith("@@"):
            body = True
            m = _HUNK_RE.match(line)
            cur = {"header": line, "old_start": int(m.group(1)) if m else 0,
                   "new_start": int(m.group(2)) if m else 0, "lines": 0}
            hunks.append(cur)
            continue
        if body:
            if cur is not None:
                cur["lines"] += 1
            if line.startswith("+"):
                add += 1
            elif line.startswith("-"):
                rem += 1
    if "added" in f:
        add, rem = int(f["added"]), int(f.get("removed", 0))
    return add, rem, hunks


def _fit(files, budget, per_file):
    """이름 순으로 담다가 넘는 파일부터 비운다. 한 파일이 per_file을 넘으면 앞부분만 둔다."""
    out = []
    for f in sorted(files, key=lambda f: f["name"]):
        raw_patch = f.get("patch") or ""
        added, removed, hunks = _file_meta(f)
        patch = raw_patch
        size = len(patch.encode("utf-8"))
        if size > per_file:
            patch, size = patch.encode("utf-8")[:per_file].decode("utf-8", "ignore"), per_file
        cut = patch != raw_patch
        if cut:  # hunks는 남긴 patch 안의 것만 둔다: 잘린 파일의 원본 hunks가 응답을 키운다(보안 M2)
            hunks = _file_meta({"patch": patch})[2]
        if len(hunks) > HUNKS_MAX:
            hunks, cut = hunks[:HUNKS_MAX], True  # 작은 hunk 수만 개가 patch 한도 안에 들어도 목록은 자른다. 화면은 cut을 "잘림"으로 보인다
        if size > budget:
            patch, size, hunks, cut = "", 0, [], True
        budget = max(budget - size - HUNK_BYTES * len(hunks), 0)  # hunks도 같은 예산에 센다. 0 아래로 내리지 않아 patch 없는 파일이 잘림으로 보이지 않는다
        out.append({**f, "patch": patch, "cut": cut, "added": added, "removed": removed, "hunks": hunks})
    return out


def cut(files, keep):
    """files: [{name, old?, patch, nopatch}]. keep(파일)이 참인 파일(보호 · 계획서)은 맨 위에 두고 KEEP_MAX까지 자르지 않는다."""
    kept = [{**f, "keep": True} for f in _fit([f for f in files if keep(f)], KEEP_MAX, KEEP_MAX)]
    rest = [{**f, "keep": False} for f in _fit([f for f in files if not keep(f)], LIMIT, PER_FILE)]
    return kept + rest


def cut_single(files, keep, limit=PER_FILE_SINGLE):
    """단일 파일 온디맨드 조회용 자르기(최대 limit 바이트, 보호 파일은 KEEP_MAX)."""
    out = []
    for f in files:
        is_keep = bool(keep(f))
        cap = KEEP_MAX if is_keep else limit
        out.extend({**x, "keep": is_keep} for x in _fit([f], cap, cap))
    return out


def stats(files):
    """서버가 센 크기: 파일 수, 더한 줄, 뺀 줄, 큰 변경 여부. 자르기 전의 patch로 센다."""
    add = rem = 0
    for f in files:
        if "added" in f:  # GitHub가 센 값(patch가 없는 큰 파일도 센다)
            add, rem = add + f["added"], rem + f["removed"]
            continue
        body = False
        for line in (f.get("patch") or "").splitlines():
            body = body or line.startswith("@@")  # 머리줄(+++ · ---)은 첫 @@ 앞에만 있다. 내용이 ++ · --로 시작해도 센다
            if body and line.startswith("+"):
                add += 1
            elif body and line.startswith("-"):
                rem += 1
    return {"files": len(files), "added": add, "removed": rem, "big": len(files) > BIG_FILES or add + rem > BIG_LINES,
            **({"more": True} if isinstance(files, Partial) else {})}
