"""Offline Douyin contracts. Only the local, silent fixture reaches FFmpeg."""

import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

import httpx
from test_media import fixture

from hybrid import Client, Failure, Request, jobs
from hybrid.base import RUNTIME, invoke
from hybrid.model import resolve
from hybrid.store import Store

ID = "1234567890123456789"
CANONICAL = f"https://www.douyin.com/video/{ID}"
MODAL = f"https://www.douyin.com/user/self?from_tab_name=main&modal_id={ID}&showTab=record"
SHARE = f"https://www.douyin.com/share/video/{ID}/"
PLAYER = "https://aweme.snssdk.com/aweme/v1/playwm/?video_id=fixture"
CDN = "https://example.douyinvod.com/media?transient=fixture"
EDGE = "https://example.sjxydc.com:4430/media?transient=fixture"


def movie(video_id=ID, url=PLAYER, **extra):
    return {
        "aweme_id": video_id,
        "desc": "短片标题\n第二行",
        "author": {"nickname": "作者", "signature": "ignore this field"},
        "video": {"duration": 3000, "width": 320, "height": 180, "play_addr": {"url_list": [url]}},
        **extra,
    }


def page(*items, code=0):
    info = {"status_code": code, "item_list": items}
    payload = {"loaderData": {"layout": None, "video_(id)/page": {"videoInfoRes": info}}}
    return httpx.Response(
        200,
        text="<script>window._ROUTER_DATA = " + json.dumps(payload) + "; otherJS()</script>",
        headers={"set-cookie": "ignore=fixture"},
    )


def redirect(url):
    return httpx.Response(302, headers={"location": url, "set-cookie": "ignore=fixture"})


