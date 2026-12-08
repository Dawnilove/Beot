"""자동 업데이트 시험. GitHub 응답과 설치 도우미 실행은 가짜다. 실행: python tests\\test_updater.py"""
import _path  # noqa: F401
import hashlib
import io
import json
import os
import tempfile
import threading
import time
from pathlib import Path

from beot import app, updater

BASE = "https://github.com/Dawnilove/Beot/releases/download"
INSTALLER = b"fake installer bytes " * 1000
SUMS_OK = f"{hashlib.sha256(INSTALLER).hexdigest()}  beot-setup-1.0.3.exe\nffff{'0' * 60}  join.py\n"


def check(name, ok):
    if not ok:
        raise SystemExit(f"FAIL {name}")
    print("PASS", name)


class Resp(io.BytesIO):
    def __init__(self, data):
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data))}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def release(tag="v1.0.3", prerelease=False, urls=None):
    assets = urls if urls is not None else [f"{BASE}/{tag}/beot-setup-{tag[1:]}.exe", f"{BASE}/{tag}/SHA256SUMS.txt", f"{BASE}/{tag}/join.py"]
    return json.dumps({"tag_name": tag, "draft": False, "prerelease": prerelease, "assets": [{"browser_download_url": u} for u in assets]}).encode()


files = {}  # 주소 -> 내용
seen = []


def fake_open(url):
    seen.append(url)
    if url not in files:
        raise OSError("404")
    return Resp(files[url])


updater._open = fake_open
tmp = tempfile.mkdtemp()
cur = updater.current_version()
check("현재 버전을 읽는다", updater.parse_ver(cur) is not None)
check("버전 비교 모양", updater.parse_ver("v1.0.10") > updater.parse_ver("1.0.9") and updater.parse_ver("x1") is None and updater.parse_ver("1.0") is None)

# 1) 확인
files[updater.LATEST_API] = release("v99.0.0")
r = updater.check()
check("새 버전이면 newer, 주소 둘을 돌려준다", r["newer"] and r["latest"] == "99.0.0" and r["installer_url"].endswith("beot-setup-99.0.0.exe") and r["sums_url"].endswith("SHA256SUMS.txt"))
files[updater.LATEST_API] = release("v0.0.1")
check("옛 버전이면 newer가 아니다", not updater.check()["newer"])
files[updater.LATEST_API] = release("v99.0.0", prerelease=True)
check("시험판은 무시한다", not updater.check()["newer"])
files[updater.LATEST_API] = release("v99.0.0", urls=["https://evil.example.com/beot-setup-99.0.0.exe", f"{BASE}/v99.0.0/SHA256SUMS.txt"])
check("다른 주소의 설치 파일은 믿지 않는다(newer 아님)", not updater.check()["newer"])
files[updater.LATEST_API] = release("v99.0.0", urls=["https://github.com/Other/Beot/releases/download/v99.0.0/beot-setup-99.0.0.exe", f"{BASE}/v99.0.0/SHA256SUMS.txt"])
check("다른 저장소의 설치 파일은 믿지 않는다", not updater.check()["newer"])
files[updater.LATEST_API] = release("v99.0.0", urls=[f"{BASE}/v99.0.0/beot-setup-98.0.0.exe", f"{BASE}/v99.0.0/SHA256SUMS.txt"])
check("릴리스 버전과 설치 파일 버전이 다르면 믿지 않는다", not updater.check()["newer"])
del files[updater.LATEST_API]
check("GitHub에 못 닿으면 오류 글", "error" in updater.check())

# 2) 내려받기와 해시
info = {"installer_url": f"{BASE}/v1.0.3/beot-setup-1.0.3.exe", "sums_url": f"{BASE}/v1.0.3/SHA256SUMS.txt"}
files[info["installer_url"]], files[info["sums_url"]] = INSTALLER, SUMS_OK.encode()
prog = []
p = updater.download(info, Path(tmp) / "u", lambda g, t: prog.append((g, t)))
check("내려받고 해시가 맞으면 최종 파일만 남는다", Path(p).read_bytes() == INSTALLER and not list((Path(tmp) / "u").glob("*.part")) and prog and prog[-1][0] == len(INSTALLER))
files[info["installer_url"]] = INSTALLER + b"x"


def raises(fn, text=""):
    try:
        fn()
    except SystemExit as e:
        return text in str(e)
    return False


