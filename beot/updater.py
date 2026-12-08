"""앱 업데이트: GitHub 최신 릴리스 확인 → 설치 파일 내려받기 → 해시 확인 → 앱을 끝낸 뒤 조용히 설치하고 다시 연다.

표준 라이브러리만 쓴다. 내려받는 주소는 공개 저장소의 릴리스 파일 주소 하나로 정해 둔다(그 밖의 주소는 거부한다).
한계: 해시는 같은 릴리스의 SHA256SUMS.txt와 비교한다. 전송 중 깨짐은 잡지만 저장소 계정이 뚫려 파일이 바뀐 것은 못 잡는다(코드 서명이 필요하다).
"""
import base64
import hashlib
import json
import os
import re
import subprocess
import urllib.request
from pathlib import Path

from . import paths

REPO = "Dawnilove/Beot"
LATEST_API = f"https://api.github.com/repos/{REPO}/releases/latest"
# 내려받기 주소는 이 모양만 믿는다. 설치 파일 이름도 beot-setup-<버전>.exe 하나뿐이다
ASSET_RE = re.compile(rf"https://github\.com/{re.escape(REPO)}/releases/download/v(?P<v>\d+\.\d+\.\d+)/(beot-setup-(?P=v)\.exe|SHA256SUMS\.txt)")
MAX_BYTES = 300 * 1024 * 1024  # 설치 파일 한도(지금은 약 38MB)
TIMEOUT = 30
EXIT_FILE = "install_exit.txt"  # 설치 파일 옆. "<마지막 종료 코드> <설치 파일 이름>" 한 줄(C2). 0이 아니면 설치 실패다


def parse_ver(s):
    """'v1.0.3' 또는 '1.0.3' → (1, 0, 3). 모양이 다르면 None."""
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", (s or "").strip())
    return tuple(int(x) for x in m.groups()) if m else None


def current_version():
    try:
        return Path(paths.data_file("VERSION")).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _open(url):
    """GitHub만 부른다(시험은 이 함수를 바꿔 끼운다)."""
    req = urllib.request.Request(url, headers={"User-Agent": "beot-updater", "Accept": "application/vnd.github+json, application/octet-stream"})
    return urllib.request.urlopen(req, timeout=TIMEOUT)


def check():
    """최신 릴리스를 확인한다. 돌려주는 값: {current, latest, newer, installer_url, sums_url}. 못 하면 {error}."""
    try:
        with _open(LATEST_API) as r:
            j = json.loads(r.read(2_000_000).decode("utf-8"))
    except (OSError, ValueError) as e:
        return {"error": f"업데이트를 확인하지 못했다({str(e)[:80]})"}
    cur, tag = current_version(), str(j.get("tag_name") or "")
    new = parse_ver(tag)
    if not new or j.get("draft") or j.get("prerelease"):
        return {"current": cur, "latest": cur, "newer": False}
    urls = {}
    for a in j.get("assets") or []:
        u = str(a.get("browser_download_url") or "")
        m = ASSET_RE.fullmatch(u)
        if m and parse_ver(m.group(1)) == new:
            urls["sums" if m.group(2) == "SHA256SUMS.txt" else "installer"] = u
    have = parse_ver(cur)
    newer = bool(have and new > have and "installer" in urls and "sums" in urls)
    return {"current": cur, "latest": ".".join(map(str, new)), "newer": newer, "installer_url": urls.get("installer"), "sums_url": urls.get("sums")}


def file_sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def _expected_hash(sums_text, name):
    for line in sums_text.splitlines():
        m = re.fullmatch(r"([0-9a-fA-F]{64})\s+\*?(\S+)", line.strip())
        if m and m.group(2) == name:
            return m.group(1).lower()
    return None


def download(info, dest_dir, progress=None):
    """설치 파일을 내려받아 해시를 확인하고 경로를 돌려준다. 주소가 다르거나 해시가 다르면 SystemExit(받은 파일은 지운다)."""
    inst, sums = str(info.get("installer_url") or ""), str(info.get("sums_url") or "")
    mi, ms = ASSET_RE.fullmatch(inst), ASSET_RE.fullmatch(sums)
    if not mi or not ms or mi.group(2) == "SHA256SUMS.txt" or ms.group(2) != "SHA256SUMS.txt" or mi.group(1) != ms.group(1):
        raise SystemExit("내려받을 주소가 올바르지 않다. 앱을 다시 시작해 새 버전을 다시 확인한다")
    name = mi.group(2)
    try:
        with _open(sums) as r:
            want = _expected_hash(r.read(100_000).decode("utf-8", "replace"), name)
    except OSError as e:
        raise SystemExit(f"확인값 목록을 받지 못했다({str(e)[:80]})")
    if not want:
        raise SystemExit("확인값 목록에 이 설치 파일이 없다")
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    final, part = dest_dir / name, dest_dir / (name + ".part")
    h, got = hashlib.sha256(), 0
    try:
        with _open(inst) as r, open(part, "wb") as f:
            total = int(r.headers.get("Content-Length") or 0)
            while chunk := r.read(1 << 20):
                got += len(chunk)
                if got > MAX_BYTES:
                    raise SystemExit("설치 파일이 너무 크다. 앱을 다시 시작해 새 버전을 다시 확인한다")
                h.update(chunk)
                f.write(chunk)
                if progress:
                    progress(got, total)
    except OSError as e:
        part.unlink(missing_ok=True)
        raise SystemExit(f"내려받지 못했다({str(e)[:80]})")
    except SystemExit:
        part.unlink(missing_ok=True)
        raise
    if h.hexdigest() != want:
        part.unlink(missing_ok=True)
        raise SystemExit("내려받은 파일이 손상됐거나 바뀌었다(확인값이 다르다). 설치하지 않는다. 다시 내려받는다")
    os.replace(part, final)
    return str(final)


