"""프로젝트 토큰 저장소(설계 S17b-T). 프로젝트 토큰 · 프로젝트 주소 · 대리 열쇠를 tokens.json 1곳(store_path)에 둔다.
쓰기는 잠금 파일(_locked) 안에서 한다. 깨진 저장소에는 쓰지 않는다(다른 폴더의 항목을 지우지 않는다).
Windows는 DPAPI(이 Windows 사용자만 푼다)로 감싼다. Windows가 아니면 평문 + 0600(옛 env.sh와 같은 수준).
프로젝트 주소도 여기에 둔다: 대리가 에이전트가 고칠 수 있는 파일(room.json)의 주소로 토큰을 보내지 않게 한다."""
import base64
import contextlib
import hashlib
import json
import os
import re
import secrets
import time
from pathlib import Path

from . import paths


def _dpapi(data, protect):
    """Windows 사용자 암호화(DPAPI). 이 Windows 사용자만 풀 수 있다. Windows가 아니거나 실패하면 None."""
    try:
        import ctypes
        from ctypes import wintypes

        class Blob(ctypes.Structure):
            _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]
        buf = ctypes.create_string_buffer(data, len(data))
        src, out = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), Blob()
        fn = ctypes.windll.crypt32.CryptProtectData if protect else ctypes.windll.crypt32.CryptUnprotectData
        if not fn(ctypes.byref(src), None, None, None, None, 0, ctypes.byref(out)):
            return None
        res = ctypes.string_at(out.pbData, out.cbData)
        ctypes.windll.kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        ctypes.windll.kernel32.LocalFree(ctypes.cast(out.pbData, ctypes.c_void_p))
        return res
    except (AttributeError, OSError, ValueError):
        return None


def protect(data):
    return _dpapi(data, True)


def unprotect(data):
    return _dpapi(data, False)


def store_path():
    """~/Beot 밖에 둔다: ~/Beot는 Codex 샌드박스 사용자가 읽는다(결정 기록 ⑪-3)."""
    return paths.local_home() / "tokens.json"


def folder_id(dest):
    """join 폴더의 대리 경로 이름. 폴더 이름은 --dest로 겹칠 수 있어 전체 경로의 해시를 쓴다."""
    return hashlib.sha256(str(Path(dest).resolve()).lower().encode()).hexdigest()[:16]


URL_RE = re.compile(r"https?://[A-Za-z0-9.\[\]:-]+(/[A-Za-z0-9._~/-]*)?")  # 대리가 토큰을 보낼 주소의 꼴(사용자 정보 · 질의 · # 없음)


BUSY_TRIES, BUSY_WAIT = 5, 0.05


def retry_busy(fn, *a, **kw):
    """fn(*a, **kw). PermissionError면 짧게 다시 한다(Windows: 다른 프로세스가 os.replace로 바꾸는 순간의 파일). 끝내 안 되면 그 PermissionError."""
    for i in range(BUSY_TRIES):
        try:
            return fn(*a, **kw)
        except PermissionError:
            if i == BUSY_TRIES - 1:
                raise
            time.sleep(BUSY_WAIT)


def _read(strict=False):
    """저장소 내용. strict(쓰기 전)면 깨진 파일에 OSError: 다른 폴더의 항목을 지우지 않는다."""
    try:
        text = retry_busy(store_path().read_text, encoding="utf-8")  # 앱이 저장하는 순간에 도우미가 "키 없음"으로 멈추지 않게
    except FileNotFoundError:
        return {}
    except OSError:
        if strict:
            raise
        return {}
    try:
        d = json.loads(text)
        if not isinstance(d, dict):
            raise ValueError
        return d
    except ValueError:
        if strict:
            raise OSError(f"토큰 저장소가 깨졌다: {store_path()}. 파일을 옮긴 뒤 앱 설정의 [토큰 등록]으로 다시 등록한다") from None
        return {}


@contextlib.contextmanager
def file_lock(lock, wait=5.0, stale=10.0):
    """읽고-고치고-쓰기를 프로세스 사이에서 1번에 1개만(앱 옮기기 · join · 대리의 첫 비밀값 · 비용 누계). stale초 넘은 잠금은 죽은 것으로 본다."""
    lock = Path(lock)
    lock.parent.mkdir(parents=True, exist_ok=True)
    end = time.monotonic() + wait
    while True:
        try:
            os.close(os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            break
        except (FileExistsError, PermissionError):  # Windows: 막 지워진 .lock에 O_EXCL로 열면 PermissionError가 난다
            try:
                if time.time() - lock.stat().st_mtime > stale:
                    lock.unlink(missing_ok=True)
                    continue
            except OSError:
                pass
            if time.monotonic() > end:
                raise OSError(f"잠겨 있다: {lock.name}") from None
            time.sleep(0.05)
    try:
        yield
    finally:
        lock.unlink(missing_ok=True)


@contextlib.contextmanager
def _locked(wait=5.0):
    cm = file_lock(store_path().with_suffix(".lock"), wait=wait)
    try:
        cm.__enter__()
    except OSError as e:  # 사용자에게 보이는 옛 문구를 지킨다(본문의 OSError는 건드리지 않는다)
        if str(e).startswith("잠겨 있다"):
            raise OSError("토큰 저장소가 잠겨 있다") from None
        raise
    try:
        yield
    finally:
        cm.__exit__(None, None, None)


def _write(d):
    p = store_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(d), encoding="utf-8")
    tmp.chmod(0o600)
    os.replace(tmp, p)  # 대리가 읽는 중에 반쯤 쓴 파일을 보지 않게 한다


