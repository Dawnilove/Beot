"""build_exe.copy_checked: 해시 파일과 같은 exe만 복사하고, 다르거나 해시 파일이 없으면 빌드를 멈춘다(C3)."""
import hashlib
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import build_exe  # noqa: E402

tmp = Path(tempfile.mkdtemp())
src, out = tmp / "cloudflared.exe", tmp / "out"
out.mkdir()
src.write_bytes(b"real exe")
sums = tmp / "cloudflared.exe.sha256"


def stops():
    try:
        build_exe.copy_checked(src, out)
    except SystemExit:
        return not (out / src.name).exists()
    return False


assert stops(), "해시 파일이 없으면 멈춘다"
sums.write_text(hashlib.sha256(b"other").hexdigest() + "\n", encoding="utf-8")
assert stops(), "해시가 다르면 복사하지 않고 멈춘다"
sums.write_text(hashlib.sha256(b"real exe").hexdigest().upper() + "\n", encoding="utf-8")
build_exe.copy_checked(src, out)
assert (out / src.name).read_bytes() == b"real exe", "해시가 같으면(대소문자 무관) 복사한다"
sums.write_text(hashlib.sha256(b"real exe").hexdigest() + " *cloudflared.exe\n", encoding="utf-8-sig")
build_exe.copy_checked(src, out)  # BOM과 sha256sum 모양도 받는다
sums.write_text("", encoding="utf-8")
(out / src.name).unlink()
assert stops(), "빈 해시 파일이면 멈춘다"

with tempfile.TemporaryDirectory() as folder:
    root = Path(folder)
    launcher = root / "launcher" / "target" / "release" / "beot.exe"
    launcher.parent.mkdir(parents=True)
    launcher.write_bytes(b"launcher")
    (root / "VERSION").write_text("1.2.6\n", encoding="utf-8")
    os.utime(launcher, (200, 200))
    inputs = [root / "launcher" / "Cargo.lock", root / "ui" / "logo" / "beot.ico"]
    for source in inputs:
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_bytes(b"input")
        os.utime(source, (100, 100))
    with patch.object(build_exe, "HERE", root), \
            patch.object(build_exe.subprocess, "run", side_effect=lambda *a, **kw: (root / "dist" / "beot-cli").mkdir(parents=True)), \
            patch.object(build_exe, "installer"), patch.object(build_exe, "portable_zip"):
        with patch.object(build_exe, "release_dir") as rel:
            build_exe.main([])
            assert not rel.called, "--release 없이는 자산을 모으지 않는다"
            build_exe.main(["--release"])
            assert rel.call_args.args[1] == "1.2.6", "--release면 판을 넘겨 부른다"
        assert (root / "dist" / "beot" / "beot.exe").read_bytes() == b"launcher", "런처가 모든 입력보다 새로우면 복사한다"
        for source in inputs:
            os.utime(source, (300, 300))
            try:
                build_exe.main()
            except SystemExit as error:
                assert "소스보다 오래됐다" in str(error), "낡은 런처 오류로 멈춘다"
            else:
                raise AssertionError(f"{source.relative_to(root)}가 런처보다 새로우면 멈춰야 한다")
            assert not (root / "dist" / "beot" / "beot.exe").exists(), "낡은 런처를 배포 폴더에 복사하지 않는다"
            os.utime(source, (100, 100))

# release_dir: 가짜 dist
from beot.updater import _expected_hash, file_sha  # noqa: E402
with tempfile.TemporaryDirectory() as folder:
    root = Path(folder)
    (root / "beot").mkdir()
    (root / "beot" / "join.py").write_bytes(b"join")
    dist = root / "dist"
    (dist / "beot").mkdir(parents=True)
    (dist / "beot" / "beot.exe").write_bytes(b"exe")
    (dist / "beot-setup-1.2.6.exe").write_bytes(b"setup")
    (dist / "beot-portable-1.2.6.zip").write_bytes(b"portable")
    names = ["beot-setup-1.2.6.exe", "beot-portable-1.2.6.zip", "beot-1.2.6-windows.zip", "join.py", "SHA256SUMS.txt"]
    with patch.object(build_exe, "HERE", root):
        stale = dist / "release-1.2.6"
        stale.mkdir()
        (stale / "old.txt").write_text("옛 판")
        build_exe.release_dir(dist / "beot", "1.2.6")
        rel = dist / "release-1.2.6"
        assert sorted(p.name for p in rel.iterdir()) == sorted(names), "자산 5개만 있다(옛 파일은 지워진다)"
        sums = (rel / "SHA256SUMS.txt").read_bytes()
        assert not sums.startswith(b"\xef\xbb\xbf") and b"\r" not in sums, "BOM 없는 UTF-8, LF"
        for n in names[:4]:
            assert _expected_hash(sums.decode(), n) == file_sha(rel / n), f"{n} 해시가 updater로 읽힌다"
        import zipfile
        assert {x.split("/")[0] for x in zipfile.ZipFile(rel / names[2]).namelist()} == {"beot"}, "windows zip 맨 위는 beot/ 1겹"
        (dist / "beot-setup-1.2.6.exe").unlink()
        try:
            build_exe.release_dir(dist / "beot", "1.2.6")
        except SystemExit as error:
            assert "beot-setup-1.2.6.exe" in str(error)
        else:
            raise AssertionError("설치 파일이 없으면 멈춰야 한다")
print("ALL PASS")
