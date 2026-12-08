"""토큰 저장소(설계 S17b-T T-1): 넣고 읽기 · 열쇠 유지 · 깨진 값 · load_local 순서. 실행: python test_secret_store.py"""
import _path  # noqa: F401
import json
import os
import tempfile
from pathlib import Path

from beot import join, secret_store

dest = Path(tempfile.mkdtemp()) / "proj"
(dest / ".git" / "beot").mkdir(parents=True)
assert secret_store.get(dest) is None
key = secret_store.put(dest, "https://r.example", "R" * 32)
assert key.startswith("bp_") and len(key) == 35
got = secret_store.get(dest)
assert got["token"] == "R" * 32 and got["key"] == key and got["room_url"] == "https://r.example"
assert secret_store.put(dest, "https://r.example", "S" * 32) == key, "토큰을 바꿔도 대리 열쇠는 그대로다"
raw = secret_store.store_path().read_text(encoding="utf-8")
assert os.name != "nt" or "S" * 32 not in raw, "Windows는 평문으로 두지 않는다"
assert secret_store.get(fid=secret_store.folder_id(dest))["token"] == "S" * 32

assert "r.example" not in raw or os.name != "nt", "프로젝트 주소도 감싼다(평문이면 고쳐서 토큰을 다른 곳에 보내게 한다)"
try:
    secret_store.put(dest, "https://u:p@evil.example/?x#y", "S" * 32)
    raise AssertionError("올바르지 않은 프로젝트 주소는 받지 않는다")
except OSError:
    pass

# 깨진 값은 None(예외 없음)
d = json.loads(raw)
d[secret_store.folder_id(dest)]["blob"] = "!!!"
secret_store.store_path().write_text(json.dumps(d), encoding="utf-8")
assert secret_store.get(dest) is None

# 깨진 저장소에는 쓰지 않는다(다른 폴더 항목을 지우지 않는다)
secret_store.store_path().write_text("{깨짐", encoding="utf-8")
try:
    secret_store.put(dest, "https://r.example", "S" * 32)
    raise AssertionError("깨진 저장소에 쓰면 안 된다")
except OSError as e:
    assert "깨졌다" in str(e)
assert secret_store.store_path().read_text(encoding="utf-8") == "{깨짐" and not secret_store.store_path().with_suffix(".lock").exists()
secret_store.store_path().write_text(json.dumps(d), encoding="utf-8")

# load_local: 저장소가 먼저(프로젝트 주소도 저장소 값), 없으면 env.sh(옛 폴더)
tdir = dest / ".git" / "beot"
(tdir / "room.json").write_text(json.dumps({"room_url": "https://evil.example", "name": "bob"}), encoding="utf-8")
(tdir / "env.sh").write_text("export ROOM_TOKEN='" + "E" * 32 + "'\n", encoding="utf-8")
assert join.load_local(dest)[1] == "E" * 32, "저장소 값이 깨졌으면 옛 env.sh"
secret_store.put(dest, "https://r.example", "T" * 32)
info, tok = join.load_local(dest)
assert tok == "T" * 32 and info["room_url"] == "https://r.example", "room.json의 주소를 믿지 않는다"
secret_store.drop(dest)
assert join.load_local(dest)[1] == "E" * 32
(tdir / "env.sh").write_text("export ROOM_TOKEN='bp_" + "a" * 32 + "'\n", encoding="utf-8")
try:
    join.load_local(dest)
    raise AssertionError("대리 열쇠를 프로젝트 토큰으로 쓰면 안 된다")
except SystemExit as e:
    assert "토큰 등록" in str(e)
assert len(secret_store.proxy_secret()) == 64 and secret_store.proxy_secret() == secret_store.proxy_secret()
# ---- 키 함수(설계 52-a 3.3 · T-S1~S6). 키는 모두 가짜다 ----
import time
import types

FAKE_KEYS = ("sk-ant-api03-" + "x" * 40, "sk-ant-usr-" + "y" * 40)
SETTINGS = {"mode": "key", "budget_usd": 180.0, "run_usd": 1.0, "reset_day": 1}
SP = secret_store.store_path()


