"""Local account lifecycle. No credentials accepted via the agent API."""

import hashlib
import json
import os
import re
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from filelock import FileLock

from .base import (
    NODE,
    RUNTIME,
    Failure,
    binary,
    child_env,
    classify,
    invoke,
    paths,
    require,
    settings,
    translate_errors,
)
from .yt_browser import binding, browser_home, connected, run_chrome


def reader_config(profile):
    acct, work = paths(profile)
    folder = work / "reader"
    folder.mkdir(parents=True, exist_ok=True)
    config = folder / "config.json"
    if not config.is_file():
        with FileLock(str(folder / "config.lock"), timeout=10):
            if not config.exists():
                config.write_text(
                    json.dumps(
                        {
                            "bilibili_auth": {"directory": str(acct / "bilibili")},
                            "gemini": {"enabled": False},
                            "vision": {"enabled": False},
                        }
                    ),
                    encoding="utf8",
                )
    return config


def reader(profile, *args, timeout=100):
    reader_config(profile)
    result = invoke([binary("reader"), "-I", "-B", "-m", "video_reader.cli", *args], profile, timeout)
    deadline = time.monotonic() + timeout
    while result.get("job_id") and result.get("status") in {"running", "queued", "pending", "starting"}:
        if time.monotonic() > deadline:
            raise Failure("timeout")
        result = invoke(
            [
                binary("reader"),
                "-I",
                "-B",
                "-m",
                "video_reader.cli",
                "job",
                "result",
                result["job_id"],
                "--wait",
                "20",
            ],
            profile,
            35,
        )
    if result.get("status") in ("failed", "timed_out", "cancelled", "unknown"):
        raise classify(str(result.get("error", "")))
    return result


def state(profile, site):
    a, _ = paths(profile)
    return {
        "bilibili": a / "bilibili" / "credential.json",
        "youtube": a / "youtube.dpapi",
        "tieba": a / "tieba" / "cookies.json",
        "quora": a / "quora" / "session.json",
    }.get(site)


def status(profile):
    out = {
        s: ("stored_unverified" if state(profile, s).is_file() else "absent")
        for s in ("bilibili", "youtube", "quora", "tieba")
    } | {"opencli": "bound_unverified" if alias(profile) else "not_bound"}
    out["youtube_downloader"] = out["youtube"]
    out["zhihu"] = out["douyin"] = "absent"
    for site in ("youtube", "zhihu", "quora", "tieba", "douyin"):
        if connected(profile, site):
            out[site] = "browser_stored_unverified"
        elif out[site] == "absent" and (browser_home(profile, site) / ".hybrid-browser").is_file():
            out[site] = "browser_profile_only"
    return out


def alias(profile):
    val = settings().get("profiles", {}).get(profile, {}).get("opencli")
    if val:
        require(isinstance(val, str) and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,61}", val))
    return val


def scope(profile, site):
    # A non-secret identifier, never derived from the contents of a cookie.
    p = state(profile, site)
    if site == "youtube" and connected(profile):
        key = binding(profile).stat().st_mtime_ns
        key2 = p.stat().st_mtime_ns if p.is_file() else 0
        return f"yt:{key}:{key2}"
    if p and p.exists():
        if site == "bilibili":
            # Video Reader rewrites verified_at even on a read. Key by login, not by file mtime.
            try:
                record = json.loads(p.read_bytes())
                marker, issued = record["account_marker"], record["created_at"]
                if marker and issued:
                    return hashlib.sha256(f"bili:{profile}:{marker}:{issued}".encode()).hexdigest()
            except (ValueError, OSError, TypeError, KeyError):
                pass
        st = p.stat()
        return f"{st.st_mtime_ns}-{st.st_size}"
    return "anonymous"


def youtube_data(source_path):
    src = Path(source_path)
    require(not str(src).startswith("\\\\") and not src.is_symlink(), "请选择本机文件。")
    require(src.is_file() and 0 < src.stat().st_size < 2_000_000, "请选择有效的站点导出文件。")
    try:
        records = src.read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeError):
        raise Failure("invalid_input", "无法读取，请重新选择 Netscape 格式的 txt 文件。") from None
    lines = []
    for line in records:
        if not line or (line.startswith("#") and not line.startswith("#HttpOnly_")):
            continue
        fields = line.split("\t")
        require(len(fields) == 7, "文件格式错误，请使用 Netscape 格式。")
        host = fields[0].removeprefix("#HttpOnly_").lstrip(".").lower()
        require(
            bool(re.fullmatch(r"(?:[a-z0-9-]+\.)*youtube\.com", host)),
            "文件包含其他网站。请只导出当前 YouTube 站点，不要使用 Export All Cookies。",
        )
        require(
            fields[1] in {"TRUE", "FALSE"}
            and fields[3] in {"TRUE", "FALSE"}
            and fields[4].isdigit()
            and fields[2].startswith("/")
            and fields[5],
            "文件格式错误，请使用 Netscape 格式。",
        )
        lines.append(line)
    require(bool(lines), "没有 YouTube 记录，请在 YouTube 页面选择 Netscape 格式。")
    return ("# Netscape HTTP Cookie File\r\n" + "\r\n".join(lines) + "\r\n").encode()


def store_youtube(profile, data):
    require(os.name == "nt", "本机导入需要 Windows DPAPI。")
    import win32crypt

    dest = state(profile, "youtube")
    dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    blob = win32crypt.CryptProtectData(data, "Hybrid YouTube", None, None, None, 1)
    with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as out:
        out.write(blob)
    Path(out.name).replace(dest)
    return {"site": "youtube", "profile": profile, "status": "stored_unverified"}


