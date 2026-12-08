"""시험 도우미: 사람 세션의 행위자를 얻는다(설계 M0a 2.5). 무인 도우미(beot agent)와 다르다."""


def human(room, name, pw="human-test-pw", token=False):
    """name의 비밀번호가 없으면 시험용 값으로 정하고 로그인한다. 사람 세션 행위자(via="session")를 돌려준다.
    비밀번호를 새로 정하면 그 멤버의 세션이 모두 지워진다. token=True면 (행위자, 사람 세션 토큰)을 돌려준다."""
    owner = {"name": name, "role": "owner", "via": "admin"}  # members_list는 행위자를 보지 않는다
    if not next(m for m in room.members_list(owner) if m["name"] == name)["has_password"]:
        room.admin_set_password(name, pw)
    tok = room.login(name, pw)["token"]
    actor = room.auth(tok)
    return (actor, tok) if token else actor
