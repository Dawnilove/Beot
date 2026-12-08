r"""벗 .exe 만들기 (H5b). 결과: dist/beot/beot.exe (폴더째 배포한다).

  .\.venv\Scripts\python -m pip install pyinstaller pystray pillow
  .\.venv\Scripts\python build_exe.py
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

from beot.updater import file_sha

HERE = Path(__file__).resolve().parent
MODULES = ["beot.start", "beot.join", "beot.server", "beot.backup", "beot.owner", "beot.ownersetup", "beot.app", "beot.watch", "beot.file", "beot.agent", "beot.proxy", "beot.tf_check", "beot.orca_auto"]  # beot_main이 importlib로 불러서 PyInstaller가 못 찾는다
# tkinter(폴더·파일 선택 상자)는 쓰므로 뺄 수 없다. Windows 대화 상자로 바꾸면 디스크 9MB지만 설치 파일은 0.3MB만 준다(되돌린 이유)
EXCLUDES = []
# PIL은 트레이 아이콘 한 장(ico 읽기·resize·원 그리기)만 쓴다. 아래 확장은 그 경로에서 import되지 않음을 확인했다(_avif만 7.9MB).
# PIL 플러그인은 없는 확장이면 ImportError를 삼키고 넘어간다. 아이콘이 깨지면 이 줄들을 지운다
EXCLUDES += ["PIL._avif", "PIL._webp", "PIL._imagingcms", "PIL._imagingtk", "PIL._imagingft", "PIL.ImageTk", "PIL.ImageQt", "PIL.ImageCms"]
# 프로젝트 서버·앱이 쓰지 않는 표준 모듈과 setuptools(PyInstaller가 딸려 넣는다)
EXCLUDES += ["setuptools", "pkg_resources", "_distutils_hack", "distutils", "lib2to3", "unittest", "test", "pydoc", "pydoc_data", "xmlrpc", "smtplib", "rlcompleter"]


def main(argv=None):
    release = "--release" in (sys.argv[1:] if argv is None else argv)
    ver = (HERE / "VERSION").read_text(encoding="utf-8").strip()
    sep = ";"  # Windows의 --add-data 구분자
    args = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir", "--name", "beot-cli", "--icon", f"ui/logo/beot.ico",
            "--add-data", f"ui{sep}ui", "--add-data", f"VERSION{sep}.", "--add-data", f"worker/index.js{sep}worker",
            *[x for m in MODULES for x in ("--hidden-import", m)],
            *[x for p in ("uvicorn", "pystray") for x in ("--collect-submodules", p)],
            *[x for m in EXCLUDES for x in ("--exclude-module", m)],
            "beot_main.py"]
    subprocess.run(args, cwd=HERE, check=True)
    # 배포 폴더: beot.exe(런처 겸 명령줄 입구) 하나만 맨 위에 두고, Python 묶음은 app/ 안에 둔다(이슈 #13)
    out, cli = HERE / "dist" / "beot", HERE / "dist" / "beot-cli"
    if out.exists():
        shutil.rmtree(out)
    (out).mkdir(parents=True)
    shutil.move(str(cli), str(out / "app"))
    tools = out / "app" / "tools"
    tools.mkdir(exist_ok=True)
    cf = HERE / "tools" / "cloudflared.exe"
    if cf.exists():
        copy_checked(cf, tools)
    else:
        print("주의: tools/cloudflared.exe가 없어 넣지 못했다(터널을 쓰려면 dist/beot/app/tools/에 둔다)")
    launcher = HERE / "launcher" / "target" / "release" / "beot.exe"  # python launcher/build.py (경로 정보를 빼고 빌드한다)
    if not launcher.exists():
        raise SystemExit("launcher/target/release/beot.exe가 없다. 먼저 python launcher/build.py 를 실행한다(beot.exe는 런처 겸 명령줄 입구라 꼭 필요하다)")
    # 1.1.8~1.1.14가 11/12 런처를 그대로 실어 포터블 창이 설치판 창을 집었다(2026-11-22 확인)
    src = [*(HERE / "launcher" / "src").rglob("*.rs"), HERE / "launcher" / "build.rs", HERE / "launcher" / "Cargo.toml", HERE / "launcher" / "Cargo.lock", HERE / "ui" / "logo" / "beot.ico"]
    if any(f.exists() and f.stat().st_mtime > launcher.stat().st_mtime for f in src):
        raise SystemExit("launcher/target/release/beot.exe가 런처 소스보다 오래됐다. 먼저 python launcher/build.py 를 실행한다")
    shutil.copy2(launcher, out / "beot.exe")
    print("완료:", out / "beot.exe", "(Python 묶음: app/beot-cli.exe)")
    installer(out, ver)
    portable_zip(out, ver)
    if release:
        release_dir(out, ver)


def release_dir(out, ver, dist=None):
    """공개 자산 5개를 dist/release-버전/에 모으고 SHA256SUMS.txt를 쓴다. 폴더는 매번 새로 만든다(옛 판 파일이 섞이지 않게).
    설치 파일이나 포터블 zip이 없으면 멈춘다: 업데이트 확인이 SHA256SUMS.txt에서 설치 파일 해시를 찾는다."""
    dist = Path(dist) if dist else HERE / "dist"
    names = [f"beot-setup-{ver}.exe", f"beot-portable-{ver}.zip"]
    missing = [n for n in names if not (dist / n).is_file()]
    if missing:
        raise SystemExit(f"{', '.join(missing)}가 없다. Inno Setup 6을 설치하고 다시 빌드한다")
    target = dist / f"release-{ver}"
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True)
    for n in names:
        shutil.copy2(dist / n, target / n)
    windows = f"beot-{ver}-windows.zip"
    shutil.make_archive(str(target / windows[:-4]), "zip", out.parent, out.name)  # 맨 위는 beot/ 1겹(포터블 zip과 같다)
    shutil.copy2(HERE / "beot" / "join.py", target / "join.py")
    listed = [*names, windows, "join.py"]
    (target / "SHA256SUMS.txt").write_bytes("".join(f"{file_sha(target / n)}  {n}\n" for n in listed).encode("utf-8"))
    print("공개 자산:", target)


def portable_zip(out, ver):
    """포터블 zip dist/beot-portable-버전.zip: 배포 폴더 + 표시 파일 portable. 설치 파일에는 표시 파일을 넣지 않는다(설치판 회귀 0)."""
    mark = out / "portable"
    mark.write_text("이 파일이 있으면 벗이 계정 상태를 옆의 data 폴더에 둔다(포터블). 지우면 설치판처럼 사용자 폴더를 쓴다.\n", encoding="utf-8")
    try:
        print("포터블:", shutil.make_archive(str(HERE / "dist" / f"beot-portable-{ver}"), "zip", out.parent, out.name))
    finally:
        mark.unlink()


def copy_checked(src, dest_dir):
    """src의 SHA256이 옆의 <이름>.sha256과 같을 때만 dest_dir에 복사한다. 다르거나 해시 파일이 없으면 빌드를 멈춘다(C3).
    빌드 PC의 파일이 바뀌어도 그대로 배포되지 않게 한다. 판을 바꾸면 공식 릴리스 노트의 SHA256으로 해시 파일도 바꾼다."""
    sums = src.with_name(src.name + ".sha256")
    try:
        want = (sums.read_text(encoding="utf-8-sig").split() or [""])[0].lower()  # 메모장 BOM, sha256sum의 "해시  이름" 모양도 받는다
    except OSError:
        raise SystemExit(f"{sums}이 없다. 공식 릴리스 노트의 SHA256을 적어 둔다")
    if file_sha(src) != want:
        raise SystemExit(f"{src}의 SHA256이 {sums.name}과 다르다. 공식 파일을 다시 받거나 해시 파일을 고친다")
    shutil.copy2(src, dest_dir / src.name)


def iscc():
    """Inno Setup 컴파일러 위치. 없으면 None."""
    local = os.environ.get("LOCALAPPDATA", "")
    for p in (Path(local) / "Programs" / "Inno Setup 6" / "ISCC.exe", Path("C:/Program Files (x86)/Inno Setup 6/ISCC.exe"), Path("C:/Program Files/Inno Setup 6/ISCC.exe")):
        if p.exists():
            return p
    return shutil.which("ISCC")


def installer(out, ver):
    """설치 파일 dist/beot-setup-버전.exe 를 만든다(installer/beot.iss). Inno Setup이 없으면 건너뛴다(설치 파일이 없으면 --release 빌드가 멈춘다)."""
    cc = iscc()
    if not cc:
        print("주의: Inno Setup 6이 없어 설치 파일은 만들지 않았다(winget install JRSoftware.InnoSetup --scope user)")
        return
    subprocess.run([str(cc), f"/DMyAppVersion={ver}", str(HERE / "installer" / "beot.iss")], check=True)
    print("설치 파일:", HERE / "dist" / f"beot-setup-{ver}.exe")


if __name__ == "__main__":
    main()
