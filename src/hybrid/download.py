"""Use the downloader as a separate application, consuming only whitelisted metadata."""

import re
from pathlib import Path

from .accounts import reader_config, state, youtube_session
from .base import Failure, binary, invoke, require, settings
from .media import probe, subtitle_result
from .model import Result, page, video_info


class YtDlp:
    name = "ytdlp"
    capabilities = {
        (s, op) for s in ("bilibili", "youtube") for op in ("info", "download", "subtitles")
    } | {("youtube", "search")}

    def call(self, r, flags, *, target=None, as_json=True, timeout=120):
        args = [
            binary(self.name),
            "-B",
            "-I",
            "-m",
            "yt_dlp",
            "--ignore-config",
            "--no-cache-dir",
            "--no-plugin-dirs",
            "--no-playlist",
            "--no-update",
            "--no-progress",
            "--quiet",
            "--socket-timeout",
            "15",
            "--retries",
            "1",
            "--extractor-retries",
            "0",
            "--js-runtimes",
            "node",
            "--no-cookies-from-browser",
            *flags,
        ]
        if not binary(self.name).exists():
            raise Failure("not_installed")
        url = target or r.source.url
        if r.site == "youtube":
            with youtube_session(r.profile) as f:
                if f:
                    args.extend(["--cookies", f])
                return invoke([*args, "--", url], r.profile, timeout, as_json=as_json)
        if state(r.profile, r.site).is_file():
            reader_config(r.profile)
            args = [binary("reader"), "-I", "-B", Path(__file__).with_name("bridge_bili.py"), *args]
        return invoke([*args, "--", url], r.profile, timeout, as_json=as_json)

    def run(self, r, directory):
        o = r.options
        if r.operation == "search":
            require(o["page"] == 1, "当前 YouTube 搜索只支持首页。")
            data = self.call(
                r,
                ["--flat-playlist", "-J", "--skip-download"],
                target=f"ytsearch{o['limit']}:{r.source.id}",
            )
            items = [
                {
                    "title": v.get("title"),
                    "url": "https://www.youtube.com/watch?v=" + v["id"],
                    "author": v.get("channel"),
                    "duration": v.get("duration"),
                }
                for v in data.get("entries", [])
                if v and re.fullmatch(r"[A-Za-z0-9_-]{11}", v.get("id", ""))
            ]
            return page(items)
        if r.operation in {"info", "subtitles"}:
            data = self.call(r, ["-J", "--skip-download"])
            if data.get("is_live") or data.get("_type") == "playlist":
                raise Failure("unsupported")
            human = data.get("subtitles") or {}
            auto = data.get("automatic_captions") or {}
            if r.operation == "info":
                return video_info(
                    data.get("title"),
                    data.get("duration"),
                    data.get("width"),
                    data.get("height"),
                    author=data.get("uploader"),
                    description=(data.get("description") or "")[:5000],
                    subtitles=list(human),
                    auto_subtitles=list(auto),
                )
            languages = [x for x in (*human, *auto) if x != "live_chat" and re.fullmatch(r"[\w-]+", x)]
            if not languages:
                raise Failure("no_subtitles")
            lang = o["language"]
            if lang == "auto":
                options = [data.get("language"), "zh-Hans", "zh-CN", "zh", "en", "ai-zh", *languages]
                lang = next(x for x in options if x in languages)
            if lang not in languages:
                raise Failure("no_subtitles")
            self.call(
                r,
                [
                    "--skip-download",
                    "--write-subs" if lang in human else "--write-auto-subs",
                    "--sub-langs",
                    f"^{lang}$",
                    "--sub-format",
                    "vtt/best",
                    "--convert-subs",
                    "vtt",
                    "-P",
                    directory,
                    "-o",
                    "captions.%(ext)s",
                ],
                as_json=False,
            )
            out = next(directory.glob("*.vtt"), None)
            if not out:
                raise Failure("no_subtitles")
            res = subtitle_result(out, lang)
            res.data["track"] = "platform" if lang in human else "automatic"
            return res
        q = o["quality"]
        height = "" if q == "best" else f"[height<={int(q[:-1])}]"
        selector = f"bv[acodec=none]{height}" if o["video_only"] else f"bv{height}+ba/b{height}"
        cap = int(settings()["storage"]["quota_mib"])
        info = self.call(
            r,
            [
                "--match-filter",
                "!is_live & !is_upcoming",
                "--abort-on-unavailable-fragments",
                "--max-filesize",
                f"{cap}M",
                "--no-overwrites",
                "--merge-output-format",
                "mp4/mkv",
                "-f",
                selector,
                "-P",
                directory,
                "-o",
                "source.%(ext)s",
                "--no-simulate",
                "--print",
                'after_move:{"title":%(title)j}',
            ],
            timeout=1200,
        )
        files = [
            p
            for p in directory.glob("source.*")
            if p.suffix in (".mp4", ".webm", ".mkv", ".flv", ".mov")
        ]
        if len(files) != 1:
            raise Failure("invalid_response")
        meta = probe(files[0])
        if o["video_only"] and meta["has_audio"]:
            raise Failure("invalid_response")
        if height and meta["height"] > int(q[:-1]):
            raise Failure("invalid_response")
        return Result({"title": info.get("title"), "path": str(files[0]), **meta})
