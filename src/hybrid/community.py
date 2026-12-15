"""Only read operations are mapped. No passthrough for provider command lines."""

import json
import re
from html.parser import HTMLParser
from pathlib import Path

from .accounts import alias, state
from .base import NODE, ROOT, Failure, binary, invoke, proxy, require, settings
from .model import page


def thread(raw, full=False):
    rows = []
    extra = False
    for v in raw["floors"]:
        pics = [
            {k: (pic.get(k) or {}).get("path") for k in ("thumb", "original")}
            for pic in v.get("images", [])
        ]
        replies = [{"author": x.get("author"), "content": x.get("text")} for x in v.get("replies", [])]
        if v.get("truncated") or v.get("replyCount", len(replies)) > len(replies):
            extra = True
        rows.append(
            dict(
                floor=v["index"],
                author=v.get("author"),
                content=v.get("text", ""),
                images=pics,
                replies=replies,
                truncated=bool(v.get("truncated")),
                time=v.get("time"),
            )
        )
    if not rows:
        raise Failure("invalid_response")
    total = raw.get("totalFloors")
    done = (
        raw.get("source") == "complete"
        and total == len(rows)
        and not extra
        and (raw.get("declaredPages") or 0) < (100 if full else 30)
    )
    result = page(
        rows,
        mode="full" if done else "sampled" if total and total > len(rows) else "partial",
        total=total,
        complete=done,
        title=raw.get("title"),
        author=raw.get("author"),
    )
    result.coverage.update(truncated=extra, full_requested=full, upstream_pages=raw.get("source"))
    return result


class Tieba:
    name = "dsh-tieba"
    capabilities = {("tieba", "read"), ("tieba", "comments")}

    def run(self, r, directory):
        if not state(r.profile, r.site).is_file():
            raise Failure("login_required")
        o = r.options
        require(o["page"] == 1, "贴吧长帖按全帖或抽样返回，不支持指定页。")
        if not (NODE / "dsh-plugin-tieba" / "lib" / "core.mjs").is_file():
            raise Failure("not_installed")
        data = invoke(
            [binary("node"), NODE.parent / "tieba.mjs"],
            r.profile,
            timeout=900,
            stdin=json.dumps(
                {
                    "id": r.source.id,
                    "proxy": proxy(),
                    "full": o["full"],
                    "images": o["images"],
                    "limit": o["limit"],
                    "refresh": o["refresh"],
                }
            ),
        )
        return thread(data, o["full"])


class OpenCLI:
    name = "opencli"
    capabilities = {
        ("zhihu", "search"),
        ("zhihu", "read"),
        ("zhihu", "comments"),
        ("youtube", "comments"),
        ("tieba", "read"),
        ("tieba", "comments"),
        ("tieba", "search"),
        ("youtube", "search"),
        ("bilibili", "search"),
    }

    def run(self, r, directory):
        src, op, o = r.source, r.operation, r.options
        if o["full"] or o["images"]:
            raise Failure("unsupported", "此备用接口只返回单页文字。")
        handle = alias(r.profile)
        if not handle:
            raise Failure("interaction_required", "先在 hybrid.local.toml 绑定专用 OpenCLI 配置。")
        exe = NODE / "@jackwener/opencli/dist/src/main.js"
        if not exe.is_file():
            raise Failure("not_installed")
        target = src.id
        require(not target.startswith("-"))
        if op == "search":
            verb = "search"
        elif src.site == "tieba":
            verb = "read"
        elif src.site == "youtube":
            verb = "comments"
            target = src.url
        elif "/answer/" in src.url:
            verb = "answer-comments" if op == "comments" else "answer-detail"
        else:
            if op == "comments":
                raise Failure("unsupported", "知乎评论需要具体回答链接。")
            verb = "question"
        flags = ["--limit", o["limit"]] if verb != "answer-detail" else []
        if verb == "read" or (verb == "search" and src.site == "bilibili"):
            flags += ["--page", o["page"]]
        else:
            require(o["page"] == 1)
        items = invoke(
            [binary("node"), exe, "--profile", handle, src.site, verb, target, *flags, "-f", "json"],
            r.profile,
        )
        if isinstance(items, dict):
            items = items.get("data", items.get("items"))
        if not isinstance(items, list):
            raise Failure("invalid_response")
        if src.site == "tieba" and verb == "read":
            rows = [
                dict(
                    floor=x.get("floor"),
                    author=x.get("author"),
                    content=x.get("content"),
                    images=[],
                    replies=[],
                    time=x.get("time"),
                    truncated=None,
                )
                for x in items
            ]
            return page(rows, title=None, author=None)
        if op == "comments":
            return page(
                [
                    dict(
                        id=x.get("id"),
                        author=x.get("author"),
                        content=x.get("text") or x.get("content"),
                        likes=x.get("likes"),
                        replies=x.get("replies"),
                    )
                    for x in items
                ]
            )
        if op == "search":
            return page(
                [
                    dict(
                        title=x.get("title"),
                        url=x.get("url"),
                        author=x.get("author"),
                        duration=x.get("duration_sec") or x.get("duration"),
                    )
                    for x in items
                ]
            )
        return page(items)