check("해시가 다르면 거부하고 파일을 지운다", raises(lambda: updater.download(info, Path(tmp) / "u2"), "확인값") and not list((Path(tmp) / "u2").glob("beot-setup*")))
files[info["installer_url"]] = INSTALLER
files[info["sums_url"]] = b"ffff" + b"0" * 60 + b"  join.py\n"
check("해시 목록에 설치 파일이 없으면 거부", raises(lambda: updater.download(info, Path(tmp) / "u3"), "확인값 목록"))
files[info["sums_url"]] = SUMS_OK.encode()
check("주소가 이 저장소 릴리스 모양이 아니면 거부", raises(lambda: updater.download({**info, "installer_url": "https://evil.example.com/beot-setup-1.0.3.exe"}, Path(tmp) / "u4"), "주소")
      and raises(lambda: updater.download({**info, "sums_url": f"{BASE}/v1.0.4/SHA256SUMS.txt"}, Path(tmp) / "u4"), "주소"))
check("해시 목록 파일 이름을 설치 파일로 받는 것은 거부", raises(lambda: updater.download({**info, "installer_url": info["sums_url"]}, Path(tmp) / "u4"), "주소"))

# 3) 도우미 글
s = updater.helper_script(r"C:\Users\it's me\Beot\beot-setup-1.0.3.exe", 1234, r"C:\Apps\Beot\beot.exe")
check("도우미: 앱 종료를 기다리고, 작은따옴표를 이스케이프하고, 조용히 설치하고 다시 연다",
      "Wait-Process -Id 1234" in s and "it''s me" in s and "/VERYSILENT" in s and "Start-Process -FilePath 'C:\\Apps\\Beot\\beot.exe'" in s)
check("도우미: 설치 전에 이 설치 폴더의 무인 도우미(agent)만 끈다(C1)",
      s.index("ExecutablePath -eq 'C:\\Apps\\Beot\\app\\beot-cli.exe'") < s.index("taskkill.exe") < s.index("/VERYSILENT") and "\\s+agent(\\s|$)" in s)
check("도우미: 마지막 설치 종료 코드를 설치 파일 옆 install_exit.txt에 쓰고 앱을 연다(C2)",
      s.index("/VERYSILENT") < s.index("Set-Content -LiteralPath 'C:\\Users\\it''s me\\Beot\\install_exit.txt'") < s.rindex("Start-Process"))

# 4) 앱 동작(Controller)
home = Path(tmp) / "Beot" / "app"
home.mkdir(parents=True)
c = app.Controller(home)
files[updater.LATEST_API] = release("v99.0.0")
files[f"{BASE}/v99.0.0/beot-setup-99.0.0.exe"] = INSTALLER
files[f"{BASE}/v99.0.0/SHA256SUMS.txt"] = f"{hashlib.sha256(INSTALLER).hexdigest()}  beot-setup-99.0.0.exe\n".encode()
r = c.call("update_check", {})
check("앱: 새 버전을 알린다", r["newer"] and r["latest"] == "99.0.0" and r["enabled"])
n = len(seen)
c.call("update_check", {})
check("앱: 30분 안에는 다시 묻지 않는다", len(seen) == n)
c._upd_cache = (time.time() - app.Controller.UPD_TTL - 1, c._upd_cache[1])
n = len(seen)
c.call("update_check", {})
check("앱: 30분이 지나면 다시 묻는다", len(seen) > n and app.Controller.UPD_TTL == 30 * 60)
n = len(seen)
c.call("update_check", {"force": True})
check("앱: force면 다시 묻는다", len(seen) > n)
c.call("update_setting", {"enabled": False})
r = c.call("update_check", {})
check("앱: 끄면 확인하지 않고 설정이 저장된다", r["enabled"] is False and not r["newer"] and json.loads((home / "app.json").read_text(encoding="utf-8")).get("update_check") is False
      and app.Controller(home).update_check is False)
c.call("update_setting", {"enabled": True})
check("앱: 켜면 설정 값이 app.json에서 사라지고 다시 켜진다", app.Controller(home).update_check is True)

check("앱: 내려받기 전 설치는 거부", "없다" in c.call("update_install", {})["error"])
c.call("update_check", {"force": True})
check("앱: 내려받기를 시작한다", c.call("update_download", {}) == {"ok": True})
for _ in range(100):
    p = c.call("update_progress", {})
    if p["phase"] != "download":
        break
    time.sleep(0.05)