def helper_script(setup, pid, beot_exe):
    """앱이 끝난 뒤 설치 파일을 조용히 실행하고 앱을 다시 여는 PowerShell 글. 설치가 '켜져 있다'며 멈추면(창이 닫히는 중) 5초 간격으로 다시 한다.

    설치 전에 이 설치 폴더의 무인 도우미(`beot-cli.exe agent ...`)를 끈다: 설치 파일의 InUse가 beot-cli.exe를 보고 설치를 막기 때문이다(C1).
    프로젝트 서버는 앱이 이미 껐다. 도우미는 다시 켜지 않는다(구독 동의를 켤 때마다 받는다).
    """
    q = lambda s: "'" + str(s).replace("'", "''") + "'"  # noqa: E731 PowerShell 작은따옴표 글
    cli = Path(beot_exe).parent / "app" / "beot-cli.exe"
    return (
        f"$ErrorActionPreference='SilentlyContinue'; Wait-Process -Id {int(pid)} -Timeout 60; Start-Sleep 2; "
        f"Get-CimInstance Win32_Process -Filter \"Name='beot-cli.exe'\" | Where-Object {{ $_.ExecutablePath -eq {q(cli)} -and $_.CommandLine -match '^(\"[^\"]*\"|\\S+)\\s+agent(\\s|$)' }} | "
        f"ForEach-Object {{ taskkill.exe /PID $_.ProcessId /T /F | Out-Null }}; "
        f"$c=-1; for($i=0;$i -lt 14;$i++){{ $p=Start-Process -FilePath {q(setup)} -ArgumentList '/VERYSILENT','/NORESTART','/SUPPRESSMSGBOXES' -PassThru; "
        # -Wait 는 자식까지 기다린다: 콘솔 프로그램이 끝나도 남는 conhost.exe 때문에 끝나지 않았다(2026-11-20). 그 프로세스만 기다린다.
        # Handle 을 먼저 읽어야 PowerShell 5.1에서 끝난 뒤 ExitCode 가 비지 않는다. 10분 넘게 멈추면(숨은 창 등) -2로 그만두고 앱을 다시 연다
        f"$c=if($p){{$null=$p.Handle; if($p.WaitForExit(600000)){{$p.ExitCode}}else{{-2}}}}else{{-1}}; if($c -eq 0 -or $c -eq -2){{break}}; Start-Sleep 5 }}; "
        f"Set-Content -LiteralPath {q(Path(setup).parent / EXIT_FILE)} -Value \"$c $(Split-Path -Leaf {q(setup)})\" -Encoding ASCII; "
        f"Start-Process -FilePath {q(beot_exe)}")


def launch_helper(setup, beot_exe=None):
    """도우미를 앱과 떨어뜨려 띄운다(앱이 끝나도 계속 돈다). 앱은 이 호출 뒤에 곧바로 끝나야 한다."""
    if os.name != "nt":
        raise SystemExit("자동 설치는 Windows에서만 한다")
    beot_exe = beot_exe or os.environ.get("BEOT_WINDOW_EXE") or str(paths.APP.parent / "beot.exe")
    script = helper_script(setup, os.getpid(), beot_exe)
    enc = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    cmd = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden", "-EncodedCommand", enc]
    # CREATE_NO_WINDOW | NEW_PROCESS_GROUP (| BREAKAWAY_FROM_JOB: 작업 개체가 허용하지 않으면 빼고 다시).
    # DETACHED_PROCESS 는 쓰지 않는다: 콘솔이 없는 PowerShell이 앱이 끝나면서 같이 죽어 설치가 시작되지 않았다(1.0.3 → 1.0.4 시험에서 확인)
    for flags in (0x08000000 | 0x00000200 | 0x01000000, 0x08000000 | 0x00000200):
        try:
            subprocess.Popen(cmd, creationflags=flags, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
        except OSError:
            continue
    raise SystemExit("설치 도우미를 실행하지 못했다")
