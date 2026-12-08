"""API 키 카드(7.1)와 도우미 줄 helperLine(6.3)의 화면 시험(T-U1 · T-U2). 화면 함수를 떼어 node로 돌린다. 실행: python test_apikey_ui.py"""
import _path  # noqa: F401
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from _js import grab

ROOT = Path(__file__).resolve().parent.parent


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


src = (ROOT / "ui" / "app-shell.html").read_text(encoding="utf-8")
HELP = json.loads((ROOT / "ui" / "help.json").read_text(encoding="utf-8"))

# T-U2: 카드의 도움말 키가 화면과 help.json에 있다(나머지 칸 · 안내서 절은 test_help_mode.py가 본다)
check("T-U2 help.json에 app_apikey가 있다", "app_apikey" in HELP)
card = src[src.index('data-help="app_apikey"'):src.index('id="c-mcp"')]
check("T-U2 카드가 '에이전트 연결' 카드 앞에 있다", src.index('data-help="app_apikey"') < src.index('data-help="app_mcp"'))
check("키 칸은 password · autocomplete off", re.search(r'<input id="ak-key" type="password" autocomplete="off"', card) is not None)
# 검토 52-a 🟢5: 제출(submit) 사건이 없어야 브라우저가 "비밀번호 저장"을 묻지 않는다
check("키 칸이 <form> 안에 없다(카드에 form · submit 단추가 없다)", "<form" not in card and 'type="submit"' not in card)
check("[저장]은 click으로 keySave, Enter도 keySave", re.search(r'\$\("ak-save"\)\.onclick=keySave', src) is not None
      and re.search(r'\$\("f-apikey"\)\.onkeydown=function\(e\)\{if\(e\.key==="Enter"[^}]*keySave\(\)', src) is not None
      and 'f-apikey").onsubmit' not in src)

# T-U1: 처음 그리기와 3초 다시 쓰기가 같은 함수를 쓴다. 옛 글 조립이 helperLine 밖에 남지 않는다
check("helperLine을 처음 그리기 · helperRefresh가 쓴다", "helperLine(h)" in grab(src, "helperRefresh") and src.count("helperLine(h)") >= 3)
check("'무인 도우미: '+h.text 조립은 helperLine 1곳뿐", src.count('"무인 도우미: "+') == 1 and '"무인 도우미: "+' in grab(src, "helperLine"))
fn = ["keySave", "keyDrop", "keyLoad", "keyStatusText", "keyFill"]
for n in fn:
    body = grab(src, n)
    check(f"{n}은 키를 title · dataset · 저장소 · 로그에 남기지 않는다", not re.search(r"\.title\s*=|dataset|localStorage|sessionStorage|console\.", body))

if not shutil.which("node"):
    print("SKIP node가 없어 화면 함수 시험을 건너뛴다")
