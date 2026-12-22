"""Read one rendered video-results page, never follow search links supplied by the site."""

import re
import unicodedata

from .base import Failure, require
from .model import page, seconds
from .yt_browser import run_chrome


def normalize(value):
    return "".join(c for c in unicodedata.normalize("NFKC", value).casefold() if c.isalnum())


def field(value):
    if not isinstance(value, str):
        return ""
    return re.sub(r"https?://\S+\?\S+", "[link]", value.strip(), flags=re.I)


def project(card):
    if not isinstance(card, dict):
        return None
    video_id = card.get("id")
    if not isinstance(video_id, str) or not re.fullmatch("[1-9][0-9]{0,19}", video_id):
        return None
    title = field(card.get("title"))[:400]
    author = field(card.get("author")).removeprefix("@").strip()[:100]
    clock = card.get("time")
    if not title or not author or not isinstance(clock, str):
        return None
    if not re.fullmatch(r"(?:\d{1,2}:[0-5]\d|\d{1,3}):[0-5]\d", clock):
        return None
    duration = seconds(clock)
    if duration == 0:
        return None
    return {
        "aweme_id": video_id,
        "url": "https://www.douyin.com/video/" + video_id,
        "title": title,
        "author": author,
        "duration": duration,
    }


class DouyinSearch:
    name = "douyin-search"
    capabilities = {("douyin", "search")}

    def run(self, request, directory):
        o = request.options
        require(o["page"] == 1, "抖音只读取搜索首页已显示的视频。")
        query = request.source.id
        author = normalize(o["author"] or "")
        require(o["author"] is None or author, "作者名须包含文字或数字。")
        try:
            data = run_chrome(request.profile, "search", site="douyin", id=query, guided=o["guided"])
        except Failure as exc:
            if not o["guided"] and exc.code in {"challenge", "login_required"}:
                raise Failure(
                    exc.code,
                    "抖音需要本人验证或登录。经用户同意，单独搜索抖音并加 --guided 或 guided=true，在专用窗口完成操作后保持窗口打开。",
                ) from None
            raise
        cards = data.get("items")
        if (
            not isinstance(cards, list)
            or len(cards) > 50
            or (not cards and data.get("empty") is not True)
        ):
            raise Failure("invalid_response")
        by_id = {}
        for card in cards:
            if item := project(card):
                by_id.setdefault(item["aweme_id"], item)
        if cards and not by_id:
            raise Failure("invalid_response", "未找到同时含作者、片名和时长的抖音视频卡片。")

        # Keep the site's order within each rank. A partial creator name is useful for long handles.
        needle = normalize(query)
        matches = [it for it in by_id.values() if author in normalize(it["author"])]
        matches.sort(
            key=lambda it: needle not in normalize(it["title"]) and needle not in normalize(it["author"])
        )
        out = page(matches[: o["limit"]], mode="partial")
        out.coverage.update(
            rendered_page=True,
            duration_source="card",
            cards=len(cards),
            usable=len(by_id),
            matched=len(matches),
            author_filter=o["author"],
        )
        return out
