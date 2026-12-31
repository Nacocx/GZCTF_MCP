"""Exercise only the local, version-pinned Docker fixtures over real MCP stdio."""

import argparse
import asyncio
import hashlib
import json
import os
import secrets
import subprocess
import sys
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
from dotenv import dotenv_values
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from gzctf_mcp import __version__
from gzctf_mcp.client import Client
from gzctf_mcp.config import Settings

ROOT = Path(__file__).resolve().parents[1]
PORTS = {"1.10.2": 18083, "1.9.0": 18084, "1.6.0": 18085}


def docker(*args):
    return subprocess.check_output(["docker", *args], text=True).strip()


def fixture(version):
    port = PORTS[version]
    name = "gzctf-mcp-v" + version.replace(".", "") + "-gzctf-1"
    assert docker("port", name, "8080/tcp") == f"127.0.0.1:{port}"
    actual = docker("exec", name, "cat", "/app/files/version.txt")
    assert actual == version + ".0", actual
    revision = docker(
        "inspect", "--format", '{{index .Config.Labels "org.opencontainers.image.revision"}}', name
    )
    return {
        "origin": f"http://127.0.0.1:{port}",
        "version": actual,
        "sourceCommit": revision,
        "image": docker("inspect", "--format", "{{.Config.Image}}", name),
    }


async def setup(folder, info):
    """Only fixture bootstrap uses HTTP directly. API encryption is persisted by GZCTF."""
    values = dotenv_values(folder / "compose.env")
    workspace = folder / "workspace"
    workspace.mkdir(mode=0o700, exist_ok=True)
    settings = Settings(
        base_url=info["origin"],
        workspace=workspace,
        admin_username="Admin",
        admin_password=values["ADMIN_PASSWORD"],
    )
    bootstrap = Client(settings)
    config_path = folder / "mcp.env"
    try:
        platform = await bootstrap.request("admin", "GET", "/api/admin/Config")
        if not platform["globalConfig"]["apiEncryption"]:
            platform["globalConfig"]["apiEncryption"] = True
            await bootstrap.request("admin", "PUT", "/api/admin/Config", json=platform)
        for _ in range(90):
            if (await bootstrap.request("public", "GET", "/api/config")).get("apiPublicKey"):
                break
            await asyncio.sleep(0.5)
        else:
            raise RuntimeError("Local API encryption key was not published")
        if config_path.exists():
            old = dotenv_values(config_path)
            if old["GZCTF_BASE_URL"] != info["origin"] or old["GZCTF_WORKSPACE"] != str(workspace):
                raise RuntimeError("Unexpected fixture configuration")
            return config_path
        username = "mcp" + secrets.token_hex(5)
        await bootstrap.request(
            "public",
            "POST",
            "/api/account/Register",
            json={
                "userName": username,
                "email": username + "@example.invalid",
                "password": await bootstrap.encrypt(values["PLAYER_PASSWORD"]),
            },
        )
        config = {
            "GZCTF_BASE_URL": info["origin"],
            "GZCTF_WORKSPACE": str(workspace),
            "GZCTF_PLATFORM_VERSION": info["version"].removesuffix(".0"),
            "GZCTF_SOURCE_COMMIT": info["sourceCommit"],
            "GZCTF_ADMIN_USERNAME": "Admin",
            "GZCTF_ADMIN_PASSWORD": values["ADMIN_PASSWORD"],
            "GZCTF_PLAYER_USERNAME": username,
            "GZCTF_PLAYER_PASSWORD": values["PLAYER_PASSWORD"],
            "GZCTF_TIMEOUT": "60",
        }
        with config_path.open("x") as f:
            config_path.chmod(0o600)
            for k, value in config.items():
                f.write(f"{k}={value}\n")
        return config_path
    finally:
        await bootstrap.close()