else:
    js = "\n".join([grab(src, "helperLine"), grab(src, "helperRefresh")] + [grab(src, n) for n in fn] + [r"""
var CSS={escape:function(s){return s}};
var els={};
function el(id){return els[id]||(els[id]={value:"",textContent:"",hidden:false,checked:false})}
function $(i){return el(i)}
var Q={};
var document={querySelector:function(s){return Q[s]||null}};
var calls=[];
var ANS={};
async function api(a,b){calls.push([a,b]);return typeof ANS[a]==="function"?ANS[a](b):ANS[a]}
async function askBox(t){calls.push(["confirm",t]);return CONF}  // A7: 기본 confirm 대신 앱 안 대화 상자(askBox)다
var CONF=true;
var NOTE="이 PC에서 벗이 센 추정이다";
(async function(){
  var out={};
  var base={dest:"d",state:"on",text:"대기",agent:"claude"};
  out.plain=helperLine(base);
  out.plain_off=helperLine({dest:"d",state:"off",text:"꺼짐"});
  out.cost=helperLine(Object.assign({},base,{cost:{used:14.35,budget:180,period:"2026-11-01"}}));
  // helperRefresh: 줄과 작은 글
  Q['[data-hstate="d"]']={textContent:""};Q['[data-hnote="d"]']={hidden:true};
  ANS.helper_status={helpers:[Object.assign({},base,{cost:{used:14.35,budget:180,period:"p"}})]};
  await helperRefresh();out.refresh_cost=Q['[data-hstate="d"]'].textContent;out.note_shown=!Q['[data-hnote="d"]'].hidden;
  ANS.helper_status={helpers:[base]};
  await helperRefresh();out.refresh_plain=Q['[data-hstate="d"]'].textContent;out.note_hidden=Q['[data-hnote="d"]'].hidden;
  // 카드: 상태 줄
  out.st_none=keyStatusText({saved:false});
  out.st_broken=keyStatusText({saved:true,broken:true});
  out.st_ok=keyStatusText({saved:true,broken:false,last4:"abcd",mode:"key",budget_usd:180,run_usd:1,reset_day:1,cost:{used:14.35,budget:180,period:"p"}});
  out.st_sub=keyStatusText({saved:true,broken:false,last4:"abcd",mode:"sub",budget_usd:180,run_usd:1,reset_day:1,cost:null});
  // 저장: 응답 error를 그대로 보이고, 키 칸은 비운다
  el("ak-key").value="sk-ant-FAKE";el("ak-budget").value="180";el("ak-run").value="1";el("ak-day").value="1";el("ak-m-key").checked=true;
  ANS.api_key_save={error:"월 예산은 0보다 크고 10000 이하인 달러 금액이다"};
  await keySave();
  out.err_shown=el("ak-m").textContent;out.key_cleared_err=el("ak-key").value;
  out.sent=JSON.stringify(calls.filter(function(c){return c[0]==="api_key_save"})[0][1]);
  // 저장 성공: 키 칸 비움 · 상태 줄 · 입력 칸 채움 · 응답 상태로 다시 그림
  el("ak-key").value="sk-ant-FAKE2";calls.length=0;
  var ok={saved:true,broken:false,last4:"abcd",mode:"key",budget_usd:180,run_usd:1,reset_day:1,cost:{used:0,budget:180,period:"p"}};
  ANS.api_key_save=ok;ANS.api_key_status=ok;
  await keySave();
  out.key_cleared_ok=el("ak-key").value;out.st_after=el("ak-st").textContent;out.status_called=calls.some(function(c){return c[0]==="api_key_status"});
  // 키 칸이 비면 키를 보내되 빈 글(서버가 설정만 고친다)
  el("ak-key").value="";calls.length=0;await keySave();
  out.empty_sent=calls.filter(function(c){return c[0]==="api_key_save"})[0][1].key;
  // 지우기: confirm 거절이면 부르지 않는다. 승인하면 부르고 상태를 다시 읽는다
  calls.length=0;CONF=false;await keyDrop();out.drop_no=calls.filter(function(c){return c[0]==="api_key_drop"}).length;
  CONF=true;ANS.api_key_drop={ok:true,stopped:2};ANS.api_key_status={saved:false};calls.length=0;await keyDrop();
  out.drop_yes=calls.filter(function(c){return c[0]==="api_key_drop"}).length;out.drop_msg=el("ak-m").textContent;out.drop_st=el("ak-st").textContent;
  out.drop_confirm=calls.filter(function(c){return c[0]==="confirm"})[0][1];
  console.log(JSON.stringify(out));
})();
"""])
    f = Path(tempfile.mkdtemp()) / "t.js"
    f.write_text(js, encoding="utf-8")
    o = json.loads(subprocess.run(["node", str(f)], capture_output=True, text=True, encoding="utf-8", check=True).stdout)
    check("T-U1 cost 없음: 글이 지금과 같다", o["plain"] == "무인 도우미: 대기 · claude" and o["plain_off"] == "무인 도우미: 꺼짐")
    check("T-U1 cost 있음: 비용 글", o["cost"] == "무인 도우미: 대기 · claude · API 키 모드 · 이번 달 추정 14.35달러 / 예산 180.00달러")
    check("T-U1 helperRefresh: cost 있으면 비용 글 + 작은 글 보임", o["refresh_cost"] == o["cost"] and o["note_shown"])
    check("T-U1 helperRefresh: cost 없으면 지금 글 + 작은 글 숨김", o["refresh_plain"] == o["plain"] and o["note_hidden"])
    check("상태 줄: 저장 없음 · 풀지 못함", "없다" in o["st_none"] and "풀지 못" in o["st_broken"])
    check("상태 줄: 키 모드 + 추정", o["st_ok"].startswith("저장한 키: …abcd · API 키 모드 · 이번 달 추정 14.35달러 / 예산 180.00달러") and "Console의 결제 화면(Billing)" in o["st_ok"])
    check("상태 줄: 구독 모드는 추정을 쓰지 않는다", "구독 모드" in o["st_sub"] and "추정" not in o["st_sub"])
    check("저장 오류: 응답 error를 그대로 보이고 키 칸을 비운다", o["err_shown"] == "월 예산은 0보다 크고 10000 이하인 달러 금액이다" and o["key_cleared_err"] == "")
    sent = json.loads(o["sent"])
    check("저장 요청 모양", sent == {"key": "sk-ant-FAKE", "mode": "key", "budget_usd": 180, "run_usd": 1, "reset_day": 1})
    check("저장 성공: 키 칸 비움 · 상태 줄 다시 그림", o["key_cleared_ok"] == "" and "…abcd" in o["st_after"])
    check("키 칸이 비면 빈 글을 보낸다(서버가 키를 두고 설정만 고친다)", o["empty_sent"] == "")
    check("지우기: confirm 거절이면 부르지 않는다", o["drop_no"] == 0)
    check("지우기: 승인하면 부르고 끈 도우미 수 · 상태를 보인다", o["drop_yes"] == 1 and "2" in o["drop_msg"] and "없다" in o["drop_st"])
    check("지우기 confirm 문구(7.1)", o["drop_confirm"] == "저장한 API 키를 지운다. 이 키로 켠 무인 도우미도 끈다. 키를 이미 다른 곳에 붙였으면 Console에서 키를 폐기한다")
print("ALL PASS")
