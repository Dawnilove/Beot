"""문서의 버전 표시(M0b-4)와 S6 문구 검사. 표준 라이브러리만 쓴다. 실행: python test_doc_version.py"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GUIDES = sorted((ROOT / "docs" / "안내서").glob("*.md"))
DOCS = [ROOT / "README.md", ROOT / "HANDOFF_재설계.md", ROOT / "ROADMAP.md", *GUIDES]
PHRASES = {  # 설계 M0b 2절 S6 표: 문서마다 있어야 하는 문구
    "안내서_팀원.md": ("입장은 사람이 직접 한다", "다른 서비스와 같은 비밀번호를 쓰지 않는다", "--accept-terms"),
    "안내서_리더.md": ("다른 서비스와 같은 비밀번호를 쓰지 않는다",),
}
fails = []


def check(name, ok):
    print(("PASS " if ok else "FAIL ") + name)
    if not ok:
        fails.append(name)


version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
check("안내서 파일이 4개 이상이다", len(GUIDES) >= 4)
for f in DOCS:
    text = f.read_text(encoding="utf-8") if f.exists() else ""
    found = re.findall(r"현재 버전: (\d+\.\d+\.\d+)", text)
    head = re.findall(r"현재 버전: (\d+\.\d+\.\d+)", "\n".join(text.splitlines()[:10]))
    check(f"{f.name}: '현재 버전: {version}'이 정확히 1개이고 맨 앞 10줄에 있다", found == [version] == head)
for name, phrases in PHRASES.items():
    text = (ROOT / "docs" / "안내서" / name).read_text(encoding="utf-8")
    for ph in phrases:
        check(f"{name}: '{ph}'", ph in text)
print("모두 통과" if not fails else f"실패 {len(fails)}개")
sys.exit(1 if fails else 0)
