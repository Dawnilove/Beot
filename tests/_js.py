"""시험 도우미: 화면 스크립트에서 함수 하나를 떼어 node로 돌릴 수 있게 한다."""
from pathlib import Path

UI = Path(__file__).resolve().parent.parent / "ui"
# Project screen scripts in the order ui/index.html loads them (design 8.7). i18n.js is not in this tree (1.3.1).
UI_SCRIPTS = ("qr.js", "core.js", "flow-layout.js", "tasks.js", "files.js", "members.js", "app.js", "talk.js", "help.js")


def grab(text, name):
    """function name(...) {...} 를 중괄호 짝으로 잘라낸다(async function도 된다)."""
    i = text.index(f"function {name}(")
    if text[max(0, i - 6):i] == "async ":
        i -= 6
    j, depth = text.index("{", i), 0
    for k in range(j, len(text)):
        depth += {"{": 1, "}": -1}.get(text[k], 0)
        if depth == 0:
            return text[i:k + 1]
    raise ValueError(name)


def ui_source():
    """All project screen scripts joined in load order, so tests keep working when functions move between files."""
    return "\n".join((UI / n).read_text(encoding="utf-8") for n in UI_SCRIPTS)


def served_source(client):
    """The same scripts as ui_source(), fetched from the server; fails if the server does not serve one of them."""
    parts = [client.get("/ui/" + n) for n in UI_SCRIPTS]
    bad = [n for n, r in zip(UI_SCRIPTS, parts) if r.status_code != 200]
    if bad:
        raise AssertionError(f"server does not serve {bad}")
    return "\n".join(r.text for r in parts)
