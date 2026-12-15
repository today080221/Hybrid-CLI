"""Durable jobs for media operations. A worker exits after one job."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import uuid

from .base import ROOT, profile_name, require
from .core import Client, fail
from .model import Request
from .store import Store


def submit(operation, source, profile="default", **kwargs):
    require(operation in ("info", "download", "frames", "clip", "subtitles", "storyboard", "preview"))
    request = Request.make(
        operation,
        source,
        profile,
        **{k: v for k, v in kwargs.items() if k not in ("provider", "download_provider")},
    )
    for key in ("provider", "download_provider"):
        if kwargs.get(key):
            profile_name(kwargs[key])
    job_id = uuid.uuid4().hex
    st = Store()
    payload = json.dumps([operation, request.source.url, kwargs])
    with st.connect() as db:
        db.execute(
            "INSERT INTO jobs VALUES (?,?,?,?,?,NULL)", (job_id, profile, "queued", time.time(), payload)
        )
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        subprocess.Popen(
            [sys.executable, "-I", "-B", "-m", "hybrid.jobs", job_id],
            cwd=ROOT,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
            start_new_session=os.name != "nt",
            close_fds=True,
        )
    except OSError:
        with st.connect() as db:
            db.execute("DELETE FROM jobs WHERE id=?", (job_id,))
        return fail("unavailable")
    return {"ok": True, "job_id": job_id, "state": "queued", "profile": profile}


def worker(job_id):
    st = Store()
    with st.connect() as db:
        if not db.execute(
            "UPDATE jobs SET state='running',updated=? WHERE id=? AND state='queued'",
            (time.time(), job_id),
        ).rowcount:
            return
        job = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    try:
        op, source, kw = json.loads(job["request"])
        res = Client().execute(op, source, profile=job["profile"], **kw)
    except Exception:
        res = fail("internal")
    with st.connect() as db:
        db.execute(
            "UPDATE jobs SET state=?,updated=?,request='',result=? WHERE id=?",
            ("done" if res["ok"] else "failed", time.time(), json.dumps(res), job_id),
        )


def inspect(job_id, profile="default"):
    profile_name(profile)
    with Store().connect() as db:
        if not job_id:
            return {
                "ok": True,
                "items": [
                    dict(d)
                    for d in db.execute(
                        "SELECT id,state,updated FROM jobs WHERE profile=? ORDER BY updated DESC LIMIT 30",
                        (profile,),
                    )
                ],
            }
        row = db.execute("SELECT * FROM jobs WHERE id=? AND profile=?", (job_id, profile)).fetchone()
    require(row, "找不到该任务。")
    return {
        "ok": True,
        "job_id": row["id"],
        "state": row["state"],
        "updated": row["updated"],
        "result": json.loads(row["result"]) if row["result"] else None,
    }


if __name__ == "__main__":
    worker(sys.argv[1])
