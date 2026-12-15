# Hybrid-CLI quick start

Hybrid gives AI agents and people the same local interface to inspect media and read community sources. It is intended for a trusted desktop user. CLI responses are JSON. MCP delivers metadata, paths and selected frames. No model API key is required.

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
