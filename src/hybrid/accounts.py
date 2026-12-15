"""Local account lifecycle. No credentials accepted via the agent API."""

import json
import os
import re
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from filelock import FileLock

from .base import NODE, RUNTIME, Failure, binary, child_env, classify, invoke, paths, require, settings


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
    return {
        s: ("stored_unverified" if state(profile, s).is_file() else "absent")
        for s in ("bilibili", "youtube", "quora", "tieba")
    } | {"opencli": "bound_unverified" if alias(profile) else "not_bound"}


def alias(profile):
    val = settings().get("profiles", {}).get(profile, {}).get("opencli")
    if val:
        require(isinstance(val, str) and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,61}", val))
    return val


def scope(profile, site):
    # A non-secret identifier, never derived from the contents of a cookie.
    p = state(profile, site)
    if p and p.exists():
        st = p.stat()
        return f"{st.st_mtime_ns}-{st.st_size}"
    return "anonymous"


def import_youtube(profile, source_path):
    require(os.name == "nt", "本机导入需要 Windows DPAPI。")
    import win32crypt

    src = Path(source_path).resolve()
    require(src.is_file() and src.stat().st_size < 2_000_000)
    lines = []
    for line in src.read_text(encoding="utf-8-sig").splitlines():
        fields = line.split("\t")
        if len(fields) != 7:
            continue
        host = fields[0].removeprefix("#HttpOnly_").lstrip(".").lower()
        if host == "youtube.com" or host.endswith(".youtube.com"):
            lines.append(line)
    require(bool(lines), "请在本机选择仅用于 YouTube 的 Netscape 格式文件。")
    data = ("# Netscape HTTP Cookie File\n" + "\n".join(lines) + "\n").encode()
    dest = state(profile, "youtube")
    dest.parent.mkdir(parents=True, exist_ok=True)
    blob = win32crypt.CryptProtectData(data, "Hybrid YouTube", None, None, None, 1)
    with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as out:
        out.write(blob)
    Path(out.name).replace(dest)
    return {"site": "youtube", "profile": profile, "status": "stored_unverified"}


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
    require(site in ("bilibili", "youtube", "tieba", "quora"))
    target = state(profile, site)
    if action == "status":
        return {"site": site, "profile": profile, "status": status(profile)[site]}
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
    if action == "logout" and site in ("youtube", "quora", "tieba"):
        target.unlink(missing_ok=True)
        return {"site": site, "status": "local_copy_removed"}
    if site == "youtube" and action == "login":
        require(file, "请用 --file 指定本机 YouTube Netscape 文件路径，勿粘贴凭据。")
        return import_youtube(profile, file)
    raise Failure("unsupported", "此站点登录由本机专用配置管理，请参阅 docs/ACCOUNTS.md。")
