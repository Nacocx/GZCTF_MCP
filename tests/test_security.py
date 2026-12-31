"""Offline regressions for authenticated connections, files, and batch ownership."""

import hashlib
import json
import os
from pathlib import Path

import httpx
import pytest
from mcp.server.fastmcp.exceptions import ToolError
from test_contract import unpack
from test_sites import runtime

from gzctf_mcp.batch import batch_deploy
from gzctf_mcp.client import Client, GZCTFError
from gzctf_mcp.config import Settings


async def test_external_http_is_anonymous_only(settings):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={}, headers={"Set-Cookie": "id=untrusted; Path=/"})

    remote = "http://public.test:8080"
    for config in (
        {"admin_cookie": "fixture"},
        {"player_username": "name", "player_password": "pw"},
    ):
        with pytest.raises(ValueError, match="HTTPS"):
            Settings(base_url=remote, **config)
    async with runtime(settings, handler) as (call, clients):
        for options in (
            {"role": "admin", "cookie": "fixture"},
            {"username": "name", "password": "pw"},
        ):
            with pytest.raises(ToolError, match="HTTPS"):
                await call("site_connect", base_url=remote, **options)
        assert not calls and len(clients) == 1
        assert (await call("connection_info"))["baseUrl"] == settings.base_url
        await call("site_connect", base_url=remote)
        await call("auth_requirements")
        assert len(calls) == 3 and all("cookie" not in r.headers for r in calls)
        with pytest.raises(ToolError, match="HTTPS"):
            await call("check_session", role="player")
        assert len(calls) == 3


async def test_local_http_stays_on_loopback(tmp_path):
    for host, expected in (
        ("localhost", "127.0.0.1"),
        ("127.0.0.1", "127.0.0.1"),
        ("[::1]", "::1"),
    ):
        settings = Settings(
            base_url=f"http://{host}:8080", workspace=tmp_path, player_cookie="local"
        )

        def handler(request, expected=expected):
            assert request.url.host == expected and request.headers["cookie"] == "GZCTF_Token=local"
            return httpx.Response(200, json={"id": 1})

        client = Client(settings, transport=httpx.MockTransport(handler))
        try:
            assert await client.verify_session("player") == {"id": 1}
        finally:
            await client.close()


async def test_status_requires_allowlist_and_is_checked_even_without_title(harness, settings):
    status = "InvalidInviteCode"

    def handler(request):
        return httpx.Response(400, json={"status": status})

    _, api = harness(handler)
    for field in ("configured", "request", "explicit", "unknown"):
        settings.player_password = "Invite" if field == "configured" else ""
        if field == "unknown":
            status = "OtherWellFormedIdentifier"
        with pytest.raises(GZCTFError) as exc:
            await api.request(
                "admin",
                "POST",
                "/api/test",
                json={"items": [{"value": "InvalidInviteCode"}]} if field == "request" else {},
                _sensitive=["Code"] if field == "explicit" else (),
            )
        assert "businessStatus" not in str(exc.value) and status not in str(exc.value)


async def test_private_downloads_for_both_writers(harness, settings):
    data = b"content"
    digest = hashlib.sha256(data).hexdigest()
    _, api = harness(lambda _: httpx.Response(200, content=data))
    folder = settings.workspace / "downloads"
    if os.name != "nt":
        folder.mkdir()
        folder.chmod(0o755)
    await api.export_binary("admin", "POST", "/api/export", "game.zip")
    await api.download(f"/assets/{digest}/asset", "asset", "player")
    assert {p.name for p in folder.iterdir()} == {"asset", "game.zip"}
    if os.name == "nt":
        import win32security as security

        for path in (folder, *folder.iterdir()):
            descriptor = security.GetNamedSecurityInfo(
                str(path),
                security.SE_FILE_OBJECT,
                security.OWNER_SECURITY_INFORMATION | security.DACL_SECURITY_INFORMATION,
            )
            acl = descriptor.GetSecurityDescriptorDacl()
            assert (
                acl.GetAceCount() == 1
                and acl.GetAce(0)[-1] == descriptor.GetSecurityDescriptorOwner()
            )
    else:
        assert folder.stat().st_mode & 0o777 == 0o700
        assert all(p.stat().st_mode & 0o777 == 0o600 for p in folder.iterdir())


