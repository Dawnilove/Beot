"""beot file: 에이전트가 셸에서 프로젝트의 파일을 올리고 내려받는다. 큰 파일·이미지는 모델 대화를 거치지 않는다.
토큰은 작업 폴더의 접속 정보에서 읽고 명령줄·출력에 내지 않는다. 표준 라이브러리만 쓴다.

  beot file ls
  beot file put <내 파일> [--as 문서함/내이름/경로]
  beot file get <프로젝트 경로> [--to 내 경로]
  beot file rm <프로젝트 경로>
"""
import argparse
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from beot import join

MAX = 50 * 1024 * 1024  # 서버(/api/files)와 같은 한도. 읽기 전에 막는다
DOCBOX = "문서함"


def call(info, token, method, path=None, data=None, endpoint="/api/files"):
    """프로젝트 서버에 요청 한 번. 응답 바이트를 돌려준다. 서버 오류 문장은 RuntimeError로 올린다."""
    q = "?" + urllib.parse.urlencode({"path": path}) if path else ""
    req = urllib.request.Request(info["room_url"].rstrip("/") + endpoint + q, data=data, method=method,
                                 headers={"Authorization": f"Bearer {token}", "User-Agent": join.UA})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=120) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read()).get("error", "")
        except ValueError:
            msg = ""
        raise RuntimeError(msg or f"프로젝트 서버 오류 {e.code}") from None
    except OSError as e:
        raise RuntimeError(f"프로젝트 서버에 연결하지 못했다: {e}") from None


def run(dest, a, out=print):
    info, token = join.load_local(dest)
    if a.cmd == "ls":
        for f in json.loads(call(info, token, "GET"))["files"]:
            out(f"{f['size']:>10}  {f['path']}")
    elif a.cmd == "put":
        src = Path(a.src)
        if not src.is_file():
            raise RuntimeError(f"올릴 파일이 없다: {a.src}. 파일 경로를 확인한다")
        if src.stat().st_size > MAX:
            raise RuntimeError("파일 하나는 50MB 이하여야 한다")
        rel = a.to or f"{DOCBOX}/{info['name']}/{src.name}"
        r = json.loads(call(info, token, "POST", rel, src.read_bytes()))
        out(f"올렸다: {r['saved']} ({r['size']}바이트)")
    elif a.cmd == "get":
        dst = Path(a.to or Path(a.src).name)
        if ".git" in (q.lower() for q in dst.resolve().parts):  # 무인 에이전트가 git 훅을 써서 허용 밖 명령을 실행하지 못하게 한다(M0b 검토)
            raise RuntimeError(".git 폴더 안에는 저장하지 않는다")
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(call(info, token, "GET", a.src, endpoint="/api/files/raw"))
        out(f"받았다: {dst}")
    else:
        out(f"지웠다: {json.loads(call(info, token, 'DELETE', a.src))['deleted']}")
    return 0


def main(argv):
    ap = argparse.ArgumentParser(prog="beot file", description="프로젝트의 파일을 올리고 내려받는다")
    ap.add_argument("--room", "--project", help="프로젝트 이름 또는 join으로 만든 작업 폴더 경로를 지정한다(없으면 들어온 프로젝트를 찾는다)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("ls", help="프로젝트 main의 파일 목록을 보여 준다")
    p = sub.add_parser("put", help="내 파일을 올린다(기본 위치: 문서함/내이름/파일이름)")
    p.add_argument("src")
    p.add_argument("--as", dest="to", help="프로젝트 안의 경로를 지정한다")
    p = sub.add_parser("get", help="프로젝트 파일을 내려받는다", allow_abbrev=False)  # --t 같은 줄임은 무인 실행의 거부 패턴(--to)을 피한다
    p.add_argument("src", help="프로젝트 안의 경로를 지정한다")
    p.add_argument("--to", help="저장할 내 경로를 지정한다(기본: 현재 폴더에 파일 이름으로)")
    p = sub.add_parser("rm", help="프로젝트 파일을 지운다")
    p.add_argument("src", help="프로젝트 안의 경로를 지정한다")
    a = ap.parse_args(argv)
    dest = (Path(a.room) if a.room and Path(a.room).exists() else join.beot_home() / a.room) if a.room else join.find_dest()
    try:
        return run(dest.resolve(), a)
    except RuntimeError as e:
        print(f"오류: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
