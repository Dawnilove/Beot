"""벤더 중립 확인: 특정 회사 CLI 없이 표준 MCP 클라이언트 라이브러리로 프로젝트 서버에 붙는다.
필요 환경 변수: ROOM_URL(예: http://127.0.0.1:8765/mcp), ROOM_TOKEN
"""
import _path  # noqa: F401  (루트를 import 경로에 넣는다)
import asyncio
import os

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client


async def main():
    headers = {"Authorization": f"Bearer {os.environ['ROOM_TOKEN']}"}
    async with streamablehttp_client(os.environ["ROOM_URL"], headers=headers) as (read, write, _):
        async with ClientSession(read, write) as s:
            await s.initialize()
            names = [t.name for t in (await s.list_tools()).tools]
            mine = await s.call_tool("my_tasks", {})
            assert not mine.isError  # 배정된 일이 없으면 내용이 비어 있다
            print(f"OK: 도구 {len(names)}개, my_tasks 호출 성공(내용 {len(mine.content)}건)")
            assert {"my_tasks", "task_claim", "task_submit", "task_note"} <= set(names)
            bad = await s.call_tool("review_decide", {"task_id": 1, "approve": True})
            assert bad.isError, "팀원이 리더 동작을 하면 거부돼야 한다"
            print("OK: 권한 없는 동작은 오류로 돌아온다 ->", bad.content[0].text[:50])


asyncio.run(main())
