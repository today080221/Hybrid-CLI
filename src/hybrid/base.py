"""Settings, errors and the process boundary shared by adapters."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tomllib
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUNTIME = ROOT / ".runtime"
PRIVATE = ROOT / ".codex" / "private"
NODE = ROOT / "integrations" / "node" / "node_modules"
SITES = ("bilibili", "youtube", "douyin", "tieba", "zhihu", "quora", "local")
FORMATS = {".mp4", ".mov", ".webm", ".mkv", ".m4v", ".avi", ".flv", ".ts"}
RETRY = {"not_installed", "unavailable", "invalid_response", "unsupported"}
# Never forward downloader diagnostics, signed URLs or environment strings to the caller.
MESSAGES = {
    "login_required": "登录状态缺失或已过期，请检查所选账号。",
    "challenge": "平台要求人工验证，未切换账号或重试。",
    "forbidden": "平台不允许访问此内容。",
    "rate_limited": "平台限流，请稍后再试。",
    "invalid_response": "上游数据与适配器约定不符。",
    "unavailable": "上游请求失败，请检查网络及依赖版本。",
    "not_installed": "所需依赖尚未安装，请运行 hybrid doctor。",
    "timeout": "操作超时。",
    "unsupported": "当前提供方不支持该能力。",
    "invalid_input": "输入不符合要求。",
    "quota": "缓存空间或单项预算不足。",
    "busy": "资源正在被其他任务使用。",
    "cancelled": "专用窗口已关闭，本次读取已取消。",
    "redirected": "页面已跳转，未读取其他内容。",
    "foreign_origin": "页面离开了指定站点，已停止。",
    "not_found": "站点未找到该页。",
    "no_subtitles": "该来源没有匹配的公开字幕轨道。",
    "internal": "操作失败，未转发原始错误以保护本地信息。",
    "interaction_required": "此接口需要先由用户在本机登录或绑定专用配置。",
}


class Failure(Exception):
    def __init__(self, code, message=None):
        self.code = code
        self.message = message or MESSAGES.get(code, code)
        super().__init__(self.message)


def require(condition, reason=None):
    if not condition:
        raise Failure("invalid_input", reason)


def profile_name(value):
    require(
        isinstance(value, str)
        and re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", value)
        and not re.fullmatch(r"con|aux|prn|nul|com\d|lpt\d", value),
        "配置别名须以小写字母开头，仅允许小写字母、数字、短横线和下划线。",
    )
    return value


def settings():
    base = tomllib.loads((ROOT / "hybrid.toml").read_text(encoding="utf-8-sig"))
    path = ROOT / "hybrid.local.toml"
    if path.exists():
        user = tomllib.loads(path.read_text(encoding="utf-8-sig"))
        for site, routes in user.pop("sites", {}).items():
            require(site in SITES)
            base["sites"][site].update(routes)
        for section, entries in user.items():
            require(section in {"storage", "profiles", "network", "tools"})
            base.setdefault(section, {}).update(entries)
    opts = base["storage"]
    require(128 <= int(opts["quota_mib"]) <= 1048576 and 1 <= int(opts["retention_days"]) <= 3650)
    for routes in base["sites"].values():
        for providers in routes.values():
            require(isinstance(providers, list) and all(isinstance(n, str) for n in providers))
    return base


def binary(name):
    if name in ("ytdlp", "reader", "quora", "core"):
        return RUNTIME / "envs" / name / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    return Path(shutil.which(name) or (RUNTIME / "missing" / name))


def paths(profile):
    profile_name(profile)
    return PRIVATE / "accounts" / profile, RUNTIME / "work" / profile


def proxy():
    # Reuse the host proxy. No connectivity probe, credentials or proxy switching.
    url = settings().get("network", {}).get("proxy")
    if url:
        require(re.fullmatch(r"https?://(127\.0\.0\.1|localhost):[0-9]{1,5}", url))
        return url
    if os.name == "nt":
        import winreg

        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"
            ) as key:
                if winreg.QueryValueEx(key, "ProxyEnable")[0]:
                    raw = winreg.QueryValueEx(key, "ProxyServer")[0]
                    if re.fullmatch(r"(?:127\.0\.0\.1|localhost):\d+", raw):
                        return "http://" + raw
        except OSError:
            pass
    return None


def child_env(profile):
    account, work = paths(profile)
    keys = {
        "SYSTEMROOT",
        "WINDIR",
        "COMSPEC",
        "PATHEXT",
        "PATH",
        "PROGRAMFILES",
        "PROGRAMFILES(X86)",
        "PROCESSOR_ARCHITECTURE",
        "NUMBER_OF_PROCESSORS",
        "LANG",
        "SYSTEMDRIVE",
        "NO_PROXY",
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
    }
    env = {k: v for k, v in os.environ.items() if k.upper() in keys}
    account.mkdir(mode=0o700, parents=True, exist_ok=True)
    for directory in (work / "tmp", work / "config", work / "local", work / "reader"):
        directory.mkdir(exist_ok=True, parents=True)
    if url := proxy():
        env["HTTP_PROXY"] = env["HTTPS_PROXY"] = url
    env.update(
        HOME=str(work),
        USERPROFILE=str(work),
        APPDATA=str(work / "config"),
        LOCALAPPDATA=str(work / "local"),
        TEMP=str(work / "tmp"),
        TMP=str(work / "tmp"),
        TMPDIR=str(work / "tmp"),
        PYTHONDONTWRITEBYTECODE="1",
        PYTHONNOUSERSITE="1",
        PYTHONUTF8="1",
        PYTHONIOENCODING="utf-8",
        UV_CACHE_DIR=str(RUNTIME / "uv-cache"),
        XDG_CACHE_HOME=str(work / "cache"),
        VIDEO_READER_HOME=str(work / "reader"),
        VIDEO_READER_CONFIG=str(work / "reader" / "config.json"),
        HF_HUB_OFFLINE="1",
        HF_HUB_DISABLE_TELEMETRY="1",
        QUORA_MCP_READ_ONLY="1",
        PLAYWRIGHT_BROWSERS_PATH=str(RUNTIME / "browsers"),
        DSH_TIEBA_HOME=str(account / "tieba"),
        QUORA_MCP_HOME=str(account / "quora"),
        OPENCLI_WINDOW="background",
        OPENCLI_SITE_SESSION="ephemeral",
    )
    return env


def classify(text):
    s = text.lower()
    for k, words in (
        (
            "challenge",
            (
                "target_blocked",
                "returned code -412",
                "http error 412",
                "captcha",
                "not a bot",
                "verification required",
                "验证码",
                "人机验证",
                "风控",
            ),
        ),
        ("rate_limited", ("429 too many", "status 429", "-352", "rate limit", "请求频繁")),
        (
            "login_required",
            (
                "not_signed_in",
                "not configured at windows user scope",
                "login_required",
                "login required",
                "authentication required",
                "sign in",
                "未登录",
                "登录态",
                "请登录",
                "cookie expired",
                "not authenticated",
                "not connected",
                "session expired",
            ),
        ),
        (
            "forbidden",
            (
                "http error 403",
                "forbidden",
                "private video",
                "not available in your country",
                "members-only",
                "paid_content",
                "drm protected",
                "permission denied",
                "scope_denied",
            ),
        ),
        ("unsupported", ("requested format is not available",)),
        ("no_subtitles", ("no subtitles", "no_subtitles", "无字幕")),
        ("not_installed", ("no module named", "cannot find module")),
    ):
        if any(x in s for x in words):
            return Failure(k)
    return Failure("unavailable")


def invoke(args, profile="default", timeout=90, env=None, stdin=None, as_json=True, capture_log=False):
    if not Path(args[0]).is_file():
        raise Failure("not_installed")
    try:
        proc = subprocess.run(
            [str(x) for x in args],
            cwd=ROOT,
            env=env or child_env(profile),
            input=stdin,
            stdin=None if stdin is not None else subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired:
        raise Failure("timeout") from None
    except OSError:
        raise Failure("not_installed") from None
    if proc.returncode:
        raise classify(proc.stderr[-5000:] + "\n" + proc.stdout[:3000])
    if capture_log:
        return proc.stderr
    if not as_json:
        return proc.stdout
    try:
        data = json.loads(proc.stdout.lstrip("\ufeff"))
    except ValueError:
        raise Failure("invalid_response") from None
    if isinstance(data, dict) and (data.get("error") or data.get("isError")):
        raise classify(proc.stdout[:2500])
    return data


def inside(path, root):
    p = Path(path).resolve()
    require(p.is_relative_to(root.resolve()), "提供方返回了超出授权目录的文件。")
    return p


def clean(value):
    """Basic output hygiene, also applied before caching normalized results."""
    if isinstance(value, dict):
        return {
            str(k): clean(v)
            for k, v in value.items()
            if not re.search(
                r"(?i)cookie|authorization|secret|password|access_token|refresh_token|http_headers",
                str(k),
            )
        }
    if isinstance(value, list):
        return [clean(v) for v in value]
    if isinstance(value, str):
        value = re.sub(
            r"(?i)(?:https?://)[^\s?]+\?[^\s]*(?:token|signature|auth_key|w_rid|sessdata|cookie)=[^\s]*",
            "[private url]",
            value,
        )
        return re.sub(
            r"(?i)\b(sessdata|bili_jct|sid|access_token|refresh_token|authorization|cookie)\s*[:=]\s*[^\s]+",
            r"\1=[redacted]",
            value,
        )
    return value


@contextmanager
def translate_errors():
    from filelock import Timeout

    try:
        yield
    except Timeout:
        raise Failure("busy") from None
    except (ValueError, KeyError, TypeError, IndexError):
        raise Failure("invalid_response") from None
