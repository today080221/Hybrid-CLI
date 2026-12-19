"""Official question answer summaries. No cookies, browser fallbacks or paid retries."""

import os
import re
import time
from contextlib import closing
from urllib.parse import urlsplit

import httpx
from filelock import FileLock

from .base import RUNTIME, Failure, proxy, require
from .model import Result

BASE = "https://developer.zhihu.com/api/v1/"
QUOTA_ID = "question_discovery"


def credential():
    key = "ZHIHU_MCP_AUTH_HEADER"
    value = os.getenv(key, "")
    if os.name == "nt":
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as env:
                value = winreg.QueryValueEx(env, key)[0]
        except FileNotFoundError:
            pass
    if not isinstance(value, str) or not re.fullmatch(r"Bearer [!-~]+", value, re.I):
        raise Failure("login_required", "请先在本机配置知乎开放平台授权。无需提供网页 Cookie。")
    return value


def request_json(path, params):
    require(path in {"quota", "content/question_answers", "content/zhihu_search"})
    try:
        headers = {
            "Authorization": credential(),
            "X-Request-Timestamp": str(int(time.time())),
            "Content-Type": "application/json",
            "Accept-Encoding": "identity",
        }
        # No redirect following, ambient cookies, or high-level URL logs.
        request = httpx.Request(
            "GET",
            BASE + path,
            params=params,
            headers=headers,
            extensions={"timeout": httpx.Timeout(16).as_dict()},
        )
        with (
            httpx.HTTPTransport(proxy=proxy(), trust_env=False) as transport,
            closing(transport.handle_request(request)) as response,
        ):
            if response.status_code == 200:
                response.read()
    except httpx.TimeoutException:
        raise Failure("timeout") from None
    except httpx.HTTPError:
        raise Failure("unavailable") from None
    if response.status_code != 200:
        raise Failure(
            {401: "login_required", 403: "forbidden", 429: "rate_limited"}.get(
                response.status_code, "unavailable"
            )
        )
    data = response.json()
    if not isinstance(data, dict) or type(data.get("Code")) is not int:
        raise Failure("invalid_response")
    if data["Code"]:
        raise Failure("unavailable", f"知乎开放平台返回错误码 {data['Code']}。")
    return data["Data"]


def metered(api, endpoint, params):
    # One quota check immediately before each request, serialized across local workers.
    with FileLock(str(RUNTIME / "zhihu-answers.lock"), timeout=30):
        quotas = request_json("quota", {"APIIDs": api})
        if not isinstance(quotas, list):
            raise Failure("invalid_response")
        left = next(
            (q.get("RemainingQuota") for q in quotas if isinstance(q, dict) and q.get("APIID") == api),
            None,
        )
        if type(left) is not int or left < 1:
            raise Failure("quota", "知乎开放平台免费额度不足或无法确认，已停止。")
        return request_json(endpoint, params)


def summaries(question, offset, limit):
    return metered(
        QUOTA_ID, "content/question_answers", {"QuestionUrl": question, "Offset": offset, "Limit": limit}
    )


def featured(item):
    # Only reuse a short excerpt supplied by this same official API. Never send browser content.
    query = " ".join(item["summary"].replace("\u200b", " ").split())[:20]
    if len(query) < 2:
        return "no_query"
    data = metered("zhihu_search", "content/zhihu_search", {"Query": query, "Count": 10})
    if not isinstance(data, dict) or not isinstance(data.get("Items"), list):
        raise Failure("invalid_response")
    for hit in data["Items"]:
        if not isinstance(hit, dict) or hit.get("ContentType") != "Answer":
            continue
        # Search ContentID is opaque. Require the exact canonical question AND answer URL.
        if not isinstance(hit.get("Url"), str):
            continue
        addr = urlsplit(hit["Url"])
        if not (
            addr.scheme == "https"
            and addr.netloc in ("www.zhihu.com", "zhihu.com")
            and addr.path.rstrip("/") == urlsplit(item["url"]).path
        ):
            continue
        rows = hit.get("CommentInfoList") or []
        if not isinstance(rows, list):
            raise Failure("invalid_response")
        item["featured_comments"] = [
            {"content": entry["Content"]}
            for entry in rows
            if isinstance(entry, dict)
            and isinstance(entry.get("Content"), str)
            and entry["Content"].strip()
        ]
        count = hit.get("CommentCount")
        item["reported_comments"] = count if type(count) is int and count >= 0 else None
        for key, name in (
            ("Title", "title"),
            ("ContentText", "search_excerpt"),
            ("AuthorName", "author"),
        ):
            if isinstance(hit.get(key), str):
                item[name] = hit[key]
        return "matched"
    return "no_exact_match"


def summary(row, question):
    if (
        not isinstance(row, dict)
        or row.get("ContentType") != "answer"
        or not isinstance(row.get("Url"), str)
    ):
        raise Failure("invalid_response")
    aid = str(row.get("ContentToken", ""))
    addr = urlsplit(row["Url"])
    if not (
        re.fullmatch(r"[1-9][0-9]{0,19}", aid)
        and addr.scheme == "https"
        and addr.netloc in ("www.zhihu.com", "zhihu.com")
        and addr.path.rstrip("/") in (urlsplit(question).path + "/answer/" + aid, "/answer/" + aid)
        and isinstance(row["Summary"], str)
    ):
        raise Failure("invalid_response")
    return {"id": aid, "url": question + "/answer/" + aid, "summary": row["Summary"]}


class ZhihuAnswers:
    name = "zhihu-api"
    capabilities = {("zhihu", "answers")}

    def run(self, r, directory):
        require(r.profile == "default", "开放平台仅绑定 default，未使用其他账号。")
        question, _, target = r.source.url.partition("/answer/")
        offset = r.options["offset"]
        items = {}
        seen = 0
        count = 0
        for _ in range(r.options["max_pages"]):
            count += 1
            data = summaries(question, offset, r.options["limit"])
            rows, paging = data["Items"], data["Paging"]
            if (
                not isinstance(rows, list)
                or not isinstance(paging, dict)
                or type(paging.get("IsEnd")) is not bool
            ):
                raise Failure("invalid_response")
            for row in rows:
                entry = summary(row, question)
                seen += 1
                if not target or entry["id"] == target:
                    items[entry["id"]] = entry
            end = paging["IsEnd"]
            next_offset = None if end else paging.get("NextOffset")
            if not end and (type(next_offset) is not int or not offset < next_offset < 2**63):
                raise Failure("invalid_response")
            if end or (target and items):
                break
            offset = next_offset
        total = paging.get("Totals")
        extra = {}
        if r.options["featured"]:
            status = "not_in_page"
            if target in items:
                try:
                    status = featured(items[target])
                except Failure as exc:
                    status = exc.code
                except (KeyError, ValueError, TypeError):
                    status = "invalid_response"
            extra = {
                "featured_status": status,
                "comments_mode": "featured",
                "comments_complete": False,
                "comments_returned": len(items.get(target, {}).get("featured_comments", [])),
            }
        return Result(
            {
                "question": question,
                "items": list(items.values()),
                "target_id": target or None,
                "matched": bool(items) if target else None,
            },
            {
                "mode": "summaries",
                "complete": False,
                "scanned": seen,
                "returned": len(items),
                "total": total if type(total) is int else None,
                "pages": count,
                "is_end": end,
                "next_offset": next_offset,
                **extra,
            },
        )
