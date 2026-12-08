"""K17-1 첫날 줄이기(설계 U-E 6.1): 안내문 붙여 넣기(parseInvite), 여러 명 추가(parseMembers), 멤버마다 안내문(inviteText), git 안내 1문장.
화면 함수는 파일에서 떼어 node로 돌린다(node가 없으면 그 부분은 건너뛴다). 실행: python test_first_day.py"""
import _path  # noqa: F401
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from beot import join
from _js import grab

ROOT = Path(__file__).resolve().parent.parent


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


src = {p: (ROOT / p).read_text(encoding="utf-8") for p in ("beot/app.py", "beot/join.py", "beot/start.py", "ui/app.js", "ui/app-shell.html")}
from _js import ui_source  # noqa: E402
src["ui/app.js"] = ui_source()  # 함수가 주인 파일(tasks · files · members …)에 흩어져 있다
check("① GIT_HINT가 4곳(app 2 · join 1 · start 1)에서 쓰이고 옛 문구가 없다", src["beot/app.py"].count("joinmod.GIT_HINT") == 2 and "raise SystemExit(GIT_HINT)" in src["beot/join.py"]
      and "raise SystemExit(GIT_HINT)" in src["beot/start.py"] and "winget install --id Git.Git" in join.GIT_HINT
      and not any("설치한 뒤 다시 누른다" in s or "git-scm.com 에서 설치" in s or "설치 후 다시 실행한다" in s for s in src.values()))
check("④ 결과 창에 이어 붙인 복사 버튼이 없다(멤버마다 따로)", "showInvites" in src["ui/app.js"] and "모두 복사" not in src["ui/app.js"] and "join(\"\\n\\n\")" not in src["ui/app.js"])


if not shutil.which("node"):
    print("SKIP node가 없어 화면 함수 시험을 건너뛴다")