def _seal(text):
    blob = protect(text.encode()) if os.name == "nt" else text.encode()
    if blob is None:
        raise OSError("DPAPI로 토큰을 감싸지 못했다")
    return base64.b64encode(blob).decode()


def _open(text):
    try:
        raw = base64.b64decode(text)
    except (ValueError, TypeError):
        return None
    out = unprotect(raw) if os.name == "nt" else raw
    try:
        return out.decode() if out is not None else None
    except UnicodeDecodeError:  # 풀린 바이트가 글이 아니어도 "풀지 못함"(None)으로 맞춘다
        return None


def put(dest, room_url, token, key=None):
    """join 폴더 dest의 프로젝트 주소 · 프로젝트 토큰을 저장하고 대리 열쇠를 돌려준다(있던 열쇠는 그대로 쓴다: 이미 쓴 연결 파일이 계속 통한다)."""
    if not URL_RE.fullmatch(room_url or ""):
        raise OSError("프로젝트 주소 모양이 아니다")
    fid = folder_id(dest)
    with _locked():
        d = _read(strict=True)
        key = key or (_entry(d.get(fid)) or {}).get("key") or "bp_" + secrets.token_hex(16)
        # 프로젝트 주소도 감싼다: 평문이면 같은 사용자가 JSON 1줄을 고쳐 토큰을 다른 주소로 보내게 할 수 있다(보안 검토 Blocker)
        d[fid] = {"dest": str(Path(dest).resolve()), "blob": _seal(json.dumps({"room_url": room_url, "token": token, "key": key}))}
        _write(d)
    return key


def _entry(e):
    if not isinstance(e, dict):
        return None
    try:
        v = json.loads(_open(e.get("blob", "")) or "")
    except ValueError:
        return None
    if not isinstance(v, dict) or not all(isinstance(v.get(k), str) and v[k] for k in ("room_url", "token", "key")) or not URL_RE.fullmatch(v["room_url"]):
        return None
    return {"dest": e.get("dest"), "room_url": v["room_url"], "token": v["token"], "key": v["key"]}


def get(dest=None, fid=None):
    """{dest, room_url, token, key} 또는 None(없거나 풀지 못함)."""
    return _entry(_read().get(fid or folder_id(dest)))


def proxy_secret():
    """대리의 살아 있음 증명(health)에 쓰는 비밀값. 처음 부를 때 만든다."""
    def have(d):
        return _open((d.get("_proxy") or {}).get("secret", "")) if isinstance(d.get("_proxy"), dict) else None
    if s := have(_read()):
        return s
    with _locked():
        d = _read(strict=True)
        if not (s := have(d)):
            s = secrets.token_hex(32)
            d["_proxy"] = {"secret": _seal(s)}
            _write(d)
    return s


KEY_ENTRY = "_claude_key"  # `_`로 시작해 폴더 해시와 겹치지 않는다
_KEY_TYPES = {"key": str, "mode": str, "budget_usd": (int, float), "run_usd": (int, float), "reset_day": int}


def _key_value(e):
    """봉인 안의 dict(칸 5개의 타입이 맞을 때) 또는 None. bool은 숫자로 보지 않는다."""
    try:
        v = json.loads(_open(e.get("blob", "")) or "") if isinstance(e, dict) else None
    except ValueError:
        return None
    if not isinstance(v, dict) or not all(isinstance(v.get(k), t) and not isinstance(v.get(k), bool) for k, t in _KEY_TYPES.items()) or not v["key"]:
        return None
    return {k: v[k] for k in _KEY_TYPES}


def put_key(settings, key=None):
    """API 키 · 예산 설정(mode, budget_usd, run_usd, reset_day)을 한 봉인으로 저장한다. key=None이면 있던 키를 그대로 두고 설정만 바꾼다.
    입력 검사는 앱이 한다(저장소는 저장만). Windows가 아니면 평문 base64가 되므로 저장하지 않는다."""
    if os.name != "nt":
        raise OSError("API 키는 Windows에서만 저장한다")
    with _locked():
        d = _read(strict=True)
        if key is None:
            key = (_key_value(d.get(KEY_ENTRY)) or {}).get("key")
            if not key:
                raise OSError("저장한 API 키가 없다")
        d[KEY_ENTRY] = {"blob": _seal(json.dumps({**settings, "key": key}))}
        _write(d)


def get_key():
    """{key, mode, budget_usd, run_usd, reset_day} 또는 None(없음 · 풀지 못함 · 모양이 틀림)."""
    return _key_value(_read().get(KEY_ENTRY))


def key_saved():
    """항목이 있는가(풀지 않는다)."""
    return KEY_ENTRY in _read()


def drop_key():
    with _locked():
        d = _read(strict=True)
        if d.pop(KEY_ENTRY, None) is None:
            return False
        _write(d)
        return True


def drop(dest):
    with _locked():
        d = _read(strict=True)
        if d.pop(folder_id(dest), None) is not None:
            _write(d)
