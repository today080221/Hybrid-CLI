"""JSON on stdout. Help and usage errors go through argparse."""

import argparse
import json
import sys
import tomllib

from . import Client, Failure, jobs
from .accounts import auth
from .base import clean, profile_name, require, translate_errors
from .core import fail
from .operations import doctor, save_copy, search


def parser():
    class Parser(argparse.ArgumentParser):
        def error(self, message):
            raise Failure("invalid_input", "参数错误，请使用 --help 查看命令。")

    root = Parser(prog="hybrid", description="本地参考资料工具 · JSON / MCP")
    root.add_argument("--version", action="version", version="Hybrid-CLI 0.1.0")
    sub = root.add_subparsers(dest="command", required=True)

    def add(group, name, help_text, profile=True):
        p = group.add_parser(name, help=help_text)
        if profile:
            p.add_argument("--profile", default="default", help="独立账号别名")
        return p

    add(sub, "doctor", "检查依赖和本地账号文件，不访问网站")
    add(sub, "mcp", "启动 stdio MCP 服务", False)
    p = add(sub, "providers", "显示站点能力和路由")
    p.add_argument("action", choices=("list", "check"), nargs="?", default="list")
    p = add(sub, "auth", "本地授权管理")
    p.add_argument("action", choices=("list", "status", "verify", "login", "poll", "refresh", "logout"))
    p.add_argument(
        "site",
        nargs="?",
        choices=(
            "bilibili",
            "youtube",
            "quora",
            "tieba",
            "zhihu",
            "douyin",
            "all",
            "youtube-downloader",
        ),
    )
    p.add_argument("--file", help="仅接收本机授权文件路径")
    p.add_argument(
        "--guided", action="store_true", help="在本机打开站点登录向导，all 逐站验证并补齐登录"
    )
    p = add(sub, "library", "查询缓存索引")
    p.add_argument("query", nargs="?", default="")
    p.add_argument("--limit", type=int, default=20)
    p = add(sub, "job", "查看后台任务状态与结果")
    p.add_argument("id", nargs="?")
    p = add(sub, "search", "按平台汇总搜索")
    p.add_argument("source", metavar="QUERY")
    p.add_argument("--sites", default="bilibili")
    p.add_argument("--author", help="只保留作者名包含此文字的抖音视频")
    p.add_argument("--guided", action="store_true", help="在专用 Chrome 打开抖音搜索，等本人完成验证")
    p.add_argument("--limit", type=int, default=10)
    p.add_argument("--page", type=int, default=1)
    p.add_argument("--provider")

    def access(p, media=False):
        p.add_argument("source", help="BV 号、站点链接或本地媒体文件")
        p.add_argument("--provider", help="指定此操作使用的实现，不自动切换")
        p.add_argument("--refresh", action="store_true")
        if media:
            p.add_argument("--background", action="store_true", help="提交异步任务")

    def quality(p):
        p.add_argument("--quality", default="1080p", help="高度上限，例 720p、1080p 或 best")

    access(add(sub, "info", "读取媒体元信息"), True)
    for name in ("read", "comments"):
        p = add(sub, name, "正文、回答与帖子" if name == "read" else "评论或回复")
        access(p)
        p.add_argument(
            "--full", action="store_true", help="展开知乎目标回答或读取贴吧全帖，仍需检查覆盖范围"
        )
        p.add_argument("--images", action="store_true", help="贴吧同时取原图")
        p.add_argument("--limit", type=int, default=10)
        p.add_argument("--page", type=int, default=1)
        p.add_argument(
            "--guided",
            action="store_true",
            default=argparse.SUPPRESS,
            help="用专用窗口读取知乎回答并等待人工验证",
        )
    for name, help_text in (
        ("answer", "同页读取知乎回答和评论"),
        ("diagnose", "检查知乎首页、回答和评论的可见性，不返回正文"),
    ):
        p = add(sub, name, help_text)
        access(p)
        p.add_argument("--limit", type=int, default=10)
        p.add_argument("--guided", action="store_true", help="显示专用 Chrome，等待本人操作")
    p = add(sub, "answers", "从知乎开放平台读取问题下的回答摘要，传回答链接时只匹配该编号")
    access(p)
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--offset", type=int, default=0)
    p.add_argument("--max-pages", type=int, default=1)
    p.add_argument(
        "--featured",
        action="store_true",
        help="用命中摘要的前 20 个字符做一次官方搜索，仅接收同一问答的精选评论",
    )
    p = add(sub, "download", "获取媒体到缓存，可显式留存")
    access(p, True)
    quality(p)
    p.add_argument("--video-only", action="store_true")
    p.add_argument("--save", nargs="?", const="", metavar="DIRECTORY")
    video = add(sub, "video", "时间点、区间和字幕", False).add_subparsers(dest="action", required=True)
    for op, desc in (
        ("frames", "按秒或时间码取帧"),
        ("clip", "截取视频"),
        ("storyboard", "等间隔采样"),
        ("preview", "B 站预览"),
        ("subtitles", "读取字幕"),
    ):
        p = add(video, op, desc)
        access(p, True)
        if op in ("clip", "frames", "storyboard"):
            quality(p)
            p.add_argument("--download-provider", help="远程文件获取器")
        if op in ("clip", "storyboard"):
            p.add_argument("--start", default="0")
            p.add_argument("--end", required=op == "clip")
        if op in ("frames", "storyboard"):
            p.add_argument("--width", type=int, default=1280)
        if op == "frames":
            p.add_argument("--at", required=True, help="时间点用逗号分隔")
        if op == "storyboard":
            p.add_argument("--interval", default="10")
        if op == "subtitles":
            p.add_argument("--language", default="auto")
        if op == "preview":
            p.add_argument("--limit", type=int, default=5)
        if op == "clip":
            p.add_argument("--video-only", action="store_true")
        if op in ("clip", "subtitles"):
            p.add_argument("--save", nargs="?", const="", metavar="DIRECTORY")
    return root


