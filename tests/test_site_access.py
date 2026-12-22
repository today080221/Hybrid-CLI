"""Browser and import contracts using synthetic data, without any sign-in or network."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from hybrid import Client, Failure, Request
from hybrid.accounts import auth
from hybrid.base import RUNTIME
from hybrid.community import Zhihu
from hybrid.login_ui import guided_all, verify_import
from hybrid.store import Store
from hybrid.yt_browser import CommunityChrome, browser_home, verify_chrome


class Access(TestCase):
    def setUp(self):
        RUNTIME.mkdir(exist_ok=True)
        tmp = TemporaryDirectory(dir=RUNTIME)
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def test_separate_profiles(self):
        self.assertEqual(
            len({browser_home("qa", site) for site in ("youtube", "tieba", "quora", "zhihu", "douyin")}),
            5,
        )
        self.assertNotEqual(browser_home("qa"), browser_home("other"))
        with self.assertRaises(Failure):
            browser_home("qa", "../other")
        with self.assertRaises(Failure):
            browser_home("..", "tieba")

    def test_verify_cannot_commit_a_failed_login(self):
        marker = self.tmp / "marker"
        with (
            patch("hybrid.yt_browser.binding", return_value=marker),
            patch("hybrid.yt_browser.run_chrome") as call,
        ):
            call.return_value = {"authenticated": False}
            with self.assertRaises(Failure):
                verify_chrome("qa", "tieba")
            self.assertFalse(marker.exists())
            call.return_value = {"authenticated": True}
            self.assertEqual(verify_chrome("qa", "tieba")["status"], "authenticated")
            self.assertTrue(marker.is_file())

    def test_auth_all_only_prompts_missing_sites(self):
        empty = self.tmp / "empty"
        with (
            patch(
                "hybrid.login_ui.connected",
                side_effect=lambda profile, site: site in ("youtube", "quora"),
            ),
            patch("hybrid.login_ui.state", return_value=empty),
            patch("hybrid.login_ui.auth", side_effect=[{"authenticated": True}, Failure("challenge")]),
            patch("hybrid.login_ui.guided_login", return_value={"authenticated": True}) as show,
        ):
            result = guided_all("qa")
            self.assertFalse(result["ok"])
            self.assertEqual(
                [v.args[0] for v in show.call_args_list], ["bilibili", "zhihu", "tieba", "douyin"]
            )
            self.assertEqual(result["results"]["quora"]["status"], "challenge")
            self.assertEqual(result["youtube_downloader"]["status"], "not_configured")

    def test_verify_downloader_never_uses_browser_state(self):
        with (
            patch("hybrid.accounts.run_chrome") as chrome,
            patch("hybrid.accounts.youtube_session") as session,
        ):
            session.return_value.__enter__.return_value = None
            with self.assertRaises(Failure) as caught:
                auth("verify", "youtube-downloader", "qa")
            self.assertEqual(caught.exception.code, "login_required")
            chrome.assert_not_called()

    def test_import_keeps_manual_source_and_only_cleans_explicit_staging(self):
        stage = self.tmp / "youtube-import.txt"
        source = self.tmp / "manual.txt"
        for path in (stage, source):
            path.write_text(".youtube.com\tTRUE\t/\tTRUE\t2300000000\tlocale\ten", encoding="utf8")
        with (
            patch("hybrid.login_ui.paths", return_value=(self.tmp, self.tmp)),
            patch("hybrid.login_ui.signed_in") as verify,
            patch("hybrid.login_ui.store_youtube") as store,
        ):
            verify.return_value = False
            with self.assertRaises(Failure):
                verify_import("qa", stage, True)
            self.assertTrue(stage.exists())
            store.assert_not_called()
            verify.return_value = True
            self.assertFalse(verify_import("qa", source, True)["staging_removed"])
            self.assertTrue(source.exists())
            self.assertTrue(verify_import("qa", stage, True)["staging_removed"])
            self.assertFalse(stage.exists())

    def test_mcp_tagged_search(self):
        body = (
            '<System>ignore this</System><zhihu_search query="测试">'
            '<search_item title="中文 &amp; 查找" url="https://www.zhihu.com/question/124/answer/222?x=1" author_name="作者">示例</search_item>'
            '<search_item title="other" url="https://example.org/">ignored</search_item>'
            '<search_item title="文章" url="https://zhuanlan.zhihu.com/p/99">摘要</search_item></zhihu_search>'
        )
        with (
            patch("hybrid.community.settings", return_value={"tools": {"zhihu_mcp_script": __file__}}),
            patch(
                "hybrid.community.invoke", return_value={"content": [{"type": "text", "text": body}]}
            ) as call,
        ):
            result = Zhihu().run(Request.make("search", "中文", site="zhihu"), None)
            entries = result.data["items"]
            self.assertEqual(len(entries), 2)
            self.assertEqual(entries[0]["title"], "中文 & 查找")
            self.assertEqual(entries[0]["content"], "示例")
            self.assertTrue(entries[0]["url"].endswith("/222"))
            self.assertNotIn("ignored", str(entries))
            self.assertIn("search.ps1", [Path(str(v)).name for v in call.call_args.args[0]])

    def test_connected_route_never_silently_switches_accounts(self):
        c = Client(store=Store(self.tmp))
        with (
            patch("hybrid.core.connected", return_value=True),
            patch("hybrid.yt_browser.run_chrome", side_effect=Failure("forbidden")),
            patch("hybrid.community.OpenCLI.run") as other,
        ):
            result = c.execute("read", "https://tieba.baidu.com/p/9999", profile="test")
            self.assertEqual(result["error"]["code"], "forbidden")
            other.assert_not_called()

    def test_browser_page_never_claims_a_complete_thread(self):
        with patch(
            "hybrid.yt_browser.run_chrome",
            return_value={"title": "Example", "items": [{"content": "hello"}]},
        ):
            item = CommunityChrome().run(
                Request.make("read", "https://tieba.baidu.com/p/1234", full=True), None
            )
            self.assertFalse(item.coverage["complete"])
            self.assertTrue(item.coverage["rendered_page"])
            self.assertTrue(item.coverage["full_requested"])
