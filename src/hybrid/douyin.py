"""Anonymous Douyin share pages and visual samples. Never fetch the input URL."""

import json
import re
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

import httpx

from .base import Failure, proxy, settings
from .media import FFmpeg, check_times
from .model import Source, video_info

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/125.0.0.0 Mobile Safari/537.36"
    ),
    "Accept-Language": "zh-CN,zh;q=0.9",
    "Accept-Encoding": "identity",
}
ROUTER = re.compile(r"window\._ROUTER_DATA\s*=\s*")
PAGE_LIMIT = 4 * 1024**2
MEDIA_LIMIT = 512 * 1024**2


def public_item(html, video_id):
    marker = ROUTER.search(html)
    if not marker:
        if re.search(r"captcha|安全验证|验证码", html, re.I):
            raise Failure("challenge")
        raise Failure("invalid_response")
    try:
        data, _ = json.JSONDecoder().raw_decode(html, marker.end())
        loaders = data["loaderData"]
    except (ValueError, KeyError, TypeError, RecursionError):
        raise Failure("invalid_response") from None
    if not isinstance(loaders, dict):
        raise Failure("invalid_response")

    for entry in loaders.values():
        result = entry.get("videoInfoRes") if isinstance(entry, dict) else None
        if not isinstance(result, dict):
            continue
        if result.get("status_code", 0) != 0:
            raise Failure("forbidden")
        for item in result.get("item_list") or []:
            if not isinstance(item, dict) or str(item.get("aweme_id")) != video_id:
                continue
            restricted = ("is_delete", "is_private", "is_prohibited", "private_status")
            if any(
                state.get(k)
                for state in (item, item.get("status"))
                if isinstance(state, dict)
                for k in restricted
            ):
                raise Failure("forbidden")
            video = item.get("video")
            if not isinstance(video, dict) or item.get("images"):
                raise Failure("unsupported", "分享页没有可用的公开视频。")
            if video.get("is_drm"):
                raise Failure("forbidden")
            return item
        if result.get("filter_list"):
            raise Failure("forbidden")
    raise Failure("invalid_response", "公开分享页中没有与指定编号匹配的视频。")


def metadata(item):
    video = item["video"]
    ms = video.get("duration")
    if type(ms) is not int or not 0 < ms < 360000000:
        raise Failure("invalid_response")

    def text(value):
        if not isinstance(value, str):
            return ""
        return re.sub(r"https?://\S+\?\S+", "[link]", value.strip(), flags=re.I)

    def dimension(value):
        return value if type(value) is int and value > 0 else None

    desc = text(item.get("desc"))
    author = item.get("author")
    video_id = str(item["aweme_id"])
    return video_info(
        desc.partition("\n")[0][:160] or f"抖音视频 {video_id}",
        ms / 1000,
        dimension(video.get("width")),
        dimension(video.get("height")),
        aweme_id=video_id,
        description=desc[:5000],
        author=text(author.get("nickname")) if isinstance(author, dict) else None,
    )


def get(transport, url):
    # Send an independent request per hop. No cookie jar, implicit redirects or HTTPX URL logs.
    request = httpx.Request(
        "GET", url, headers=HEADERS, extensions={"timeout": httpx.Timeout(20, connect=10).as_dict()}
    )
    return closing(transport.handle_request(request))


def chunks(response, limit):
    if response.status_code != 200:
        code = {
            401: "login_required",
            403: "forbidden",
            404: "forbidden",
            410: "forbidden",
            412: "challenge",
            429: "rate_limited",
        }.get(response.status_code, "unavailable")
        raise Failure(code)
    size = int(response.headers.get("content-length", 0))
    if size > limit:
        raise Failure("quota")
    deadline = monotonic() + 100
    received = 0
    for block in response.iter_bytes(128 * 1024):
        if monotonic() > deadline:
            raise Failure("timeout")
        received += len(block)
        if received > limit:
            raise Failure("quota")
        yield block
    if not received or (size and received != size):
        raise Failure("invalid_response")


def allowed_media(url, previous=None):
    if url.scheme != "https" or url.userinfo or url.fragment:
        return False
    # This edge is only trusted as a handoff from Douyin's video CDN.
    if url.host.endswith(".sjxydc.com"):
        return (
            previous is not None
            and previous.host.endswith(".douyinvod.com")
            and url.port in (None, 4430)
        )
    if url.port is not None:
        return False
    if url.host in {"aweme.snssdk.com", "www.douyin.com"}:
        return url.path in {"/aweme/v1/playwm/", "/aweme/v1/play/"}
    return url.host.endswith(".douyinvod.com")


def fetch_media(transport, video, path):
    addr = video.get("play_addr")
    urls = addr.get("url_list") if isinstance(addr, dict) else None
    if not isinstance(urls, list) or not urls:
        raise Failure("unsupported", "公开分享页未提供视频地址。")
    url = next((u for s in urls if isinstance(s, str) and allowed_media(u := httpx.URL(s))), None)
    if not url:
        raise Failure("forbidden")
    limit = min(MEDIA_LIMIT, int(settings()["storage"]["quota_mib"]) * 1024**2)
    for _ in range(5):
        with get(transport, url) as response:
            if response.has_redirect_location:
                target = url.join(response.headers["location"])
                if not allowed_media(target, url):
                    raise Failure("forbidden", "公开媒体跳转到了未获准的地址。")
                url = target
                continue
            with path.open("xb") as out:
                for block in chunks(response, limit):
                    # Do not give HTML, playlists or other formats to the local decoder.
                    if not out.tell() and block[4:8] != b"ftyp":
                        raise Failure("invalid_response")
                    out.write(block)
            return
    raise Failure("invalid_response")


class DouyinPublic:
    name = "douyin-public"
    capabilities = {("douyin", op) for op in ("info", "frames", "storyboard")}

    def run(self, request, directory):
        source = request.source
        url = f"https://www.douyin.com/share/video/{source.id}/"
        try:
            with httpx.HTTPTransport(proxy=proxy(), trust_env=False) as transport:
                with get(transport, url) as response:
                    html = b"".join(chunks(response, PAGE_LIMIT)).decode("utf-8")
                item = public_item(html, source.id)
                info = metadata(item)
                if request.operation == "info":
                    return info
                step = None
                if request.operation == "storyboard":
                    request, step = request.sample(info.data["duration"])
                check_times("frames", request.options, info.data)
                with TemporaryDirectory(dir=directory) as staging:
                    path = Path(staging) / "source.mp4"
                    fetch_media(transport, item["video"], path)
                    local = replace(request, source=Source("local", path.name, str(path)))
                    frames = FFmpeg().run(local, directory)
        except httpx.TimeoutException:
            raise Failure("timeout") from None
        except httpx.InvalidURL:
            raise Failure("invalid_response") from None
        except httpx.HTTPError:
            raise Failure("unavailable") from None
        if step is not None:
            frames.coverage["effective_interval"] = step
        return frames
