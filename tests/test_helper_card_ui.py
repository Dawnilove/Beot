"""리더 에이전트가 Orca 봇이면 꺼진 도우미 카드를 만들지 않고, 이미 있는 카드는 지운다(화면 함수를 떼어 node로 돌린다). 실행: python test_helper_card_ui.py"""
import _path  # noqa: F401
import json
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
check("카드 흐름(ownerCard · 리더 에이전트 변경)도 leader_orca를 본다", "s.leader_orca" in grab(src, "ownerCard") and "helperCards()" in src.split('api("leader_agent_set"')[1].split("\n")[0])

if not shutil.which("node"):
    print("SKIP node가 없어 화면 함수 시험을 건너뛴다")
else:
    js = "\n".join([grab(src, "offOrErr"), grab(src, "helperCard"), grab(src, "helperCards"), r"""
var HCARD={}, boxes={hcards:{hidden:true,children:[],append:function(r){this.children.push(r)}}};
function $(i){return boxes[i]}
function mk(t,x,c){return {remove:function(){var b=boxes.hcards;b.children=b.children.filter(function(y){return y!==this},this)},append:function(){},onclick:null}}
var H=[];
async function api(){return {helpers:H}}
async function helperStart(){}
function h(o){return Object.assign({dest:"d",name:"p-owner",state:"off",text:"꺼짐",remembered:true,agent:"claude",owner_room:"p",room_on:true,leader_orca:false},o)}
(async function(){
  var out={};
  H=[h({leader_orca:true})];await helperCards();out.orca_off=boxes.hcards.children.length;
  H=[h({})];await helperCards();out.helper_off=boxes.hcards.children.length;
  H=[h({leader_orca:true})];await helperCards();out.removed=boxes.hcards.children.length+"/"+Object.keys(HCARD).length+"/"+boxes.hcards.hidden;
  H=[h({})];await helperCards();out.back=boxes.hcards.children.length;
  H=[h({state:"on",leader_orca:false})];await helperCards();
  console.log(JSON.stringify(out));
})();
"""])
    f = Path(tempfile.mkdtemp()) / "t.js"
    f.write_text(js, encoding="utf-8")
    o = json.loads(subprocess.run(["node", str(f)], capture_output=True, text=True, encoding="utf-8", check=True).stdout)
    check("leader_orca 참 + 꺼짐: 카드를 만들지 않는다", o["orca_off"] == 0)
    check("leader_orca 거짓 + 꺼짐: 카드를 만든다", o["helper_off"] == 1)
    check("이미 만든 카드는 leader_orca가 참이 되면 지운다(HCARD · 상자 숨김)", o["removed"] == "0/0/true")
    check("helper로 되돌리면 다시 나타난다", o["back"] == 1)
print("ALL PASS")
