"""시험 파일이 저장소 루트의 모듈을 import하게 한다."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import tempfile  # noqa: E402

from beot import proxy, secret_store  # noqa: E402

_STORE = Path(tempfile.mkdtemp()) / "tokens.json"
secret_store.store_path = lambda: _STORE  # 시험이 사용자의 진짜 토큰 저장소(%LOCALAPPDATA%\Beot)를 건드리지 않게 한다
proxy.ensure_proxy_real, proxy.ensure_proxy = proxy.ensure_proxy, lambda *a, **k: None  # 시험이 이 PC에 진짜 대리를 켜지 않게 한다(test_proxy는 _real을 쓴다)
