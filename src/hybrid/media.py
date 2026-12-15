"""Two independent local media backends. Never play to an audio device."""

import re
import shutil
from pathlib import Path

from .accounts import reader, state
from .base import Failure, binary, inside, invoke, paths, require
from .model import Result, page


def probe(path):
    data = invoke(
        [
            binary("ffprobe"),
            "-v",
            "error",
            "-protocol_whitelist",
            "file",
            "-show_entries",
            "format=duration,size:stream=index,codec_type,codec_name,width,height,duration,avg_frame_rate:stream_tags=language",
            "-of",
            "json",
            path,
        ]
    )
    streams = data["streams"]
    v = next((s for s in streams if s["codec_type"] == "video" and s.get("width")), None)
    require(v is not None, "找不到可解码的视频轨。")
    duration = float(data["format"].get("duration", v.get("duration", 0)))
    require(0 < duration < 360000, "视频时长不可用。")
    return dict(
        duration=duration,
        width=v["width"],
        height=v["height"],
        codec=v["codec_name"],
        frame_rate=v.get("avg_frame_rate"),
        has_audio=any(s["codec_type"] == "audio" for s in streams),
        bytes=Path(path).stat().st_size,
        subtitles=[
            dict(index=s["index"], language=s.get("tags", {}).get("language", "und"))
            for s in streams
            if s["codec_type"] == "subtitle"
        ],
    )


def check_times(op, options, metadata):
    if op == "frames":
        require(all(t < metadata["duration"] for t in options["at"]), "取帧时间超出视频时长。")
    if op == "clip":
        require(options["end"] <= metadata["duration"] + 0.001, "截取区间超出视频时长。")


def ffmpeg(source, output, args, before=(), timeout=300, frame=False):
    log = invoke(
        [
            binary("ffmpeg"),
            "-hide_banner",
            "-loglevel",
            "info" if frame else "error",
            "-nostdin",
            "-n",
            "-protocol_whitelist",
            "file",
            *before,
            "-i",
            source,
            *args,
            output,
        ],
        timeout=timeout,
        as_json=False,
        capture_log=True,
    )
    if not output.is_file() or not output.stat().st_size:
        raise Failure("invalid_response")

    if frame:
        match = re.search(r"showinfo[^\n]*\bn:\s*0\s+pts:\s*-?\d+\s+pts_time:\s*(\S+)", log)
        if not match:
            raise Failure("invalid_response")
        return float(match.group(1))


def frame_result(files, times, actual):
    return Result(
        {
            "frames": [
                {"time": t, "actual_time": a, "path": str(p)}
                for t, a, p in zip(times, actual, files, strict=True)
            ]
        },
        {"mode": "sampled", "requested": len(times), "returned": len(files), "complete": False},
    )


def clip_result(out, start, end):
    meta = probe(out)
    if abs(meta["duration"] - (end - start)) > 0.5:
        raise Failure("invalid_response")
    return Result(
        {"path": str(out), "start": start, "end": end, **meta},
        {"mode": "interval", "start": start, "end": end, "complete": False},
    )


class FFmpeg:
    name = "ffmpeg"
    capabilities = {("local", x) for x in ("info", "frames", "clip", "subtitles")}

    def run(self, request, directory):
        src = Path(request.source.url)
        o = request.options
        meta = probe(src)
        op = request.operation
        check_times(op, o, meta)
        if op == "info":
            return Result({"title": src.name, "path": str(src), **meta})
        if op == "frames":
            files = []
            actual = []
            for i, t in enumerate(o["at"]):
                out = directory / f"frame-{i:02}-{t:.3f}.jpg"
                pts = ffmpeg(
                    src,
                    out,
                    [
                        "-map",
                        "0:v:0",
                        "-frames:v",
                        "1",
                        "-an",
                        "-sn",
                        "-vf",
                        f"showinfo,scale='min({o['width']},iw)':-2",
                        "-q:v",
                        "2",
                    ],
                    ["-copyts", "-start_at_zero", "-ss", t],
                    timeout=45,
                    frame=True,
                )
                actual.append(pts)
                files.append(out)
            return frame_result(files, o["at"], actual)
        if op == "clip":
            out = directory / "clip.mp4"
            audio = ["-an"] if o["video_only"] else ["-map", "0:a:0?", "-c:a", "aac"]
            ffmpeg(
                src,
                out,
                [
                    "-t",
                    o["end"] - o["start"],
                    "-map",
                    "0:v:0",
                    *audio,
                    "-c:v",
                    "libx264",
                    "-crf",
                    "18",
                    "-preset",
                    "veryfast",
                    "-pix_fmt",
                    "yuv420p",
                    "-movflags",
                    "+faststart",
                    "-map_metadata",
                    "-1",
                ],
                ["-ss", o["start"]],
                timeout=900,
            )
            return clip_result(out, o["start"], o["end"])
        track = next((t for t in meta["subtitles"] if o["language"] in ("auto", t["language"])), None)
        if not track:
            raise Failure("no_subtitles")
        out = directory / "captions.vtt"
        ffmpeg(src, out, ["-map", f"0:{track['index']}", "-c:s", "webvtt"])
        return subtitle_result(out, track["language"])


