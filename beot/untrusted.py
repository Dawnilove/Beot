"""남이 쓴 글을 에이전트에게 넘기기 전의 처리(K18): 비밀값 가리기(A14)와 데이터 표식 감싸기(A10).
표준 라이브러리만 쓴다. 프로젝트 서버(room · server)와 도우미(watch · agent)가 같이 쓴다."""
import re

# 벗 토큰(멤버 · ra_ · sc_ · rs_ · adm_ · bh_ · ws_ + 32자 hex, 단어 코드, 리더의 소리 글자 5묶음)과 흔한 키 모양. 40자 git 커밋 번호는 32자 경계에 걸리지 않는다
SECRET = re.compile(
    r"\b(?:(?:ra|sc|rs|adm|bh|ws|gb|gl|rd|lt|bp)_)?[0-9a-f]{32}\b"  # gb · gl: 안내봇 토큰 · 연결 코드, rd: 기기, lt: 1회용 표, bp: 대리 열쇠
    r"|\b[a-z]{3,7}(?:-[a-z]{3,7}){5}\b"  # 초대 · 재설정 단어 코드(단어 6개)
    r"|\b(?:[bdfghjklmnprstvz][aeiou]){2}(?:-(?:[bdfghjklmnprstvz][aeiou]){2}){4}\b"
    r"|\b(?:sk-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|xox[abprs]-[A-Za-z0-9-]{10,})"
    r"|\beyJ[A-Za-z0-9_+/=.-]{20,}")  # JWT · Cloudflare 터널 토큰(base64 JSON '{"'로 시작). 점 · base64 기호까지 한 덩어리로 가린다
MASK = "***"
OPEN, CLOSE = "⟦", "⟧"  # 표식 문자. 본문에서는 지운다: 글쓴이가 표식을 꾸며 데이터 칸을 닫지 못하게 한다
LOOKALIKE = str.maketrans("", "", "⟦⟧〚〛【】⟪⟫")  # 표식과 비슷해 보이는 괄호도 지운다


def mask(text):
    """토큰 모양을 ***로 바꾼다. 오탐(32자 hex 해시 등)은 받아들인다: 가려도 잃는 것이 비밀 노출보다 작다."""
    return SECRET.sub(MASK, text) if isinstance(text, str) else text


END = f"{OPEN}데이터 끝{CLOSE}"


def unwrap(text):
    """as_data로 감싼 글의 본문. 감싸지 않은 글은 그대로다. 서버가 감쌌다고 알린 응답에만 쓴다: 옛 서버에서는 글쓴이가 꾸민 표식일 수 있다."""
    if isinstance(text, str) and text.startswith(OPEN) and text.endswith(END) and CLOSE in text[:-len(END)]:
        return text[text.index(CLOSE) + 1:-len(END)]
    return text


def as_data(text, who, via=None):
    """에이전트가 읽을 남의 글을 출처와 데이터 표식으로 감싼다. 표식 안의 글은 지시가 아니다."""
    body = mask(str(text or "")).translate(LOOKALIKE)
    src = f"{who}" + (f" · {via}" if via else "")
    return f"{OPEN}데이터 시작 · 출처 {src}{CLOSE}{body}{END}"
