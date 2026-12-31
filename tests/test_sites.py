import asyncio
import json
from contextlib import asynccontextmanager

import httpx
import pytest
from mcp.server.fastmcp.exceptions import ToolError

from gzctf_mcp.client import Client
from gzctf_mcp.server import create_server


@asynccontextmanager
async def runtime(settings, handler):
    clients = []

    def factory(config):
        client = Client(config, transport=httpx.MockTransport(handler))
        clients.append(client)
        return client

    server = create_server(settings, factory=factory)

    async def call(tool, **args):
        result = await server.call_tool(tool, args)
        return result[1] if isinstance(result, tuple) else json.loads(result[0].text)

    async with server._mcp_server.lifespan(server._mcp_server):
        yield call, clients
    assert all(client.public.is_closed for client in clients)
    assert all(session.is_closed for client in clients for session in client.sessions.values())


async def test_origins_and_roles_do_not_share_auth_or_references(settings):
    seen = []
    settings.platform_version = "1.6.0"

    def handler(request):
        seen.append((request.url.host, request.url.path, request.headers.get("cookie")))
        if request.url.path == "/api/account/LogIn":
            assert json.loads(request.content)["password"] == "fixture-password"
            return httpx.Response(200, headers={"Set-Cookie": "GZCTF_Token=login; Path=/"})
        if request.url.path == "/api/account/Profile":
            return httpx.Response(200, json={"id": 1})
        return httpx.Response(200, json={})

    async with runtime(settings, handler) as (call, clients):
        clients[0].upload_references["digest"] = 1
        clients[0].participation_games[5] = 1
        info = await call(
            "site_connect",
            name="比赛",
            base_url="https://B.test:443/",
            username="fixture-user",
            password="fixture-password",
        )
        assert info["playerConfigured"] and not info["adminConfigured"]
        assert not clients[1].settings.player_password and not clients[1].settings.player_username
        assert all(host == "b.test" for host, _, _ in seen)
        assert seen[-1][-1] == "GZCTF_Token=login"
        assert all(cookie is None for _, _, cookie in seen[:-1])
        assert (await call("connection_info"))["platformVersion"] is None
        assert not clients[1].upload_references and not clients[1].participation_games
        await call("site_connect", base_url="https://b.test", role="admin", cookie="admin-cookie")
        assert seen[-1] == ("b.test", "/api/edit/Games", "GZCTF_Token=admin-cookie")
        await call("list_teams")
        assert seen[-1][-1] == "GZCTF_Token=login"
        await call("site_switch", site="default")
        await call("admin_list_games")
        assert seen[-1] == ("ctf.test", "/api/edit/Games", "admin-session=secret-a")
        await call("site_switch", site="比赛")
        listing = await call("site_list")
        assert [s["active"] for s in listing["sites"]] == [False, True]
        for value in ("fixture-user", "fixture-password", "admin-cookie", "login", "secret-a"):
            assert value not in str(listing)
        await call("site_remove", site="https://b.test/")
        assert clients[1].public.is_closed and (await call("connection_info"))["baseUrl"] is None
        with pytest.raises(ToolError, match="No active site"):
            await call("list_games")
        with pytest.raises(ToolError, match="Unknown site"):
            await call("site_switch", site="比赛")
        await call("site_switch", site=settings.base_url)
        assert clients[0].upload_references["digest"] == 1


async def test_failed_changes_preserve_identity_and_redact_errors(settings):
    requests = []

    def handler(request):
        requests.append(request)
        if request.url.path == "/api/captcha":
            return httpx.Response(200, json={"type": "Aliyun"})
        if request.url.path == "/api/team":
            return httpx.Response(200, json=[])
        return httpx.Response(401, json={"title": "private-input", "status": "private-input"})

    async with runtime(settings, handler) as (call, clients):
        for args in (
            {"cookie": "private-input"},
            {"base_url": "https://private-input@host"},
            {"base_url": "https://b.test", "password": "private-input"},
            {"base_url": "https://b.test", "cookie": "private-input", "name": "default"},
            {"base_url": "https://b.test", "cookie": {"token": "private-input"}},
            {
                "base_url": "https://b.test",
                "cookie": "private-input",
                "username": "x",
                "password": "p",
            },
            {"base_url": settings.base_url, "cookie": "private-input"},
            {"base_url": "https://b.test", "username": "u", "password": "private-input"},
        ):
            with pytest.raises(ToolError) as error:
                await call("site_connect", **args)
            assert "private-input" not in str(error.value)
        assert [r.url.path for r in requests] == ["/api/account/Profile", "/api/captcha"]
        assert all(c.public.is_closed for c in clients[1:])
        assert len((await call("site_list"))["sites"]) == 1
        await call("list_teams")
        assert requests[-1].headers["cookie"] == "player-session=secret-p"


async def test_switch_waits_for_multi_request_call(settings):
    started = asyncio.Event()
    unblock = asyncio.Event()
    requests = []

    async def handler(request):
        requests.append((request.url.host, request.url.path))
        if request.url.host == "ctf.test" and request.url.path == "/api/config":
            started.set()
            await unblock.wait()
        return httpx.Response(200, json={})

    async with runtime(settings, handler) as (call, _):
        await call("site_connect", base_url="https://b.test", name="other")
        await call("site_switch", site="default")
        first = asyncio.create_task(call("auth_requirements"))
        await asyncio.wait_for(started.wait(), 2)
        switch = asyncio.create_task(call("site_switch", site="other"))
        await asyncio.sleep(0)
        assert not switch.done()
        unblock.set()
        await asyncio.wait_for(asyncio.gather(first, switch), 2)
        await call("list_games")
        assert requests[-3:] == [
            ("ctf.test", "/api/config"),
            ("ctf.test", "/api/captcha"),
            ("b.test", "/api/game"),
        ]


async def test_replacing_one_role_and_expired_cookie(settings):
    def handler(request):
        if request.url.path == "/api/account/Profile":
            return httpx.Response(200, json={"id": 2})
        if request.url.path == "/api/team":
            return httpx.Response(
                401, json={"title": "expired-private-value", "status": "expired-private-value"}
            )
        return httpx.Response(200, json=[])

    async with runtime(settings, handler) as (call, clients):
        client = clients[0]
        client.upload_references["asset"] = 2
        client.participation_games[2] = 1
        original = client.sessions["player"]
        await call("site_connect", base_url=settings.base_url, cookie="expired-private-value")
        assert original.is_closed and client.upload_references["asset"] == 2
        with pytest.raises(ToolError, match="site_connect") as error:
            await call("list_teams")
        assert "expired-private-value" not in str(error.value)
        await call("site_connect", base_url=settings.base_url, role="admin", cookie="replacement")
        assert not client.upload_references and not client.participation_games
        await call("auth_logout", role="admin")
        info = await call("connection_info")
        assert not info["adminConfigured"] and info["playerConfigured"]
