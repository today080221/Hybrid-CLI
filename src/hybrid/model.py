"""Normalized sources and the v1 capability contract."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import parse_qs, quote, unquote, urlsplit

import httpx

from .base import FORMATS, SITES, Failure, profile_name, proxy, require


@dataclass(frozen=True)
class Source:
    site: str
    id: str
    url: str


def resolve(value: str, *, _short=True) -> Source:
    require(
        isinstance(value, str) and 0 < len(value.strip()) <= 2048 and not any(ord(c) < 32 for c in value)
    )
    value = value.strip()
    if re.fullmatch(r"BV[a-zA-Z0-9]{10}(?:\?p=\d+)?", value):
        value = "https://www.bilibili.com/video/" + value
    if value.startswith(
        (
            "b23.tv/",
            "www.bilibili.com/",
            "youtube.com/",
            "www.youtube.com/",
            "youtu.be/",
            "douyin.com/",
            "www.douyin.com/",
            "m.douyin.com/",
            "www.iesdouyin.com/",
            "iesdouyin.com/",
            "tieba.baidu.com/",
            "www.zhihu.com/",
            "www.quora.com/",
        )
    ):
        value = "https://" + value
    if not re.match(r"^https?://", value, re.I):
        require(
            "://" not in value and not value.startswith(("//", "\\", "-")),
            "请提供支持的站点链接或本地视频路径。",
        )
        file = Path(value).resolve()
        require(
            file.is_file() and file.suffix.lower() in FORMATS and not str(file).startswith("\\\\"),
            "没有找到受支持的本地视频。",
        )
        return Source("local", file.name, str(file))
    try:
        u = urlsplit(value)
        require(not u.username and not u.password and u.port in (None, 80, 443) and "\\" not in value)
        host = u.hostname or ""
    except ValueError:
        raise Failure("invalid_input") from None
    path = u.path.rstrip("/")
    args = parse_qs(u.query)
    if host == "b23.tv" and _short:
        require(re.fullmatch("/[a-zA-Z0-9]+", path))
        try:
            r = httpx.get("https://b23.tv" + path, follow_redirects=False, timeout=10, proxy=proxy())
            follow = r.headers.get("location", "")
        except httpx.HTTPError:
            raise Failure("unavailable") from None
        require(follow.startswith(("https://www.bilibili.com/video/", "https://m.bilibili.com/video/")))
        return resolve(follow, _short=False)
    if host in ("www.bilibili.com", "m.bilibili.com", "bilibili.com"):
        m = re.fullmatch(r"/video/(BV[A-Za-z0-9]{10}|av\d{1,16})", path)
        p = args.get("p", ["1"])[0]
        require(m and re.fullmatch("[1-9][0-9]{0,4}", p))
        part = m[1] + ("?p=" + p if p != "1" else "")
        return Source("bilibili", part, "https://www.bilibili.com/video/" + part)
    if host in ("www.youtube.com", "m.youtube.com", "youtube.com", "music.youtube.com", "youtu.be"):
        parts = path.split("/")
        vid = (
            path[1:]
            if host == "youtu.be"
            else args.get("v", [""])[0]
            if path == "/watch"
            else (parts[2] if len(parts) == 3 and parts[1] in ("live", "shorts", "embed") else "")
        )
        require(re.fullmatch(r"[\w-]{11}", vid, re.ASCII))
        return Source("youtube", vid, "https://www.youtube.com/watch?v=" + vid)
    if host in ("douyin.com", "www.douyin.com", "m.douyin.com", "www.iesdouyin.com", "iesdouyin.com"):
        # Parse the copied address locally. Never fetch a profile, history or a caller's query.
        modal = parse_qs(u.query.replace("&amp;", "&"), keep_blank_values=True).get("modal_id", [])
        if path == "/user/self" or re.fullmatch(r"/(?:jingxuan/)?search(?:/[^/]+)?", path):
            require(
                len(modal) == 1 and re.fullmatch(r"[1-9][0-9]{0,19}", modal[0]),
                "请提供带唯一 modal_id 的抖音链接或公开视频链接。",
            )
            video_id = modal[0]
        else:
            match = re.fullmatch(r"/(?:share/)?video/([1-9][0-9]{0,19})", path)
            require(match and (not modal or modal == [match[1]]), "抖音视频编号缺失或有冲突。")
            video_id = match[1]
        return Source("douyin", video_id, "https://www.douyin.com/video/" + video_id)
    if host in ("tieba.baidu.com", "tieba.baidu.cn"):
        m = re.fullmatch(r"/p/([1-9]\d{0,18})", path)
        require(m)
        return Source("tieba", m[1], "https://tieba.baidu.com" + path)
    if host in ("zhihu.com", "www.zhihu.com"):
        require(re.fullmatch(r"/question/\d+(?:/answer/\d+)?", path))
        return Source("zhihu", path.split("/")[-1], "https://www.zhihu.com" + path)
    if host in ("quora.com", "www.quora.com"):
        slug = unquote(path[1:])
        require(
            re.fullmatch(r"[\w.-][\w.-]{0,400}(?:/answer/[\w.-]+)?", slug)
            and ".." not in slug
            and not slug.startswith(".")
        )
        return Source("quora", slug, "https://www.quora.com/" + quote(slug))
    raise Failure("unsupported", "暂不支持该网站。")


def seconds(value):
    try:
        parts = str(value).split(":")
        require(1 <= len(parts) <= 3 and all(re.fullmatch(r"\d+", s) for s in parts[:-1]))
        require(re.fullmatch(r"\d+(?:\.\d+)?", parts[-1]) is not None)
        nums = [float(s) for s in parts]
        require(all(x < 60 for x in nums[1:]))
        x = sum(v * (60**i) for i, v in enumerate(reversed(nums)))
        require(math.isfinite(x) and 0 <= x < 360000)
        return round(x, 6)
    except (ValueError, TypeError, OverflowError):
        raise Failure("invalid_input", "时间格式应为秒数、分:秒或时:分:秒。") from None


@dataclass(frozen=True)
class Request:
    operation: str
    source: Source
    profile: str = "default"
    options: dict = field(default_factory=dict)

    @property
    def site(self):
        return self.source.site

    @classmethod
    def make(cls, op, src, profile="default", **opts):
        profile_name(profile)
        require(isinstance(src, str) and src.strip())
        if op == "search":
            site = opts.pop("site", "")
            require(
                site in SITES
                and site != "local"
                and len(src.strip()) <= 100
                and not src.startswith("-")
                and src.isprintable()
            )
            source = Source(site, src.strip(), "")
        else:
            source = resolve(src)
        if op == "read" and source.site in ("local", "bilibili", "youtube", "douyin"):
            op = "info"
        require(
            op
            in (
                "info",
                "read",
                "search",
                "answers",
                "answer",
                "diagnose",
                "comments",
                "preview",
                "clip",
                "frames",
                "download",
                "subtitles",
                "storyboard",
            )
        )
        defaults = {
            "quality": "1080p",
            "video_only": False,
            "limit": 10,
            "page": 1,
            "full": False,
            "images": False,
            "language": "auto",
            "width": 1280,
            "refresh": False,
        }
        if op == "search" and source.site == "douyin":
            require(source.id not in (".", ".."))
            author = opts.get("author")
            if author is not None:
                require(isinstance(author, str) and author.isprintable() and len(author) <= 64)
                opts["author"] = author.strip().removeprefix("@").strip()
                require(opts["author"], "请提供抖音作者名。")
            require(type(opts.get("guided", False)) is bool)
            defaults.update(author=None, guided=False)
        elif op in ("answer", "diagnose") or "guided" in opts:
            require(
                op in ("answer", "diagnose", "read", "comments")
                and source.site == "zhihu"
                and "/answer/" in source.url,
                "请提供知乎具体回答链接。",
            )
            require(type(opts.get("guided", False)) is bool)
            defaults.update(guided=False)
            if op in ("answer", "diagnose"):
                defaults.update(full=True)
        if op == "answers":
            require(source.site == "zhihu")
            defaults.update(offset=0, max_pages=1, featured=False)
        require(set(opts) <= set(defaults) | {"start", "end", "at", "interval"}, "参数不支持。")
        o = defaults | {k: v for k, v in opts.items() if v is not None}
        if op == "answers":
            require(
                type(o["featured"]) is bool and (not o["featured"] or "/answer/" in source.url),
                "精选评论只支持具体回答链接。",
            )
            require(type(o["offset"]) is int and 0 <= o["offset"] < 2**63)
            require(type(o["max_pages"]) is int and 1 <= o["max_pages"] <= 5)
            require(o["page"] == 1, "请使用服务返回的 next_offset 翻页。")
        for key in ("video_only", "full", "images", "refresh"):
            require(type(o[key]) is bool)
        for key, lo, hi in (("limit", 1, 50), ("page", 1, 1000), ("width", 160, 3840)):
            require(type(o[key]) is int and lo <= o[key] <= hi)
        require(isinstance(o["language"], str) and re.fullmatch(r"[a-zA-Z0-9-]{1,24}", o["language"]))
        require(o["quality"] in ("best", "2160p", "1440p", "1080p", "720p", "480p", "360p"))
        if op == "frames":
            a = o.get("at")
            if isinstance(a, str):
                a = a.split(",")
            require(isinstance(a, list) and 1 <= len(a) <= 24, "每次请求 1 到 24 个时间点。")
            o["at"] = list(dict.fromkeys(seconds(v) for v in a))
        if op in ("clip", "storyboard"):
            o["start"] = seconds(o.get("start", 0))
            if "end" in o:
                o["end"] = seconds(o["end"])
            require(op == "storyboard" or "end" in o)
            if "end" in o:
                require(o["end"] > o["start"], "结束时间须大于开始时间。")
            if op == "storyboard":
                o["interval"] = seconds(o.get("interval", 10))
                require(o["interval"] > 0)
        if op in ("frames", "storyboard"):
            o["video_only"] = True
        return cls(op, source, profile, o)

    def sample(self, duration):
        """Plan the same bounded, end-exclusive storyboard for any media provider."""
        require(duration, "此视频没有可用于采样的固定时长。")
        o = self.options
        end = min(duration, o.get("end", duration))
        require(end > o["start"])
        step = max(o["interval"], (end - o["start"]) / 24)
        times = []
        for i in range(24):
            t = round(o["start"] + i * step, 6)
            if t >= end:
                break
            times.append(t)
        return replace(self, operation="frames", options={**o, "at": times}), step


@dataclass
class Result:
    data: dict[str, Any]
    coverage: dict = field(default_factory=lambda: {"mode": "item", "complete": True})


class Provider(Protocol):
    name: str
    capabilities: set[tuple[str, str]]

    def run(self, request: Request, directory: Path) -> Result: ...


def page(items, *, mode="page", total=None, complete=False, **metadata):
    return Result(
        {"items": items, **metadata},
        {"mode": mode, "returned": len(items), "total": total, "complete": complete},
    )


def video_info(title, duration, width=None, height=None, **more):
    return Result(dict(title=title, duration=duration, width=width, height=height, **more))
