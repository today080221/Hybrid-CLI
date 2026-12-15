"""Launch a dedicated, user-controlled Chrome profile for YouTube."""

import json
import os
import subprocess
from pathlib import Path

from filelock import FileLock

from .base import MESSAGES, NODE, Failure, binary, child_env, inside, invoke, paths, require
from .model import Result, page, video_info

SIGN_IN = "https://www.youtube.com/signin?next=%2F"


def browser_home(profile):
    base = paths(profile)[0]
    return base / "youtube-chrome"


def start_chrome(profile):
    require(os.name == "nt", "此登录入口当前支持 Windows。")
    home = browser_home(profile)
    require(home.resolve() == home.absolute() and not home.is_junction(), "专用窗口需要独立的本机目录。")
    require(not home.exists() or (home / ".hybrid-browser").is_file(), "请选择新的本机账号别名。")
    for variable in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        base = os.getenv(variable)
        if not base:
            continue
        exe = Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe"
        if exe.is_file():
            home.mkdir(mode=0o700, parents=True, exist_ok=True)
            (home / ".hybrid-browser").touch(exist_ok=True)
            binding(profile).unlink(missing_ok=True)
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
                    SIGN_IN,
                ],
                env=chrome_env(profile),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
    raise Failure("not_installed", "未找到 Chrome。请先安装 Google Chrome，或选择已有的 YouTube 文件。")


def binding(profile):
    return browser_home(profile) / ".hybrid-authorized"


def connected(profile):
    return binding(profile).is_file()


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


def run_chrome(profile, action, **params):
    require(action in ("verify", "search", "info", "frames"))
    home = browser_home(profile)
    if not (home / ".hybrid-browser").is_file() or (action != "verify" and not connected(profile)):
        raise Failure("not_installed", "请先在 YouTube 登录向导里连接 Chrome。")
    require(home.resolve() == home.absolute() and not home.is_junction())
    with FileLock(str(home.parent / "youtube.lock"), timeout=10):
        result = invoke(
            [binary("node"), NODE.parent / "youtube.mjs"],
            profile,
            timeout=135,
            env=chrome_env(profile),
            stdin=json.dumps({"profile": profile, "action": action, **params}),
        )
    if error := result.get("failure"):
        if error == "busy":
            raise Failure("busy", "请关闭 Hybrid 打开的专用 Chrome 窗口，然后重试。")
        raise Failure(error if error in MESSAGES else "invalid_response")
    return result


def verify_chrome(profile):
    result = run_chrome(profile, "verify")
    if result.get("authenticated") is not True:
        raise Failure("login_required", "未确认登录。请登录 YouTube，看到右上角头像后再关窗。")
    binding(profile).touch()
    return {"status": "authenticated", "authenticated": True, "method": "chrome"}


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
