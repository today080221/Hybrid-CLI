"""Contract tests use fabricated transport responses, never a logged-in user."""

import json
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from hybrid.base import RUNTIME, Failure, classify
from hybrid.community import Quora, Zhihu
from hybrid.core import Client
from hybrid.download import YtDlp
from hybrid.model import Request
from hybrid.public import BiliPublic
from hybrid.store import Store


class Adapters(TestCase):
    def test_quora_top_answers_is_a_list_but_answers_is_a_count(self):
        with (
            patch("hybrid.community.state", return_value=Path(__file__)),
            patch("hybrid.community.invoke") as run,
        ):
            run.return_value = {
                "answers": 19,
                "question": "What is x?",
                "top_answers": [{"answer_id": "9", "text": "answer"}],
            }
            r = Quora().run(Request.make("read", "https://www.quora.com/What-is-x"), None)
            self.assertEqual(r.coverage["total"], 19)
            self.assertEqual(r.data["items"][0]["content"], "answer")
            self.assertIn("--read-only", run.call_args.args[0])
            run.return_value = {
                "questions": [{"question": "question", "question_url": "https://www.quora.com/example"}]
            }
            r = Quora().run(Request.make("search", "thing", site="quora"), None)
            self.assertTrue(r.data["items"][0]["url"].endswith("example"))

    def test_zhihu_existing_mcp(self):
        with (
            patch("hybrid.community.settings", return_value={"tools": {"zhihu_mcp_script": __file__}}),
            patch("hybrid.community.invoke") as run,
        ):
            run.return_value = {
                "content": [{"type": "text", "text": json.dumps([{"title": "title", "url": "link"}])}]
            }
            r = Zhihu().run(Request.make("search", "example", site="zhihu"), None)
            self.assertEqual(r.data["items"][0]["title"], "title")
            self.assertIn("zhihu_search", run.call_args.args[0])

    def test_bili_parts_and_comments(self):
        adapter = BiliPublic()
        fixture = {
            "aid": 123,
            "owner": {"name": "author"},
            "title": "test",
            "pages": [{"duration": 5}, {"duration": 8}],
        }
        with patch.object(adapter, "get", return_value=fixture):
            info = adapter.run(Request.make("info", "BV1ab1234567?p=2"), None)
            self.assertEqual(info.data["duration"], 8)
            with self.assertRaises(Failure):
                adapter.run(Request.make("info", "BV1ab1234567?p=3"), None)
        with patch.object(
            adapter,
            "get",
            side_effect=[fixture, {"replies": [{"rpid": 42, "content": {"message": "hello"}}]}],
        ):
            out = adapter.run(Request.make("comments", "BV1ab1234567"), None)
            self.assertFalse(out.coverage["complete"])
            self.assertEqual(out.data["items"][0]["content"], "hello")

    def test_no_provider_diagnostics_in_result(self):
        for msg in ("HTTP Error 403", "please sign in", "Captcha required", "429 Too Many Requests"):
            error = classify(msg + " sensitive-string")
            self.assertNotIn("sensitive-string", error.message)
            self.assertIn(error.code, ("forbidden", "login_required", "challenge", "rate_limited"))

    def test_caption_languages_do_not_trigger_asr(self):
        adapter = YtDlp()
        with patch.object(
            adapter, "call", return_value={"subtitles": {}, "automatic_captions": {}}
        ) as call:
            with self.assertRaises(Failure) as e:
                adapter.run(Request.make("subtitles", "BV1ab1234567"), None)
            self.assertEqual(e.exception.code, "no_subtitles")
            self.assertEqual(call.call_count, 1)

    def test_cache_reuse_for_remote_and_derived_operations(self):
        class Fake:
            name = "fake"
            capabilities = {("youtube", "download"), ("local", "frames")}
            calls = 0

            def run(self, r, d):
                from hybrid.model import Result

                if r.operation == "download":
                    self.calls += 1
                    target = d / "video.mp4"
                    target.write_bytes(b"offline fixture")
                    return Result({"path": str(target)})
                (d / "frame.jpg").write_bytes(b"offline")
                return Result({"frames": []})

        fake = Fake()
        RUNTIME.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=RUNTIME) as tmp:
            client = Client(
                [fake], {"youtube": {"download": ["fake"]}, "local": {"frames": ["fake"]}}, Store(tmp)
            )
            video = "https://youtu.be/abcdefghijk"
            self.assertTrue(client.execute("download", video, video_only=True)["ok"])
            res = client.execute("frames", video, at=["1"])
            self.assertTrue(res["acquisition"]["cached"])
            self.assertEqual(fake.calls, 1)
