"""Compatibility and discoverability checks against the published v0.4 tool inventory."""

import json
import re
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest
from mcp.server.fastmcp.exceptions import ToolError

from gzctf_mcp.catalog import CANONICAL, PUBLIC_TOOLS, Catalog
from gzctf_mcp.client import Client
from gzctf_mcp.server import create_server

INVENTORY = Path(__file__).resolve().parents[1] / "docs" / "tools-v0.4.md"


def original_arguments():
    tools = {}
    for line in INVENTORY.read_text(encoding="utf-8").splitlines():
        if line.startswith("| `"):
            _, tool, parameters, *_ = line.split("|")
            tools[tool.strip(" `")] = re.findall(r"`([a-z_]+)(\*?)`", parameters)
    assert len(tools) == 77
    return tools


@asynccontextmanager
async def local_server(settings, *, handler=None, **options):
    def factory(config):
        def unexpected(request):
            pytest.fail(f"Unexpected platform request to {request.url.path}")

        return Client(config, transport=httpx.MockTransport(handler or unexpected))

    server = create_server(settings, factory=factory, **options)
    async with server._mcp_server.lifespan(server._mcp_server):
        yield server


async def call(server, name, **arguments):
    result = await server.call_tool(name, arguments)
    return result[1] if isinstance(result, tuple) else json.loads(result[0].text)


async def test_default_preserves_wire_names_and_arguments(settings):
    async with local_server(settings) as server:
        inventory = original_arguments()
        tools = await server.list_tools()
        assert {tool.name for tool in tools} == inventory.keys()
        assert len({tool.title for tool in tools if tool.title}) == len(tools)
        params = 0
        for tool in tools:
            expected = inventory[tool.name]
            schema = tool.inputSchema
            assert list(schema["properties"]) == [key for key, _ in expected]
            assert schema.get("required", []) == [key for key, required in expected if required]
            assert tool.description and tool.annotations
            params += len(schema["properties"])
            for model in [schema, *schema.get("$defs", {}).values()]:
                for name, field in model["properties"].items():
                    assert field.get("description", "").strip(), (tool.name, name)
        assert params == 157
        info = await call(server, "connection_info")
        assert info["toolProfile"] == "full" and info["canonicalNames"] is False


@pytest.mark.parametrize("profile, count", [("public", 15), ("player", 37), ("full", 77)])
@pytest.mark.parametrize("canonical", [False, True])
async def test_selected_inventory_and_references(settings, profile, count, canonical):
    old = set(original_arguments())
    assert CANONICAL.keys() <= old and not old.intersection(CANONICAL.values())
    assert len(set(CANONICAL.values())) == len(CANONICAL)
    async with local_server(settings, profile=profile, canonical_names=canonical) as server:
        tools = {tool.name: tool for tool in await server.list_tools()}
        selected = old
        if profile == "player":
            selected = {name for name in old if not name.startswith("admin_")}
        if profile == "public":
            selected = PUBLIC_TOOLS
        expected = {CANONICAL.get(name, name) if canonical else name for name in selected}
        assert len(tools) == count and tools.keys() == expected
        assert len({t.title for t in tools.values()}) == count
        for tool in tools.values():
            assert tool.inputSchema["title"] == f"{tool.name}Arguments"
            role = tool.inputSchema["properties"].get("role")
            if role and profile != "full":
                assert "admin" not in role.get("enum", []) and role.get("const") != "admin"
        guidance = " ".join(
            [
                server.instructions,
                server.catalog.workflow(),
                *(t.description for t in tools.values()),
            ]
        )
        available_ids = old.union(CANONICAL.values())
        mentioned = set(re.findall(r"[a-z]+_[a-z_]+", guidance)) & available_ids
        assert mentioned <= expected
        info = await call(server, "connection_info")
        assert info["toolProfile"] == profile and info["canonicalNames"] == canonical
        if canonical:
            assert await call(server, "get_connection_info") == info
        if profile != "full":
            for name in ["admin_list_games", "admin_files", "admin_list_files"]:
                with pytest.raises(ToolError, match="Unknown tool"):
                    await call(server, name)
            for name in (
                "site_connect",
                "check_session",
                "platform_config",
                "auth_login",
                "auth_logout",
            ):
                args = (
                    {"base_url": "https://test.invalid", "cookie": "secret"}
                    if name == "site_connect"
                    else {}
                )
                with pytest.raises(ToolError):
                    await call(server, name, role="admin", **args)
            for name in ("proxy_open", "download_attachment"):
                args = (
                    {"game_id": 1, "challenge_id": 2}
                    if name == "proxy_open"
                    else {"asset_path": "/assets/" + "0" * 64 + "/x", "filename": "x"}
                )
                with pytest.raises(ToolError):
                    await call(server, name, role="admin", **args)
        if profile == "public":
            with pytest.raises(ToolError, match="Unknown tool"):
                await call(server, "list_teams")


async def test_canonical_calls_old_calls_and_guidance(settings):
    paths = []

    def handler(request):
        paths.append(request.url.path)
        if request.url.path == "/api/config":
            return httpx.Response(200, json={})
        if request.url.path.endswith("/Challenges/3"):
            return httpx.Response(200, json=15)
        if request.url.path == "/api/game":
            return httpx.Response(401, json={"title": "site_connect"})
        return httpx.Response(200, json={"nextTool": "site_connect"})

    async with local_server(settings, handler=handler, canonical_names=True) as server:
        for name in ("notices", "list_notices"):
            data = await call(server, name, game_id=2)
            assert data == {"data": {"nextTool": "site_connect"}}
        assert paths == ["/api/game/2/Notices"] * 2
        submission = await call(server, "submit_flag", game_id=2, challenge_id=3, flag="test")
        assert submission["nextTool"] == "get_submission_status"
        with pytest.raises(ToolError) as failure:
            await call(server, "list_games")
        message = str(failure.value)
        assert '"nextTool": "connect_site"' in message and '"title": "site_connect"' in message
        await call(server, "remove_site", site="default")
        assert (await call(server, "get_connection_info"))["nextTool"] == "connect_site"
        with pytest.raises(ToolError, match="connect_site or switch_site"):
            await call(server, "list_teams")


async def test_canonical_auth_preserves_private_inputs(settings):
    async with local_server(settings, canonical_names=True) as server:
        tools = {t.name: t for t in await server.list_tools()}
        properties = tools["connect_site"].inputSchema["properties"]
        for field in ("username", "password", "challenge", "cookie"):
            assert properties[field]["writeOnly"] is True
        for name in ("site_connect", "connect_site", "auth_login", "login_from_config"):
            args = {"challenge": {"private": "sensitive-value"}, "role": "player"}
            if name.endswith("site") or name == "site_connect":
                args.update(base_url="https://test.invalid", cookie="sensitive-value")
            with pytest.raises(ToolError) as error:
                await call(server, name, **args)
            assert "sensitive-value" not in str(error.value)


def test_reject_invalid_profile():
    with pytest.raises(ValueError, match="profile"):
        Catalog("unknown")
