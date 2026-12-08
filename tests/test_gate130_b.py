"""1.3.0 앱 첫 화면 UX 지적 U1 · U2 · U3 · U6 · U8 · U14 시험(문자열 검사: 화면은 헤드리스로 못 연다). 실행: python tests\\test_gate130_b.py"""
import _path  # noqa: F401
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
shell = (ROOT / "ui" / "app-shell.html").read_text(encoding="utf-8")
help_json = (ROOT / "ui" / "help.json").read_text(encoding="utf-8")


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


# U1: 카드 칸이 맨 위(첫 구역 앞)가 아니라 방금 한 일 줄(e-home · e-join) 바로 뒤에 있다
check("U1 카드 칸이 e-home 바로 뒤", re.search(r'id="e-home"[^>]*></p>\s*<div[^>]*id="hcards"', shell) is not None)
check("U1 카드 칸이 첫 구역 앞에 없다", shell.index('id="hcards"') > shell.index('id="v-profile"'))
check("U1 입장 화면에서는 오류 줄이 든 카드 칸들(.cols) 바로 뒤로 옮긴다(A7: 오류 줄이 [들어가기] 아래 카드 안으로 들어갔다)", '$("f-join").closest(".cols").after($("hcards"))' in shell)

# U2: 이 두 곳은 브라우저 prompt · confirm을 쓰지 않는다(다른 곳은 이번 범위 밖)
# sub-fix: 위 안내 글(#sub)은 show()가 단계마다 정한다(프로필 화면의 글이 로그인 카드 위에 남던 문제)
check("sub-fix show()가 #sub를 정한다", re.search(r'function show\(w\)\{[^\n]*\$\("sub"\)\.textContent=', shell) is not None)
check("sub-fix 입구 글(A7 U-18: 낱말 · 갈림길 풀이 1줄)", "팀원이면 받은 초대 링크를 붙인다. 리더면 입구 주소로 로그인한다. 입구가 없으면 새로 연다." in shell)
check("sub-fix 로그인 글", "입구의 닉네임과 비밀번호로 로그인한다." in shell)
check("sub-fix 프로젝트 단계는 입구 주소", 'if(w==="home")$("sub").textContent=DOM' in shell)

check("U2 저장 위치 prompt 없음", 'prompt("옮겨 둔 저장 폴더' not in shell)
check("U2 저장 위치 confirm 없음", 'confirm("이 파일로 저장 위치를 바꾼다' not in shell)
check("U2 처음 입구 confirm 없음", 'confirm("처음 들어가는 입구 주소다' not in shell)
check("U2 앱 안 대화 상자 함수", "function askBox(" in shell and "dialog .big" in shell)
check("U2 H9 문구 · 보안 동작 유지", "리더에게 들은 주소와 같을 때만 [확인]을 누른다" in shell and "body.confirm_server=r.confirm_server" in shell)
check("U2 확인 대화 상자는 취소가 기본 선택", "no.focus()" in shell)

# U3: [입구 열기] 단추는 보조 모양
check("U3 입구 열기가 보조 단추", re.search(r'<button id="b-new" type="button" class="s">', shell) is not None)

# U6: 입장 성공 뒤 안내와 요약 줄을 지운다
check("U6 성공하면 붙여 넣기 안내 · 요약 지움", re.search(r'else\{\$\("e-join"\)\.textContent="들어왔다[^;]*;\$\("jpaste-m"\)\.textContent=\$\("jpaste-s"\)\.textContent="";', shell) is not None)

# U8: 저장 위치 없는 줄은 [켜기] 비활성 + 이유, [닫기]는 뜻이 드러나는 이름
check("U8 problem 줄 켜기 비활성", 'b.disabled=!!r.problem&&t==="켜기"' in shell)
check("U8 닫기 이름 바꿈", 'btn("닫기",function(){if(confirm(r.name' not in shell and 'btn("프로젝트 닫기"' in shell)

# U14: 입구 쪽 상태는 입구에서 닿는지, 이 PC 쪽은 켜짐 · 꺼짐
check("U14 입구 쪽 이름", '"입구에서 닿음"' in shell and '"입구에서 닿지 않음"' in shell and '(r.online?"켜짐":"꺼짐")' not in shell)
check("U14 도움말에 두 뜻을 적음", "입구에서 닿음" in help_json)

