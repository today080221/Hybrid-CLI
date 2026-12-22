"""Shared command implementations. Diagnostics never access live accounts."""

import importlib.metadata as md
import json
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .accounts import status
from .base import NODE, ROOT, RUNTIME, SITES, Failure, binary, inside, profile_name, require, settings


def doctor(profile="default"):
    profile_name(profile)

    def pkg(name, dist):
        if not binary(name).is_file():
            return None
        env = binary(name).parents[1]
        libs = (
            env / "Lib" / "site-packages"
            if sys.platform == "win32"
            else next((env / "lib").glob("python*/site-packages"), env)
        )
        return next(
            (
                x.version
                for x in md.distributions(path=[str(libs)])
                if x.name and x.name.lower().replace("_", "-") == dist
            ),
            None,
        )

    def nodepkg(name):
        p = NODE / name / "package.json"
        return json.loads(p.read_text(encoding="utf8"))["version"] if p.is_file() else None

    checks = {
        "ffmpeg": bool(shutil.which("ffmpeg")),
        "ffprobe": bool(shutil.which("ffprobe")),
        "node": bool(shutil.which("node")),
        "yt-dlp": pkg("ytdlp", "yt-dlp"),
        "reader": pkg("reader", "agent-video-reader"),
        "quora": pkg("quora", "quora-api-mcp"),
        "opencli": nodepkg("@jackwener/opencli"),
        "dsh-tieba": nodepkg("dsh-plugin-tieba"),
        "zhihu-mcp": Path(settings().get("tools", {}).get("zhihu_mcp_script", ""))
        .expanduser()
        .is_file(),
    }
    return {
        "ok": all(checks[n] for n in ("ffmpeg", "ffprobe", "node", "yt-dlp", "reader")),
        "tieba_browser": any((RUNTIME / "browsers").glob("chromium_headless_shell-*")),
        "python": sys.version.split()[0],
        "mcp": md.version("mcp"),
        "dependencies": checks,
        "accounts": status(profile),
        "profile": profile,
        "storage": settings()["storage"],
        "free_mib": shutil.disk_usage(ROOT).free // (1024**2),
        "network_tested": False,
    }


def search(
    client,
    query,
    sites,
    profile="default",
    limit=10,
    provider=None,
    page=1,
    *,
    author=None,
    guided=False,
):
    require(isinstance(sites, list) and 1 <= len(sites) <= len(SITES) - 1)
    require(all(isinstance(site, str) and "search" in client.routes.get(site, {}) for site in sites))
    sites = list(dict.fromkeys(sites))
    require(type(guided) is bool)
    require(
        sites == ["douyin"] or (author is None and not guided), "作者筛选和人工验证仅支持单独搜索抖音。"
    )

    def one(site):
        extra = {"author": author, "guided": guided} if site == "douyin" else {}
        return client.execute(
            "search",
            query,
            site=site,
            profile=profile,
            provider=provider,
            limit=limit,
            page=page,
            **extra,
        )

    if len(sites) == 1:
        # Keep interactive progress on the calling visit's context.
        groups = {sites[0]: one(sites[0])}
    else:
        with ThreadPoolExecutor(max_workers=3) as pool:
            groups = dict(zip(sites, pool.map(one, sites), strict=True))
    return {
        "ok": any(x["ok"] for x in groups.values()),
        "all_succeeded": all(x["ok"] for x in groups.values()),
        "results": groups,
    }


def save_copy(data, profile, folder):
    """Explicit retention. Refuse to overwrite, or to promote unrelated local files."""
    require(data.get("ok") and data.get("operation") in ("download", "clip", "subtitles"))
    src = inside(data["data"]["path"], RUNTIME / "cache")
    dest = Path(folder).resolve() if folder else RUNTIME / "library" / profile_name(profile)
    require(not dest.is_relative_to(RUNTIME / "cache"))
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / (src.parent.name + "-" + src.name)
    if target.exists():
        raise Failure("invalid_input", "保存位置已有同名文件，未覆盖。")
    with src.open("rb") as f, target.open("xb") as out:
        shutil.copyfileobj(f, out)
    data["saved_path"] = str(target)
    return data
