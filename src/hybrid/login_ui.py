"""Local, opt-in login windows. The personal browser profile is never opened."""

import os
import queue
import re
import threading
import time
from pathlib import Path

import httpx

from .accounts import auth, state, store_youtube, youtube_data
from .base import Failure, paths, proxy, require
from .yt_browser import start_chrome, verify_chrome

YOUTUBE = "https://www.youtube.com/"


def downloads():
    if os.name == "nt":
        import winreg

        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
            ) as key:
                raw = winreg.QueryValueEx(key, "{374DE290-123F-4565-9164-39C4925E467B}")[0]
                return Path(os.path.expandvars(raw))
        except OSError:
            pass
    return Path.home() / "Downloads"


def signed_in(data):
    """Check a first-party login flag only. Never follow a redirect or return page content."""
    import warnings
    from http.cookiejar import MozillaCookieJar
    from io import StringIO

    jar = MozillaCookieJar()
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            jar._really_load(StringIO(data.decode()), "<local>", True, False)
    except (OSError, ValueError, AssertionError) as exc:
        raise Failure("invalid_input", "文件无效，请重新导出 Netscape 格式。") from exc
    if not any(
        c.name in {"SID", "__Secure-3PSID", "__Secure-1PSID", "SAPISID", "__Secure-3PAPISID"} and c.value
        for c in jar
    ):
        raise Failure(
            "login_required", "没有有效登录记录。请在 Chrome 确认 YouTube 右上角有头像，然后重新导出。"
        )
    try:
        with (
            httpx.Client(
                cookies=jar,
                timeout=12,
                trust_env=False,
                follow_redirects=False,
                proxy=proxy(),
                headers={
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36"
                },
            ) as client,
            client.stream("GET", YOUTUBE) as res,
        ):
            if res.status_code == 429:
                raise Failure("rate_limited")
            if res.is_redirect or res.status_code in (401, 403):
                raise Failure("challenge")
            res.raise_for_status()
            buf = b""
            for chunk in res.iter_bytes(32768):
                buf += chunk
                match = re.search(rb'"LOGGED_IN"\s*:\s*(true|false)', buf)
                if match:
                    if match[1] != b"true":
                        raise Failure(
                            "login_required",
                            "YouTube 显示未登录，请切到已登录的 Chrome 窗口后重新导出。",
                        )
                    return True
                if len(buf) > 1_048_576:
                    break
    except httpx.HTTPError:
        raise Failure("unavailable") from None
    raise Failure(
        "invalid_response", "未能确认 YouTube 登录状态。请检查浏览器里的验证提示，原会话已保留。"
    )


def verify_import(profile, path):
    data = youtube_data(path)
    if not signed_in(data):
        raise Failure("login_required")
    store_youtube(profile, data)
    return {"authenticated": True, "status": "authenticated"}


