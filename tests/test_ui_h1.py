"""보기 제목 계층: 보기마다 뼈대(skel*) 안에 <h1>이 정확히 1개다. 소스 글자를 읽는 시험이라 node가 필요 없다."""
import _path  # noqa: F401
import re

from _js import UI


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


src = "\n".join(p.read_text(encoding="utf-8") for p in sorted(UI.glob("*.js")))
views = dict(re.findall(r'\$\(\'\.view\[data-v="(\w+)"\]\'\)\.append\(\.\.\.(\w+)\(\)\)', src))
check("보기 10개의 뼈대를 찾았다", len(views) == 10)
for view, fn in views.items():
    start = src.index(f"function {fn}(")
    nxt = re.search(r"\nfunction |\n// ----", src[start + 1:])
    body = src[start:start + 1 + (nxt.start() if nxt else len(src))]
    check(f"{view} 보기({fn})에 h1이 1개다", body.count('el("h1"') == 1)
