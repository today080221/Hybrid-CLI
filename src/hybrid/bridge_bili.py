"""Worker executed only in the isolated reader venv. No session data on stdout."""

import subprocess
import sys

from video_reader.bilibili_auth import BilibiliAuth
from video_reader.common import settings


def main():
    try:
        cfg = settings()
        with BilibiliAuth(cfg).reader_profile(cfg["platforms"]["bilibili"]) as (profile, _, public):
            if not (public and public.get("authenticated")) or not profile.get("cookies_file"):
                raise ValueError("login_required")
            args = sys.argv[1:]
            return subprocess.run(
                [*args[:-2], "--cookies", profile["cookies_file"], *args[-2:]]
            ).returncode
    except Exception:
        print("login_required", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