def guided_login(site, profile):
    require(site in ("youtube", "bilibili"))
    require(site != "youtube" or os.name == "nt", "YouTube 本地导入目前需要 Windows。")
    try:
        import tkinter as tk
        from tkinter import filedialog, messagebox
    except ImportError:
        raise Failure("not_installed", "请安装支持 Tk 的 Python 或使用命令行登录。") from None
    try:
        win = tk.Tk()
    except tk.TclError:
        raise Failure("interaction_required", "需要图形桌面，或改用命令行登录。") from None
    win.withdraw()
    title = "YouTube" if site == "youtube" else "哔哩哔哩"
    win.title(f"Hybrid-CLI  ·  {title} 登录向导")
    win.configure(bg="white")
    win.resizable(False, False)
    account = state(profile, site)
    paths(profile)[0].mkdir(mode=0o700, parents=True, exist_ok=True)
    account.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    font = "Microsoft YaHei UI" if os.name == "nt" else "TkDefaultFont"
    output = {"ok": False, "site": site, "profile": profile, "status": "cancelled"}
    status = tk.StringVar(value="")
    messages = queue.Queue()
    busy = False
    stopped = threading.Event()
    controls = []

    def text(s, bold=False, color="#31465f", top=5, size=10):
        line = tk.Label(
            win,
            text=s,
            fg=color,
            bg="white",
            justify="left",
            wraplength=570,
            font=(font, size, "bold" if bold else "normal"),
        )
        line.pack(anchor="w", padx=26, pady=(top, 0))
        return line

    def row():
        box = tk.Frame(win, bg="white")
        box.pack(anchor="w", padx=26, pady=(8, 0))
        return box

    def button(parent, label, action, primary=False):
        def click():
            try:
                action()
            except Failure as exc:
                status.set(exc.message)
            except Exception:
                status.set("操作未完成，请检查路径、浏览器和访问权限。")

        btn = tk.Button(
            parent,
            text=label,
            command=click,
            relief="flat",
            cursor="hand2",
            bg="#006859" if primary else "#e7eff4",
            fg="white" if primary else "#16374b",
            font=(font, 10, "bold"),
            padx=12,
            pady=6,
        )
        btn.pack(side="left", padx=(0, 9))
        controls.append(btn)

    def run(fn, *args):
        nonlocal busy
        if busy:
            return
        busy = True
        for b in controls:
            b.configure(state="disabled")

        def worker():
            try:
                messages.put(fn(*args))
            except Failure as e:
                messages.put({"error": e.message})
            except Exception:
                messages.put({"error": "未能验证。请检查网络和文件格式后再试。"})

        threading.Thread(target=worker, daemon=True).start()

    def finish():
        stopped.set()
        win.destroy()

    def confirm():
        return not account.exists() or messagebox.askyesno(
            "已有本地会话",
            f"验证成功后替换 {profile} 的 {title} 登录？如需切换账号，建议使用新的 profile。",
            parent=win,
        )

    text(f"HYBRID   /   {profile}", True, "#006859", 17, 10)
    text(f"连接 {title}", True, "#10273d", 1, 18)
    if site == "youtube":
        text("登录后就能搜索、读视频信息和取画面。", True, top=14, size=12)
        text(
            "点「登录 YouTube」，在新窗口登录。看到右上角有账号头像后，直接关掉那个窗口。这里会自动确认结果。"
        )
        text("无需插件。专用 Chrome 只保存在这台电脑上，与日常浏览器分开。", color="#006859", top=10)

        def login_chrome():
            proc = start_chrome(profile)
            while proc.poll() is None:
                if stopped.wait(0.5):
                    return {}
            if stopped.is_set():
                return {}
            messages.put({"checking": True})
            return verify_chrome(profile)

        def launch():
            status.set("在新窗口完成登录，看到头像后关闭新窗口。")
            run(login_chrome)

        button(row(), "登录 YouTube", launch, True)
        text(
            "仅下载器需要额外授权时，才需要单独导入文件。浏览器登录不会向下载器复制登录凭据。",
            color="#526275",
            top=17,
        )

        def choose():
            selected = filedialog.askopenfilename(
                parent=win,
                initialdir=str(downloads()),
                title="选择已导出的 YouTube 站点文件",
                filetypes=[("Netscape", "*.txt *.cookies"), ("所有文件", "*.*")],
            )
            if selected and confirm():
                status.set("正在验证你选择的文件…")
                run(verify_import, profile, Path(selected))

        button(row(), "高级选项 · 为下载器选择已有文件", choose)
    else:
        image = text("")

        def start():
            if confirm():
                status.set("正在向哔哩哔哩申请二维码…")
                run(auth, "login", site, profile)

        button(row(), "获取或刷新二维码", start, True)
        text("在哔哩哔哩 App 扫码并确认，窗口会自动检测。请勿分享二维码。")
        win.after(350, start)
    status_label = text("", True, "#006859", 12)
    status_label.configure(textvariable=status, wraplength=550)
    status_label.pack_configure(pady=(10, 16))
    if site == "youtube":
        status.set("先点绿色按钮。已登录过的账号也可以重新验证。")
    due = 0

    def poll():
        nonlocal busy, due
        if stopped.is_set():
            return
        if not messages.empty():
            reply = messages.get()
            if reply.get("checking"):
                status.set("正在向 YouTube 确认登录状态…")
                win.after(250, poll)
                return
            busy = False
            if reply.get("authenticated") is True:
                output.update(ok=True, authenticated=True, status="authenticated")
                if site == "bilibili":
                    image.configure(image="")
                output["method"] = reply.get("method", "qr" if site == "bilibili" else "file")
                status.set(
                    (
                        "登录成功，已连接到本机。"
                        if reply.get("method") == "chrome"
                        else "下载器登录已验证，请保管好原文件。"
                    )
                    if site == "youtube"
                    else "扫码登录成功，已在本机确认。"
                )
                win.after(3500, finish)
                return
            if site == "bilibili" and reply.get("status") in {"waiting_scan", "waiting", "scanned"}:
                if reply.get("qr_image_path"):
                    photo = tk.PhotoImage(file=reply["qr_image_path"])
                    if photo.width() > 500:
                        photo = photo.subsample(2)
                    image.configure(image=photo)
                    image.photo = photo
                    due = reply["expires_at"]
                status.set(
                    "已扫码，请在手机确认。"
                    if reply["status"] == "scanned"
                    else f"请扫码，剩余约 {max(0, int(due - time.time()))} 秒。"
                )
                run(auth, "poll", site, profile)
            else:
                if site == "bilibili":
                    image.configure(image="")
                status.set(
                    reply.get("error", "二维码失效，请刷新后再试。")
                    + (" 可点「登录 YouTube」重试。" if site == "youtube" else "")
                )
                for b in controls:
                    b.configure(state="normal")
        win.after(250, poll)

    win.protocol("WM_DELETE_WINDOW", finish)
    win.after(250, poll)
    win.deiconify()
    win.lift()
    win.mainloop()
    return output