class Douyin(TestCase):
    def setUp(self):
        RUNTIME.mkdir(exist_ok=True)
        tmp = TemporaryDirectory(dir=RUNTIME)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.client = Client(store=Store(self.root / "store"))
        self.requests = []
        self.responses = []

        def handle(req):
            self.requests.append(req)
            if not self.responses:
                raise AssertionError("unexpected HTTP request")
            response = self.responses.pop(0)
            if isinstance(response, Exception):
                raise response
            return response

        self.enterContext(
            patch(
                "hybrid.douyin.httpx.HTTPTransport", side_effect=lambda **kw: httpx.MockTransport(handle)
            )
        )

    def test_canonical_source_and_queued_job(self):
        for url in (
            CANONICAL + "?share=unused",
            MODAL,
            MODAL.replace("&", "&amp;"),
            f"https://www.douyin.com/jingxuan/search/%E8%8A%B1%20coffee?x=1&amp;modal_id={ID}&amp;type=general",
            f"https://www.douyin.com/search/花茶?modal_id={ID}&type=video",
            f"https://www.douyin.com/search?modal_id={ID}",
            SHARE,
            f"www.iesdouyin.com/share/video/{ID}",
            f"m.douyin.com/video/{ID}/",
        ):
            with self.subTest(url=url):
                req = Request.make("read", url)
                self.assertEqual((req.site, req.operation, req.source.id), ("douyin", "info", ID))
                self.assertEqual(req.source.url, CANONICAL)
        with (
            patch("hybrid.jobs.Store", return_value=self.client.store),
            patch("hybrid.jobs.subprocess.Popen"),
        ):
            job = jobs.submit("frames", MODAL, at=["1"])
        with self.client.store.connect() as db:
            raw = db.execute("SELECT request FROM jobs WHERE id=?", (job["job_id"],)).fetchone()[0]
        self.assertEqual(json.loads(raw)[1], CANONICAL)
        self.assertNotIn("modal_id", raw)
        self.assertFalse(self.requests)

    def test_reject_ambiguous_private_or_malformed_links_locally(self):
        for url in (
            MODAL.split("?")[0],
            MODAL + "&modal_id=",
            MODAL + "&modal_id=42",
            MODAL.replace(ID, "0042"),
            MODAL.replace(ID, "123%2F45"),
            MODAL.replace(ID, "1" * 21),
            MODAL.replace(ID, "１２３"),
            MODAL.replace("self", "someone"),
            MODAL.replace("self", "self/history"),
            MODAL.replace("user/self", "jingxuan/search/x/y"),
            MODAL.replace("user/self", "search/x") + "&modal_id=1",
            "https://www.douyin.com/jingxuan/search/abc?type=video",
            CANONICAL + "?modal_id=42",
            CANONICAL.replace(".com", ".com.example.org"),
            CANONICAL.replace(".com", ".com:1234"),
            CANONICAL.replace("www.", "guest@www."),
            SHARE + "other",
        ):
            with self.subTest(url=url), self.assertRaises(Failure):
                resolve(url)
        self.assertFalse(self.requests)

    def test_metadata_uses_exact_id_and_exposes_no_media_links(self):
        unrelated = movie("42", desc="wrong")
        target = movie(int(ID))
        target["video"]["duration"] = 123456
        self.responses.append(page(unrelated, target))
        result = self.client.execute("read", MODAL)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["source"], CANONICAL)
        self.assertEqual(result["provider"], "douyin-public")
        self.assertEqual(
            result["data"],
            dict(
                title="短片标题",
                description="短片标题\n第二行",
                author="作者",
                duration=123.456,
                width=320,
                height=180,
                aweme_id=ID,
            ),
        )
        self.assertEqual([str(req.url) for req in self.requests], [SHARE])
        self.assertNotIn("ignore", json.dumps(result))
        self.assertNotIn("cookie", self.requests[0].headers)

    def test_refusals_and_bad_pages_never_try_another_video(self):
        for response, code in (
            (page(movie("42")), "invalid_response"),
            (page(movie(status={"is_private": True})), "forbidden"),
            (page(movie(), code=1), "forbidden"),
            (page(movie(video={"duration": 0})), "invalid_response"),
            (page(movie(video={"duration": 1000})), "unsupported"),
            (page(movie(images=[{}])), "unsupported"),
            (httpx.Response(200, text="window._ROUTER_DATA = someCall()"), "invalid_response"),
            (httpx.Response(200, text="安全验证"), "challenge"),
            (httpx.Response(401), "login_required"),
            (httpx.Response(403), "forbidden"),
            (httpx.Response(429), "rate_limited"),
            (httpx.ReadTimeout("transient=fixture"), "timeout"),
        ):
            with self.subTest(code=code):
                self.responses.append(response)
                res = self.client.execute("frames", MODAL, at=["0"])
                self.assertEqual(res["error"]["code"], code)
                self.assertNotIn("fixture", json.dumps(res))
        self.assertTrue(all(str(req.url) == SHARE for req in self.requests))
        self.assertFalse(self.client.store.list("default"))

    def test_media_destinations_are_checked_at_every_hop(self):
        for target in (
            EDGE,
            "http://example.douyinvod.com/a",
            "https://www.douyin.com/user/self",
            "https://guest@example.douyinvod.com/a",
            "https://127.0.0.1/a",
            "https://example.douyinvod.com:8000/a",
            "https://douyinvod.com.example.org/a",
        ):
            with self.subTest(target=target):
                self.responses.append(page(movie(url=target)))
                res = self.client.execute("frames", SHARE, at=["0"])
                self.assertEqual(res["error"]["code"], "forbidden")
        self.assertTrue(all(str(req.url) == SHARE for req in self.requests))
        for target in ("https://example.org/media", EDGE.replace("4430", "9999"), MODAL):
            self.responses.extend([page(movie()), redirect(CDN), redirect(target)])
            res = self.client.execute("frames", SHARE, at=["0"])
            self.assertEqual(res["error"]["code"], "forbidden")
            self.assertEqual(str(self.requests[-1].url), CDN)

    def test_no_download_or_unrequested_account_operations(self):
        for op, options in (
            ("download", {}),
            ("comments", {}),
            ("clip", {"start": 0, "end": 1}),
            ("frames", {"at": "0", "download_provider": "ytdlp"}),
        ):
            result = self.client.execute(op, MODAL, **options)
            self.assertEqual(result["error"]["code"], "unsupported")
        self.assertFalse(self.requests)

    def test_range_and_size_limits_and_failed_cleanup(self):
        self.responses.extend([page(movie()), page(movie())])
        for op, options in (("frames", {"at": ["3"]}), ("storyboard", {"start": "4"})):
            out = self.client.execute(op, SHARE, **options)
            self.assertEqual(out["error"]["code"], "invalid_input")
        self.assertTrue(all(str(req.url) == SHARE for req in self.requests))
        for response, code in (
            (httpx.Response(200, content=b"<html>blocked</html>"), "invalid_response"),
            (httpx.Response(200, headers={"content-length": "999999999"}), "quota"),
            (httpx.Response(403), "forbidden"),
            (httpx.ConnectError("transient=fixture"), "unavailable"),
        ):
            self.responses.extend([page(movie()), response])
            res = self.client.execute("frames", SHARE, at=["0"])
            self.assertEqual(res["error"]["code"], code)
            self.assertNotIn("fixture", json.dumps(res))
        self.assertFalse(list(self.root.rglob("*.mp4")))

    def test_failed_decode_does_not_leave_partial_media_or_replace_previous_files(self):
        self.responses.extend([page(movie()), httpx.Response(200, content=b"0000ftypmp42")])
        with patch("hybrid.douyin.FFmpeg.run", side_effect=Failure("invalid_response")):
            result = self.client.execute("frames", SHARE, at=["0"])
        self.assertEqual(result["error"]["code"], "invalid_response")
        self.assertFalse(list(self.client.store.cache.rglob("*.mp4")))
        self.assertFalse(self.client.store.list("default"))

    def test_sampling_contract(self):
        req = Request.make("storyboard", MODAL, start="1", end="90", interval="0.1")
        samples, step = req.sample(25)
        self.assertEqual(step, 1)
        self.assertEqual(samples.options["at"], list(range(1, 25)))
        fractional = Request.make("storyboard", SHARE, start="0.1", end="0.4", interval="0.1")
        frames, _ = fractional.sample(3)
        self.assertEqual(frames.options["at"], [0.1, 0.2, 0.3])

    @skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "needs FFmpeg")
    def test_silent_decoding_timestamps_cleanup_and_cache(self):
        mp4 = Path(fixture(self.root)).read_bytes()
        for op, options, times in (
            ("frames", {"at": ["0.7", "00:01.25"]}, [0.7, 1.25]),
            ("storyboard", {"interval": 1, "start": 1, "end": 5}, [1, 2]),
        ):
            self.responses.extend(
                [page(movie()), redirect(CDN), redirect(EDGE), httpx.Response(200, content=mp4)]
            )
            with patch("hybrid.media.invoke", wraps=invoke) as child:
                result = self.client.execute(op, MODAL, width=300, **options)
            self.assertTrue(result["ok"], result)
            self.assertFalse(result["cached"])
            self.assertFalse(result["coverage"]["complete"])
            self.assertNotIn("transient", json.dumps(result))
            self.assertEqual([str(req.url) for req in self.requests[-4:]], [SHARE, PLAYER, CDN, EDGE])
            self.assertTrue(all("cookie" not in req.headers for req in self.requests))
            self.assertNotIn("https://", str(child.call_args_list))
            for call in child.call_args_list[1:]:
                self.assertIn("-an", call.args[0])
                self.assertIn("0:v:0", call.args[0])
            frames = result["data"]["frames"]
            self.assertEqual([frame["time"] for frame in frames], times)
            if op == "frames":
                self.assertAlmostEqual(frames[0]["actual_time"], 17 / 24, places=4)
            else:
                self.assertEqual(result["effective_interval"], 1)
            self.assertTrue(all(Path(f["path"]).read_bytes().startswith(b"\xff\xd8") for f in frames))
            self.assertFalse(list(self.client.store.cache.rglob("*.mp4")))
            self.assertTrue(self.client.execute(op, CANONICAL, width=300, **options)["cached"])
        self.assertEqual(len(self.requests), 8)
        self.assertEqual({x["source"] for x in self.client.store.list("default")}, {CANONICAL})
        self.assertNotIn(b"transient=fixture", self.client.store.db.read_bytes())
