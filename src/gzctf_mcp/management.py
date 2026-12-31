"""Typed platform administration and participant workflows, aligned with upstream controllers."""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import Field

from .client import GZCTFError
from .models import DivisionConfig, GameCreate, GamePatch, Id, TeamConfig

Page = Annotated[int, Field(ge=1, le=100)]
Offset = Annotated[int, Field(ge=0)]
Hash = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


def wire_value(value):
    # GZCTF serializes DateTimeOffset as Unix milliseconds, dropping sub-ms precision.
    if isinstance(value, datetime):
        return value.replace(microsecond=value.microsecond // 1000 * 1000)
    return value


async def registration_check(api, game_id, game=None):
    if game is None:
        game = await api.request("player", "GET", f"/api/game/{game_id}")
    divisions = game.get("divisions") or []
    # Pre-1.7 has names on the game and no Check route.
    if divisions and all(isinstance(d, str) for d in divisions):
        return {"divisionNames": divisions, "legacy": True}
    if not all(isinstance(d, dict) and "id" in d for d in divisions):
        raise GZCTFError("Unknown division format; inspect get_game")
    try:
        return await api.request("player", "GET", f"/api/game/{game_id}/Check")
    except GZCTFError as error:
        # Old instances may serve their HTML index for an unknown GET.
        if divisions or not (error.http_status in (404, 405) or error.html_response):
            raise
        return {"divisionNames": [], "legacy": True}


def join_division(divisions, check, division_id, division_name):
    if check.get("legacy"):
        if division_id is not None:
            raise GZCTFError("This game uses division_name instead of a numeric ID")
        if divisions and division_name is None:
            raise GZCTFError("Choose an explicit division name before registration")
        if division_name is not None and divisions.count(division_name) != 1:
            raise GZCTFError("Division name must identify exactly one division; inspect get_game")
        return {"division": division_name} if division_name is not None else {}

    if division_name is not None:
        matches = [d for d in divisions if d["name"] == division_name]
        if len(matches) != 1:
            raise GZCTFError("Division name must identify exactly one division; inspect get_game")
        if division_id is not None and division_id != matches[0]["id"]:
            raise GZCTFError("Division name and ID disagree")
        division_id = matches[0]["id"]
    available = check.get("joinableDivisions")
    if (available if available is not None else divisions) and division_id is None:
        raise GZCTFError("Choose an explicit division ID or name before registration")
    if division_id is not None and division_id not in [d["id"] for d in divisions]:
        raise GZCTFError("Division does not belong to this game")
    if available is not None and division_id is not None and division_id not in available:
        raise GZCTFError("Chosen division is not joinable; inspect registration status")
    return {"divisionId": division_id}


async def join(api, game_id, team_id, division_id=None, invite_code=None, division_name=None):
    game = await api.request("player", "GET", f"/api/game/{game_id}")
    check = await registration_check(api, game_id, game)
    division = join_division(game.get("divisions") or [], check, division_id, division_name)
    await api.request(
        "player",
        "POST",
        f"/api/game/{game_id}",
        json={"teamId": team_id, "inviteCode": invite_code, **division},
    )
    final = await api.request("player", "GET", f"/api/game/{game_id}")
    return {
        "status": final.get("status"),
        "accepted": final.get("status") == "Accepted",
        "division": final.get("division"),
        "data": final,
    }


def register_management(tool, sites):

    async def get_participation(game_id, participation_id):
        api = sites.active.api
        rows = await api.request("admin", "GET", f"/api/game/{game_id}/Participations")
        matches = [row for row in rows if row["id"] == participation_id]
        if len(matches) != 1:
            raise GZCTFError("Participation not found in this game; inspect admin_participations")
        return matches[0]

    @tool(read=True)
    async def admin_list_divisions(game_id: Id) -> dict[str, Any]:
        """Read division settings including permissions and per-challenge overrides."""
        api = sites.active.api
        game = await api.request("admin", "GET", f"/api/edit/Games/{game_id}")
        if "divisions" in game:
            return {"data": [{"name": name} for name in game["divisions"] or []], "legacy": True}
        return {"data": await api.request("admin", "GET", f"/api/edit/Games/{game_id}/Divisions")}

    @tool(destructive=True)
    async def admin_save_division(
        game_id: Id, division: DivisionConfig, division_id: Id | None = None
    ) -> dict[str, Any]:
        """Create/update division. Named permission list is ORed; [] denies all, All includes review.

        challengeConfigs replaces the complete override list; omit to preserve on update.
        Empty inviteCode clears it; null/omitted preserves it on update.
        On legacy name-only servers only creation with a name is available.
        """
        api = sites.active.api
        game_path = f"/api/edit/Games/{game_id}"
        async with api.game_locks[game_id]:
            game = await api.request("admin", "GET", game_path)
            if "divisions" in game:
                if division_id or division.model_fields_set != {"name"}:
                    raise GZCTFError("This server supports division names only")
                names = game["divisions"] or []
                if division.name in names:
                    raise GZCTFError("Division name already exists")
                game["divisions"] = [*names, division.name]
                await api.request("admin", "PUT", game_path, json=game)
                final = await api.request("admin", "GET", game_path)
                if set(final.get("divisions") or []) != set(game["divisions"]):
                    raise GZCTFError("Division readback differs; inspect admin_list_divisions")
                return {"data": {"name": division.name}, "legacy": True}
        path = game_path + "/Divisions"
        if division_id:
            path += f"/{division_id}"
        return {
            "data": await api.request(
                "admin", "PUT" if division_id else "POST", path, json=division.payload()
            )
        }

    @tool(destructive=True)
    async def admin_delete_division(game_id: Id, division_id: Id) -> dict[str, Any]:
        """Delete a division and its permissions; inspect participation assignments first."""
        api = sites.active.api
        return {
            "data": await api.request(
                "admin", "DELETE", f"/api/edit/Games/{game_id}/Divisions/{division_id}"
            )
        }

    @tool(read=True)
    async def admin_participations(game_id: Id) -> dict[str, Any]:
        """List registration IDs, assigned divisions and approval states."""
        api = sites.active.api
        rows = await api.request("admin", "GET", f"/api/game/{game_id}/Participations")
        api.participation_games.update((row["id"], game_id) for row in rows)
        return {"data": rows}

    @tool(destructive=True)
    async def admin_review_participation(
        participation_id: Id,
        status: Literal["Pending", "Accepted", "Rejected", "Suspended"],
        division_id: Id | None = None,
        game_id: Id | None = None,
    ) -> dict[str, Any]:
        """Review a registration. Pass game_id or list admin_participations first to keep its group.

        On ID-based servers rejection clears the group. Set division_id to reassign on approval.
        """
        api = sites.active.api
        game_id = game_id or api.participation_games.get(participation_id)
        path = f"/api/admin/Participation/{participation_id}"
        if status == "Rejected" and division_id is not None:
            raise GZCTFError("Rejection clears the division; omit division_id")
        if game_id is None:
            # Preserve old calls with an explicit target or an intentionally clearing status.
            if division_id is None and status != "Rejected":
                raise GZCTFError(
                    "Provide game_id or call admin_participations first to preserve the division"
                )
            body = {"status": status}
            if division_id is not None:
                body["divisionId"] = division_id
            return {"data": await api.request("admin", "PUT", path, json=body)}

        async with api.game_locks[game_id]:
            current = await get_participation(game_id, participation_id)
            if "divisionId" in current:
                field = "divisionId"
                target = current[field] if division_id is None else division_id
                if status == "Rejected":
                    target = None
                if division_id is not None and target != current[field]:
                    groups = await api.request(
                        "admin", "GET", f"/api/edit/Games/{game_id}/Divisions"
                    )
                    if not any(d["id"] == target for d in groups):
                        raise GZCTFError("Division does not belong to this game")
            elif "division" in current and division_id is None:
                field, target = "division", current["division"]
            else:
                raise GZCTFError("Cannot determine division format; inspect admin_participations")
            data = await api.request("admin", "PUT", path, json={"status": status, field: target})
            final = await get_participation(game_id, participation_id)
            if final.get("status") != status or field not in final or final[field] != target:
                raise GZCTFError(
                    "Review readback differs; inspect admin_participations before retrying"
                )
            return {"data": data, "status": status, field: target}

    @tool(destructive=True)
    async def admin_update_game(game_id: Id, patch: GamePatch) -> dict[str, Any]:
        """Read full settings, merge explicit patch, validate, PUT. Blood bonuses use per mille."""
        api = sites.active.api
        path = f"/api/edit/Games/{game_id}"
        async with api.game_locks[game_id]:
            current = await api.request("admin", "GET", path)
            updates = patch.payload()
            current.update(updates)
            # Validate merged dates/limits without erasing unpatched server fields.
            fields = {f.alias or name: name for name, f in GameCreate.model_fields.items()}
            expected = GameCreate.model_validate({k: v for k, v in current.items() if k in fields})
            await api.request("admin", "PUT", path, json=current)
            final = await api.request("admin", "GET", path)
            observed = GameCreate.model_validate({k: v for k, v in final.items() if k in fields})
            if any(
                wire_value(getattr(expected, fields[k])) != wire_value(getattr(observed, fields[k]))
                for k in updates
            ):
                raise GZCTFError(
                    "Game update readback differs from patch; another editor or server rule "
                    "may have changed it. Inspect admin_get_game before retrying."
                )
            return {"data": final}

    @tool(destructive=True)
    async def admin_delete_game(game_id: Id) -> dict[str, Any]:
        """Permanently delete an entire competition and close owned tunnels for it."""
        api = sites.active.api
        data = await api.request("admin", "DELETE", f"/api/edit/Games/{game_id}")
        for item in sites.active.proxies.list():
            if item["gameId"] == game_id:
                await sites.active.proxies.close_one(item["proxyId"])
        return {"data": data}

    @tool(destructive=True)
    async def admin_game_poster(game_id: Id, path: str) -> dict[str, Any]:
        """Upload a competition poster from workspace (at most 3 MiB)."""
        api = sites.active.api
        return {
            "data": await api.multipart(
                "admin", "PUT", f"/api/edit/Games/{game_id}/Poster", path, max_bytes=3 * 1024 * 1024
            )
        }

    @tool(read=True)
    async def admin_notices(game_id: Id) -> dict[str, Any]:
        """Read editable competition announcements."""
        api = sites.active.api
        return {"data": await api.request("admin", "GET", f"/api/edit/Games/{game_id}/Notices")}

    @tool(destructive=True)
    async def admin_save_notice(
        game_id: Id, content: str, notice_id: Id | None = None
    ) -> dict[str, Any]:
        """Create/update a normal announcement; cannot edit system notices."""
        api = sites.active.api
        path = f"/api/edit/Games/{game_id}/Notices"
        return {
            "data": await api.request(
                "admin",
                "PUT" if notice_id else "POST",
                path + (f"/{notice_id}" if notice_id else ""),
                json={"content": content},
            )
        }

    @tool(destructive=True)
    async def admin_delete_notice(game_id: Id, notice_id: Id) -> dict[str, Any]:
        """Delete a normal competition announcement."""
        api = sites.active.api
        return {
            "data": await api.request(
                "admin", "DELETE", f"/api/edit/Games/{game_id}/Notices/{notice_id}"
            )
        }

    @tool()
    async def admin_flush_scoreboard(game_id: Id) -> dict[str, Any]:
        """Invalidate competition scoreboard cache."""
        api = sites.active.api
        return {
            "data": await api.request(
                "admin", "POST", f"/api/edit/Games/{game_id}/Scoreboard/Flush"
            )
        }

    @tool(read=True)
    async def admin_files(
        count: Annotated[int, Field(ge=1, le=500)] = 50, skip: Offset = 0
    ) -> dict[str, Any]:
        """Inspect uploaded file hashes and references before cleanup."""
        api = sites.active.api
        return {
            "data": await api.request(
                "admin", "GET", "/api/admin/Files", params={"count": count, "skip": skip}
            )
        }

    @tool(destructive=True)
    async def admin_delete_file(file_hash: Hash, dry_run: bool = True) -> dict[str, Any]:
        """Preview/delete one file reference. Shared blobs may remain; inspect admin_files afterward."""
        api = sites.active.api
        if dry_run:
            return {
                "dryRun": True,
                "hash": file_hash,
                "effect": "decrement reference or remove blob",
            }
        # A failed/uncertain deletion must not leave a reusable local upload credit.
        api.upload_references.pop(file_hash, None)
        return {
            "data": await api.request("admin", "DELETE", f"/api/assets/{file_hash}"),
            "storageDeletionConfirmed": False,
            "nextTool": "admin_files",
        }

    @tool(read=True)
    async def get_team(team_id: Id) -> dict[str, Any]:
        """Read team details and membership."""
        api = sites.active.api
        return {"data": await api.request("player", "GET", f"/api/team/{team_id}")}

    @tool(destructive=True)
    async def save_team(team: TeamConfig, team_id: Id | None = None) -> dict[str, Any]:
        """Create/update a team. Explicit name prevents upstream defaults erasing it."""
        api = sites.active.api
        body = team.payload()
        if team_id and "bio" not in body:
            current = await api.request("player", "GET", f"/api/team/{team_id}")
            body["bio"] = current.get("bio")
        return {
            "data": await api.request(
                "player",
                "PUT" if team_id else "POST",
                f"/api/team/{team_id}" if team_id else "/api/team",
                json=body,
            )
        }

    @tool(read=True)
    async def team_invite(team_id: Id) -> dict[str, Any]:
        """Read team invitation code (sensitive; share only with intended members)."""
        api = sites.active.api
        return {"data": await api.request("player", "GET", f"/api/team/{team_id}/Invite")}

    @tool(destructive=True)
    async def team_rotate_invite(team_id: Id) -> dict[str, Any]:
        """Rotate the team invitation code, invalidating the old one."""
        api = sites.active.api
        return {"data": await api.request("player", "PUT", f"/api/team/{team_id}/Invite")}

    @tool()
    async def team_accept_invite(code: str) -> dict[str, Any]:
        """Join a team using its invitation code."""
        api = sites.active.api
        return {"data": await api.request("player", "POST", "/api/team/Accept", json=code)}

    @tool(destructive=True)
    async def team_action(
        team_id: Id,
        action: Literal["leave", "delete", "kick", "transfer"],
        user_id: UUID | None = None,
    ) -> dict[str, Any]:
        """Leave/delete a team, kick member or transfer captaincy; kick/transfer need user UUID."""
        api = sites.active.api
        path = f"/api/team/{team_id}"
        if action in ("kick", "transfer") and user_id is None:
            raise GZCTFError("user_id is required for kick/transfer")
        method, body = "POST", {}
        if action == "leave":
            path += "/Leave"
        elif action == "delete":
            method = "DELETE"
        elif action == "kick":
            path += f"/Kick/{user_id}"
        else:
            method, path = "PUT", path + "/Transfer"
            body = {"json": {"newCaptainId": str(user_id)}}
        return {"data": await api.request("player", method, path, **body)}

    @tool(destructive=True)
    async def team_avatar(team_id: Id, path: str) -> dict[str, Any]:
        """Upload a team avatar from workspace."""
        api = sites.active.api
        return {
            "data": await api.multipart(
                "player", "PUT", f"/api/team/{team_id}/Avatar", path, max_bytes=3 * 1024 * 1024
            )
        }

    @tool(destructive=True)
    async def leave_game(game_id: Id) -> dict[str, Any]:
        """Withdraw current membership while Pending/Rejected; upstream forbids withdrawal after approval."""
        api = sites.active.api
        return {"data": await api.request("player", "DELETE", f"/api/game/{game_id}")}

    @tool(read=True)
    async def writeup_status(game_id: Id) -> dict[str, Any]:
        """Read current team's writeup submission state."""
        api = sites.active.api
        return {"data": await api.request("player", "GET", f"/api/game/{game_id}/Writeup")}

    @tool(read=True)
    async def admin_events(
        game_id: Id, count: Page = 50, skip: Offset = 0, hide_container: bool = False
    ) -> dict[str, Any]:
        """Read paginated competition events with organizer access."""
        api = sites.active.api
        return {
            "data": await api.request(
                "admin",
                "GET",
                f"/api/game/{game_id}/Events",
                params={"count": count, "skip": skip, "hideContainer": hide_container},
            )
        }

    @tool(read=True)
    async def admin_submissions(
        game_id: Id,
        count: Page = 50,
        skip: Offset = 0,
        result: Literal["FlagSubmitted", "Accepted", "WrongAnswer", "CheatDetected", "NotFound"]
        | None = None,
    ) -> dict[str, Any]:
        """Read paginated submissions; optional result is upstream AnswerResult enum."""
        api = sites.active.api
        params = {"count": count, "skip": skip}
        if result is not None:
            params["type"] = result
        return {
            "data": await api.request(
                "admin", "GET", f"/api/game/{game_id}/Submissions", params=params
            )
        }

    @tool(read=True)
    async def admin_instances() -> dict[str, Any]:
        """Read active challenge container instances."""
        api = sites.active.api
        return {"data": await api.request("admin", "GET", "/api/admin/Instances")}

    @tool(destructive=True)
    async def admin_stop_instance(instance_id: UUID) -> dict[str, Any]:
        """Destroy a specific challenge instance by UUID."""
        api = sites.active.api
        data = await api.request("admin", "DELETE", f"/api/admin/Instances/{instance_id}")
        await sites.active.proxies.close_instance(instance_id)
        return {"data": data}

    @tool(destructive=True)
    async def admin_import_game(path: str) -> dict[str, Any]:
        """Import an official game ZIP from workspace. Creates a competition; never retries."""
        api = sites.active.api
        import zipfile

        file = api.local_file(path)
        if file.suffix.lower() != ".zip" or not zipfile.is_zipfile(file):
            raise GZCTFError("Expected an official game ZIP archive")
        return {"data": await api.multipart("admin", "POST", "/api/edit/Games/Import", path)}

    @tool()
    async def admin_export_game(game_id: Id, filename: str) -> dict[str, Any]:
        """Export an official ZIP to workspace/downloads; contains author-only material."""
        api = sites.active.api
        return await api.export_binary(
            "admin", "POST", f"/api/edit/Games/{game_id}/Export", filename
        )

    @tool()
    async def admin_export_records(
        game_id: Id, kind: Literal["scoreboard", "submissions", "writeups"], filename: str
    ) -> dict[str, Any]:
        """Stream scoreboard/submissions XLSX or all writeups TAR to downloads; never overwrites."""
        api = sites.active.api
        path = {
            "scoreboard": f"/api/game/{game_id}/ScoreboardSheet",
            "submissions": f"/api/game/{game_id}/SubmissionSheet",
            "writeups": f"/api/admin/Writeups/{game_id}/All",
        }[kind]
        return await api.export_binary("admin", "GET", path, filename)
