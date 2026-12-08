"""태블릿 보기(2026-11-19 결정): QR 생성기(ui/qr.js) · QR 주소 고르기 · 로그인 화면 안내 문구.
QR 정답 값은 만든 날 OpenCV QRCodeDetector로 원문이 그대로 읽히는 것을 확인한 행렬이다. 실행: python test_tablet_ui.py"""
import _path  # noqa: F401
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

os.environ["ROOM_DB"] = os.path.join(tempfile.mkdtemp(), "room.db")
from beot import server  # noqa: E402

from _js import grab, ui_source  # noqa: E402

UI = Path(__file__).resolve().parent.parent / "ui"
html, css = ((UI / n).read_text(encoding="utf-8") for n in ("index.html", "app.css"))
app = ui_source()  # 함수가 주인 파일로 흩어져 있어도 같은 글을 본다(index.html · app.css는 껍데기라 그대로)


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


# 주소 고르기: 터널 주소가 먼저, 이 PC 안에서만 열렸으면 없음. QR에 로그인 정보는 들어가지 않는다
T = server.tablet_url
check("터널이면 공개 주소", T(True, "https://r-ab.beot.space", "127.0.0.1", 8765, None) == "https://r-ab.beot.space/ui")
check("127.0.0.1에만 열렸으면 없음", T(False, "http://127.0.0.1:8765", "127.0.0.1", 8765, "192.168.0.5") is None)
check("0.0.0.0이면 같은 네트워크 주소", T(False, "", "0.0.0.0", 8765, "192.168.0.5") == "http://192.168.0.5:8765/ui")
check("네트워크 주소를 못 찾으면 없음", T(False, "", "0.0.0.0", 8765, None) is None)
check("특정 주소에 열렸으면 그 주소(IPv6는 괄호)", T(False, "", "10.0.0.7", 9000, None) == "http://10.0.0.7:9000/ui" and T(False, "", "fe80::1", 1, None) == "http://[fe80::1]:1/ui")
check("QR 창은 state.tablet_url만 쓴다(토큰 · 1회용 표 없음)", "qrMatrix(url)" in grab(app, "showTabletQr") and "token" not in grab(app, "showTabletQr").lower())

# 화면 문구
check("서버가 qr.js를 낸다(공개 경로)", "/ui/qr.js" in server.UI_FILES and "/ui/qr.js" in server.PUBLIC and '<script src="/ui/qr.js">' in html)
check("PC 화면 머리줄에 [태블릿으로 열기], 태블릿 폭에서는 숨김", 'id="qr-btn"' in html and ">태블릿으로 열기<" in html and "@media (max-width:1100px) { #qr-btn { display:none; } }" in css)
check("로그인 화면에 늘 보이는 비밀번호 안내 1줄(이름 존재 여부와 무관)", '<p id="pw-first" class="dim sm">비밀번호를 아직 정하지 않았으면 PC 앱 설정에서 비밀번호를 먼저 정한다.</p>' in html)
check("손가락 기기 · 1100px 이하에서 44px 터치 규칙", "@media (max-width:1100px), (pointer:coarse)" in css)

if not shutil.which("node"):
    print("SKIP node가 없어 QR 생성기 시험을 건너뛴다")
    raise SystemExit(0)
js = (UI / "qr.js").read_text(encoding="utf-8") + "\n" + grab(app, "tabletQrText") + r"""
const hex = (m) => m.map((r) => parseInt(r.map((b) => (b ? 1 : 0)).join(""), 2).toString(16).padStart(Math.ceil(m.length / 4), "0"));
const hello = [32, 91, 11, 120, 209, 114, 220, 77, 67, 64, 236, 17, 236, 17, 236, 17];  // "HELLO WORLD" 판 1-M 데이터(공개 예제)
console.log(JSON.stringify({
  ecc: qrEcc(hello, 10), fmt: [qrFormat(0), qrFormat(5)], v2: hex(qrMatrix("http://10.0.0.5:8765/ui")),
  sizes: [qrMatrix("a").length, qrMatrix("x".repeat(106)).length], long: qrMatrix("x".repeat(107)), kr: qrMatrix("https://예시.kr/ui").length,
  msg: [tabletQrText(null, null), tabletQrText("u", null), tabletQrText("u", [[true]])],
}));
"""
with tempfile.TemporaryDirectory() as d:
    f = Path(d) / "t.js"
    f.write_text(js, encoding="utf-8")
    out = json.loads(subprocess.run(["node", str(f)], capture_output=True, text=True, encoding="utf-8", check=True).stdout)

check("리드-솔로몬: HELLO WORLD 1-M 정정 코드 10개", out["ecc"] == [196, 35, 39, 119, 235, 215, 231, 226, 93, 23])
check("형식 정보: M 마스크 0 · 5 (표준 표 값)", out["fmt"] == [0b101010000010010, 0b100000011001110])
check("알려진 주소 → 알려진 행렬(판 2, OpenCV로 디코드 확인함)", out["v2"] == ["1fc547f", "1040e41", "175165d", "175895d", "175745d", "105be41", "1fd557f", "0019000", "17c997c", "072e402", "014f78b", "16ba701", "0bf5b77", "1d8888a", "16d3e6b", "129a549", "116adf4", "001971c", "1fcc55f", "105171a", "1759fff", "175ca77", "175f205", "10425b9", "1fdf23f"])
check("크기: 1바이트 판 1(21칸), 106바이트 판 6(41칸), 107바이트는 null", out["sizes"] == [21, 41] and out["long"] is None)
check("한글이 든 주소도 UTF-8 바이트로 만든다", out["kr"] == 25)
check("안내: 주소 없음 · 너무 김 · 정상", "이 PC 안에서만" in out["msg"][0] and "직접 친다" in out["msg"][1] and "주소만 들어 있다" in out["msg"][2])
