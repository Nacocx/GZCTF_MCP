"""Regressions for both name- and ID-based GZCTF deployments."""

import hashlib
import json

import httpx
import pytest
from mcp.server.fastmcp.exceptions import ToolError
from test_contract import unpack

from gzctf_mcp import __version__


async def test_review_reloads_division_and_checks_write(harness):
    row = {"id": 5, "divisionId": 2, "status": "Pending"}
    writes = []

    def handler(request):
        if request.method == "GET":
            assert request.url.path == "/api/game/8/Participations"
            return httpx.Response(200, json=[row])
        writes.append(json.loads(request.content))
        if len(writes) == 1:
            row.update(writes[-1])
        return httpx.Response(200)

    server, _ = harness(handler)
    args = {"participation_id": 5, "status": "Accepted"}
    with pytest.raises(ToolError, match="game_id"):
        await server.call_tool("admin_review_participation", args)
    assert not writes
    await server.call_tool("admin_participations", {"game_id": 8})
    row["divisionId"] = 7
    await server.call_tool("admin_review_participation", args)
    assert writes == [{"divisionId": 7, "status": "Accepted"}]
    with pytest.raises(ToolError, match="readback"):
        await server.call_tool("admin_review_participation", {**args, "status": "Suspended"})
    assert len(writes) == 2


async def test_review_game_scope_reassignment_and_rejection(harness):
    row = {"id": 1, "divisionId": 3, "status": "Pending"}
    writes = []

    def handler(request):
        if request.method == "GET":
            if request.url.path.endswith("/Divisions"):
                return httpx.Response(200, json=[{"id": 4}])
            return httpx.Response(200, json=[row])
        writes.append(json.loads(request.content))
        row.update(writes[-1])
        return httpx.Response(200)

    server, _ = harness(handler)
    args = {"participation_id": 1, "game_id": 2, "status": "Accepted"}
    with pytest.raises(ToolError, match="not found"):
        await server.call_tool("admin_review_participation", {**args, "participation_id": 2})
    with pytest.raises(ToolError, match="does not belong"):
        await server.call_tool("admin_review_participation", {**args, "division_id": 6})
    await server.call_tool("admin_review_participation", {**args, "division_id": 4})
    await server.call_tool("admin_review_participation", {**args, "status": "Rejected"})
    assert writes == [
        {"status": "Accepted", "divisionId": 4},
        {"status": "Rejected", "divisionId": None},
    ]


async def test_join_empty_is_different_from_unknown_or_forbidden(harness):
    writes = []
    check = {"joinableDivisions": []}

    def handler(request):
        if request.url.path.endswith("/Check"):
            return httpx.Response(403) if check.get("denied") else httpx.Response(200, json=check)
        if request.method == "POST":
            writes.append(json.loads(request.content))
            return httpx.Response(200)
        return httpx.Response(200, json={"divisions": [{"id": 9, "name": "staff"}]})

    server, _ = harness(handler)
    args = {"team_id": 3, "game_id": 5}
    await server.call_tool("join_game", args)
    with pytest.raises(ToolError, match="not joinable"):
        await server.call_tool("join_game", {**args, "division_name": "staff"})
    check.clear()
    with pytest.raises(ToolError, match="explicit division"):
        await server.call_tool("join_game", args)
    check["denied"] = True
    with pytest.raises(ToolError, match="403"):
        await server.call_tool("join_game", args)
    assert writes == [{"teamId": 3, "divisionId": None, "inviteCode": None}]


