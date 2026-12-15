import json
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from hybrid import Client, Failure, Request, Result
from hybrid.base import RUNTIME, child_env, clean
from hybrid.community import OpenCLI, thread
from hybrid.model import resolve, seconds
from hybrid.store import Store

URL = "https://tieba.baidu.com/p/12345678"


class Standin:
    capabilities = {("tieba", "read")}

    def __init__(self, name, error=None):
        self.name = name
        self.calls = 0
        self.error = error

    def run(self, r, directory):
        self.calls += 1
        if self.error:
            raise Failure(self.error)
        return Result({"items": [{"floor": 1, "content": "hello"}]})


class Contracts(TestCase):
    def setUp(self):
        RUNTIME.mkdir(exist_ok=True)
        tmp = TemporaryDirectory(dir=RUNTIME)
        self.addCleanup(tmp.cleanup)
        self.store = Store(tmp.name)

    def router(self, *providers):
        return Client(list(providers), {"tieba": {"read": [p.name for p in providers]}}, self.store)

    def test_identical_contract_after_swap(self):
        a, b = Standin("old"), Standin("new")
        first = self.router(a, b).execute("read", URL)
        second = self.router(b, a).execute("read", URL)
        self.assertEqual(first.pop("provider"), "old")
        self.assertEqual(second.pop("provider"), "new")
        self.assertEqual(first, second)

    def test_fallback_and_explicit_pin(self):
        a, b = Standin("a", "not_installed"), Standin("b")
        client = self.router(a, b)
        result = client.execute("read", URL)
        self.assertEqual(result["provider"], "b")
        self.assertEqual(result["attempts"][0]["error"], "not_installed")
        self.assertFalse(client.execute("read", URL, provider="a")["ok"])
        self.assertFalse(client.execute("read", URL, provider="bogus")["ok"])
        self.assertEqual(b.calls, 1)

    def test_never_fall_through_account_or_platform_errors(self):
        for code in (
            "login_required",
            "challenge",
            "rate_limited",
            "forbidden",
            "interaction_required",
            "timeout",
        ):
            b = Standin("b")
            result = self.router(Standin("a", code), b).execute("read", URL)
            self.assertEqual(result["error"]["code"], code)
            self.assertEqual(b.calls, 0)

    def test_unsafe_provider_or_route(self):
        with self.assertRaises(Failure):
            Client([Standin("a")], {"tieba": {"login": ["a"]}}, self.store)
        with self.assertRaises(Failure):
            self.router(Standin("a"), Standin("a"))

    def test_tieba_sample_is_not_complete(self):
        raw = {
            "source": "complete",
            "totalFloors": 3000,
            "floors": [{"index": 5, "text": "abc", "truncated": False}],
        }
        self.assertFalse(thread(raw, True).coverage["complete"])
        self.assertEqual(thread(raw).coverage["mode"], "sampled")
        raw["totalFloors"] = 1
        self.assertTrue(thread(raw).coverage["complete"])
        raw["floors"][0]["replyCount"] = 12
        self.assertFalse(thread(raw).coverage["complete"])

    def test_tieba_adapter_schema(self):
        a = thread({"totalFloors": 2, "source": "partial", "floors": [dict(index=5, text="content")]})
        with (
            patch("hybrid.community.alias", return_value="sandbox"),
            patch("hybrid.community.Path.is_file", return_value=True),
            patch("hybrid.community.invoke", return_value=[dict(floor=5, content="content")]),
        ):
            b = OpenCLI().run(Request.make("read", URL), None)
        self.assertEqual(a.data.keys(), b.data.keys())
        self.assertEqual(a.data["items"][0].keys(), b.data["items"][0].keys())
        self.assertFalse(b.coverage["complete"])

    def test_video_normalization(self):
        self.assertEqual(resolve("BV1ab1234567?p=3").id, "BV1ab1234567?p=3")
        expected = "https://www.youtube.com/watch?v=abcdefghijk"
        for s in ("youtu.be/abcdefghijk?si=test", expected + "&t=22", "youtube.com/shorts/abcdefghijk"):
            self.assertEqual(resolve(s).url, expected)
        self.assertEqual(resolve("https://www.zhihu.com/question/5/answer/8").id, "8")
        self.assertEqual(resolve("https://www.quora.com/What-is-science").site, "quora")

    def test_limits_and_url_rejection(self):
        for val in (
            "https://www.youtube.com.attacker.invalid/watch?v=abcdefghijk",
            "https://name@youtube.com/watch?v=abcdefghijk",
            "https://tieba.baidu.com:1189/p/123",
            "https://example.com/x",
            "file:///tmp/a.mov",
            "https://www.quora.com/../path",
            "https://youtube.com/watch?v=abc",
        ):
            with self.assertRaises(Failure, msg=val):
                resolve(val)
        for profile in ("../a", "../../", "con", "a:bad", "root dir"):
            with self.assertRaises(Failure):
                Request.make("read", URL, profile)
        for kw in ({"at": "-1"}, {"at": []}, {"at": [1] * 25}, {"at": "NaN"}, {"at": "0:63"}):
            with self.assertRaises(Failure):
                Request.make("frames", "BV1ab1234567", **kw)
        self.assertEqual(seconds("01:02:03.25"), 3723.25)
        with self.assertRaises(Failure):
            Request.make("clip", "BV1ab1234567", start="5", end="4")

    def test_environment_and_output_hygiene(self):
        import os

        with patch.dict(os.environ, {"SENSITIVE_TEST_VALUE": "marker", "OPENAI_API_KEY": "marker"}):
            env = child_env("unittest")
        self.assertNotIn("SENSITIVE_TEST_VALUE", env)
        self.assertNotIn("OPENAI_API_KEY", env)
        out = clean(
            {
                "authorization": "marker",
                "nested": [{"cookies": "marker"}],
                "url": "https://example.org/test?signature=marker",
            }
        )
        self.assertNotIn("marker", json.dumps(out))

    def test_registry_health(self):
        client = Client(store=self.store)
        self.assertIn("ffmpeg", client.capabilities()["routes"]["local"]["frames"])
        self.assertFalse(client.execute("info", URL)["ok"])
