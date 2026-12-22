"""Short-lived, in-memory MCP handles for the user's visible site tab."""

import asyncio
import uuid

from .base import Failure, profile_name, require
from .core import fail
from .yt_browser import progress


class Visit:
    def __init__(self, profile, execute, kind):
        self.kind = kind
        self.profile = profile
        self.ident = uuid.uuid4().hex
        self.status = {"state": "running"}
        self.changed = asyncio.Event()
        loop = asyncio.get_running_loop()

        def run():
            token = progress.set(lambda event: loop.call_soon_threadsafe(self.update, event))
            try:
                return execute()
            finally:
                progress.reset(token)

        self.task = asyncio.create_task(asyncio.to_thread(run))
        self.task.add_done_callback(lambda _: loop.call_later(300, visits.pop, self.ident, None))

    def update(self, event):
        self.status = event
        self.changed.set()

    async def poll(self, seconds):
        self.changed.clear()
        wake = asyncio.create_task(self.changed.wait())
        try:
            await asyncio.wait((self.task, wake), timeout=seconds, return_when=asyncio.FIRST_COMPLETED)
        finally:
            wake.cancel()
        if self.task.done():
            visits.pop(self.ident, None)
            return self.task.result()
        return {"ok": True, "visit_id": self.ident, "profile": self.profile, **self.status}


visits: dict[str, Visit] = {}


async def start(profile, execute, *, kind="zhihu"):
    profile_name(profile)
    if any(v.profile == profile and not v.task.done() for v in visits.values()):
        return fail("busy")
    visit = Visit(profile, execute, kind)
    visits[visit.ident] = visit
    return await visit.poll(40)


async def resume(ident, profile, wait, *, kind="zhihu"):
    try:
        profile_name(profile)
        require(type(wait) is int and 0 <= wait <= 45)
        visit = visits.get(ident)
        require(visit and visit.profile == profile and visit.kind == kind)
        return await visit.poll(wait)
    except Failure as exc:
        return fail(exc.code)