async def test_legacy_division_and_port_dialect(harness):
    writes = []

    def handler(request):
        if request.method != "GET":
            writes.append(json.loads(request.content))
            return httpx.Response(200)
        if request.url.path.endswith("/Challenges/4"):
            return httpx.Response(200, json={"containerExposePort": 80, "deadlineUtc": None})
        if request.url.path.endswith("/Participations"):
            return httpx.Response(200, json=[{"id": 3, "division": "alpha", "status": "Accepted"}])
        assert request.url.path == "/api/game/1"
        return httpx.Response(200, json={"divisions": ["alpha"]})

    server, _ = harness(handler)
    await server.call_tool("join_game", {"game_id": 1, "team_id": 2, "division_name": "alpha"})
    await server.call_tool(
        "admin_review_participation", {"game_id": 1, "participation_id": 3, "status": "Accepted"}
    )
    args = {"game_id": 1, "challenge_id": 4}
    await server.call_tool(
        "admin_update_challenge",
        {**args, "configuration": {"exposePort": 8000, "clearDeadline": True}},
    )
    with pytest.raises(ToolError, match="networkMode"):
        await server.call_tool(
            "admin_update_challenge", {**args, "configuration": {"networkMode": "Isolated"}}
        )
    assert writes == [
        {"teamId": 2, "division": "alpha", "inviteCode": None},
        {"status": "Accepted", "division": "alpha"},
        {"containerExposePort": 8000, "deadlineUtc": "1970-01-01T00:00:00Z"},
    ]


async def test_multi_upload_all_or_no_credits(harness, settings):
    payload = b"shared"
    (settings.workspace / "a").write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()
    sent = []

    def handler(request):
        sent.append(request)
        assert request.url.params["filename"] == "合并.txt"
        assert request.content.count(b'name="files"') == 2
        return httpx.Response(200, json=[{"hash": digest}] * len(sent))

    server, api = harness(handler)
    for invalid in [
        {"path": "a", "paths": ["a"]},
        {"paths": ["a", "missing"]},
        {"paths": []},
        {"path": "a", "filename": "../bad"},
    ]:
        with pytest.raises(ToolError):
            await server.call_tool("admin_upload_file", invalid)
    assert not sent
    args = {"paths": ["a", "a"], "filename": "合并.txt"}
    with pytest.raises(ToolError, match="mismatch"):
        await server.call_tool("admin_upload_file", args)
    assert len(sent) == 1 and not api.upload_references
    await server.call_tool("admin_upload_file", args)
    assert api.upload_references[digest] == 2


async def test_public_selection_no_downgrade_and_admin_page_limit(harness):
    requests = []

    def handler(request):
        requests.append(request)
        if request.url.path == "/api/game" and request.headers.get("cookie"):
            return httpx.Response(401)
        return httpx.Response(200, json={})

    server, _ = harness(handler)
    info = unpack(await server.call_tool("connection_info", {}))
    assert info["mcpVersion"] == __version__ and info["sourceCommit"] is None
    assert info["platformVersion"] is None and not requests
    with pytest.raises(ToolError, match="401"):
        await server.call_tool("list_games", {})
    await server.call_tool("list_games", {"role": "public", "count": 50})
    await server.call_tool("admin_list_games", {"count": 100})
    with pytest.raises(ToolError):
        await server.call_tool("list_games", {"count": 51})
    assert len(requests) == 3
    assert "cookie" not in requests[1].headers
    assert requests[2].url.params["count"] == "100"


async def test_aliyun_params_and_challenge_passthrough(harness, settings):
    captcha = {
        "type": "Aliyun",
        "params": {"region": "region", "prefix": "prefix", "sceneId": "scene"},
    }
    settings.player_username = settings.player_password = "fixture"
    requests = []

    def handler(request):
        if request.url.path == "/api/captcha":
            return httpx.Response(200, json=captcha)
        if request.url.path == "/api/config":
            return httpx.Response(200, json={})
        requests.append(request)
        return httpx.Response(200, headers={"Set-Cookie": "GZCTF_Token=fixture; Path=/"})

    server, _ = harness(handler)
    assert unpack(await server.call_tool("auth_requirements", {}))["captcha"] == captcha
    with pytest.raises(ToolError, match="Captcha required"):
        await server.call_tool("auth_login", {"role": "player"})
    await server.call_tool("auth_login", {"role": "player", "challenge": "fixture-input"})
    assert len(requests) == 1 and json.loads(requests[0].content)["challenge"] == "fixture-input"