def subtitle_result(out, language):
    text = out.read_text(encoding="utf-8-sig", errors="replace")
    if not text.strip():
        raise Failure("no_subtitles")
    return Result(
        {"path": str(out), "language": language, "text": text[:18000]},
        {"mode": "track", "truncated": len(text) > 18000, "complete": len(text) <= 18000},
    )


class Reader:
    name = "reader"
    capabilities = {
        ("local", "frames"),
        ("local", "clip"),
        ("bilibili", "preview"),
        ("bilibili", "search"),
        ("bilibili", "comments"),
        ("bilibili", "download"),
        ("youtube", "download"),
    }

    def run(self, r, directory):
        o, p, op = r.options, r.profile, r.operation
        work = paths(p)[1] / "reader"
        if op == "search":
            if not state(p, "bilibili").is_file():
                raise Failure("not_installed", "未配置 B 站登录搜索。")
            res = reader(
                p,
                "search",
                r.source.id,
                "--page",
                o["page"],
                "--page-size",
                o["limit"],
                "--include-cached",
            )
            if (res.get("authentication") or {}).get("authenticated") is not True:
                raise Failure("login_required")
            return page(
                [
                    {
                        "title": item.get("title"),
                        "author": item.get("uploader"),
                        "url": item["url"],
                        "duration": item.get("duration_seconds"),
                    }
                    for item in res["items"][: o["limit"]]
                ],
                total=res.get("total_results"),
            )
        if op in ("preview", "comments"):
            if not state(p, "bilibili").is_file():
                raise Failure("login_required")
            args = (
                ["preview", r.source.url, "--max-frames", str(min(o["limit"], 24))]
                if op == "preview"
                else [
                    "comments",
                    r.source.url,
                    "--page",
                    str(o["page"]),
                    "--page-size",
                    str(min(o["limit"], 20)),
                ]
            )
            res = reader(p, *args)
            if res.get("status") in {"blocked", "failed"}:
                raise Failure("challenge" if res["status"] == "blocked" else "unavailable")
            if op == "comments":
                from .public import comments

                part = comments(res.get("items", res.get("comments", [])), o["limit"])
                part.coverage.update(
                    total=res.get("reported_total"), complete=bool(res.get("collection_complete"))
                )
                return part
            frames = []
            for i, v in enumerate(res["frames"]):
                path = inside(v["path"], work)
                dest = directory / f"preview-{i}.jpg"
                shutil.copyfile(path, dest)
                frames.append({"time": v.get("timestamp_seconds", v.get("time")), "path": str(dest)})
            return Result(
                {"frames": frames}, {"mode": "sampled", "complete": False, "returned": len(frames)}
            )
        if op == "download":
            if o["video_only"] or state(p, r.site).exists() and r.site == "youtube":
                raise Failure("unsupported", "Reader 无法保持所选轨道或登录身份。")
            # Preserve the adapter's quality contract by requiring explicit native selection.
            if o["quality"] != "best":
                raise Failure("unsupported", "Reader 下载仅支持 --quality best。")
        if r.site == "local":
            check_times(op, o, probe(r.source.url))
        res = reader(p, "open", r.source.url, "--media-only", "--wait", "25", timeout=900)
        if op == "download":
            path = inside(res["path"], work)
            out = directory / ("source" + path.suffix)
            shutil.copyfile(path, out)
            return Result({"path": str(out), "title": res.get("title"), **probe(out)})
        sid = res["session_id"]
        if op == "clip":
            if o["video_only"] and res["metadata"].get("has_audio"):
                raise Failure("unsupported")
            data = reader(
                p, "media", sid, "clip", "--range", o["start"], o["end"], "--wait", "25", timeout=900
            )
            src = inside(data["clips"][0]["path"], work)
            out = directory / "clip.mp4"
            shutil.copyfile(src, out)
            return clip_result(out, o["start"], o["end"])
        files = []
        actual = []
        # Reader delivers up to 8 per page. Small batches also bound IPC memory.
        for offset in range(0, len(o["at"]), 4):
            times = o["at"][offset : offset + 4]
            data = reader(
                p,
                "read",
                sid,
                "--timestamps",
                ",".join(map(str, times)),
                "--width",
                o["width"],
                "--no-verify",
                "--no-temporal",
                "--wait",
                "25",
            )
            frames = data["visual"]["frames"]
            for t in times:
                v = next(
                    (
                        f
                        for f in frames
                        if abs(f.get("requested_timestamp_seconds", f["timestamp_seconds"]) - t) < 0.002
                    ),
                    None,
                )
                if not v:
                    raise Failure("invalid_response")
                actual.append(v["timestamp_seconds"])
                src = inside(v["path"], work)
                out = directory / f"frame-{len(files):02}-{t:.3f}.jpg"
                shutil.copyfile(src, out)
                files.append(out)
        return frame_result(files, o["at"], actual)
