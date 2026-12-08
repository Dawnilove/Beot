"""화면 개선 A7: PC 앱(ui/app-shell.html)의 동작 · 오류 · 문구 · 접근성을 글 모양으로 확인한다(완료 기준 1~5). 실행: python test_ui_app_a7.py"""
import _path  # noqa: F401
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from _js import grab

ROOT = Path(__file__).resolve().parent.parent
html = (ROOT / "ui" / "app-shell.html").read_text(encoding="utf-8")


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


def between(start, end):
    a = html.index(start)
    return html[a:html.index(end, a)]


# 1. U-02: 만들기 오류면 다시 그리지 않는다(loadRooms가 오류 글을 바로 지운다)
room_new = between('$("f-room").onsubmit=', '$("b-conn").onclick=')
check("1 만들기 오류면 render 앞에서 return한다", "if(r.error)return;" in room_new and room_new.index("if(r.error)return;") < room_new.rindex('render(await api("state"))'))

# 2. U-16: 입구 오류는 1줄 칸 1개이고 [들어가기] 아래 카드 안에 있다
join_form = between('<form id="f-join"', "</form>")
check("2 입구 오류 칸은 e-join 1개(e-choice 없음)", html.count('id="e-join"') == 1 and "e-choice" not in html)
check("2 오류 줄이 [들어가기] 바로 아래 같은 카드 안에 있다", join_form.index('id="b-join"') < join_form.index('id="e-join"') < join_form.index('id="b-conn"'))

# 3. U-46: 기본 대화상자(confirm · alert · prompt)를 쓰지 않는다(test_api.py의 정규식과 같다)
check("3 기본 대화상자 호출 0개", not re.search(r"(?<![\w.])(confirm|alert|prompt)\(\s*[^)\s]", html))
check("3 window.confirm · window.alert · 인자 없는 호출도 0개", not re.search(r"window\.(confirm|alert|prompt)\(|(?<![\w.])(confirm|alert|prompt)\(\)", html))

# 4. U-45: 단계 화면마다 h2 1개, 단계가 바뀌면 그 h2로 초점과 창 제목을 옮긴다
sections = re.findall(r'<section id="(v-\w+)"[^>]*>(.*?)</section>', html, re.S)
check("4 단계 화면 7개", [s[0] for s in sections] == ["v-profile", "v-choice", "v-settings", "v-files", "v-new", "v-auth", "v-home"])
check("4 단계 화면마다 h2 정확히 1개(tabindex=-1)", all(len(re.findall(r"<h2[ >]", body)) == 1 and 'tabindex="-1"' in body.split("<h2")[1].split(">")[0] for _id, body in sections))
check("4 show()가 단계가 바뀔 때만 stepFocus를 부른다", "var moved=w!==CUR" in html and "if(moved)stepFocus(w)" in html and "h.focus()" in between("function stepFocus", "function tab("))
check("4 #sub는 role=status", 'id="sub" role="status"' in html)

# 5. U-99: 영어 · 줄임말 낱말이 문구에 남지 않는다
for word in ("입구(Worker)", "봇 TF", "Active 도메인", "Zone 범위", "Console Billing", "학습 PC"):
    check(f"5 '{word}' 0개", word not in html)

# 그 밖의 항목
check("U-47 설정 · 검토 화면은 앞 화면의 #sub 글을 비운다", 'else if(w==="settings"||w==="files")$("sub").textContent=""' in html)
check("U-47 알림 카드(#wk · #upd)는 홈 · 입구 고르기에서만 보인다", ":not(:has(#v-home:not([hidden]),#v-choice:not([hidden]))) :is(#wk,#upd){display:none}" in html)
check("U-48 붙여 넣기 처음에 세 칸 · 오류 줄 · 요약을 비운다", 'jpaste").oninput' in html and '["js","jc","ji"].forEach(function(i){$(i).value=""});$("e-join").textContent=""' in html)
check("U-49 확인창을 취소해도 입구 주소 · 프로젝트 코드 · 요약을 지우지 않고 [다시 들어가기]를 보인다", '$("b-join").textContent="다시 들어가기"' in html and 'return $("e-join").textContent="취소했다' not in html and '$("jpaste-s").textContent="";$("jpaste-m").textContent="초대 코드를 다시' not in html)
check("U-52 결정 요청은 앞 3건만 펼치고 'N건 더'로 접는다", "var DSHOW=3" in html and "(n-DSHOW)+\"건 더\"" in html)
check("U-91 pwBox에 창 이름(aria-labelledby)과 입력칸 이름이 있다", 'title.id="pw-title";d.setAttribute("aria-labelledby",title.id)' in html and '"복구 명령":"비밀번호"' in html)
check("U-97 연결이 끊기면 영어 원문 대신 한국어 문구를 던진다", "앱에 닿지 않았다" in html and "Failed to fetch" not in html)
check("U-17 새 입구 진입 때 앞 상태를 비운다", "function newReset()" in html and '$("b-new").onclick=function(){newReset();' in html)
check("U-44 프로필 로그인 화면 문구", '"이 PC 프로필 로그인"' in html and '"이 PC 열기"' in html and "처음 1번" not in html)
check("U-18 입구 고르기 안내 1줄", "팀원이면 받은 초대 링크를 붙인다. 리더면 입구 주소로 로그인한다. 입구가 없으면 새로 연다." in html)

