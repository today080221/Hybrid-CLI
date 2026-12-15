"""Offline tests. All browser and account interactions are simulated."""

import json
import tomllib
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from hybrid import Client, Failure, Request
from hybrid.accounts import auth, scope, youtube_data
from hybrid.base import RUNTIME
from hybrid.cli import dispatch, parser
from hybrid.media import Reader
from hybrid.onboard import launch_spec, register
from hybrid.store import Store
from hybrid.yt_browser import run_chrome

VIDEO = "https://youtu.be/abcdefghijk"


class Setup(TestCase):
    def setUp(self):
        RUNTIME.mkdir(exist_ok=True)
        tmp = TemporaryDirectory(dir=RUNTIME)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.file = self.root / "test config.toml"

    def test_preserve_and_repeat(self):
        old = '# 本地设置\r\n[mcp_servers.existing]\r\ncommand = "other"'.encode()
        self.file.write_bytes(old)
        spec = launch_spec() | {"cwd": 'Folder with spaces / 引号 " and \\ slash'}
        self.assertEqual(register(self.file, spec), "registered")
        data = self.file.read_bytes()
        self.assertTrue(data.startswith(old + b"\r\n[mcp_servers.hybrid]"))
        self.assertNotIn(b"\n", data.replace(b"\r\n", b""))
        entry = tomllib.loads(data.decode())["mcp_servers"]["hybrid"]
        self.assertEqual(entry["cwd"], spec["cwd"])
        self.assertEqual(register(self.file, spec), "already_registered")
        self.assertEqual(data, self.file.read_bytes())

    def test_can_create_and_refuse_other_checkout(self):
        dest = self.root / "new" / "config.toml"
        spec = launch_spec()
        self.assertEqual(register(dest, spec), "registered")
        old = dest.read_bytes()
        with self.assertRaises(ValueError):
            register(dest, spec | {"command": "another executable"})
        self.assertEqual(dest.read_bytes(), old)

    def test_conflicts_never_overwritten(self):
        for old in [b"[mcp_servers.hybrid]\nenabled=false\n", b"[invalid", b"mcp_servers = 1"]:
            self.file.write_bytes(old)
            with self.assertRaises(ValueError):
                register(self.file, launch_spec())
            self.assertEqual(self.file.read_bytes(), old)

    def test_guided_is_an_explicit_local_action(self):
        with patch("hybrid.login_ui.guided_login", return_value={"ok": True}) as mock:
            self.assertTrue(
                dispatch(parser().parse_args(["auth", "login", "youtube", "--guided"]))["ok"]
            )
            mock.assert_called_once_with("youtube", "default")
            for args in [
                ["status", "youtube"],
                ["verify", "bilibili"],
                ["login", "youtube", "--file", "bad"],
            ]:
                with self.assertRaises(Failure):
                    dispatch(parser().parse_args(["auth", *args, "--guided"]))

    def test_site_only_import(self):
        line = ".youtube.com\tTRUE\t/\tTRUE\t2300000000\tlocale\ten"
        self.file.write_text(line, encoding="utf8")
        self.assertIn(line.encode(), youtube_data(self.file))
        for suffix in ["youtube.com.invalid", "another.invalid", "x/youtube.com"]:
            self.file.write_text(line + "\n" + line.replace("youtube.com", suffix), encoding="utf8")
            with self.assertRaises(Failure):
                youtube_data(self.file)

    def test_session_scope_ignores_verification_timestamp(self):
        def stamp(t, issue):
            self.file.write_text(
                json.dumps({"created_at": issue, "account_marker": "sample", "verified_at": t}),
                encoding="utf8",
            )
            return scope("sample", "bilibili")

        with patch("hybrid.accounts.state", return_value=self.file):
            a = stamp(1, 2)
            self.assertEqual(a, stamp(100, 2))
            self.assertNotEqual(a, stamp(100, 3))

    def test_bili_authenticated_search_filters_private_fields(self):
        self.file.touch()
        with patch("hybrid.media.state", return_value=self.file), patch("hybrid.media.reader") as read:
            sample = {
                "authentication": {"authenticated": True, "account_marker": "private"},
                "items": [
                    {"title": "a", "url": "test-url", "uploader": "author", "duration_seconds": 3}
                ],
                "total_results": 1,
            }
            read.return_value = sample
            req = Request.make("search", "test", site="bilibili", profile="sample")
            out = Reader().run(req, None)
            self.assertEqual(out.data["items"][0]["author"], "author")
            self.assertNotIn("private", str(out))
            read.return_value = sample | {"authentication": None}
            with self.assertRaises(Failure):
                Reader().run(req, None)

    def test_browser_guard(self):
        with (
            patch("hybrid.yt_browser.browser_home", return_value=self.root),
            patch("hybrid.yt_browser.invoke") as call,
        ):
            for action in ["verify", "frames", "login", "unknown"]:
                with self.assertRaises(Failure):
                    run_chrome("sample", action)
            call.assert_not_called()

    def test_live_verify_filters_data(self):
        self.file.touch()
        with (
            patch("hybrid.accounts.state", return_value=self.file),
            patch("hybrid.accounts.reader") as read,
        ):
            read.return_value = {"authenticated": True, "account_marker": "private"}
            out = auth("verify", "bilibili", "sample")
            self.assertTrue(out["authenticated"])
            self.assertNotIn("private", str(out))
        with (
            patch("hybrid.accounts.connected", return_value=True),
            patch("hybrid.accounts.run_chrome") as call,
        ):
            call.return_value = {"authenticated": True, "something_else": "private"}
            self.assertEqual(auth("verify", "youtube", "sample")["method"], "chrome")
            call.return_value = {"authenticated": False}
            with self.assertRaises(Failure):
                auth("verify", "youtube", "sample")

    def test_chrome_frames_are_not_a_download(self):
        client = Client(store=Store(self.root))

        def capture(profile, op, **kw):
            self.assertEqual(op, "frames")
            self.assertEqual(profile, "isolated-test")
            (Path(kw["output"]) / "shot.jpg").write_bytes(b"sample")
            return {"frames": [{"file": "shot.jpg", "position": 1.1, "actual": 1.125}]}

        with (
            patch("hybrid.core.connected", return_value=True),
            patch("hybrid.yt_browser.run_chrome", side_effect=capture),
            patch("hybrid.download.YtDlp.run") as download,
        ):
            result = client.execute("frames", VIDEO, profile="isolated-test", at=["1.1"])
            self.assertTrue(result["ok"], result)
            self.assertEqual(result["data"]["frames"][0]["actual_time"], 1.125)
            self.assertNotIn("acquisition", result)
            self.assertFalse(result["coverage"]["complete"])
            download.assert_not_called()

    def test_login_errors_do_not_change_provider(self):
        client = Client(store=Store(self.root))
        with (
            patch("hybrid.core.connected", return_value=True),
            patch("hybrid.yt_browser.run_chrome", side_effect=Failure("challenge")),
            patch("hybrid.download.YtDlp.run") as download,
        ):
            result = client.execute("info", VIDEO, profile="isolated-test")
            self.assertEqual(result["error"]["code"], "challenge")
            download.assert_not_called()