@asynccontextmanager
async def connect(folder, info, config=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GZCTF_")}
    env.update(
        PYTHONPATH=str(ROOT / "src"),
        GZCTF_BASE_URL=info["origin"],
        GZCTF_WORKSPACE=str(folder / "workspace"),
    )
    args = ["-m", "gzctf_mcp", "--transport", "stdio"]
    if config:
        args.extend(["--env-file", str(config)])
    params = StdioServerParameters(command=sys.executable, args=args, env=env, cwd=str(ROOT))
    async with (
        stdio_client(params) as (reader, writer),
        ClientSession(reader, writer) as session,
    ):
        await session.initialize()
        assert len((await session.list_tools()).tools) == 77

        async def call(name, **arguments):
            result = await session.call_tool(name, arguments)
            if result.isError:
                raise RuntimeError(name + ": " + result.content[0].text)
            return result.structuredContent or json.loads(result.content[0].text)

        yield call


async def run(version):
    os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"
    info = fixture(version)
    folder = ROOT / ".local-test" / f"compat-{version}"
    workspace = folder / "workspace"
    run_id = secrets.token_hex(5)
    report = {
        **info,
        "mcpVersion": __version__,
        "transport": "stdio",
        "tools": 77,
        "startedAt": datetime.now(UTC).isoformat(),
        "checks": [],
        "completed": False,
    }

    def persist():
        (folder / "result.json").write_text(json.dumps(report, indent=2) + "\n")

    def passed(name):
        report["checks"].append(name)
        persist()
        print(version, "PASS", name, flush=True)

    persist()
    config = await setup(folder, info)
    games, team_id, unbound = [], None, set()
    legacy = version == "1.6.0"
    async with connect(folder, info, config) as call:

        async def new_game(label):
            now = datetime.now(UTC)
            data = (
                await call(
                    "admin_create_game",
                    game={
                        "title": label + run_id,
                        "hidden": False,
                        "start": (now - timedelta(hours=1)).isoformat(),
                        "end": (now + timedelta(days=1)).isoformat(),
                    },
                )
            )["data"]
            gid = data["id"]
            games.append(gid)
            return gid

        async def verdict(cid, value, expected):
            submission = await call("submit_flag", game_id=gid, challenge_id=cid, flag=value)
            for _ in range(40):
                result = await call(
                    "submission_status",
                    game_id=gid,
                    challenge_id=cid,
                    submission_id=submission["submissionId"],
                )
                if not result["pending"]:
                    assert result["status"] == expected, result["status"]
                    return
                await asyncio.sleep(0.5)
            raise RuntimeError("Judgement timed out")

        try:
            meta = await call("connection_info")
            assert (
                meta["platformVersion"] == version and meta["sourceCommit"] == info["sourceCommit"]
            )
            assert meta["mcpVersion"] == __version__
            requirements = await call("auth_requirements")
            assert requirements["config"]["apiPublicKey"]
            report["captchaParams"] = "params" in requirements["captcha"]
            for role in ["admin", "player"]:
                await call("auth_login", role=role)
                await call("check_session", role=role)
            passed("stdio_handshake_version_encrypted_login_both_roles")
            gid = await new_game("division ")
            team_id = (await call("save_team", team={"name": "compat" + run_id}))["data"]["id"]
            page = (await call("admin_list_games", count=100))["data"]
            assert gid in [g["id"] for g in page["data"]]
            async with connect(folder, info) as public:
                assert not (await public("connection_info"))["playerConfigured"]
                report["portMapping"] = (await public("platform_config"))["data"]["portMapping"]
                assert report["portMapping"] == "PlatformProxy"
                await public("list_games", count=50)
                assert (await public("get_game", game_id=gid))["data"]["id"] == gid
                await public("notices", game_id=gid)
                await public("scoreboard", game_id=gid)
            passed("admin_100_public_50_anonymous_game_notices_scoreboard_config")

            division = (await call("admin_save_division", game_id=gid, division={"name": "alpha"}))[
                "data"
            ]
            assert (await call("admin_list_divisions", game_id=gid))["data"][0]["name"] == "alpha"
            check = (await call("join_check", game_id=gid))["data"]
            expected = "alpha" if legacy else division["id"]
            assert expected in check["divisionNames" if legacy else "joinableDivisions"]
            join = await call("join_game", game_id=gid, team_id=team_id, division_name="alpha")
            assert join["status"] == "Pending" and join["division"] == expected
            part = (await call("admin_participations", game_id=gid))["data"][0]
            key = "division" if legacy else "divisionId"
            assert part[key] == expected
            await call("admin_review_participation", participation_id=part["id"], status="Accepted")
            part = (await call("admin_participations", game_id=gid))["data"][0]
            assert part["status"] == "Accepted" and part[key] == expected
            assert (await call("get_game", game_id=gid))["data"]["division"] == expected
            assert (await call("get_game", game_id=gid, role="public"))["data"][
                "status"
            ] == "Unsubmitted"
            passed("named_join_pending_approval_preserves_division_and_public_isolation")

            ungrouped = await new_game("no open division ")
            if not legacy:
                await call(
                    "admin_save_division",
                    game_id=ungrouped,
                    division={"name": "closed", "defaultPermissions": []},
                )
                assert (await call("get_game", game_id=ungrouped))["data"]["divisions"]
                assert (await call("join_check", game_id=ungrouped))["data"][
                    "joinableDivisions"
                ] == []
            plain = await call("join_game", game_id=ungrouped, team_id=team_id)
            assert plain["division"] is None and plain["status"] == "Pending"
            await call("leave_game", game_id=ungrouped)
            passed(
                "legacy_join_without_check_route"
                if legacy
                else "no_joinable_divisions_ungrouped_join"
            )

            files = {name: (run_id + name).encode() for name in ["a.txt", "b.txt", "c.txt"]}
            for name, content in files.items():
                (workspace / name).write_bytes(content)
            hashes = [hashlib.sha256(v).hexdigest() for v in files.values()]
            unbound.update(hashes)
            uploaded = (
                await call("admin_upload_file", paths=["a.txt", "b.txt"], filename="combined.txt")
            )["data"]
            assert [f["name"] for f in uploaded] == ["combined.txt"] * 2
            uploaded.extend((await call("admin_upload_file", path="c.txt"))["data"])
            assert hashes == [f["hash"] for f in uploaded]
            answer = "flag{" + secrets.token_hex(15) + "}"
            for index, digest in enumerate(hashes):
                result = await call(
                    "admin_deploy_challenge",
                    game_id=gid,
                    dry_run=False,
                    manifest={
                        "challenge": {"title": f"asset {index}"},
                        "publish": True,
                        "flags": [
                            {"flag": answer if not index else "flag{" + secrets.token_hex(15) + "}"}
                        ],
                        "attachment": {"attachmentType": "Local", "fileHash": digest},
                    },
                )
                if not result["completed"]:
                    raise RuntimeError(result.get("error", result["stage"]))
                unbound.discard(digest)
                if not index:
                    cid = result["challengeId"]
            detail = (await call("get_challenge", game_id=gid, challenge_id=cid))["data"]
            url = detail["context"]["url"]
            downloaded = await call("download_attachment", asset_path=url, filename=run_id + ".txt")
            assert Path(downloaded["path"]).read_bytes() == files["a.txt"]
            passed("multi_single_upload_override_three_bindings_and_anonymous_download")
            await verdict(cid, "flag{fixture-wrong}", "WrongAnswer")
            await verdict(cid, answer, "Accepted")
            passed("encrypted_submit_wrong_and_accepted")

            dynamic = version == "1.10.2"
            container = await call(
                "admin_deploy_challenge",
                game_id=gid,
                dry_run=False,
                manifest={
                    "challenge": {
                        "title": "local container",
                        "type": "DynamicContainer" if dynamic else "StaticContainer",
                    },
                    "configuration": {
                        "containerImage": "gzctf-mcp-fixture:compat",
                        "exposePort": 8000,
                        "cpuCount": 1,
                        "memoryLimit": 64,
                        **({"flagTemplate": "flag{[GUID]}"} if dynamic else {}),
                    },
                    "flags": [] if dynamic else [{"flag": "flag{local-container}"}],
                    "publish": True,
                },
            )
            assert container["completed"], container.get("error")
            ids = {"game_id": gid, "challenge_id": container["challengeId"]}
            port_key = "containerExposePort" if legacy else "exposePort"
            detail = (await call("admin_get_challenge", **ids))["data"]
            assert detail[port_key] == 8000
            await call("admin_update_challenge", **ids, configuration={"exposePort": 8001})
            assert (await call("admin_get_challenge", **ids))["data"][port_key] == 8001
            passed("deploy_and_edit_port_" + port_key)
            if dynamic:
                await call(
                    "admin_update_challenge",
                    **ids,
                    configuration={"exposePort": 8000, "networkMode": "Open"},
                )
                for tool in ["admin_test_container", "container_action"]:
                    await call(tool, **ids, action="start")
                    try:
                        containers = docker(
                            "ps", "-q", "--filter", "ancestor=gzctf-mcp-fixture:compat"
                        ).splitlines()
                        assert containers and not any(docker("port", c) for c in containers)
                        role = "admin" if tool == "admin_test_container" else "player"
                        tunnel = await call("proxy_open", **ids, role=role)
                        assert tunnel["localHost"] == "127.0.0.1"
                        report["wsrxVersion"] = tunnel["wsrxVersion"]
                        async with httpx.AsyncClient(trust_env=False, timeout=4) as http:
                            for attempt in range(20):
                                try:
                                    response = await http.get("http://" + tunnel["localAddress"])
                                    response.raise_for_status()
                                    assert response.text.startswith("flag{")
                                    if tool == "container_action":
                                        await verdict(
                                            ids["challenge_id"], response.text, "Accepted"
                                        )
                                    break
                                except httpx.RequestError:
                                    if attempt == 19:
                                        raise
                                    await asyncio.sleep(0.5)
                    finally:
                        await asyncio.sleep(11)
                        await call(tool, **ids, action="stop")
                    assert not (await call("proxy_list"))["proxies"]
                    passed(tool + "_start_loopback_http_injection_stop")
        finally:
            for game in reversed(games):
                await call("admin_delete_game", game_id=game)
            if team_id is not None:
                await call("team_action", action="delete", team_id=team_id)
            existing = {row["hash"] for row in (await call("admin_files"))["data"]["data"]}
            for digest in unbound & existing:
                await call("admin_delete_file", file_hash=digest, dry_run=False)
            report["afterCleanup"] = {
                "games": (await call("admin_list_games"))["data"]["total"],
                "playerTeams": len((await call("list_teams"))["data"]),
                "instances": (await call("admin_instances"))["data"]["total"],
                "files": (await call("admin_files"))["data"]["total"],
            }
            persist()
        assert not any(report["afterCleanup"].values()), report["afterCleanup"]
        report["completed"] = True
        report["finishedAt"] = datetime.now(UTC).isoformat()
        passed("cleanup_verified")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version", choices=PORTS)
    if not __debug__:
        parser.error("Run without -O so acceptance assertions are enabled")
    asyncio.run(run(parser.parse_args().version))
