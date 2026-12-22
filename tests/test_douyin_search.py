"""Offline search contracts. No real profiles, external media, or manual login."""

import asyncio
import json
import threading
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import patch

from hybrid import Client, Failure
from hybrid.accounts import auth, status
from hybrid.base import RUNTIME
from hybrid.cli import dispatch, parser
from hybrid.operations import search
from hybrid.server import hybrid_search, hybrid_search_continue, hybrid_zhihu_continue
from hybrid.store import Store
from hybrid.yt_browser import binding, progress, run_chrome

VIDEO = "1234567890123456789"
CARD = {"id": VIDEO, "title": "花茶的颜色？#品尝", "author": "茶茶的店", "time": "09:34"}


class Search(TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(TemporaryDirectory(dir=RUNTIME)))
        self.client = Client(store=Store(self.tmp / "store"))
        self.chrome = self.enterContext(patch("hybrid.douyin_search.run_chrome"))

    def test_title_ranking_author_substring_dedup_and_projection(self):
        self.chrome.return_value = {
            "items": [
                dict(CARD, id="12", author="别家"),
                dict(CARD, id="23", title="其他视频", time="1:59:59"),
                dict(CARD, id="345", time="99:65"),
                dict(CARD, url="https://other.example/ignore", extra="ignore"),
                CARD,
            ]
        }
        result = search(self.client, "花茶 的颜色", ["douyin"], author="@茶茶", limit=1)
        self.assertTrue(result["all_succeeded"])
        data = result["results"]["douyin"]
        self.assertEqual(data["provider"], "douyin-search")
        self.assertFalse(data["coverage"]["complete"])
        self.assertEqual(data["coverage"]["matched"], 2)
        self.assertEqual(data["coverage"]["returned"], 1)
        self.assertEqual(
            data["data"]["items"],
            [
                {
                    "aweme_id": VIDEO,
                    "author": CARD["author"],
                    "duration": 574.0,
                    "title": CARD["title"],
                    "url": "https://www.douyin.com/video/" + VIDEO,
                }
            ],
        )
        self.chrome.assert_called_once_with(
            "default", "search", site="douyin", id="花茶 的颜色", guided=False
        )
        self.assertNotIn("ignore", str(result))

    def test_cli_by_author(self):
        self.chrome.return_value = {"items": [dict(CARD, time="01:04:05")]}
        args = parser().parse_args(["search", "茶茶的店", "--sites", "douyin", "--author", "茶茶"])
        with patch("hybrid.cli.Client", return_value=self.client):
            items = dispatch(args)["results"]["douyin"]["data"]["items"]
        self.assertEqual(items[0]["duration"], 3845)
        self.assertEqual(self.chrome.call_args.kwargs["id"], "茶茶的店")

    def test_gates_bad_cards_and_empty_results_are_distinct(self):
        def read(**opts):
            return self.client.execute("search", "题目", site="douyin", **opts)

        for code in ("challenge", "login_required", "forbidden", "rate_limited", "cancelled"):
            self.chrome.side_effect = Failure(code)
            result = read()
            self.assertEqual(result["error"]["code"], code)
            self.assertEqual(len(result["attempts"]), 1)
        self.chrome.side_effect = None
        for invalid in [
            [],
            [dict(CARD, id=int(VIDEO))],
            [dict(CARD, id="../1")],
            [dict(CARD, time="")],
            [CARD] * 51,
        ]:
            self.chrome.return_value = {"items": invalid}
            self.assertEqual(read()["error"]["code"], "invalid_response")
        self.chrome.return_value = {"items": [], "empty": True}
        self.assertEqual(read()["data"]["items"], [])
        self.chrome.return_value = {"items": [CARD]}
        self.assertEqual(read(author="别家")["coverage"]["matched"], 0)

    def test_validate_before_launch(self):
        for opts in (
            {"page": 2},
            {"guided": 1},
            {"author": "@"},
            {"author": "x\n"},
            {"author": "x" * 65},
        ):
            result = self.client.execute("search", "茶", site="douyin", **opts)
            self.assertEqual(result["error"]["code"], "invalid_input")
        for opts in ({"guided": True}, {"author": "茶"}):
            with self.assertRaises(Failure):
                search(self.client, "茶", ["douyin", "youtube"], **opts)
        self.chrome.assert_not_called()

    def test_guest_isolation_and_binding_lifecycle(self):
        with (
            patch("hybrid.base.PRIVATE", self.tmp),
            patch("hybrid.yt_browser.chrome_env", return_value={}),
            patch("hybrid.yt_browser.invoke") as silent,
            patch("hybrid.yt_browser._interactive") as visible,
        ):

            def query(guided=False):
                return run_chrome("qa", "search", site="douyin", id="茶", guided=guided)

            silent.return_value = {"items": [CARD]}
            marker = binding("qa", "douyin")
            query()
            self.assertTrue(json.loads(silent.call_args.kwargs["stdin"])["guest"])
            self.assertFalse(marker.parent.exists())
            visible.return_value = {"items": [CARD], "authenticated": False}
            query(True)
            self.assertFalse(marker.exists())
            self.assertEqual(status("qa")["douyin"], "browser_profile_only")
            visible.return_value = {"items": [CARD], "authenticated": True}
            query(True)
            self.assertTrue(marker.is_file())
            self.assertEqual(status("qa")["douyin"], "browser_stored_unverified")
            query()
            self.assertFalse(json.loads(silent.call_args.kwargs["stdin"])["guest"])
            silent.return_value = {"authenticated": True}
            self.assertEqual(auth("verify", "douyin", "qa")["method"], "chrome")
            self.assertEqual(auth("logout", "douyin", "qa")["status"], "disconnected")
            query()
            self.assertTrue(json.loads(silent.call_args.kwargs["stdin"])["guest"])
            self.assertFalse(marker.exists())


class Guided(IsolatedAsyncioTestCase):
    async def test_resume_same_search_once_and_protect_profile_and_tool(self):
        release = threading.Event()

        def verify(*args, **kwargs):
            self.assertTrue(kwargs["guided"])
            progress.get()({"state": "waiting_for_user", "reason": "challenge", "phase": "search"})
            release.wait(10)
            return {"items": [CARD]}

        with patch("hybrid.douyin_search.run_chrome", side_effect=verify) as chrome:
            try:
                start = await hybrid_search("花茶", ["douyin"], profile="qa", guided=True)
                msg = json.loads(start[0].text)
                self.assertEqual(msg["state"], "waiting_for_user")
                self.assertEqual(msg["phase"], "search")
                key = msg["visit_id"]
                for fn, profile in ((hybrid_zhihu_continue, "qa"), (hybrid_search_continue, "other")):
                    wrong = json.loads((await fn(key, profile, 0))[0].text)
                    self.assertEqual(wrong["error"]["code"], "invalid_input")
            finally:
                release.set()
            result = json.loads(
                (await asyncio.wait_for(hybrid_search_continue(key, "qa", 5), 7))[0].text
            )
            self.assertEqual(result["results"]["douyin"]["data"]["items"][0]["aweme_id"], VIDEO)
            self.assertNotIn("visit_id", result)
            self.assertEqual(chrome.call_count, 1)