check("앱: 내려받기가 끝나면 ready", p["phase"] == "ready" and p["version"] == "99.0.0")

launched, quits = [], []
updater.launch_helper = lambda path, beot_exe=None: launched.append(path)
c.quit_app = lambda: quits.append(1)
check("앱: 설치한 앱(.exe)이 아니면 자동 설치를 거부", "설치한 앱" in c.call("update_install", {})["error"] and not launched)
os.environ["BEOT_UPDATE_TEST"] = "1"
c._running_rooms = lambda: [("amber", {})]
stopped = []
c.do_room_stop = lambda b: stopped.append(b["name"]) or {"ok": True}
r = c.call("update_install", {})
time.sleep(1.3)
check("앱: 켜진 프로젝트가 있어도 묻지 않고 도우미를 띄우고 앱을 끝낸다(프로젝트는 설치기가 끄고 다시 켠다)",
      r == {"ok": True} and stopped == [] and launched == [c.upd["path"]] and quits == [1])
# 내려받은 뒤 파일이 바뀌면 설치하지 않는다
Path(c.upd["path"]).write_bytes(b"tampered")
launched.clear()
r = c.call("update_install", {})
check("앱: 내려받은 파일이 바뀌었으면 설치하지 않는다", "바뀌었다" in r["error"] and not launched)

# 자동 업데이트: 새 판을 찾으면 묻지 않고 받고 설치한다. 같은 판 설치가 실패했으면 다시 하지 않는다
a = app.Controller(Path(tmp) / "auto" / "app")
a.quit_app = lambda: quits.append(2)
launched.clear()
check("자동: 새 판이 있으면 받고 설치한다", a.auto_update() is True and launched and Path(launched[0]).name == "beot-setup-99.0.0.exe")
exitf = a.file.parent / "updates" / updater.EXIT_FILE
exitf.write_text("1 beot-setup-99.0.0.exe", encoding="ascii")
b2 = app.Controller(a.file.parent)
launched.clear()
check("자동: 같은 판 설치가 실패했으면 다시 하지 않는다", b2.auto_update() is False and not launched)
exitf.write_text("1 beot-setup-98.0.0.exe", encoding="ascii")
check("자동: 실패 기록이 옛 판이면 새 판은 설치한다", b2._install_failed("99.0.0") is False)
b2.update_check = False
check("자동: 설정을 끄면 하지 않는다", b2.auto_update() is False)
done_ev, calls = threading.Event(), []
b2.auto_update = lambda: calls.append(1) or len(calls) >= 2
b2.AUTO_EVERY = 0.05
t = threading.Thread(target=app._auto_update_loop, args=(b2, done_ev, 0.05))
t.start()
t.join(3)
check("자동: 고리는 간격마다 확인하고 설치를 시작하면 멈춘다", not t.is_alive() and len(calls) == 2)
src = (Path(app.__file__).resolve().parent.parent / "installer" / "update_prep.ps1").read_text(encoding="utf-8-sig")
iss = (Path(app.__file__).resolve().parent.parent / "installer" / "beot.iss").read_text(encoding="utf-8-sig")
check("설치기: 켜진 벗을 끄고(stop) 설치 뒤 다시 켠다(resume). 이 설치 폴더의 프로세스만 본다",
      "RunPrep('stop')" in iss and "RunPrep('resume')" in iss and "ssPostInstall" in iss and "'--stop'" in src and "'--background'" in src)
check("설치기: 끄지 못했거나 설치가 취소 · 실패해도 끈 프로젝트를 다시 켠다",
      "if not RunPrep('stop') or InUse(" in iss and "procedure DeinitializeSetup();\nbegin\n  Resume();" in iss.replace("\r\n", "\n") and "exit 1" in src)
check("설치기 stop: 작업 폴더 읽기가 실패하면 앞 프로세스의 폴더를 쓰지 않는다 · C# 컴파일은 stop에서만",
      "$cwd = $null" in src and "try { $cwd = [BeotCwd]::Get(" in src and src.index("if ($Mode -eq 'stop')") < src.index("Add-Type") < src.index("if ($Mode -eq 'resume')"))
