"""Exercise real uvx installs without contacting any GZCTF platform."""

import argparse
import asyncio
import json
import os
import shutil
import tempfile
import tomllib
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]
PROFILES = {"full": 77, "player": 37, "public": 15}


async def check(source, profile="full", canonical=False):
    example = json.loads((ROOT / "examples/mcp-client.json").read_text())["mcpServers"]["gzctf"]
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    assert example["command"] == "uvx" and example["args"] == [project["name"]]
    assert not example.get("env")
    executable = shutil.which(example["command"])
    if not executable:
        raise RuntimeError("Install uv before running the uvx acceptance check")
    with tempfile.TemporaryDirectory(prefix="gzctf-uvx-") as temporary:
        workspace = Path(temporary)
        env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith(("GZCTF_", "CONDA_"))
            and key not in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV")
        }
        # Exercise the wheel with no preconfiguration and the sdist with legacy settings.
        use_config = source.name.endswith(".tar.gz")
        if use_config:
            config = workspace / "test.env"
            config.write_text(f"GZCTF_BASE_URL=https://ctf.invalid\nGZCTF_WORKSPACE={workspace}\n")
            env["GZCTF_ENV_FILE"] = str(config)
        args = ["--python", "3.12", "--from", str(source), *example["args"]]
        if profile != "full" or canonical:
            args.extend(["--profile", profile])
        if canonical:
            args.append("--canonical-names")
        parameters = StdioServerParameters(
            command=executable, args=args, cwd=str(workspace), env=env
        )
        async with (
            stdio_client(parameters) as (reader, writer),
            ClientSession(reader, writer) as session,
        ):
            await session.initialize()
            tools = (await session.list_tools()).tools
            names = {t.name for t in tools}
            assert len(tools) == len(names) == PROFILES[profile]
            legacy_sites = {"site_connect", "site_switch", "site_list", "site_remove"}
            canonical_sites = {"connect_site", "switch_site", "list_sites", "remove_site"}
            assert (canonical_sites if canonical else legacy_sites) <= names
            assert not names.intersection(legacy_sites if canonical else canonical_sites)
            assert ("list_teams" in names) == (profile != "public")
            assert sum(name.startswith("admin_") for name in names) == (
                40 if profile == "full" else 0
            )
            for tool in tools:
                assert tool.title and tool.description and tool.annotations
                schema = tool.inputSchema
                for model in [schema, *schema.get("$defs", {}).values()]:
                    assert all(f.get("description") for f in model["properties"].values())
            info_name = "get_connection_info" if canonical else "connection_info"
            result = await session.call_tool(info_name, {})
            assert not result.isError
            info = result.structuredContent
            assert info["mcpVersion"] == project["version"]
            assert info["toolProfile"] == profile and info["canonicalNames"] == canonical
            assert info["baseUrl"] == (
                "https://ctf.invalid" if use_config else "http://localhost:8080"
            )
            assert info["workspace"] == str(workspace.resolve())
            assert not info["adminConfigured"] and not info["playerConfigured"]
            missing = await session.call_tool("list_teams", {})
            expected = "Unknown tool" if profile == "public" else "GZCTF_PLAYER_COOKIE"
            assert missing.isError and expected in missing.content[0].text
            resources = (await session.list_resources()).resources
            assert str(resources[0].uri) == "gzctf://workflow"
            workflow = (await session.read_resource(resources[0].uri)).contents[0].text
            assert info_name in workflow
            assert ("admin_list_games" in workflow) == (profile == "full")
            assert ("submit_flag" in workflow) == (profile != "public")
        return {
            "source": str(source),
            "profile": profile,
            "canonicalNames": canonical,
            "tools": len(tools),
            "passed": True,
            "transport": "stdio",
            "platformRequests": 0,
            "checks": [
                "initialize",
                "tools/list",
                "parameter_descriptions",
                info_name,
                "package_version",
                "explicit_env_file" if use_config else "no_configuration",
                "workspace_outside_source",
                "excluded_tool_isError" if profile == "public" else "missing_auth_isError",
                "resources/list",
                "resources/read",
            ],
        }


async def run(sources):
    report = {"checks": [], "completed": False}
    path = ROOT / ".local-test/uvx-report.json"
    path.parent.mkdir(exist_ok=True)
    for source in sources:
        for profile in PROFILES:
            for canonical in (False, True):
                result = await check(source.resolve(strict=True), profile, canonical)
                report["checks"].append(result)
                path.write_text(json.dumps(report, indent=2) + "\n")
                mode = "canonical" if canonical else "legacy"
                print(
                    f"PASS uvx stdio: {source.name} {profile} {mode} ({result['tools']} tools)",
                    flush=True,
                )
    report["completed"] = True
    path.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", action="append", type=Path, required=True)
    asyncio.run(run(parser.parse_args().source))
