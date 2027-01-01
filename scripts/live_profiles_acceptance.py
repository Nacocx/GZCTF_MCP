"""Test the three tool profiles on the version-pinned, loopback Docker fixtures."""

import asyncio
import secrets
import sys
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from tempfile import TemporaryDirectory

from dotenv import dotenv_values
from live_compat_acceptance import PORTS, ROOT, fixture
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from gzctf_mcp import __version__


@asynccontextmanager
async def process(profile, count, *, canonical=False):
    args = ["-m", "gzctf_mcp", "--profile", profile]
    if canonical:
        args.append("--canonical-names")
    with TemporaryDirectory() as workspace:
        params = StdioServerParameters(command=sys.executable, args=args, cwd=workspace)
        async with (
            stdio_client(params) as streams,
            ClientSession(*streams) as session,
        ):
            await session.initialize()
            tools = {tool.name for tool in (await session.list_tools()).tools}
            assert len(tools) == count
            assert ("admin_list_games" in tools) == (profile == "full")
            assert ("list_teams" in tools) == (profile != "public")

            async def call(tool, **arguments):
                result = await session.call_tool(tool, arguments)
                if result.isError:
                    raise RuntimeError(f"{profile}/{tool} failed: {result.content[0].text}")
                return result.structuredContent

            info = await call("get_connection_info" if canonical else "connection_info")
            assert info["mcpVersion"] == __version__ and info["toolProfile"] == profile
            assert not info["playerConfigured"] and not info["adminConfigured"]
            yield call


async def inventory(admin, player):
    games = (await admin("admin_list_games", count=100))["data"]
    teams = (await player("list_teams"))["data"]
    return games["total"], {team["id"] for team in teams}


async def exercise(version, admin, player, public):
    origin = fixture(version)["origin"]
    creds = dotenv_values(ROOT / ".local-test" / f"compat-{version}" / "mcp.env")
    if creds["GZCTF_BASE_URL"] != origin:
        raise RuntimeError("Local test configuration does not match the pinned container")
    for call, role in ((admin, "admin"), (player, "player")):
        prefix = f"GZCTF_{role.upper()}_"
        await call(
            "connect_site",
            base_url=origin,
            name=version,
            role=role,
            username=creds[prefix + "USERNAME"],
            password=creds[prefix + "PASSWORD"],
        )
        assert (await call("check_session", role=role))["role"] == role
    await public("site_connect", base_url=origin, name=version)
    assert (await public("connection_info"))["baseUrl"] == origin
    baseline = await inventory(admin, player)
    name = "profile-" + secrets.token_hex(4)
    start = datetime.now(UTC)
    game_id = team_id = None
    try:
        game = await admin(
            "admin_create_game",
            game={
                "title": name,
                "hidden": False,
                "start": (start - timedelta(hours=1)).isoformat(),
                "end": (start + timedelta(days=1)).isoformat(),
            },
        )
        game_id = game["data"]["id"]
        assert (await public("get_game", game_id=game_id))["data"]["title"] == name
        await admin("admin_upsert_notice", game_id=game_id, content=name)
        records = (await admin("admin_list_notices", game_id=game_id))["data"]
        assert any(row["type"] == "Normal" and name in row["values"] for row in records)
        assert name in str((await public("notices", game_id=game_id))["data"])
        await public("scoreboard", game_id=game_id, role="public")
        await player("get_scoreboard", game_id=game_id)
        await player("list_notices", game_id=game_id)
        division = await admin("admin_upsert_division", game_id=game_id, division={"name": name})
        team_id = (await player("upsert_team", team={"name": name}))["data"]["id"]
        check = (await player("check_registration", game_id=game_id))["data"]
        if version == "1.6.0":
            assert check.get("legacy") and name in check["divisionNames"]
        else:
            assert division["data"]["id"] in check["joinableDivisions"]
        joined = await player("join_game", game_id=game_id, team_id=team_id, division_name=name)
        assert joined["status"] == "Pending"
        registrations = (await admin("admin_list_participations", game_id=game_id))["data"]
        assert len(registrations) == 1
        await player("leave_game", game_id=game_id)
    finally:
        if game_id is not None:
            assert (await admin("admin_get_game", game_id=game_id))["data"]["title"] == name
            await admin("admin_delete_game", game_id=game_id)
        if team_id is not None:
            assert (await player("get_team", team_id=team_id))["data"]["name"] == name
            await player("manage_team_membership", team_id=team_id, action="delete")
        assert await inventory(admin, player) == baseline
    print(f"PASS {version}: identities, notices, scoreboard, registration, cleanup", flush=True)


async def run():
    async with (
        process("full", 77, canonical=True) as admin,
        process("player", 37, canonical=True) as player,
        process("public", 15) as public,
    ):
        for version in PORTS:
            await exercise(version, admin, player, public)
        for version in reversed(PORTS):
            for call, role in ((admin, "admin"), (player, "player")):
                switched = await call("switch_site", site=version)
                assert switched["baseUrl"] == f"http://127.0.0.1:{PORTS[version]}"
                await call("check_session", role=role)
            switched = await public("site_switch", site=version)
            assert not switched["adminConfigured"] and not switched["playerConfigured"]
            await public("list_games")
        print(f"PASS {__version__}: round trip across three Docker sites in each profile")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O so acceptance assertions are enabled")
    asyncio.run(run())