if os.name == "nt":
    # 실제로 돌린다: stop은 이 설치 폴더의 beot.exe · app\ 아래만 끈다. 그 자식(앱이 연 사용자 Claude 콘솔)과 같은 폴더의 다른 프로그램은 남긴다
    import shutil
    import subprocess

    def alive(pid):
        return str(pid).encode() in subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True).stdout

    root = Path(tempfile.mkdtemp(prefix="prep it's "))
    (root / "app").mkdir()
    cmd_exe = Path(os.environ["SystemRoot"]) / "System32" / "cmd.exe"
    shutil.copy(cmd_exe, root / "app" / "beot-cli.exe")
    shutil.copy(cmd_exe, root / "other.exe")
    ours = subprocess.Popen([str(root / "app" / "beot-cli.exe"), "/c", "ping -n 60 127.0.0.1"], stdout=subprocess.DEVNULL)
    other = subprocess.Popen([str(root / "other.exe"), "/c", "ping -n 60 127.0.0.1"], stdout=subprocess.DEVNULL)
    # 켜져 있던 무인 도우미: 가짜 exe(cmd)는 인수를 무시하고 입력을 기다린다. 공백 · 한글 작업 폴더. sc_ + 8자는 토큰 모양이지만 폴더 이름이라 적어야 한다
    work = root / "sc_firmware01 작업 폴더"
    work.mkdir()
    helper_args = ["agent", "--agent", "claude", "--room", str(work), "--accept-terms"]
    helper = subprocess.Popen([str(root / "app" / "beot-cli.exe"), *helper_args], cwd=work, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    kid = None
    for _ in range(20):
        out = subprocess.run(["powershell.exe", "-NoProfile", "-Command", f"(Get-CimInstance Win32_Process -Filter \"ParentProcessId={ours.pid} and Name='PING.EXE'\").ProcessId"], capture_output=True).stdout
        if out.strip().isdigit():
            kid = int(out.strip())
            break
        time.sleep(0.3)
    try:
        prep = Path(app.__file__).resolve().parent.parent / "installer" / "update_prep.ps1"
        rc = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(prep), "-Mode", "stop", "-App", str(root), "-List", str(root / "list.txt")]).returncode
        try:
            ours.wait(5)
        except subprocess.TimeoutExpired:
            pass
        check("설치기 stop: 이 설치 폴더의 벗만 끝내고 그 자식 · 같은 폴더의 다른 프로그램은 남긴다",
              rc == 0 and ours.poll() is not None and kid and alive(kid) and other.poll() is None)
        listed = (root / "list.txt").read_text(encoding="utf-8-sig").splitlines()
        want = subprocess.list2cmdline(helper_args)
        check("설치기 stop: 켜져 있던 도우미만 실행 파일 · 작업 폴더 · 인수를 적는다(꺼져 있던 안내봇은 적지 않는다)",
              helper.poll() is not None and len(listed) == 1 and listed[0].split("\t")[2].rstrip("\\") == str(work) and listed[0].endswith("\t" + want))
        subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(prep), "-Mode", "resume", "-App", str(root), "-List", str(root / "list.txt")])
        back = []
        for _ in range(20):
            out = subprocess.run(["powershell.exe", "-NoProfile", "-Command",
                                  "[Console]::OutputEncoding = [Text.Encoding]::UTF8; "
                                  f"Get-CimInstance Win32_Process | Where-Object {{ $_.ExecutablePath -eq '{str(root / 'app' / 'beot-cli.exe').replace(chr(39), chr(39) * 2)}' }} | ForEach-Object {{ \"$($_.ProcessId)`t$($_.CommandLine)\" }}"],
                                 capture_output=True, encoding="utf-8").stdout
            back = [ln.split("\t", 1) for ln in out.splitlines() if "\t" in ln]
            if back:
                break
            time.sleep(0.3)
        check("설치기 resume: 도우미를 같은 인수로 1개만 다시 켠다", len(back) == 1 and back[0][1].rstrip().endswith(want))
        for pid, _ in back:
            subprocess.run(["taskkill", "/PID", pid, "/T", "/F"], capture_output=True)
        # resume이 적힌 작업 폴더에서 켜는지: 가짜 exe(cmd)가 지금 폴더에 파일을 남긴다(안내봇은 지금 폴더가 안내 폴더다)
        (root / "list.txt").write_text(f"helper\t{root / 'app' / 'beot-cli.exe'}\t{work}\\\t/c echo x> here.txt\n", encoding="utf-8-sig")
        subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(prep), "-Mode", "resume", "-App", str(root), "-List", str(root / "list.txt")])
        for _ in range(20):
            if (work / "here.txt").is_file():
                break
            time.sleep(0.3)
        check("설치기 resume: 적힌 작업 폴더에서 다시 켠다", (work / "here.txt").is_file())
    finally:
        for p in (ours, other, helper):
            p.kill()
        if kid:
            subprocess.run(["taskkill", "/PID", str(kid), "/F"], capture_output=True)
        time.sleep(0.5)
        shutil.rmtree(root, ignore_errors=True)
