"""A real stdio session, independent of user sign-ins."""

import asyncio
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from test_media import fixture

from hybrid.base import ROOT, RUNTIME, child_env


class Protocol(IsolatedAsyncioTestCase):
    async def test_stdio(self):
        env = child_env("unittest")
        server = StdioServerParameters(
            command=sys.executable, args=["-I", "-B", "-m", "hybrid", "mcp"], env=env, cwd=ROOT
        )
        with TemporaryDirectory(dir=RUNTIME) as tmp, open(Path(tmp) / "server.log", "w") as log:
            src = fixture(tmp)
            async with stdio_client(server, errlog=log) as streams:
                async with ClientSession(*streams) as c:
                    await c.initialize()
                    names = {tool.name for tool in (await c.list_tools()).tools}
                    self.assertTrue(
                        {
                            "hybrid_video_open",
                            "hybrid_video_frames",
                            "hybrid_storyboard",
                            "hybrid_zhihu_answer",
                            "hybrid_zhihu_answers",
                            "hybrid_zhihu_continue",
                            "hybrid_search",
                            "hybrid_search_continue",
                            "hybrid_comments",
                            "hybrid_info",
                            "hybrid_auth",
                            "hybrid_job",
                        }
                        <= names
                    )
                    self.assertFalse(any("cloud" in n or "post" in n for n in names))
                    capabilities = await c.call_tool("hybrid_capabilities", {})
                    routes = json.loads(capabilities.content[0].text)["routes"]
                    self.assertEqual(set(routes["douyin"]), {"search", "info", "frames", "storyboard"})
                    self.assertEqual(routes["douyin"]["search"], ["douyin-search"])
                    self.assertEqual(routes["douyin"]["frames"], ["douyin-public"])
                    invalid = await c.call_tool(
                        "hybrid_search",
                        {"query": "sample", "sites": ["douyin"], "page": 2, "author": "author"},
                    )
                    self.assertEqual(
                        json.loads(invalid.content[0].text)["results"]["douyin"]["error"]["code"],
                        "invalid_input",
                    )
                    rejected = await c.call_tool(
                        "hybrid_info",
                        {"source": "https://www.douyin.com/user/self?modal_id=1&modal_id=2"},
                    )
                    self.assertEqual(
                        json.loads(rejected.content[0].text)["error"]["code"], "invalid_input"
                    )
                    self.assertEqual(routes["zhihu"]["answers"], ["zhihu-api"])
                    for name, kwargs in [
                        (
                            "hybrid_zhihu_answer",
                            {"source": "https://www.zhihu.com/question/42", "guided": True},
                        ),
                        (
                            "hybrid_zhihu_answers",
                            {"source": "https://www.zhihu.com/question/42", "offset": -1},
                        ),
                        ("hybrid_zhihu_continue", {"visit_id": "missing", "wait_seconds": 0}),
                        ("hybrid_search_continue", {"visit_id": "missing", "wait_seconds": 0}),
                        ("hybrid_search", {"query": "sample", "sites": ["zhihu"], "guided": True}),
                    ]:
                        rejected = await c.call_tool(name, kwargs)
                        self.assertEqual(
                            json.loads(rejected.content[0].text)["error"]["code"], "invalid_input"
                        )
                    params = dict(source=src, profile="unittest")
                    info = await c.call_tool("hybrid_info", params)
                    self.assertFalse(info.isError)
                    self.assertEqual(json.loads(info.content[0].text)["data"]["height"], 180)
                    ret = await c.call_tool(
                        "hybrid_video_frames", dict(**params, at=["0.7", "1.1"], width=300)
                    )
                    self.assertFalse(ret.isError)
                    self.assertEqual([x.type for x in ret.content], ["text", "image", "image"])
                    self.assertEqual(json.loads(ret.content[0].text)["inline_images"], 2)
                    queued = await c.call_tool(
                        "hybrid_video_clip", dict(**params, start="0", end="1", background=True)
                    )
                    ident = json.loads(queued.content[0].text)["job_id"]
                    for _ in range(80):
                        out = await c.call_tool("hybrid_job", dict(job_id=ident, profile="unittest"))
                        status = json.loads(out.content[0].text)
                        if status.get("state") in {"done", "failed"}:
                            break
                        await asyncio.sleep(0.2)
                    self.assertEqual(status.get("state"), "done", status)
                    self.assertEqual(status["result"]["data"]["duration"], 1.0)
                    wrong = await c.call_tool("hybrid_job", dict(job_id=ident, profile="other"))
                    self.assertFalse(json.loads(wrong.content[0].text)["ok"])
