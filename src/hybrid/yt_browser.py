"""Dedicated, user-controlled Chrome profiles. Browser sessions stay separate per site."""

import json
import os
import subprocess
import sys
import threading
from contextvars import ContextVar
from pathlib import Path

from filelock import FileLock

from .base import MESSAGES, NODE, ROOT, Failure, binary, child_env, inside, invoke, paths, require
from .model import Result, page, video_info

SIGN_IN = "https://www.youtube.com/signin?next=%2F"
SITES = {
    "youtube": SIGN_IN,
    "douyin": "https://www.douyin.com/",
    "zhihu": "https://www.zhihu.com/signin",
    "tieba": "https://tieba.baidu.com/",
    "quora": "https://www.quora.com/",
}


def browser_home(profile, site="youtube"):
    require(site in SITES)
    base = paths(profile)[0]
    return base / f"{site}-chrome"


DOWNLOAD_PAGES = {
    "store": "https://chromewebstore.google.com/detail/get-cookiestxt-locally/cclelndahbckbenkjhflpdbgdldlbecc",
    "youtube": "https://www.youtube.com/robots.txt",
    "extensions": "chrome://extensions/",
}


def prepare_home(home):
    require(home.resolve() == home.absolute() and not home.is_junction(), "专用窗口需要独立的本机目录。")
    require(not home.exists() or (home / ".hybrid-browser").is_file(), "请选择新的本机账号别名。")
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    (home / ".hybrid-browser").touch(exist_ok=True)