# 보완(네온 교차 검토): 정적 줄
check("보완 1 도메인이 0개일 때의 오류는 보이는 칸(m1)에 쓴다", 'if(!r.zones.length)return msg("m1",' in html)
check("보완 7 newReset 본문이 비지 않았고 입력칸 · 철자 칸 · 세션 번호를 비운다", all(t in grab(html, "newReset") for t in ("NEWSES++", '"subbox"', '"tok","nsub","ap"', '$("b-set").disabled=true')))
check("보완 5 경고는 다시 그린 뒤에 보인다", html.index('await render(await api("state"));if(r.warn)') > html.index("async function roomRun"))

# 보완: 화면 함수를 떼어 node로 돌린다
if not shutil.which("node"):
    print("SKIP node가 없어 화면 함수 시험을 건너뛴다")
else:
    js = "\n".join([grab(html, n) for n in ("msg", "newReset", "joinFail", "lockRun", "poll", "stepFocus", "show")] + [r"""
var els={},focused="",calls=[],TITLE="벗",CUR="",NEWSES=0,DOM="d",PROF=true,SUBS={},STOP={};
var document={title:""};
function el(id){return els[id]||(els[id]={hidden:false,value:"x",textContent:"x",open:false,disabled:false,
  focus:function(){focused=id},scrollIntoView:function(){},after:function(){},closest:function(){return el("cols")},
  querySelector:function(){return el("h2-"+id)}})}
function $(i){return el(i)}
function drawRoad(){}
var li=function(){},ANS={progress:{steps:[],done:false}};
async function api(a){calls.push(a);return ANS[a]}
(async function(){
  var out={};
  // newReset: 값 · 숨김 · 세션 번호
  ["tok","nsub","ap"].forEach(function(i){el(i).value="앞 값"});el("subbox").hidden=false;el("n2").hidden=false;el("n3").hidden=false;
  var s0=NEWSES;newReset();
  out.reset={tok:el("tok").value,nsub:el("nsub").value,ap:el("ap").value,subbox:el("subbox").hidden,n2:el("n2").hidden,n3:el("n3").hidden,ses:NEWSES-s0};
  // joinFail: 기본은 첫 빈 칸, id를 주면 그 칸
  el("js").value="";el("jc").value="";el("ji").value="";joinFail("오류");out.def=focused;
  el("js").value="";joinFail("오류","js");out.js=focused;out.err=el("e-join").textContent;
  // lockRun: 실행 중 잠기고 던져도 풀린다
  var b={disabled:false},during=null;await lockRun(b,async function(){during=b.disabled});out.lock=[during,b.disabled];
  try{await lockRun(b,async function(){throw new Error("x")})}catch(e){}out.afterThrow=b.disabled;
  // poll: 세션 번호가 낡으면 그리지도 다시 부르지도 않는다
  el("steps").textContent="비움";calls.length=0;await poll(NEWSES-1);out.stale=[calls.length,el("steps").textContent];
  // show: 단계가 바뀔 때만 초점 · 창 제목
  el("v-home").querySelector=function(){return {textContent:"이 PC의 프로젝트",focus:function(){focused="h2"}}};
  focused="";show("home");out.first=[focused,TITLE];focused="";show("home");out.again=focused;
  console.log(JSON.stringify(out));
})();
"""])
    f = Path(tempfile.mkdtemp()) / "t.js"
    f.write_text(js, encoding="utf-8")
    p = subprocess.run(["node", str(f)], capture_output=True, text=True, encoding="utf-8")
    check("보완 node 실행이 끝난다: " + p.stderr[-300:], p.returncode == 0)
    o = json.loads(p.stdout)
    check("보완 7 newReset이 칸 · 숨김 · 세션 번호를 바꾼다", o["reset"] == {"tok": "", "nsub": "", "ap": "", "subbox": True, "n2": True, "n3": True, "ses": 1})
    check("보완 4 joinFail은 기본 첫 빈 칸(jc), [리더 로그인]은 입구 주소(js)로 초점을 보낸다", o["def"] == "js" and o["js"] == "js" and o["err"] == "오류")
    check("보완 6 lockRun은 실행 중 잠그고 던져도 푼다", o["lock"] == [True, False] and o["afterThrow"] is False)
    check("보완 7 낡은 세션의 poll은 아무것도 하지 않는다", o["stale"] == [1, "비움"])
    check("보완 U-45 show는 단계가 바뀔 때만 h2 초점 · 창 제목을 옮긴다", o["first"] == ["h2", "벗 · 이 PC의 프로젝트"] and o["again"] == "")
