"""Offline answer contracts. Do not use anyone's login or live developer quota."""

import asyncio
import json
import sys
import threading
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import patch

import httpx

from hybrid import Client, Failure, visits, zhihu_api
from hybrid.base import RUNTIME
from hybrid.store import Store
from hybrid.yt_browser import _interactive, progress

QUESTION = "https://www.zhihu.com/question/234"
AID = "1234567890123456789"
ANSWER = QUESTION + "/answer/" + AID
OTHER = QUESTION + "/answer/2345"


def entry(aid=AID):
    return dict(
        Url=QUESTION + "/answer/" + aid,
        ContentType="answer",
        ContentToken=aid,
        Summary="一段问题回答的测试摘要",
    )


def response(rows, end=True, offset=None):
    return dict(Items=rows, Paging=dict(IsEnd=end, NextOffset=offset, Totals=9))


class Official(TestCase):
    def setUp(self):
        RUNTIME.mkdir(exist_ok=True)
        tmp = TemporaryDirectory(dir=RUNTIME)
        self.addCleanup(tmp.cleanup)
        self.client = Client(store=Store(Path(tmp.name)))
        self.pages = []
        self.requests = []

        def handle(req):
            self.requests.append(req)
            if req.url.path.endswith("/quota"):
                data = [{"APIID": req.url.params["APIIDs"], "RemainingQuota": 5}]
            else:
                data = self.pages.pop(0)
            return (
                data
                if isinstance(data, httpx.Response)
                else httpx.Response(200, json={"Code": 0, "Data": data})
            )

        self.enterContext(patch("hybrid.zhihu_api.credential", return_value="offline"))
        self.enterContext(
            patch(
                "hybrid.zhihu_api.httpx.HTTPTransport",
                side_effect=lambda **kw: httpx.MockTransport(handle),
            )
        )

    def test_skip_filtered_empty_page_and_stop_on_exact_answer(self):
        self.pages.extend([response([], False, 37), response([entry("2345"), entry()], False, 93)])
        res = self.client.execute("answers", ANSWER + "?tracking=ignored", max_pages=4)
        self.assertTrue(res["data"]["matched"])
        self.assertEqual([i["url"] for i in res["data"]["items"]], [ANSWER])
        self.assertFalse(res["coverage"]["complete"])
        self.assertEqual(res["coverage"]["pages"], 2)
        self.assertEqual(res["coverage"]["next_offset"], 93)
        self.assertEqual([x.url.params["Offset"] for x in self.requests[1::2]], ["0", "37"])
        self.assertEqual(self.requests[1].url.params["QuestionUrl"], QUESTION)
        self.assertTrue(all(req.url.host == "developer.zhihu.com" for req in self.requests))
        self.assertTrue(all("cookie" not in req.headers for req in self.requests))
        self.assertFalse(self.client.store.list("default"))

    def test_question_and_miss_are_distinct(self):
        self.pages.extend([response([entry("2345")]), response([entry("2345")])])
        listed = self.client.execute("answers", QUESTION)
        self.assertIsNone(listed["data"]["matched"])
        self.assertEqual(listed["data"]["items"][0]["url"], OTHER)
        miss = self.client.execute("answers", ANSWER, featured=True)
        self.assertFalse(miss["data"]["matched"])
        self.assertEqual(miss["data"]["items"], [])
        self.assertEqual(miss["coverage"]["featured_status"], "not_in_page")
        self.assertEqual(len(self.requests), 4)

    def test_official_featured_comments_need_exact_url(self):
        self.pages.extend(
            [
                response([entry()]),
                {
                    "Items": [
                        {
                            "ContentType": "Answer",
                            "Url": OTHER,
                            "ContentID": AID,
                            "CommentInfoList": [{"Content": "wrong"}],
                        },
                        {
                            "ContentType": "Answer",
                            "Url": ANSWER.replace("www.zhihu.com", "example.org"),
                            "CommentInfoList": [{"Content": "wrong"}],
                        },
                        {
                            "ContentType": "Answer",
                            "Url": ANSWER + "?tracking=ignored",
                            "ContentID": "opaque",
                            "CommentCount": 112,
                            "ContentText": "excerpt",
                            "CommentInfoList": [{"Content": "test"}],
                        },
                    ]
                },
            ]
        )
        res = self.client.execute("answers", ANSWER, featured=True)
        item = res["data"]["items"][0]
        self.assertEqual(item["featured_comments"], [{"content": "test"}])
        self.assertEqual(item["reported_comments"], 112)
        self.assertEqual(item["search_excerpt"], "excerpt")
        self.assertFalse(res["coverage"]["comments_complete"])
        self.assertNotIn("wrong", json.dumps(res))
        self.assertNotIn("tracking", json.dumps(res))
        self.assertEqual(self.requests[-2].url.params["APIIDs"], "zhihu_search")

    def test_unknown_quota_blocks_paid_call(self):
        with patch.object(zhihu_api, "request_json", return_value=[]) as check:
            self.assertEqual(self.client.execute("answers", ANSWER)["error"]["code"], "quota")
            check.assert_called_once_with("quota", {"APIIDs": "question_discovery"})

    def test_requested_metadata_does_not_disappear_when_search_fails(self):
        self.pages.extend([response([entry()]), httpx.Response(429)])
        result = self.client.execute("answers", ANSWER, featured=True)
        self.assertTrue(result["data"]["matched"])
        self.assertEqual(result["coverage"]["featured_status"], "rate_limited")
        self.assertEqual(len(self.requests), 4)

    def test_reject_mismatched_ids_bad_paging_and_untrusted_redirect(self):
        for data, code in [
            (response([entry() | {"Url": OTHER}]), "invalid_response"),
            (response([], False, 0), "invalid_response"),
            (httpx.Response(302, headers={"Location": "https://example.org/ignore"}), "unavailable"),
            (httpx.Response(403, text="SENSITIVE"), "forbidden"),
            (httpx.Response(200, json={"Code": 123, "Message": "SENSITIVE"}), "unavailable"),
        ]:
            self.pages.append(data)
            result = self.client.execute("answers", ANSWER)
            self.assertEqual(result["error"]["code"], code)
            self.assertNotIn("SENSITIVE", str(result))
        self.assertEqual(len(self.requests), 10)

    def test_worker_reports_only_safe_events(self):
        events = []
        token = progress.set(events.append)
        script = """
import sys,json
sys.stdin.read()
for event in [
 {"state":"waiting_for_user","phase":"comments","reason":"challenge","private":"ignore"},
 {"state":"resumed"}, {"items":[{"content":"answer"}]}
]:
 print(json.dumps(event),flush=True)
"""
        try:
            result = _interactive(
                [sys.executable, "-I", "-B", "-c", script], "test", env=None, stdin="{}", timeout=5
            )
        finally:
            progress.reset(token)
        self.assertEqual(
            events,
            [
                {"state": "waiting_for_user", "reason": "challenge", "phase": "comments"},
                {"state": "resumed"},
            ],
        )
        self.assertEqual(result, {"items": [{"content": "answer"}]})

    def test_scope_and_input_checks_before_network(self):
        for op, url, opts in [
            ("answers", ANSWER, {"profile": "someone"}),
            ("answers", ANSWER, {"offset": -1}),
            ("answers", ANSWER, {"max_pages": 6}),
            ("answers", QUESTION, {"featured": True}),
            ("diagnose", QUESTION, {}),
            ("answer", QUESTION, {}),
            ("answer", OTHER, {"guided": 1}),
            ("comments", "https://tieba.baidu.com/p/123", {"guided": True}),
        ]:
            self.assertFalse(self.client.execute(op, url, **opts)["ok"])
        self.assertFalse(self.requests)

    def test_guided_choice_requires_bound_browser_and_no_fallback(self):
        with patch("hybrid.core.connected", return_value=False):
            self.assertEqual(
                self.client.execute("answer", ANSWER, guided=True)["error"]["code"],
                "interaction_required",
            )
        with (
            patch("hybrid.core.connected", return_value=True),
            patch("hybrid.yt_browser.run_chrome") as run,
        ):
            run.return_value = {
                "diagnostics": {"http_status": 200, "comments": "visible"},
                "items": [{"content": "ok"}],
                "comments": [{"content": "shown"}],
            }
            res = self.client.execute("answer", ANSWER, guided=True)
            self.assertEqual(res["coverage"]["comments_returned"], 1)
            self.assertFalse(res["coverage"]["complete"])
            self.assertTrue(run.call_args.kwargs["guided"])
            self.assertEqual(run.call_args.kwargs["target"], ANSWER)
            run.return_value = {"diagnostics": {"http_status": 200}, "items": []}
            self.assertEqual(self.client.execute("diagnose", ANSWER)["data"]["items"], [])
            stop = Failure("forbidden")
            stop.diagnostics = {"http_status": 403, "comments": "not_checked"}
            run.side_effect = stop
            res = self.client.execute("read", ANSWER)
            self.assertEqual(res["diagnostics"]["http_status"], 403)
            self.assertEqual(len(res["attempts"]), 1)