# Worker 번호(WORKER_REV): 서버의 입구 코드가 앱에 묶인 코드보다 낮으면 서버장에게만 알린다
from beot import owner as ownermod

check("앱에 묶인 Worker 번호를 worker/index.js 에서 읽는다", ownermod.bundled_worker_rev() >= 2)
mine = ownermod.bundled_worker_rev()
wcalls = []


def fake_api(rev):
    def f(method, path, body=None):
        wcalls.append(path)
        return 200, ({"latest": "1.0.4"} if rev is None else {"latest": "1.0.4", "rev": rev})
    return f


c.domain, c.kind = "x.example.com", "admin"
c._api = fake_api(None)
r = c.call("worker_check", {})
check("번호가 없는 옛 Worker는 낮은 것으로 본다(서버 업데이트를 알린다)", r["outdated"] is True and r["server"] == 0 and r["bundled"] == mine)
n = len(wcalls)
c.call("worker_check", {})
check("30분 안에는 다시 묻지 않는다", len(wcalls) == n)
c._wk_cache = None
c._api = fake_api(mine - 1)
check("서버 번호가 낮으면 알린다", c.call("worker_check", {})["outdated"] is True)
c._wk_cache = None
c._api = fake_api(mine)
check("같으면 알리지 않는다", c.call("worker_check", {})["outdated"] is False)
c._wk_cache = None
c._api = fake_api(mine + 5)
check("서버가 더 높아도 알리지 않는다(앱이 오래된 경우)", c.call("worker_check", {})["outdated"] is False)
c._wk_cache = None
c._api = fake_api(None)
c.kind = "host"
n = len(wcalls)
check("서버장(admin)이 아니면 묻지도 알리지도 않는다", c.call("worker_check", {}) == {"outdated": False} and len(wcalls) == n)
c.kind = "admin"
c._api = lambda m, p, b=None: (500, {})
check("서버가 오류를 주면 알리지 않는다", c.call("worker_check", {"force": True})["outdated"] is False)
# 실제로 띄운다: 도우미를 띄운 프로세스(앱)가 끝나도 도우미가 살아서 설치 파일을 실행하고 앱을 다시 연다.
# (1.0.3 → 1.0.4 시험에서 DETACHED_PROCESS 로 띄운 도우미가 앱과 함께 죽어 설치가 시작되지 않았다. 가짜 설치 파일·가짜 beot 로 확인한다)
if os.name == "nt":
    import subprocess
    import sys

    d = tempfile.mkdtemp(prefix="upd it's ")
    open(os.path.join(d, "setup.cmd"), "w").write('@echo %* > "%~dp0setup_ran.txt"\r\n@exit /b 0\r\n')
    open(os.path.join(d, "beot.cmd"), "w").write('@echo ok > "%~dp0beot_started.txt"\r\n')
    open(os.path.join(d, "child.py"), "w", encoding="utf-8").write(
        "import sys\nsys.path.insert(0, " + repr(str(Path(__file__).resolve().parent.parent)) + ")\nfrom beot import updater\n"
        "updater.launch_helper(" + repr(os.path.join(d, "setup.cmd")) + ", " + repr(os.path.join(d, "beot.cmd")) + ")\n")
    subprocess.run([sys.executable, os.path.join(d, "child.py")], check=True)  # 이 프로세스가 끝나자마자 도우미가 일해야 한다
    for _ in range(60):
        if all(os.path.exists(os.path.join(d, f)) for f in ("setup_ran.txt", "beot_started.txt")):
            break
        time.sleep(0.5)
    check("도우미는 앱이 끝난 뒤에도 살아서 조용히 설치하고 앱을 다시 연다", os.path.exists(os.path.join(d, "setup_ran.txt")) and os.path.exists(os.path.join(d, "beot_started.txt"))
          and "/VERYSILENT" in open(os.path.join(d, "setup_ran.txt")).read())
print("ALL PASS")
