"""Reproducible checkout-based installation, with no global npm or pip installs."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / ".runtime"
PROJECTS = {
    "core": ROOT,
    "reader": ROOT / "integrations/reader",
    "ytdlp": ROOT / "integrations/ytdlp",
    "quora": ROOT / "integrations/quora",
}


def run(command, cwd, env):
    print(">", *command, flush=True)
    subprocess.run(command, cwd=cwd, env=env, check=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--python", default="3.13", help="Installed interpreter or version for uv")
    parser.add_argument("--only", choices=[*PROJECTS, "node"], nargs="+")
    parser.add_argument(
        "--tieba-browser", action="store_true", help="Install the optional local Chromium headless shell"
    )
    parser.add_argument("--offline", action="store_true")
    parser.add_argument(
        "--agent", action="store_true", help="Verify project dependencies, MCP and frames"
    )
    parser.add_argument(
        "--codex", action="store_true", help="Verify, then register this checkout in Codex"
    )
    parser.add_argument("--verify-only", action="store_true", help="Verify without installing packages")
    args = parser.parse_args()
    if (args.agent or args.codex or args.verify_only) and args.only:
        parser.error("Use a full install with --agent or --codex.")
    if args.verify_only and args.tieba_browser:
        parser.error("--verify-only does not install browsers.")
    tmp = RUNTIME / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    env = dict(
        os.environ,
        UV_CACHE_DIR=str(RUNTIME / "uv-cache"),
        TEMP=str(tmp),
        TMP=str(tmp),
        TMPDIR=str(tmp),
        UV_PYTHON_DOWNLOADS="never",
        UV_LINK_MODE="copy",
        UV_NO_PROGRESS="1",
        GIT_TERMINAL_PROMPT="0",
        GIT_LFS_SKIP_SMUDGE="1",
        PYTHONDONTWRITEBYTECODE="1",
        npm_config_cache=str(RUNTIME / "npm-cache"),
        npm_config_update_notifier="false",
        PLAYWRIGHT_BROWSERS_PATH=str(RUNTIME / "browsers"),
    )
    if os.name == "nt":
        for scheme, url in urllib.request.getproxies().items():
            if scheme in ("http", "https"):
                env.setdefault(f"{scheme.upper()}_PROXY", url)
    names = [] if args.verify_only else (args.only or [*PROJECTS, "node"])
    for name in names:
        if name == "node":
            npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
            if not npm:
                sys.exit("Node.js and npm are required for community adapters")
            run(
                [
                    npm,
                    "ci",
                    "--ignore-scripts",
                    "--no-fund",
                    "--no-audit",
                    *(["--offline"] if args.offline else []),
                ],
                ROOT / "integrations/node",
                env,
            )
        else:
            if not shutil.which("uv"):
                sys.exit("Install uv and a supported Python interpreter first")
            venv = RUNTIME / "envs" / name
            run(
                [
                    "uv",
                    "--no-config",
                    "sync",
                    "--locked",
                    "--python",
                    args.python,
                    *(["--offline"] if args.offline else []),
                ],
                PROJECTS[name],
                dict(env, UV_PROJECT_ENVIRONMENT=str(venv)),
            )
    if args.tieba_browser:
        if args.offline:
            sys.exit("Installing the optional browser requires network access")
        run(
            ["node", "node_modules/playwright/cli.js", "install", "--only-shell", "chromium"],
            ROOT / "integrations/node",
            env,
        )
    if args.agent or args.codex or args.verify_only:
        core = RUNTIME / "envs" / "core" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        if not core.is_file():
            sys.exit("Missing core. Run scripts/setup.py --agent first.")
        run(
            [
                str(core),
                "-I",
                "-B",
                "-X",
                "utf8",
                "-m",
                "hybrid.onboard",
                *(["--codex"] if args.codex else []),
            ],
            ROOT,
            env,
        )
        return
    print("Ready. Run .\\hybrid.cmd doctor on Windows, or sh hybrid doctor on Unix.")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as e:
        sys.exit(e.returncode)