class Visits(IsolatedAsyncioTestCase):
    async def test_same_session_wait_resume_profile_and_one_time_poll(self):
        release = threading.Event()
        calls = []

        def visit():
            calls.append(1)
            progress.get()({"state": "waiting_for_user", "phase": "answer", "reason": "challenge"})
            release.wait(5)
            progress.get()({"state": "resumed"})
            return {"ok": True, "data": {"items": ["visible"]}}

        try:
            status = await visits.start("test", visit)
            key = status["visit_id"]
            self.assertEqual(status["state"], "waiting_for_user")
            self.assertFalse((await visits.resume(key, "other", 0))["ok"])
            self.assertEqual((await visits.start("test", visit))["error"]["code"], "busy")
            self.assertEqual((await visits.resume(key, "test", 0))["state"], "waiting_for_user")
        finally:
            release.set()
        result = await visits.resume(key, "test", 1)
        if "visit_id" in result:
            await asyncio.sleep(0.01)
            result = await visits.resume(key, "test", 1)
        self.assertEqual(result["data"]["items"], ["visible"])
        self.assertEqual(calls, [1])
        self.assertFalse((await visits.resume(key, "test", 0))["ok"])

    async def test_refusal_never_requests_human_verification(self):
        status = await visits.start("test", lambda: {"ok": False, "error": {"code": "forbidden"}})
        self.assertNotIn("visit_id", status)
        self.assertFalse(status["ok"])