def raises(fn, *a, text=""):
    try:
        fn(*a)
    except OSError as e:
        assert text in str(e), str(e)
        return str(e)
    raise AssertionError("OSError가 나야 한다")


# T-S1: 비 Windows는 저장하지 않는다(평문 base64로 쓰지 않는다). os 모듈 자체를 바꾸면 pathlib이 깨져 이 모듈의 os만 바꾼다
SP.write_text("{}", encoding="utf-8")
real_os = secret_store.os
secret_store.os = types.SimpleNamespace(name="posix")
try:
    msg = raises(secret_store.put_key, SETTINGS, FAKE_KEYS[0], text="API 키는 Windows에서만 저장한다")
finally:
    secret_store.os = real_os
assert FAKE_KEYS[0] not in msg and SP.read_text(encoding="utf-8") == "{}", "비 Windows 거부는 파일을 건드리지 않고 문구에 키가 없다"

if os.name == "nt":
    assert not secret_store.key_saved() and secret_store.get_key() is None
    for fk in FAKE_KEYS:  # 두 키 모양 모두
        secret_store.put_key(SETTINGS, fk)
        assert secret_store.get_key() == {"key": fk, **SETTINGS} and secret_store.key_saved()
        raw = SP.read_text(encoding="utf-8")
        assert fk not in raw and fk[-8:] not in raw and "budget_usd" not in raw and "180.0" not in raw, "디스크에는 봉인(blob)만 있다"
        assert fk not in repr(secret_store.get_key().get("mode")) and not SP.with_suffix(".lock").exists()
    assert set(json.loads(raw)["_claude_key"]) == {"blob"}, "봉인 말고 다른 칸이 없다"

    # T-S2: 없음 · 깨짐 · UTF-8 아님 · 칸 타입이 틀림 → 모두 None, 예외 없음
    SP.write_text("{}", encoding="utf-8")
    assert secret_store.get_key() is None and not secret_store.key_saved()
    secret_store.put_key(SETTINGS, FAKE_KEYS[0])
    d = json.loads(SP.read_text(encoding="utf-8"))
    good = d["_claude_key"]["blob"]
    d["_claude_key"]["blob"] = "!!!"
    SP.write_text(json.dumps(d), encoding="utf-8")
    assert secret_store.get_key() is None and secret_store.key_saved()
    d["_claude_key"]["blob"] = good
    SP.write_text(json.dumps(d), encoding="utf-8")
    real_unprotect = secret_store.unprotect
    try:
        secret_store.unprotect = lambda b: b"\xff"
        assert secret_store.get_key() is None and secret_store.key_saved(), "UTF-8이 아니어도 예외 없이 None"
        assert secret_store.get(dest) is None, "get도 같이 좋아진다"
        for bad in ({**SETTINGS, "key": FAKE_KEYS[0], "budget_usd": "abc"}, {**SETTINGS, "key": FAKE_KEYS[0], "reset_day": True},
                    {**SETTINGS, "key": FAKE_KEYS[0], "run_usd": True}, {**SETTINGS, "key": ""}, [1]):
            secret_store.unprotect = lambda b, bad=bad: json.dumps(bad).encode()
            assert secret_store.get_key() is None, bad
    finally:
        secret_store.unprotect = real_unprotect
    assert secret_store.get_key()["key"] == FAKE_KEYS[0]

    # T-S3: drop_key는 그 항목만 지운다
    secret_store.put(dest, "https://r.example", "T" * 32)
    secret_store.proxy_secret()
    before = json.loads(SP.read_text(encoding="utf-8"))
    assert secret_store.drop_key() is True and not secret_store.key_saved()
    after = json.loads(SP.read_text(encoding="utf-8"))
    assert after == {k: v for k, v in before.items() if k != "_claude_key"} and "_proxy" in after and secret_store.folder_id(dest) in after
    assert secret_store.drop_key() is False, "없으면 False"

    # T-S4: key=None은 있던 키를 그대로 두고 설정만 바꾼다
    raises(secret_store.put_key, SETTINGS, text="저장한 API 키가 없다")
    secret_store.put_key(SETTINGS, FAKE_KEYS[1])
    secret_store.put_key({**SETTINGS, "mode": "sub", "budget_usd": 50.0})
    assert secret_store.get_key() == {"key": FAKE_KEYS[1], **SETTINGS, "mode": "sub", "budget_usd": 50.0}
    d = json.loads(SP.read_text(encoding="utf-8"))
    d["_claude_key"]["blob"] = "!!!"
    SP.write_text(json.dumps(d), encoding="utf-8")
    raises(secret_store.put_key, SETTINGS, text="저장한 API 키가 없다")  # 풀지 못해도 같다

    # T-S5: 깨진 tokens.json에는 쓰지 않는다
    SP.write_text("{깨짐", encoding="utf-8")
    msg = raises(secret_store.put_key, SETTINGS, FAKE_KEYS[0], text="깨졌다")
    assert FAKE_KEYS[0] not in msg and SP.read_text(encoding="utf-8") == "{깨짐" and not SP.with_suffix(".lock").exists()

