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


async def test_http_startup_password_and_cookie(tmp_path, monkeypatch):
    for key in list(os.environ):
        if key.startswith("GZCTF_"):
            monkeypatch.delenv(key)
    monkeypatch.setenv("GZCTF_WORKSPACE", str(tmp_path))
    monkeypatch.setenv("GZCTF_BASE_URL", "http://192.0.2.12:8080")
    monkeypatch.setenv("GZCTF_ADMIN_COOKIE", "admin-test")
    monkeypatch.setenv("GZCTF_PLAYER_USERNAME", "player")
    monkeypatch.setenv("GZCTF_PLAYER_PASSWORD", "fixture-password")
    requests = []

    def handler(request):
        requests.append(request)
        assert request.url.host == "192.0.2.12" and request.url.port == 8080
        assert request.url.scheme == "http"
        if request.url.path == "/api/account/LogIn":
            assert json.loads(request.content)["userName"] == "player"
            return httpx.Response(200, headers={"Set-Cookie": "GZCTF_Token=login; Path=/"})
        return httpx.Response(200, json={"id": 1})

    async with runtime(Settings.from_env(), handler) as (call, _):
        await call("check_session", role="player")
        assert requests[-1].headers["cookie"] == "GZCTF_Token=login"
        await call("check_session", role="admin")
        assert requests[-1].headers["cookie"] == "GZCTF_Token=admin-test"
        await call("list_games", role="public")
        assert "cookie" not in requests[-1].headers
        assert sum(r.url.path == "/api/account/LogIn" for r in requests) == 1


async def test_http_runtime_login_keeps_anonymous_and_https_sessions_separate(settings):
    calls = []

    def handler(request):
        calls.append(request)
        if request.url.path == "/api/account/LogIn":
            assert json.loads(request.content)["password"] == "fixture-password"
            return httpx.Response(200, headers={"Set-Cookie": "GZCTF_Token=runtime; Path=/"})
        if request.url.path in {"/api/config", "/api/captcha"}:
            return httpx.Response(200, json={}, headers={"Set-Cookie": "id=untrusted; Path=/"})
        return httpx.Response(200, json={"id": 1})

    remote = "http://ctf.test"
    async with runtime(settings, handler) as (call, _):
        await call("site_connect", base_url=remote, name="plain")
        await call("auth_requirements")
        assert len(calls) == 3 and all("cookie" not in r.headers for r in calls)
        with pytest.raises(ToolError, match="GZCTF_PLAYER_COOKIE"):
            await call("check_session", role="player")
        assert len(calls) == 3
        await call("site_connect", base_url=remote, username="player", password="fixture-password")
        assert calls[-1].headers["cookie"] == "GZCTF_Token=runtime"
        await call("site_connect", base_url=remote, role="admin", cookie="admin-test")
        assert calls[-1].headers["cookie"] == "GZCTF_Token=admin-test"
        await call("list_games")
        assert calls[-1].headers["cookie"] == "GZCTF_Token=runtime"
        await call("list_games", role="public")
        assert "cookie" not in calls[-1].headers
        assert all(r.url.scheme == "http" for r in calls)
        await call("site_switch", site="default")
        await call("list_teams")
        assert calls[-1].url.scheme == "https"
        assert calls[-1].headers["cookie"] == "player-session=secret-p"
        await call("site_switch", site="plain")
        await call("list_teams")
        assert calls[-1].url.scheme == "http"
        assert calls[-1].headers["cookie"] == "GZCTF_Token=runtime"


async def test_authenticated_requests_stay_on_origin(harness):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(307, headers={"Location": "http://ctf.test/api/game"})

    _, api = harness(handler)
    for origin in ["http://ctf.test", "https://other.test", "https://ctf.test:8443"]:
        with pytest.raises(GZCTFError, match="configured site"):
            await api.request("player", "GET", origin + "/api/game")
        with pytest.raises(GZCTFError, match="configured site"):
            async with api.stream("admin", "GET", origin + "/api/export"):
                pytest.fail("Cross-site stream opened")
    assert not requests
    with pytest.raises(GZCTFError, match="HTTP 307"):
        await api.request("player", "GET", "/api/game")
    assert len(requests) == 1 and requests[0].url.scheme == "https"


async def test_failed_https_connect_never_retries_over_http(settings):
    attempted = []

    def handler(request):
        attempted.append(str(request.url))
        raise httpx.ConnectError("TLS handshake failed", request=request)

    async with runtime(settings, handler) as (call, _):
        with pytest.raises(ToolError, match="Site verification failed"):
            await call("site_connect", base_url="https://new.test", cookie="fixture")
        assert attempted == ["https://new.test/api/account/Profile"]
        assert (await call("connection_info"))["baseUrl"] == settings.base_url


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
