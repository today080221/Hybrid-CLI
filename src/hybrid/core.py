"""One capability router shared by Python, CLI and MCP."""

from __future__ import annotations

import math
from dataclasses import replace
from pathlib import Path

from .base import RETRY, Failure, clean, require, settings, translate_errors
from .model import Provider, Request, Result, Source
from .store import Store
from .yt_browser import CommunityChrome, YouTubeChrome, connected


def builtin():
    from .community import OpenCLI, Quora, Tieba, Zhihu
    from .download import YtDlp
    from .media import FFmpeg, Reader
    from .public import BiliPublic

    return [
        FFmpeg(),
        Reader(),
        YtDlp(),
        BiliPublic(),
        Tieba(),
        OpenCLI(),
        Zhihu(),
        Quora(),
        YouTubeChrome(),
        CommunityChrome(),
    ]


class Client:
    """Inject independently implemented Provider instances or use the locked defaults."""

    def __init__(self, providers: list[Provider] | None = None, routes=None, store=None):
        providers = builtin() if providers is None else providers
        self.adapters = {p.name: p for p in providers}
        require(len(self.adapters) == len(providers), "提供方名称重复。")
        self.routes = routes if routes is not None else settings()["sites"]
        self.store = store or Store()
        for site, ops in self.routes.items():
            for op, names in ops.items():
                for n in names:
                    require(
                        n in self.adapters and (site, op) in self.adapters[n].capabilities,
                        f"路由未实现 {site}.{op} / {n}",
                    )

    def capabilities(self):
        return {
            "routes": self.routes,
            "providers": {
                n: sorted(f"{s}.{op}" for s, op in p.capabilities) for n, p in self.adapters.items()
            },
            "schema": "hybrid/v1",
        }

    def _route(self, r, preferred=None):
        names = self.routes.get(r.site, {}).get(r.operation, [])
        if "community-chrome" in names and not preferred:
            if connected(r.profile, r.site):
                names = ["community-chrome"]
            else:
                names = [n for n in names if n != "community-chrome"]
        if r.site == "youtube" and "youtube-chrome" in names and not preferred:
            # Bind the selected account explicitly. Do not silently switch identities.
            names = (
                ["youtube-chrome"]
                if connected(r.profile)
                else [n for n in names if n != "youtube-chrome"]
            )
        if preferred:
            require(preferred in names, "指定的提供方没有在此站点能力下启用。")
            names = [preferred]
        tried = []
        for i, name in enumerate(names):
            p = self.adapters[name]
            try:
                with translate_errors():
                    if r.operation in ("download", "frames", "clip", "subtitles", "preview"):
                        res, hit = self.store.artifact(r, p)
                    else:
                        res, hit = p.run(r, None), False
                    if not isinstance(res, Result) or not isinstance(res.data, dict):
                        raise Failure("invalid_response")
                return dict(
                    provider=name, cached=hit, attempts=tried, data=res.data, coverage=res.coverage
                )
            except Failure as exc:
                tried.append({"provider": name, "error": exc.code})
                if exc.code not in RETRY or i + 1 == len(names):
                    exc.attempts = tried
                    raise
        raise Failure("unsupported", f"未配置 {r.site}.{r.operation}。")

    def execute(
        self, operation, source, *, profile="default", provider=None, download_provider=None, **options
    ):
        try:
            r = Request.make(operation, source, profile, **options)
            src = r.source
            extra = {}
            if operation in ("clip", "frames", "storyboard"):
                browser_frames = (
                    r.site == "youtube"
                    and operation in ("frames", "storyboard")
                    and not download_provider
                    and (
                        provider == "youtube-chrome"
                        or (
                            not provider
                            and connected(profile)
                            and "youtube-chrome" in self.routes.get("youtube", {}).get("frames", [])
                        )
                    )
                )
                if browser_frames:
                    provider = "youtube-chrome"
                if r.site != "local" and not browser_frames:
                    require(r.site in ("bilibili", "youtube"))
                    acquired = self._route(
                        replace(
                            r,
                            operation="download",
                            options={k: r.options[k] for k in ("quality", "video_only", "refresh")},
                        ),
                        download_provider,
                    )
                    path = Path(acquired["data"]["path"])
                    r = replace(r, source=Source("local", path.name, str(path)))
                    extra["acquisition"] = {k: acquired[k] for k in ("provider", "attempts", "cached")}
                if operation == "storyboard":
                    info = self._route(
                        replace(r, operation="info"), "youtube-chrome" if browser_frames else None
                    )["data"]
                    require(info.get("duration"), "此视频没有可用于采样的固定时长。")
                    o = r.options
                    end = min(info["duration"], o.get("end", info["duration"]))
                    require(end > o["start"])
                    n = math.ceil((end - o["start"]) / o["interval"])
                    count = min(n, 24)
                    step = o["interval"] if n <= 24 else (end - o["start"]) / 24
                    times = [round(o["start"] + i * step, 6) for i in range(count)]
                    r = replace(r, operation="frames", options={**o, "at": times})
                    extra.update(effective_interval=step)
            out = self._route(r, provider)
            return clean(
                dict(
                    schema="hybrid/v1",
                    ok=True,
                    operation=operation,
                    site=src.site,
                    source=src.url or src.id,
                    profile=profile,
                    **extra,
                    **out,
                )
            )
        except Failure as exc:
            return dict(
                schema="hybrid/v1",
                ok=False,
                operation=operation,
                error={"code": exc.code, "message": exc.message},
                attempts=getattr(exc, "attempts", []),
            )
        except (TypeError, ValueError):
            return fail("invalid_input")
        except Exception:
            return fail("internal")


def fail(code):
    return {
        "schema": "hybrid/v1",
        "ok": False,
        "error": {"code": code, "message": Failure(code).message},
    }