# T-S6: file_lock — 죽은 잠금(10초 넘음)은 대기 안에 풀리고, 살아 있는 잠금은 wait 뒤 OSError
lock = Path(tempfile.mkdtemp()) / "x.lock"
lock.write_text("", encoding="utf-8")
os.utime(lock, (time.time() - 11, time.time() - 11))
with secret_store.file_lock(lock, wait=1.0):
    assert lock.exists() and time.time() - lock.stat().st_mtime < 5, "죽은 잠금을 지우고 새로 잡는다"
assert not lock.exists(), "나가면 풀린다"
lock.write_text("", encoding="utf-8")
t0 = time.monotonic()
raises(lambda: secret_store.file_lock(lock, wait=0.3).__enter__(), text="잠겨 있다")
assert 0.25 <= time.monotonic() - t0 < 3 and lock.exists(), "살아 있는 잠금은 지우지 않는다"
os.utime(lock, (time.time() - 3, time.time() - 3))
with secret_store.file_lock(lock, wait=0.3, stale=2.0):
    pass  # stale 인수: 3초 된 잠금도 stale=2면 죽은 것

# Windows: 다른 스레드가 막 지운 .lock에 O_EXCL로 열면 FileExistsError가 아니라 PermissionError가 난다 → 재시도해 잠금을 얻는다
real_open, calls = os.open, []


def flaky_open(p, flags, *a, **k):
    calls.append(p)
    if len(calls) == 1:
        raise PermissionError(13, "Permission denied")
    return real_open(p, flags, *a, **k)


os.open = flaky_open
try:
    with secret_store.file_lock(lock.with_name("perm.lock"), wait=2.0):
        pass
finally:
    os.open = real_open
assert len(calls) == 2, "PermissionError 뒤 재시도해 잠금을 얻는다"

# 토큰 저장소의 잠금 실패 문구는 옛 그대로다(사용자에게 보이는 글)
SP.with_suffix(".lock").write_text("", encoding="utf-8")
raises(lambda: secret_store._locked(wait=0.2).__enter__(), text="토큰 저장소가 잠겨 있다")
SP.with_suffix(".lock").unlink()

# Windows 경쟁(검토 52-a 🟢4): 앱이 저장하는 순간(os.replace) 읽으면 PermissionError. 짧게 다시 읽는다
SP.write_text("{}", encoding="utf-8")
secret_store.put(dest, "https://r.example", "W" * 32)
real_read_text, left = Path.read_text, [0]


def busy_read_text(self, *a, **k):
    if self == SP and left[0] > 0:
        left[0] -= 1
        raise PermissionError(13, "다른 프로세스가 사용 중")
    return real_read_text(self, *a, **k)


Path.read_text = busy_read_text
try:
    left[0] = 2
    assert (secret_store.get(dest) or {}).get("token") == "W" * 32, "재시도 안에 풀리면 정상 값(키 없음으로 보지 않는다)"
    left[0] = 10 ** 6
    assert secret_store.get(dest) is None, "계속 실패하면 지금 동작 그대로({} → None)"
    raw = real_read_text(SP, encoding="utf-8")
    raises(secret_store.put, dest, "https://r.example", "V" * 32)
    assert real_read_text(SP, encoding="utf-8") == raw, "strict 읽기: 읽지 못한 저장소에는 쓰지 않는다"
finally:
    Path.read_text = real_read_text

print("OK test_secret_store")
