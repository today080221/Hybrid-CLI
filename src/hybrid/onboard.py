"""An offline end-to-end check, followed by optional per-user Codex registration."""

import argparse
import asyncio
import json
import os
import subprocess
import tempfile
import tomllib
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from .base import ROOT, RUNTIME, binary
from .operations import doctor

PROBE_TOOLS = {
    "hybrid_auth",
    "hybrid_capabilities",
    "hybrid_video_frames",
    "hybrid_job",
    "hybrid_info",
    "hybrid_search",
    "hybrid_search_continue",
}


def launch_spec():
    temp = str(RUNTIME / "tmp")
    return dict(
        command=str(binary("core")),
        args=["-I", "-B", "-X", "utf8", "-m", "hybrid", "mcp"],
        cwd=str(ROOT),
        env={"TMP": temp, "TEMP": temp},
    )


def register(path, spec):
    """Append one pre-validated section. Never replace a server, reformat or echo config."""
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError("Choose a regular config.toml.")
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    old = path.read_bytes() if path.exists() else b""
    parsed = tomllib.loads(old.decode("utf-8-sig"))
    table = parsed.setdefault("mcp_servers", {})
    if not isinstance(table, dict):
        raise ValueError("Invalid [mcp_servers].")
    if "hybrid" in table:
        current = table["hybrid"]
        if (
            not isinstance(current, dict)
            or not current.get("enabled", True)
            or any(current.get(k) != v for k, v in spec.items())
        ):
            raise ValueError(
                "Existing hybrid entry differs or is disabled. Check it before changing hosts."
            )
        return "already_registered"
    table["hybrid"] = {**spec, "enabled": True, "startup_timeout_sec": 30, "tool_timeout_sec": 180}
    lines = ["", "[mcp_servers.hybrid]"]
    for k, v in table["hybrid"].items():
        if k != "env":
            lines.append(f"{k} = {json.dumps(v, ensure_ascii=False)}")
    lines.append("[mcp_servers.hybrid.env]")
    lines.extend(f"{k} = {json.dumps(v, ensure_ascii=False)}" for k, v in spec["env"].items())
    newline = "\r\n" if b"\r\n" in old else "\n"
    extra = newline.join([*lines, ""]).encode()
    if tomllib.loads((old + extra).decode("utf-8-sig")) != parsed:
        raise ValueError("Unexpected configuration change.")
    fresh = not path.exists()
    with path.open("xb+" if fresh else "r+b") as fp:
        if fresh and os.name != "nt":
            os.fchmod(fp.fileno(), 0o600)
        if fp.read() != old:
            raise ValueError("Config changed during setup.")
        fp.write(extra)
        fp.flush()
        os.fsync(fp.fileno())
    if path.read_bytes() != old + extra:
        raise ValueError("Check the config before retrying.")
    return "registered"


async def check(spec):
    """Start exactly the command that will be registered. Use a silent generated test pattern."""
    with tempfile.TemporaryDirectory(dir=RUNTIME) as tmp:
        video = Path(tmp) / "smoke test.mp4"
        subprocess.run(
            [
                str(binary("ffmpeg")),
                "-nostdin",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=320x180:rate=24:duration=1",
                "-an",
                "-c:v",
                "libx264",
                str(video),
            ],
            check=True,
            timeout=20,
        )
        async with stdio_client(StdioServerParameters(**spec)) as streams, ClientSession(*streams) as c:
            await c.initialize()
            names = {tool.name for tool in (await c.list_tools()).tools}
            if not PROBE_TOOLS <= names:
                raise ValueError("Missing MCP tools.")
            response = await c.call_tool(
                "hybrid_video_frames",
                {
                    "profile": "setup-test",
                    "source": str(video),
                    "at": ["0.50"],
                    "width": 320,
                    "provider": "ffmpeg",
                },
            )
            if response.isError or sum(v.type == "image" for v in response.content) != 1:
                raise ValueError("MCP sample failed.")
            return len(names)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--codex", action="store_true")
    flags = parser.parse_args()
    spec = launch_spec()
    report = {
        "ok": False,
        "mcpServers": {"hybrid": spec},
        "codex": "not_requested",
        "network_tested": False,
    }
    step = "dependencies"
    try:
        status = doctor()
        report.update(
            dependencies=status["dependencies"],
            accounts=status["accounts"],
            tieba_browser=status["tieba_browser"],
        )
        missing = [k for k, v in status["dependencies"].items() if not v and k != "zhihu-mcp"]
        if missing:
            report.update(missing=missing)
            raise ValueError("Missing dependencies")
        step = "stdio_and_frames"
        report["tools"] = asyncio.run(asyncio.wait_for(check(spec), timeout=75))
        report["sample_images"] = 1
        if flags.codex:
            step = "codex_registration"
            home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser()
            if not home.is_absolute():
                raise ValueError("Use an absolute CODEX_HOME")
            report["codex"] = register(home / "config.toml", spec)
        report["ok"] = True
    except Exception:
        recovery = {
            "dependencies": "Check missing components in docs/SETUP.md and run setup again.",
            "stdio_and_frames": "Check ffmpeg, ffprobe, libx264 and tests/test_mcp.py.",
            "codex_registration": "Check CODEX_HOME, TOML validity, write access and the existing hybrid entry. Run codex mcp get hybrid.",
        }
        report.update(failed_step=step, next_action=recovery[step])
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
