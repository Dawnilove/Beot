"""M3-7: 안내서 4개에 "미확인" 표지가 없다. 실행: python test_guides.py"""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)
from pathlib import Path

GUIDES = Path(__file__).resolve().parent.parent / "docs" / "안내서"
names = sorted(p.name for p in GUIDES.glob("*.md"))
assert len(names) == 4, names
left = {n: (GUIDES / n).read_text(encoding="utf-8").count("미확인") for n in names}
assert not any(left.values()), left
print("PASS 안내서 4개의 미확인 0개")
