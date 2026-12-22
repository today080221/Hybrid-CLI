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
from .yt_browser import binding, connected, start_chrome, verify_chrome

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
            jar._really_load(StringIO(data.decode(), newline=None), "<local>", True, False)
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


def verify_import(profile, path, remove_staging=False):
    data = youtube_data(path)
    if not signed_in(data):
        raise Failure("login_required")
    store_youtube(profile, data)
    removed = False
    if remove_staging and path == paths(profile)[0] / "youtube-import.txt":
        try:
            if not path.is_symlink() and youtube_data(path) == data:
                path.unlink()
                removed = True
        except (OSError, Failure):
            pass
    return {"authenticated": True, "status": "authenticated", "staging_removed": removed}


LABELS = {
    "bilibili": "哔哩哔哩",
    "youtube": "YouTube",
    "zhihu": "知乎",
    "tieba": "百度贴吧",
    "quora": "Quora",
    "douyin": "抖音",
}


def guided_all(profile):
    results = {}
    for site in LABELS:
        if (site == "bilibili" and state(profile, site).is_file()) or connected(profile, site):
            try:
                results[site] = auth("verify", site, profile)
                continue
            except Failure as err:
                if err.code != "login_required":
                    results[site] = {"status": err.code}
                    continue
        try:
            results[site] = guided_login(site, profile)
        except Failure as err:
            results[site] = {"status": err.code}
    # The optional downloader is a different authorization, never initiate an extension install.
    downloader = {"status": "not_configured"}
    if state(profile, "youtube").is_file():
        try:
            downloader = auth("verify", "youtube-downloader", profile)
        except Failure as err:
            downloader = {"status": err.code}
    return {
        "profile": profile,
        "ok": all(result.get("authenticated") is True for result in results.values()),
        "results": results,
        "youtube_downloader": downloader,
    }


def guided_login(site, profile):
    require(site in LABELS or site == "youtube-downloader")
    require(site == "bilibili" or os.name == "nt", "专用 Chrome 登录目前需要 Windows。")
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
    title = LABELS.get(site, "YouTube 下载授权")
    win.title(f"Hybrid-CLI  ·  {title} 登录向导")
    win.configure(bg="white")
    win.resizable(False, False)
    account = (
        state(profile, "youtube")
        if site == "youtube-downloader"
        else (state(profile, site) if site in ("bilibili", "youtube") else binding(profile, site))
    )
    paths(profile)[0].mkdir(mode=0o700, parents=True, exist_ok=True)
    if site == "bilibili":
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
    if site == "youtube-downloader":
        dest = paths(profile)[0] / "youtube-import.txt"
        text("1    在专用 Chrome 添加扩展", True, top=11, size=11)
        text(
            "Get cookies.txt LOCALLY，发布者 kairi003。有读取站点及下载权限，用后可移除。已有站点文件可直接到第 3 步。"
        )
        button(row(), "打开 Chrome 商店", lambda: start_chrome(profile, download_page="store"))
        text("2    只导出 YouTube 这一站", True, top=13, size=11)
        text(
            "点绿色按钮后会打开一页英文规则。点 Chrome 右上角的拼图 → Get cookies.txt LOCALLY → Netscape → Export As。请勿点 Export All Cookies。"
        )

        def prepare():
            win.clipboard_clear()
            win.clipboard_append(str(dest))
            win.update_idletasks()
            status.set("已复制文件名。在另存为窗口按 Ctrl+V，再点保存。")
            start_chrome(profile, download_page="youtube")

        button(row(), "复制完整文件名并打开 YouTube", prepare, True)
        text("在「文件名」框按 Ctrl+V 再保存。完整路径如下。")
        filepath = tk.Entry(
            win, readonlybackground="#eef3f7", relief="flat", width=68, font=("Consolas", 10)
        )
        filepath.insert(0, str(dest))
        filepath.configure(state="readonly")
        filepath.pack(fill="x", padx=26, pady=(6, 0), ipady=5)
        text("3    保存后回到这里验证", True, top=12, size=11)
        text(
            "用 Windows 当前账号加密保存。绿色按钮会在成功后删除上方临时明文。手动选的文件由你保管。请勿分享文件。",
            color="#8b5209",
        )

        def import_one(path, temporary=False):
            if not path.is_file():
                status.set("未找到临时文件。请确认保存位置，或点「手动选文件」。")
                return
            if confirm():
                status.set("正在向 YouTube 确认登录状态…")
                run(verify_import, profile, path, temporary)

        def pick_file():
            path = filedialog.askopenfilename(
                title="选择 YouTube 专用文件",
                initialdir=str(downloads()),
                filetypes=[("Netscape", "*.txt *.cookies"), ("所有文件", "*.*")],
                parent=win,
            )
            if path:
                import_one(Path(path))

        r = row()
        button(r, "验证并清理临时文件", lambda: import_one(dest, True), True)
        button(r, "手动选文件", pick_file)
        button(r, "管理扩展", lambda: start_chrome(profile, download_page="extensions"))
        text("登录授权不保证所有格式均可下载，自动化访问存在账号风险。", color="#657385")
    elif site != "bilibili":
        text(
            "登录后可搜索视频、读信息和取画面。"
            if site == "youtube"
            else "可按片名或作者搜索抖音视频。已有作品链接可直接读取，无需登录。"
            if site == "douyin"
            else "授权 Hybrid 在这台电脑上读取站点资料。",
            True,
            top=14,
            size=12,
        )
        text(
            "点下面的绿色按钮，在新窗口完成登录。看到账号头像后关掉那个窗口，向导就会自动检查登录结果。"
        )
        text("无需插件。专用 Chrome 只保存在这台电脑上，与日常浏览器分开。", color="#006859", top=10)

        def login_chrome():
            proc = start_chrome(profile, site)
            while proc.poll() is None:
                if stopped.wait(0.5):
                    return {}
            if stopped.is_set():
                return {}
            messages.put({"checking": True})
            return verify_chrome(profile, site)

        def launch():
            status.set("在新窗口完成登录，看到头像后关闭新窗口。")
            run(login_chrome)

        button(row(), f"登录 {title}", launch, True)
        if site == "youtube":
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
    if site != "bilibili":
        status.set("关闭向导可跳过这一站。")
    due = 0

    def poll():
        nonlocal busy, due
        if stopped.is_set():
            return
        if not messages.empty():
            reply = messages.get()
            if reply.get("checking"):
                status.set(f"正在向{title}确认登录状态…")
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
                    if site != "bilibili"
                    else "扫码登录成功，已在本机确认。"
                )
                if site == "youtube-downloader":
                    output["staging_removed"] = reply.get("staging_removed", False)
                    status.set(
                        "验证通过。"
                        + ("已清理临时文件。" if output["staging_removed"] else "请保管好文件原件。")
                        + "请移除扩展并关掉专用 Chrome。"
                    )
                    win.after(12000, finish)
                else:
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
                    + (f" 可点「登录 {title}」重新确认。" if site != "bilibili" else "")
                )
                if site == "youtube-downloader":
                    status.set(reply.get("error", "请检查文件和登录状态。"))
                for b in controls:
                    b.configure(state="normal")
        win.after(250, poll)

    win.protocol("WM_DELETE_WINDOW", finish)
    win.after(250, poll)
    win.deiconify()
    win.lift()
    win.mainloop()
    return output
