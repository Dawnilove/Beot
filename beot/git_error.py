"""git 클라이언트(github_client·local_client)와 프로젝트 규칙(room.py)이 함께 쓰는 오류."""

BRANCH_CHANGED = "제출 후 가지가 바뀌었다. 팀원이 다시 제출해야 한다"


class GitError(Exception):
    pass


class MergeConflict(GitError):
    """병합이 main과 충돌했다. files: 충돌한 파일(알 수 없으면 빈 목록)."""

    def __init__(self, msg, files=()):
        super().__init__(msg)
        self.files = list(files)