def start_chrome(profile, site="youtube", *, download_page=None):
    require(os.name == "nt", "此登录入口当前支持 Windows。")
    home = browser_home(profile, site)
    if download_page is not None:
        require(
            site == "youtube" and connected(profile) and download_page in DOWNLOAD_PAGES,
            "请先连接 YouTube 专用窗口。",
        )
    for variable in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        base = os.getenv(variable)
        if not base:
            continue
        exe = Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe"
        if exe.is_file():
            prepare_home(home)
            if download_page is None:
                binding(profile, site).unlink(missing_ok=True)
            return subprocess.Popen(
                [
                    str(exe),
                    f"--user-data-dir={home}",
                    "--no-first-run",
                    "--no-default-browser-check",
                    "--disable-sync",
                    "--disable-background-mode",
                    "--mute-audio",
                    "--new-window",
                    SITES[site] if download_page is None else DOWNLOAD_PAGES[download_page],
                ],
                env=chrome_env(profile),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
    raise Failure("not_installed", "未找到 Chrome。请先安装 Google Chrome，或选择已有的 YouTube 文件。")


def binding(profile, site="youtube"):
    return browser_home(profile, site) / ".hybrid-authorized"


def connected(profile, site="youtube"):
    return binding(profile, site).is_file()


def chrome_env(profile):
    # Chrome on Windows depends on real OS special folders even for a distinct --user-data-dir.
    # Keep the clean allowlist. Do not forward either user config or the parent process environment.
    env = child_env(profile)
    if os.name == "nt":
        from win32com.shell import shell, shellcon

        for name, csidl in (
            ("APPDATA", shellcon.CSIDL_APPDATA),
            ("LOCALAPPDATA", shellcon.CSIDL_LOCAL_APPDATA),
            ("USERPROFILE", shellcon.CSIDL_PROFILE),
        ):
            env[name] = shell.SHGetFolderPath(0, csidl, None, 0)
        for key in (
            "USERDOMAIN",
            "USERNAME",
            "SESSIONNAME",
            "HOMEDRIVE",
            "HOMEPATH",
            "ALLUSERSPROFILE",
            "PROGRAMDATA",
            "PUBLIC",
        ):
            if key in os.environ:
                env[key] = os.environ[key]
    return env


def _report(event):
    if event["state"] == "waiting_for_user":
        print(
            "请在 Hybrid 专用 Chrome 中完成抖音验证或登录，保留窗口，搜索会自动继续。"
            if event["phase"] == "search"
            else "请在 Hybrid 专用 Chrome 中完成知乎登录或验证，保留窗口，读取会自动继续。",
            file=sys.stderr,
            flush=True,
        )


progress = ContextVar("hybrid_progress", default=_report)


def _interactive(args, profile, *, env, stdin, timeout):
    """Consume the local adapter's status events without exposing upstream diagnostics."""
    try:
        proc = subprocess.Popen(
            args,
            cwd=ROOT,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            encoding="utf-8",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError:
        raise Failure("not_installed") from None
    timer = threading.Timer(timeout, proc.kill)
    timer.daemon = True
    timer.start()
    try:
        with proc, proc.stdin:
            proc.stdin.write(stdin)
            proc.stdin.close()
            for line in proc.stdout:
                result = json.loads(line)
                if not isinstance(result, dict):
                    raise Failure("invalid_response")
                if result.get("state") == "waiting_for_user" and result.get("reason") in (
                    "challenge",
                    "login_required",
                ):
                    progress.get()(
                        {
                            "state": "waiting_for_user",
                            "reason": result["reason"],
                            "phase": result.get("phase")
                            if result.get("phase") in ("comments", "search")
                            else "answer",
                        }
                    )
                elif result.get("state") == "resumed":
                    progress.get()({"state": "resumed"})
                else:
                    return result
            raise Failure("timeout" if not timer.is_alive() else "unavailable")
    finally:
        timer.cancel()


def run_chrome(profile, action, *, site="youtube", **params):
    require(
        action
        in (
            ("verify", "search", "info", "frames")
            if site == "youtube"
            else ("verify", "read", "search", "comments", "answer", "diagnose")
        )
    )
    home = browser_home(profile, site)
    if action in ("answer", "diagnose"):
        require(site == "zhihu")
    if site == "douyin":
        require(action in ("verify", "search"))
    guided = params.get("guided") is True
    search = site == "douyin" and action == "search"
    require(home.resolve() == home.absolute() and not home.is_junction())
    with FileLock(str(home.parent / f"{site}.lock"), timeout=10):
        if search and guided:
            prepare_home(home)
        guest = search and not guided and not connected(profile, site)
        if search:
            params["guest"] = guest
        if not guest and (
            not (home / ".hybrid-browser").is_file()
            or (action != "verify" and not (search and guided) and not connected(profile, site))
        ):
            raise Failure("not_installed", f"请先在本机登录 {site}。")
        runner = _interactive if guided else invoke
        result = runner(
            [binary("node"), NODE.parent / ("youtube.mjs" if site == "youtube" else "community.mjs")],
            profile,
            timeout=435 if guided else 135,
            env=chrome_env(profile),
            stdin=json.dumps({"profile": profile, "site": site, "action": action, **params}),
        )
        if search and guided and result.get("authenticated") is True and "failure" not in result:
            binding(profile, site).touch()
    if error := result.get("failure"):
        if error == "busy":
            raise Failure("busy", "请关闭 Hybrid 打开的专用 Chrome 窗口，然后重试。")
        exc = Failure(error if error in MESSAGES else "invalid_response")
        if site == "zhihu" and isinstance(result.get("diagnostics"), dict):
            exc.diagnostics = result["diagnostics"]
        raise exc
    return result


def verify_chrome(profile, site="youtube", *, interactive=False):
    result = run_chrome(profile, "verify", site=site, interactive=interactive)
    if result.get("authenticated") is not True:
        raise Failure("login_required", f"未确认登录。请登录 {site}，看到账号头像后再关窗。")
    binding(profile, site).touch()
    return {"status": "authenticated", "authenticated": True, "method": "chrome"}


class CommunityChrome:
    name = "community-chrome"
    capabilities = {
        ("zhihu", "read"),
        ("zhihu", "answer"),
        ("zhihu", "diagnose"),
        ("zhihu", "search"),
        ("zhihu", "comments"),
        ("tieba", "search"),
        ("tieba", "read"),
        ("tieba", "comments"),
        ("quora", "search"),
        ("quora", "read"),
    }

    def run(self, r, directory):
        o = r.options
        require(o["page"] == 1, "网页登录通道只读取当前页。")
        if r.operation == "comments" and r.site == "zhihu":
            require("/answer/" in r.source.url, "请提供具体的回答链接。")
        data = run_chrome(
            r.profile,
            r.operation,
            site=r.site,
            id=r.source.id,
            limit=o["limit"],
            target=r.source.url,
            images=o["images"],
            guided=o.get("guided", False),
            full=o["full"],
        )
        details = data.get("diagnostics")
        allow_empty = isinstance(details, dict) and (
            r.operation == "diagnose"
            or (r.operation == "comments" and details.get("comments") == "empty")
        )
        if not isinstance(data.get("items"), list) or (not data["items"] and not allow_empty):
            raise Failure("invalid_response")
        out = page(data["items"][: o["limit"]], mode="partial", title=data.get("title"))
        if details:
            out.data["diagnostics"] = details
            if r.operation == "answer":
                out.data["comments"] = data.get("comments", [])
                out.coverage["comments_returned"] = len(out.data["comments"])
        out.coverage.update(full_requested=o["full"], rendered_page=True)
        return out


class YouTubeChrome:
    name = "youtube-chrome"
    capabilities = {("youtube", op) for op in ("info", "frames", "search")}

    def run(self, r, directory):
        o = r.options
        if r.operation == "search":
            require(o["page"] == 1, "当前只支持搜索首页。")
            data = run_chrome(r.profile, "search", id=r.source.id, limit=o["limit"])
            return page(
                [
                    {"title": v["title"], "url": "https://www.youtube.com/watch?v=" + v["id"]}
                    for v in data["items"]
                ]
            )
        if r.operation == "info":
            data = run_chrome(r.profile, "info", id=r.source.id)
            return video_info(
                data["title"],
                data["duration"] or None,
                author=data.get("author"),
                playable=data.get("playable"),
            )
        require(r.operation == "frames" and directory is not None)
        data = run_chrome(
            r.profile,
            "frames",
            id=r.source.id,
            times=o["at"],
            output=str(directory),
            width=o["width"],
            cap=4320 if o["quality"] == "best" else int(o["quality"][:-1]),
        )
        frames = []
        for t, row in zip(o["at"], data["frames"], strict=True):
            path = inside(directory / row["file"], directory)
            require(path.is_file() and path.suffix == ".jpg")
            frames.append(
                {
                    "time": t,
                    "player_time": row["position"],
                    "actual_time": row.get("actual"),
                    "path": str(path),
                }
            )
        return Result(
            {"frames": frames},
            {
                "mode": "sampled",
                "method": "player_frame",
                "complete": False,
                "requested": len(o["at"]),
                "returned": len(frames),
            },
        )