# ---- 네온 UX 교차 검토 지적(neonux-fix) ----
check("중간1: 켜진 줄의 거부 글(keep)은 지우기만 하고 그리지 않는다", "if(n&&n.keep&&r.on)delete NOTE[r.name];else if(n)" in shell)
ask = shell[shell.index("function askBox("):shell.index("function pwBox(")]
check("중간2: 바깥 클릭은 취소로 닫는다", "e.target===d" in ask)
check("중간2: 대화 상자에 aria-labelledby", "aria-labelledby" in ask)
check("중간2: 경로 입력에 라벨", 'i.setAttribute("aria-label"' in ask)
check("중간2: 닫힌 뒤 연 요소로 포커스를 되돌린다", "document.activeElement" in ask and ".focus()" in ask[ask.index("d.onclose"):])
css = (ROOT / "ui" / "app.css").read_text(encoding="utf-8")
check("낮음1: 라벨 단추도 sm-b 높이 규칙을 받는다", "label.sm-b" in css)
# ---- 재점검 새 UX(ux-fix2) ----
join_sub = shell[shell.index('$("f-join").onsubmit'):shell.index("function loadHosts(")]
check("N2(A7 U-49): 취소해도 요약 줄을 남기고 [다시 들어가기]로 알린다", '[다시 들어가기]' in join_sub and '다시 들어가기"' in join_sub and '$("jpaste-s").textContent=""' not in join_sub[:join_sub.index("body.confirm_server=")])
cancel = join_sub[join_sub.index("if(r.confirm_server)"):join_sub.index("body.confirm_server=")]
check("N3: 확인 대화 상자가 열리기 전에 '들어가는 중'을 지운다", cancel.index('$("e-join").textContent=""') < cancel.index("askBox("))
check("N3: 확인을 받은 뒤에 '들어가는 중'을 다시 보인다", "들어가는 중" in join_sub[join_sub.index("body.confirm_server="):])
css_line = [ln for ln in shell.splitlines() if "button:disabled{" in ln][0]
check("N4(B7 U-72): 비활성 단추는 opacity 없이 color-mix(--dim 70%, --bg)로 대비 3:1 이상을 유지한다",
      "color-mix(in srgb,var(--dim) 70%,var(--bg))" in css_line and "opacity:" not in css_line)
rooms = shell[shell.index("async function loadLocal("):shell.index("var WV=!!window.__BEOT_WEBVIEW")]
check("N7: 이유 글 칸(why)이 단추보다 앞(상태 바로 아래)", 'class="why"' not in rooms and 'mk("div","","why")' in rooms and rooms.index('mk("div","","why")') < rooms.index("function btn("))
check("N7: 이유 글은 한 줄 전체를 쓴다", re.search(r"\.row \.why\{[^}]*flex:0 0 100%", shell) is not None)
check("N7: 대기 · 저장 위치 · 거부 이유가 why 칸으로 간다", "why.append(mk(\"span\",r.problem" in rooms and 'why.append(mk("span","포트 "' in rooms and "why.append(mk(\"span\",n.text" in rooms)
# 대화 상자 안 빈 여백(padding) 클릭이 취소로 읽히지 않게, 여백은 form이 가진다
check("N8: dialog는 여백이 없고 form이 여백을 가진다(e.target===d는 바깥만)", re.search(r"dialog\{[^}]*padding:0[;}]", shell) is not None and re.search(r"dialog form\{[^}]*padding:20px 22px 18px", shell) is not None)
# ---- 앱 첫 화면 배치 균형(loginbal): 안내 글 · 단계 표시줄 · 카드 · 아래 안내가 한 기둥(main)에서 가운데 정렬 ----
check("균형1: main은 기본이 좁은 기둥(696px = 640 + 여백 56)이고 가운데다", re.search(r"main\{max-width:696px;margin:0 auto;", shell) is not None)
check("균형2: 넓은 화면(입구 고르기 · 프로젝트 목록)과 설정 · 검토는 기둥 폭을 따로 준다", "main:has(#v-choice:not([hidden]),#v-home:not([hidden])){max-width:1040px}" in shell and "main:has(#v-settings:not([hidden]),#v-files:not([hidden])){max-width:816px}" in shell)
check("균형3: 구역마다 따로 두던 max-width가 없다(기둥이 정한다)", "#v-profile,#v-new,#v-auth{max-width" not in shell and "#v-settings,#v-files{max-width" not in shell)
check("균형4: 위 막대 안쪽이 기둥과 같은 왼쪽 선이고 테마 칸이 오른쪽 끝", ".bar .g{flex:1}" in shell and "calc((100% - 696px)/2 + 28px)" in shell and "calc((100% - 1040px)/2 + 28px)" in shell and "calc((100% - 816px)/2 + 28px)" in shell)
print("ALL PASS")
