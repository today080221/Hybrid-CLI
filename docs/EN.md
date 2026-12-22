# Hybrid-CLI quick start

Hybrid gives AI agents and people the same local interface to inspect media and read community sources. It is intended for a trusted desktop user. CLI responses are JSON. MCP delivers metadata, paths and selected frames. No model API key is required.

## For an agent that received only the project link

Start with the user's goal and the permissions of the local host. Reuse a stable checkout. Check prerequisites, install missing components where authorized, verify a real MCP image and report the result. A request to review the project only needs a review. Keep users out of path lookup and diagnostics.

On Windows run `.\setup.ps1 --codex` to install, test and register the current user's Codex server. On Linux and macOS use `python3 -B scripts/setup.py --codex`. Replace `--codex` with `--agent` to print a portable MCP entry without modifying the host. `--verify-only` skips installation. An existing different or disabled entry is preserved. Confirm `ok`, `tools` and `sample_images` in the final JSON line. Call `hybrid_capabilities` in the host when available.

For Zhihu links, use `hybrid_zhihu_answers` for official paginated summaries. An exact answer URL with `featured=true` adds one official search for selected comments. Check the match, coverage and next offset. For a rendered answer and comments use `hybrid_zhihu_answer`. Request `diagnose_only=true` for status only. With user permission, `guided=true` opens the dedicated browser. On `waiting_for_user` ask the user to verify on the site, keep the tab open and poll `hybrid_zhihu_continue` with the same visit ID. Stop on denial. CLI equivalents are `answers`, `answer --guided` and `diagnose`.

Search Douyin with `hybrid_search(query="title or creator", sites=["douyin"])`. Use the optional `author` substring filter for a creator. Check the first page's titles, authors and durations in seconds, then confirm the selected URL with `hybrid_info`. If the site asks for verification, request permission for `guided=true`. Ask the user to complete the prompt and keep the dedicated Chrome window open. Poll `hybrid_search_continue` with the same visit ID. The CLI equivalent is `.\hybrid.ps1 search "keywords" --sites douyin --author "creator" --guided`. Stop on denial or rate limiting.

For a public Douyin video, pass the /video/ or /share/video/ link, or a /user/self, /search/ or /jingxuan/search/ link with a single modal_id, directly to `hybrid_info`, `hybrid_storyboard` or `hybrid_video_frames`. Use `.\hybrid.ps1` with a quoted URL in PowerShell so that query parameters stay intact. Hybrid extracts one ID locally and fetches its public share page. It never opens account history or requires a sign-in. The project-local temporary MP4 is limited to 512 MiB or the configured quota, whichever is smaller. Only sampled images enter the cache. Downloads and clips are unavailable for this source.

With permission to connect all sites, run `.\hybrid.cmd auth login all --guided` on Windows. The optional YouTube downloader has its own `auth login youtube-downloader --guided` and `auth verify youtube-downloader` commands. Never send session files through chat. Browser authorization can succeed even when the site denies background reads.

For authorized Windows sign-in, open `.\hybrid.cmd auth login bilibili --guided` or `.\hybrid.cmd auth login youtube --guided` one at a time. The user confirms the Bilibili QR or signs in through a dedicated Chrome window and closes it. Recheck with `auth verify` and the site name. YouTube browser playback frames, search and metadata use that browser session. The downloader has a separate authorization scope. Report capabilities independently.

## Install

Install Git, uv, Python 3.13, Node.js 22 or 24 with npm, and FFmpeg with ffprobe on PATH. In a fresh clone run these commands.

```sh
python3 -B scripts/setup.py
sh hybrid doctor
sh hybrid video frames ./demo.mp4 --at 0.7,1.25
sh hybrid video clip ./demo.mp4 --start 0 --end 2 --video-only
```

On Windows use PowerShell 7, `.\setup.ps1` and `.\hybrid.cmd`. The checkout is part of the installation. For a local FFmpeg-only build, use `--only core` with the installer. The full install uses a pinned Git revision of Video Reader and separate environments for the downloader and Quora. Browser integration is optional.

## MCP

Use the absolute path to `.runtime/envs/core/bin/python` (Windows uses `.runtime/envs/core/Scripts/python.exe`) and arguments `-I -B -X utf8 -m hybrid mcp`. The transport is stdio. Start with `hybrid_capabilities`. For long operations request background execution and poll with `hybrid_job`.

## Routing

The built-in routes live in `hybrid.toml`. Override individual capabilities in `hybrid.local.toml`. Use `--provider reader` or `--provider ffmpeg` to test the same local operation. Look at `coverage` before relying on a complete read. An empty metadata field, a sampled thread or a local file path does not establish what a viewer observed.

## Accounts

Log in locally only when needed. The CLI supports a Bilibili QR flow and a Windows-only import of a user-supplied YouTube session file. Website authentication may expire. Use separate test profiles. No credentials are required for the offline test suite. Never commit local sessions, authorized media, screenshots, provider logs or local settings. See [account notes](ACCOUNTS.md) for details.

Use media you have permission to process. Upstream providers have independent licenses. Hybrid's MIT license covers the project code.