def dispatch(args):
    kw = vars(args).copy()
    op = kw.pop("command")
    profile = profile_name(kw.pop("profile", "default"))
    if op == "doctor":
        return doctor(profile)
    if op == "auth":
        if kw.pop("guided"):
            if (
                kw["action"] == "verify"
                and kw["site"] in ("quora", "tieba", "zhihu", "douyin")
                and not kw["file"]
            ):
                from .yt_browser import verify_chrome

                return {
                    "ok": True,
                    "site": kw["site"],
                    "profile": profile,
                    **verify_chrome(profile, kw["site"], interactive=True),
                }
            require(kw["action"] == "login" and kw["site"] is not None and not kw["file"])
            from .login_ui import guided_all, guided_login

            if kw["site"] == "all":
                return guided_all(profile)
            return guided_login(kw["site"], profile)
        return {"ok": True, **auth(profile=profile, **kw)}
    if op == "job":
        return jobs.inspect(kw["id"], profile)
    client = Client()
    if op == "providers":
        return {"ok": True, **client.capabilities()} if kw["action"] == "list" else doctor(profile)
    if op == "library":
        return {"ok": True, "items": client.store.list(profile, **kw)}
    src = kw.pop("source")
    if op == "search":
        return search(client, src, [s.strip() for s in kw.pop("sites").split(",")], profile, **kw)
    if op == "video":
        op = kw.pop("action")
    save = kw.pop("save", None)
    if kw.pop("background", False):
        require(save is None, "后台任务先写入缓存，完成后可用相同命令 --save 留存。")
        return jobs.submit(op, src, profile, **kw)
    result = client.execute(op, src, profile=profile, **kw)
    if save is not None and result.get("ok"):
        return save_copy(result, profile, save)
    return result


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    try:
        args = parser().parse_args()
        if args.command == "mcp":
            from .server import serve

            serve()
            return 0
        with translate_errors():
            result = dispatch(args)
    except Failure as exc:
        result = {"ok": False, "error": {"code": exc.code, "message": exc.message}}
    except (OSError, tomllib.TOMLDecodeError):
        result = fail("unavailable")
    except Exception:
        result = fail("internal")
    print(json.dumps(clean(result), ensure_ascii=False, allow_nan=False))
    return 0 if result["ok"] else 2