class _SearchItems(HTMLParser):
    """Official MCP also returns tagged text. Only retain concrete search hits."""

    def __init__(self):
        super().__init__()
        self.items = []
        self.row = None
        self.text = []

    def handle_starttag(self, tag, attrs):
        if tag != "search_item":
            return
        row = dict(attrs)
        link = (row.get("url") or "").partition("?")[0].partition("#")[0].rstrip("/")
        self.row = None
        self.text = []
        if re.fullmatch(
            r"https://(?:(?:www\.)?zhihu\.com/(?:question/\d+(?:/answer/\d+)?|answer/\d+)|zhuanlan\.zhihu\.com/p/\d+)",
            link,
        ):
            self.row = {
                "title": row.get("title"),
                "url": link,
                "author": row.get("author_name"),
                "type": row.get("content_type"),
            }

    def handle_data(self, data):
        if self.row is not None:
            self.text.append(data)

    def handle_endtag(self, tag):
        if tag == "search_item" and self.row is not None:
            self.items.append({**self.row, "content": "".join(self.text).strip()[:16000]})
            self.row = None
            self.text = []


class Zhihu:
    name = "zhihu-mcp"
    capabilities = {("zhihu", "search")}

    def run(self, r, directory):
        require(r.profile == "default" and len(r.source.id) >= 2 and r.options["page"] == 1)
        script = Path(settings().get("tools", {}).get("zhihu_mcp_script", "")).expanduser()
        if not script.is_file():
            raise Failure("not_installed")
        result = invoke(
            [
                binary("pwsh"),
                "-NoLogo",
                "-NoProfile",
                "-NonInteractive",
                "-File",
                ROOT / "integrations" / "zhihu" / "search.ps1",
                "-Adapter",
                script,
                "-Server",
                "zhihu_search",
                "-Query",
                r.source.id,
                "-Count",
                min(20, r.options["limit"]),
            ],
            r.profile,
        )
        items = []
        for block in result.get("content", []):
            if block.get("type") != "text":
                continue
            body = block["text"]
            if "<zhihu_search" in body or "<search_item" in body:
                parsed = _SearchItems()
                parsed.feed(body)
                parsed.close()
                if "<search_item" in body and not parsed.items:
                    raise Failure("invalid_response")
                items.extend(parsed.items)
                continue
            try:
                obj = json.loads(body)
            except ValueError:
                obj = body
            if isinstance(obj, dict):
                obj = obj.get("data", obj)
                if isinstance(obj, dict):
                    obj = obj.get("items", obj.get("results", obj))
            for row in obj if isinstance(obj, list) else [obj]:
                if isinstance(row, dict):
                    items.append(
                        {k: row.get(k) for k in ("title", "url", "author", "content", "excerpt", "id")}
                        | {
                            "content": row.get("content")
                            or row.get("summary")
                            or row.get("description")
                            or row.get("excerpt")
                        }
                    )
                else:
                    items.append({"content": str(row), "title": None, "url": None})
        return page(items[: r.options["limit"]])


class Quora:
    name = "quora-mcp"
    capabilities = {("quora", "search"), ("quora", "read")}

    def run(self, r, directory):
        if not state(r.profile, r.site).is_file():
            raise Failure("login_required")
        require(r.options["page"] == 1)
        if r.operation == "search":
            tool = "search_questions"
            args = {"query": r.source.id, "limit": r.options["limit"]}
        else:
            tool = "get_question"
            args = {
                "question_url": r.source.url.split("/answer/")[0],
                "answers_limit": min(r.options["limit"], 20),
            }
        result = invoke(
            [
                binary("quora"),
                "-I",
                "-B",
                "-m",
                "quora_api_mcp.cli",
                "call",
                "--read-only",
                tool,
                json.dumps(args, ensure_ascii=False),
            ],
            r.profile,
        )
        if tool == "search_questions":
            return page(
                [
                    dict(
                        title=x.get("title") or x.get("text") or x.get("question"),
                        url=x.get("question_url") or x.get("url"),
                        author=None,
                    )
                    for x in result["questions"]
                ]
            )
        answers = result["top_answers"]
        if "/answer/" in r.source.url:
            answers = [a for a in answers if (a.get("url") or "").rstrip("/") == r.source.url]
            if not answers:
                raise Failure("unavailable", "所选回答不在当前返回的热门回答中。")
        return page(
            [
                dict(
                    id=a.get("answer_id"),
                    author=a.get("author"),
                    content=a.get("text"),
                    url=a.get("url"),
                    votes=a.get("upvotes"),
                )
                for a in answers
            ],
            total=result.get("answers"),
            question=result.get("question"),
            url=result.get("question_url"),
        )