else:
    js = "\n".join([grab(src["ui/app-shell.html"], "parseInvite"), grab(src["ui/app-shell.html"], "inviteSummary"), grab(src["ui/app.js"], "parseMembers"), grab(src["ui/app.js"], "inviteText"),
                    grab(src["ui/app.js"], "usageText"), "const " + re.search(r"const (WHY = \{.*?\});", src["ui/app.js"]).group(1) + ";", r"""
const out = {};
const r = {name: "bob", code: "amber-river-moss-12", hours: 24, room_url: "https://r-1.a.example.com"};
const text = inviteText(r, {server: "beot.example.com", code: "kind-sun-sea-123"});
out.full = parseInvite(text);
out.shuffled = parseInvite(text.split("\n").reverse().join("\n"));
out.noentry = parseInvite(inviteText(r, null));
out.viewer = parseInvite(inviteText({name: "v", token: "x".repeat(32), room_url: "https://r-1.a.example.com"}, null));
out.partial = parseInvite("입구 주소: beot.example.com\n프로젝트 코드: kind-sun-sea-123");
out.old_server = parseInvite("서버 주소: beot.example.com\n프로젝트 코드: kind-sun-sea-123\n초대 코드: amber-river-moss-12");
out.old_owner = parseInvite("서버장 주소: beot.example.com\n프로젝트 코드: kind-sun-sea-123\n단어 코드: amber-river-moss-12");
out.members = parseMembers("bob\n carol, 보기\n\ndave, dave-gh\nbob\n잘못된이름\nalice", ["alice"]);
out.nick = parseMembers("_a\na\n1234567890\n12345678901\ndave, -gh\neve, gh-ok\nfay, " + "g".repeat(40), []);  // N2(R2-5): 서버 check_nick · check_git_user와 같은 규칙
out.why = WHY;
out.code_once = (text.match(/amber-river-moss-12/g) || []).length;
const LINK = "https://beot.example.com/#j=kind-sun-sea-123&i=amber-river-moss-12";
out.text = text;
out.link = parseInvite(LINK);
out.link_in_text = parseInvite("안녕하세요\n" + LINK + "\n끝");
out.encoded = parseInvite("https://safe.example.net/redirect?u=" + encodeURIComponent(LINK) + "&x=1");
out.connect = parseInvite("https://r-1.a.example.com/ui#t=abcdefgh12345678");
out.connect_encoded = parseInvite("https://safe.example.net/r?u=" + encodeURIComponent("https://r-1.a.example.com/ui#t=abcdefgh12345678"));
out.garbage = parseInvite("그냥 아무 글이다 %E0%A4%A");
out.empty = parseInvite("");
out.summary = inviteSummary(out.link);
const rows = (a) => a.map(([mode, runs, usd, period, received]) => ({member: "m", device: "d", mode, runs, usd, period, received}));
out.u_none = usageText([]);
out.u_key = usageText(rows([["key", 12, 4.2, "2026-11-01", "2026-12-02T14:20:05+09:00"]]));
out.u_sub = usageText(rows([["sub", 12, null, "2026-12-01", "2026-12-02T09:01:44+09:00"]]));
out.u_other = usageText(rows([["other", 3, null, "2026-12-01", "2026-12-02T09:01:44+09:00"]]));
out.u_mixed = usageText(rows([["key", 12, 4.2, "2026-11-01", "2026-12-02T14:20:05+09:00"], ["sub", 8, null, "2026-12-01", "2026-12-02T09:01:44+09:00"]]));
out.u_two_key = usageText(rows([["key", 2, 1.1,"2026-11-01", "2026-12-02T14:20:05+09:00"], ["key", 3, 2, "2026-11-05", "2026-12-03T01:00:00+09:00"]]));
console.log(JSON.stringify(out));
"""])
    f = Path(tempfile.mkdtemp()) / "t.js"
    f.write_text(js, encoding="utf-8")
    o = json.loads(subprocess.run(["node", str(f)], capture_output=True, text=True, encoding="utf-8", check=True).stdout)
    check("② 서버장 형식 안내문 → 세 칸", o["full"] == {"server": "beot.example.com", "code": "kind-sun-sea-123", "invite": "amber-river-moss-12"})
    check("② 줄 순서가 달라도 된다", o["shuffled"] == o["full"])
    check("② '프로젝트 주소:' 형식 · 보기 전용(프로젝트 토큰)은 채우지 않는다", o["noentry"] == {"wrong": True} and o["viewer"] == {"wrong": True})
    check("② 못 찾은 칸은 빈 값(화면이 '찾지 못했다'를 보인다)", o["partial"] == {"server": "beot.example.com", "code": "kind-sun-sea-123", "invite": ""})
    check("② 옛 안내문('서버 주소:' · '서버장 주소:' · '단어 코드:')도 같은 세 칸으로 읽는다(이미 보낸 안내문 호환)", o["old_server"] == o["old_owner"] == o["full"])
    T = {"server": "beot.example.com", "code": "kind-sun-sea-123", "invite": "amber-river-moss-12"}
    check("D1 parseInvite ① 초대 링크(글 속에 있어도) → 세 칸", o["link"] == T and o["link_in_text"] == T)
    check("D1 parseInvite ② 퍼센트 인코딩된 링크(보안 서비스가 감싼 주소) → 세 칸", o["encoded"] == T)
    check("D1 parseInvite ④ 연결 링크(/ui#t=)는 채우지 않고 안내만(감싸도 같다)", o["connect"] == {"connect": True} == o["connect_encoded"])
    check("D1 parseInvite ⑤ 잘못된 글 · 빈 글은 빈 칸(깨진 % 인코딩에도 죽지 않는다)", o["garbage"] == o["empty"] == {"server": "", "code": "", "invite": ""})
    lines = o["text"].split("\n")
    check("D1 새 inviteText: 링크 줄이 있고 옛 3줄도 남는다(1.2.5 이하 앱 호환)", lines[1] == "초대 링크: https://beot.example.com/#j=kind-sun-sea-123&i=amber-river-moss-12"
          and "입구 주소: beot.example.com" in lines and "프로젝트 코드: kind-sun-sea-123" in lines and any(x.startswith("초대 코드: amber-river-moss-12 (") for x in lines))
    check("D1 풀린 뒤 입구 주소 1줄", o["summary"] == "입구 주소: beot.example.com · 프로젝트 코드: kind-sun-sea-123" and "\n" not in o["summary"])
    check("B1 카드 글 ① 보고 없음", o["u_none"] == "사용량 보고 없음")
    check("B1 카드 글 ② 키 모드: 실행 수 · 추정 비용 · 주기 · 받은 시각", o["u_key"] == "무인 도우미 실행 12번 · 추정 비용 4.20달러 (11-01부터 · 12-02 14:20 받음)")
    check("B1 카드 글 ③ 구독 · 그 밖: 비용 모름", o["u_sub"] == "무인 도우미 실행 12번 · 비용 모름(구독 요금제)" and o["u_other"] == "무인 도우미 실행 3번 · 비용 모름(구독 요금제)")
    check("B1 카드 글 ④ 기기가 섞임: 합계 + 모름(기기 1대)", o["u_mixed"] == "무인 도우미 실행 20번 · 추정 비용 4.20달러 + 모름(기기 1대) (11-01부터 · 12-02 14:20 받음)")
    check("B1 키 모드 기기 2대는 합산, 가장 이른 주기 · 가장 늦은 받은 시각", o["u_two_key"] == "무인 도우미 실행 5번 · 추정 비용 3.10달러 (11-01부터 · 12-03 01:00 받음)")
    m = {x["line"]: x for x in o["members"]}
    check("③ 여러 줄: 이름 · 보기 · GitHub 이름을 읽는다", (m["bob"]["role"], m["carol, 보기"]["role"], m["dave, dave-gh"]["git_user"]) == ("member", "viewer", "dave-gh") and not m["dave, dave-gh"]["error"])
    check("③ 틀린 이름 · 겹침(목록 안 · 이미 있는 멤버)을 막는다", "영문자" in m["잘못된이름"]["error"] and "겹친" in m["alice"]["error"]
          and [x["error"] for x in o["members"] if x["name"] == "bob"][1].startswith("이미"))
    nk = {x["line"]: x["error"] for x in o["nick"]}
    check("N2 닉네임 `_a`는 거부(앞 글자는 영문자 · 숫자)", "시작" in nk["_a"])
    check("N2 닉네임 `a`는 통과", nk["a"] == "")
    check("N2 닉네임 10자는 통과", nk["1234567890"] == "")
    check("N2 닉네임 11자는 거부", "10자" in nk["12345678901"])
    check("N2 GitHub 이름 `-gh`는 거부(하이픈으로 시작)", "GitHub" in nk["dave, -gh"] and nk["eve, gh-ok"] == "" and "GitHub" in nk["fay, " + "g" * 40])
    check("N2 오류 글 WHY에 pw_confirm이 있다(한국어)", re.search(r"[가-힣]", o["why"].get("pw_confirm", "")) is not None and "비밀번호" in o["why"]["pw_confirm"])
    check("안내문의 초대 코드는 링크 1곳 + 코드 줄 1곳(그 멤버의 것만)", o["code_once"] == 2)
check("⑤ 연습 일: 멤버마다 다른 파일 · 담당 = 그 멤버(화면 코드)", re.search(r"연습/\$\{r\.name\}\.md", src["ui/app.js"]) is not None
      and 'call("task_assign", { task_id: t.id, member: r.name })' in src["ui/app.js"])
print("ALL PASS")