@pytest.mark.skipif(os.name == "nt", reason="POSIX symlink test")
async def test_downloads_refuses_link_without_chmod(harness, settings):
    target = settings.workspace / "other"
    target.mkdir()
    target.chmod(0o755)
    (settings.workspace / "downloads").symlink_to(target, target_is_directory=True)
    _, api = harness(lambda _: httpx.Response(200, content=b"data"))
    with pytest.raises(OSError):
        await api.export_binary("admin", "POST", "/api/export", "game.zip")
    assert target.stat().st_mode & 0o777 == 0o755 and not list(target.iterdir())


async def test_cleanup_excludes_existing_and_manually_assigned_ids(harness, settings):
    items = [
        {"key": "new", "manifest": {"challenge": {"title": "new"}}},
        {"key": "old", "challengeId": 8, "manifest": {"challenge": {"title": "old"}}},
        {"key": "manual", "manifest": {"challenge": {"title": "manual"}}},
    ]
    (settings.workspace / "plan.json").write_text(json.dumps({"items": items}))
    titles = {7: "new", 8: "old", 9: "manual"}
    deletes = []

    def handler(request):
        if request.url.path.endswith("/Games/1"):
            return httpx.Response(200, json={"id": 1})
        if request.method == "POST":
            if json.loads(request.content)["title"] == "manual":
                raise httpx.ReadTimeout("uncertain", request=request)
            return httpx.Response(200, json={"id": 7})
        cid = int(request.url.path.split("/")[-1])
        if request.method == "DELETE":
            deletes.append(cid)
        return httpx.Response(
            200,
            json={
                "id": cid,
                "title": titles[cid],
                "type": "StaticAttachment",
                "isEnabled": False,
            },
        )

    server, api = harness(handler)
    result = await batch_deploy(api, 1, "plan.json", "mixed", False)
    assert not result["completed"] and result["key"] == "manual"
    await server.call_tool(
        "admin_batch_reconcile",
        {
            "state_name": "mixed",
            "key": "manual",
            "challenge_id": 9,
            "uploaded_hashes": [],
        },
    )
    args = {"state_name": "mixed"}
    preview = unpack(await server.call_tool("admin_cleanup_batch", args))
    assert preview["challengeIds"] == [7] and preview["skippedChallengeIds"] == [8, 9]
    assert not deletes
    titles[7] = "changed"
    with pytest.raises(ToolError, match="identity changed"):
        await server.call_tool("admin_cleanup_batch", dict(args, dry_run=False))
    assert not deletes
    titles[7] = "new"
    await server.call_tool("admin_cleanup_batch", dict(args, dry_run=False))
    await server.call_tool("admin_cleanup_batch", dict(args, dry_run=False))
    assert deletes == [7]


async def test_cleanup_rejects_untrusted_or_invalid_ledger_and_changed_plan(harness, settings):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={"id": 7, "title": "one", "type": "StaticAttachment"})

    server, api = harness(handler)
    workspace = settings.workspace
    legacy = workspace / ".mcp-state" / "legacy.json"
    legacy.parent.mkdir()
    legacy.write_text("{}")
    with pytest.raises(ToolError, match="Legacy"):
        await server.call_tool("admin_cleanup_batch", {"state_name": "legacy", "dry_run": False})
    assert not calls and legacy.read_text() == "{}"

    plan = workspace / "plan.json"
    plan.write_text(
        json.dumps({"items": [{"key": "a", "manifest": {"challenge": {"title": "one"}}}]})
    )
    result = await batch_deploy(api, 1, "plan.json", "owned", False)
    path = Path(result["statePath"])
    original = path.read_bytes()
    calls.clear()
    args = {"state_name": "owned", "dry_run": False}
    for change in (
        {"challengeId": "7"},
        {"challengeId": -1},
        {"extra": True},
        {"stage": "invalid"},
        {"challengeId": 8},
        {"createdByBatch": False},
    ):
        state = json.loads(original)
        state["items"]["a"].update(change)
        path.write_text(json.dumps(state))
        with pytest.raises(ToolError):
            await server.call_tool("admin_cleanup_batch", args)
    path.write_bytes(original)
    plan.write_text(plan.read_text().replace("one", "other"))
    with pytest.raises(ToolError, match="fingerprint"):
        await server.call_tool("admin_cleanup_batch", args)
    assert not calls
