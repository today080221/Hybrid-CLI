"""Anonymous, read-only Bilibili metadata, comments and search."""

import html
import re

import httpx

from .base import Failure, proxy, require
from .model import page, video_info


def comments(raw, limit):
    items = []
    for v in raw[:limit]:
        content = v.get("content", {})
        user = v.get("member", {})
        author = v.get("author")
        if isinstance(author, dict):
            author = author.get("name")
        items.append(
            {
                "id": str(v.get("rpid") or v.get("id") or ""),
                "author": user.get("uname") or author or v.get("user"),
                "content": (content.get("message") if isinstance(content, dict) else content)
                or v.get("text", ""),
                "likes": v.get("like", v.get("likes")),
                "replies": v.get("rcount", v.get("reply_count")),
            }
        )
    return page(items)


class BiliPublic:
    name = "bili-public"
    capabilities = {("bilibili", op) for op in ("info", "search", "comments")}

    def get(self, api, **params):
        try:
            r = httpx.get(
                "https://api.bilibili.com/x/" + api,
                params=params,
                timeout=16,
                proxy=proxy(),
                headers={
                    "Referer": "https://www.bilibili.com/",
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/136.0.0.0 Safari/537.36",
                },
            )
        except httpx.HTTPError:
            raise Failure("unavailable") from None
        if r.status_code in (403, 412, 429):
            raise Failure("rate_limited" if r.status_code == 429 else "challenge")
        if not r.is_success:
            raise Failure("unavailable")
        j = r.json()
        code = j.get("code")
        if code != 0:
            raise Failure(
                {
                    -101: "login_required",
                    -403: "forbidden",
                    -352: "challenge",
                    -412: "challenge",
                    -509: "rate_limited",
                    -404: "forbidden",
                    62002: "forbidden",
                }.get(code, "unavailable")
            )
        return j["data"]

    def run(self, r, directory):
        source, op, o = r.source, r.operation, r.options
        if op == "search":
            data = self.get(
                "web-interface/search/type", keyword=source.id, search_type="video", page=o["page"]
            )
            result = data.get("result") or []
            return page(
                [
                    dict(
                        title=html.unescape(re.sub(r"<[^>]+>", "", v["title"])),
                        author=v.get("author"),
                        url="https://www.bilibili.com/video/" + v["bvid"],
                        duration=v.get("duration"),
                    )
                    for v in result[: o["limit"]]
                    if v.get("bvid")
                ],
                total=data.get("numResults"),
            )
        key, _, part = source.id.partition("?p=")
        data = self.get(
            "web-interface/view", **({"bvid": key} if key.startswith("BV") else {"aid": key[2:]})
        )
        pages = data["pages"]
        index = int(part or "1") - 1
        require(index < len(pages), "请求的分 P 不存在。")
        if op == "comments":
            results = self.get(
                "v2/reply", oid=data["aid"], type=1, sort=2, pn=o["page"], ps=min(20, o["limit"])
            )
            res = comments(
                (results.get("top_replies") or []) + (results.get("replies") or []), o["limit"]
            )
            res.coverage["total"] = (results.get("page") or {}).get("acount")
            return res
        v = pages[index]
        dim = v.get("dimension") or {}
        return video_info(
            data["title"],
            v["duration"],
            dim.get("width"),
            dim.get("height"),
            description=data.get("desc", "")[:5000],
            author=data["owner"]["name"],
            part=index + 1,
            parts=len(pages),
        )