def import_youtube(profile, source_path):
    return store_youtube(profile, youtube_data(source_path))


@contextmanager
def youtube_session(profile):
    p = state(profile, "youtube")
    if not p.is_file():
        yield None
        return
    import win32crypt

    try:
        raw = win32crypt.CryptUnprotectData(p.read_bytes(), None, None, None, 1)[1]
    except Exception:
        raise Failure("login_required") from None
    with tempfile.TemporaryDirectory(dir=p.parent, prefix="yt-") as d:
        f = Path(d) / "session.txt"
        f.write_bytes(raw)
        yield f


def auth(action, site, profile, *, file=None):
    if action in ("list", "status") and not site:
        return {"profile": profile, "accounts": status(profile)}
    if site == "youtube-downloader":
        if action == "status":
            return {"site": site, "profile": profile, "status": status(profile)["youtube_downloader"]}
        if action == "login":
            require(file, "请选择本机授权文件或使用 --guided。")
            from .login_ui import verify_import

            return {"site": site, "profile": profile, **verify_import(profile, Path(file))}
        if action == "verify":
            from .login_ui import signed_in

            with youtube_session(profile) as src:
                if src is None or not signed_in(src.read_bytes()):
                    raise Failure("login_required")
            return {
                "site": site,
                "profile": profile,
                "authenticated": True,
                "status": "authenticated",
                "method": "file",
            }
        if action == "logout":
            state(profile, "youtube").unlink(missing_ok=True)
            return {"site": site, "status": "local_copy_removed"}
        raise Failure("unsupported")
    require(site in ("bilibili", "youtube", "tieba", "quora", "zhihu", "douyin"))
    target = state(profile, site)
    if action == "status":
        return {"site": site, "profile": profile, "status": status(profile)[site]}
    if action == "verify":
        with translate_errors():
            if site == "bilibili" and target.is_file():
                result = reader(profile, "login", "status")
                method = "reader"
            elif site in ("youtube", "zhihu", "quora", "tieba", "douyin") and connected(profile, site):
                result = run_chrome(profile, "verify", site=site)
                method = "chrome"
            elif site == "youtube" and target.is_file():
                from .login_ui import signed_in

                with youtube_session(profile) as src:
                    result = {"authenticated": signed_in(src.read_bytes())}
                method = "file"
            elif (
                site in ("zhihu", "quora", "tieba", "douyin")
                and (browser_home(profile, site) / ".hybrid-browser").is_file()
            ):
                raise Failure("interaction_required", "专用窗口已创建，仍需在本机完成验证。")
            elif site in ("youtube", "bilibili") or target is None or not target.is_file():
                raise Failure("login_required")
            else:
                raise Failure("unsupported")
        if result.get("status") == "unavailable":
            raise Failure("unavailable")
        if result.get("authenticated") is not True:
            raise Failure("login_required")
        return {
            "site": site,
            "profile": profile,
            "status": "authenticated",
            "authenticated": True,
            "method": method,
        }
    if site == "bilibili":
        require(action in ("login", "poll", "refresh", "logout"))
        pending = target.parent / "pending.id"
        if action == "poll":
            require(pending.exists(), "请先开始扫码登录。")
            result = reader(
                profile, "login", "poll", pending.read_text(encoding="ascii"), "--wait", "15"
            )
        else:
            result = reader(profile, "login", ("start" if action == "login" else action))
        if action == "login":
            pending.write_text(result["login_id"], encoding="ascii")
        elif result.get("status") in ("authenticated", "expired", "logged_out"):
            pending.unlink(missing_ok=True)
        return {
            "site": site,
            "profile": profile,
            **{
                k: result[k]
                for k in (
                    "authenticated",
                    "status",
                    "expires_at",
                    "qr_image_path",
                    "requires_login",
                    "refresh_capable",
                )
                if k in result
            },
        }
    if site == "tieba" and action == "login":
        import subprocess

        path = NODE / "dsh-plugin-tieba" / "src" / "login.mjs"
        if not path.exists() or not (RUNTIME / "browsers").is_dir():
            raise Failure(
                "not_installed", "请运行 python scripts/setup.py --only node --tieba-browser。"
            )
        env = child_env(profile)
        qr = target.parent / "login-tieba.png"
        qr.parent.mkdir(parents=True, exist_ok=True)
        # Login stays local and is initiated only from the user's CLI.
        qr.unlink(missing_ok=True)
        proc = subprocess.Popen(
            [str(binary("node")), str(path), "--site", "tieba", "--timeout", "180"],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            start_new_session=os.name != "nt",
        )
        for _ in range(65):
            if qr.exists() and qr.stat().st_size > 0:
                return {
                    "site": site,
                    "status": "waiting_scan",
                    "qr_image_path": str(qr),
                    "timeout_seconds": 180,
                }
            if proc.poll() is not None:
                break
            time.sleep(1)
        if proc.poll() is None:
            proc.terminate()
        raise Failure("unavailable")
    if action == "logout" and site in ("youtube", "quora", "tieba", "zhihu", "douyin"):
        if target is not None:
            target.unlink(missing_ok=True)
        if connected(profile, site):
            binding(profile, site).unlink(missing_ok=True)
            return {"site": site, "status": "disconnected", "browser_session_retained": True}
        return {"site": site, "status": "local_copy_removed"}
    if site == "youtube" and action == "login":
        require(file, "请用 --file 指定本机 YouTube Netscape 文件路径，勿粘贴凭据。")
        return import_youtube(profile, file)
    raise Failure("unsupported", "此站点登录由本机专用配置管理，请参阅 docs/ACCOUNTS.md。")
