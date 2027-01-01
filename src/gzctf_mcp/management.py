"""Typed platform administration and participant workflows, aligned with upstream controllers."""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import Field

from .client import GZCTFError
from .models import DivisionConfig, GameCreate, GamePatch, Id, TeamConfig
from .parameters import AdminGameId, GameId, Offset, OutputFile, Page, TeamId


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

    @tool("List divisions and permission rules", read=True)
    async def admin_list_divisions(game_id: AdminGameId) -> dict[str, Any]:
        """List division IDs, permissions and challenge overrides for an organizer before editing
        or reviewing registrations. Older games return legacy=true with names only. Players
        can check registration options with `join_check`.
        """
        api = sites.active.api
        game = await api.request("admin", "GET", f"/api/edit/Games/{game_id}")
        if "divisions" in game:
            return {"data": [{"name": name} for name in game["divisions"] or []], "legacy": True}
        return {"data": await api.request("admin", "GET", f"/api/edit/Games/{game_id}/Divisions")}

    @tool("Create or update a game division", destructive=True)
    async def admin_save_division(
        game_id: AdminGameId,
        division: Annotated[
            DivisionConfig,
            Field(
                description="Division settings including the required name. Legacy games accept the name alone."
            ),
        ],
        division_id: Annotated[
            Id | None,
            Field(
                description="Omit to create. To update, select an existing ID from admin_list_divisions."
            ),
        ] = None,
    ) -> dict[str, Any]:
        """Create or update one division as an organizer. Check admin_list_divisions first.
        Permissions combine by union. An empty list denies all and All includes review.
        Supplied challengeConfigs replace every override. Legacy games allow creation by name
        only.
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

    @tool("Delete a division and its rules", destructive=True)
    async def admin_delete_division(
        game_id: AdminGameId,
        division_id: Annotated[
            Id,
            Field(
                description="Numeric ID from admin_list_divisions in this game. Legacy names are unsupported."
            ),
        ],
    ) -> dict[str, Any]:
        """Delete an organizer division and its permission rules. Check `admin_participations`
        for assigned teams before removal. To change permissions while keeping the group use
        `admin_save_division`.
        """
        api = sites.active.api
        return {
            "data": await api.request(
                "admin", "DELETE", f"/api/edit/Games/{game_id}/Divisions/{division_id}"
            )
        }

    @tool("List team registrations and decisions", read=True)
    async def admin_participations(game_id: AdminGameId) -> dict[str, Any]:
        """List registrations, decision states and assigned divisions for one organizer game. Use
        participation IDs for admin_review_participation. This also remembers the game for
        each registration on the active site.
        """
        api = sites.active.api
        rows = await api.request("admin", "GET", f"/api/game/{game_id}/Participations")
        api.participation_games.update((row["id"], game_id) for row in rows)
        return {"data": rows}

    @tool("Review or reassign a team registration", destructive=True)
    async def admin_review_participation(
        participation_id: Annotated[
            Id,
            Field(
                description="Registration record ID from this game's participation list. Team IDs are distinct."
            ),
        ],
        status: Annotated[
            Literal["Pending", "Accepted", "Rejected", "Suspended"],
            Field(
                description="New review decision. Rejected clears the group on ID-based servers."
            ),
        ],
        division_id: Annotated[
            Id | None,
            Field(
                description="Optional reassignment within this game. Omit to preserve the current group or when rejecting."
            ),
        ] = None,
        game_id: Annotated[
            Id | None,
            Field(
                description="Parent game for reading the existing division and verifying the update. Defaults to the last recorded game for this participation."
            ),
        ] = None,
    ) -> dict[str, Any]:
        """Change a team's registration decision as an organizer. Pass game_id or call
        `admin_participations` first to retain the division and verify the update. Inspect the
        registration again if verification fails. Legacy games preserve the division name.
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

    @tool("Update and verify game settings", destructive=True)
    async def admin_update_game(
        game_id: AdminGameId,
        patch: Annotated[
            GamePatch,
            Field(
                description="Changed fields only. Use timezone-aware dates and per-mille bonuses. Only inviteCode accepts null."
            ),
        ],
    ) -> dict[str, Any]:
        """Update an existing organizer game. Reads current settings, merges supplied fields and
        verifies them after saving. Check admin_get_game before retrying a mismatch. Use
        admin_create_game for a new game.
        """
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

    @tool("Delete an entire game permanently", destructive=True)
    async def admin_delete_game(game_id: AdminGameId) -> dict[str, Any]:
        """Permanently delete a whole game and close its local proxies. Confirm the target with
        admin_get_game and consider admin_export_game first. To hide the game, set hidden=true
        via admin_update_game.
        """
        api = sites.active.api
        data = await api.request("admin", "DELETE", f"/api/edit/Games/{game_id}")
        for item in sites.active.proxies.list():
            if item["gameId"] == game_id:
                await sites.active.proxies.close_one(item["proxyId"])
        return {"data": data}

    @tool("Upload a game poster", destructive=True)
    async def admin_game_poster(
        game_id: AdminGameId,
        path: Annotated[
            str, Field(description="Poster image inside GZCTF_WORKSPACE, at most 3 MiB.")
        ],
    ) -> dict[str, Any]:
        """Upload or replace the organizer's poster for one game. Check admin_get_game for the
        intended target first. This takes a local file directly and needs no prior
        admin_upload_file call.
        """
        api = sites.active.api
        return {
            "data": await api.multipart(
                "admin", "PUT", f"/api/edit/Games/{game_id}/Poster", path, max_bytes=3 * 1024 * 1024
            )
        }

    @tool("List game announcements for editing", read=True)
    async def admin_notices(game_id: AdminGameId) -> dict[str, Any]:
        """List announcement records for one game in the organizer editor. Read messages from
        values. Use IDs of type Normal with `admin_save_notice` or admin_delete_notice.
        For the paginated audience view use `notices`.
        """
        api = sites.active.api
        return {"data": await api.request("admin", "GET", f"/api/edit/Games/{game_id}/Notices")}

    @tool("Create or update a game announcement", destructive=True)
    async def admin_save_notice(
        game_id: AdminGameId,
        content: Annotated[
            str, Field(description="Complete announcement text to publish or replace.")
        ],
        notice_id: Annotated[
            Id | None,
            Field(
                description="Omit to create. Supply a normal announcement ID from this game to edit it."
            ),
        ] = None,
    ) -> dict[str, Any]:
        """Publish or replace one normal game announcement as an organizer. System notices cannot
        be edited. Use `admin_notices` to select an ID or confirm the result before repeating
        a request.
        """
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

    @tool("Delete a game announcement", destructive=True)
    async def admin_delete_notice(
        game_id: AdminGameId,
        notice_id: Annotated[
            Id,
            Field(
                description="ID of a normal announcement in the selected game. System entries cannot be deleted here."
            ),
        ],
    ) -> dict[str, Any]:
        """Remove a normal game announcement as an organizer. Confirm its ID in `admin_notices`
        before deletion. Use `admin_save_notice` with that ID to correct the text instead.
        """
        api = sites.active.api
        return {
            "data": await api.request(
                "admin", "DELETE", f"/api/edit/Games/{game_id}/Notices/{notice_id}"
            )
        }

    @tool("Invalidate the game scoreboard cache")
    async def admin_flush_scoreboard(game_id: AdminGameId) -> dict[str, Any]:
        """Invalidate cached standings for one game as an organizer after a scoring change. This
        requests a refresh without changing submissions. Read the resulting rankings
        separately with `scoreboard`.
        """
        api = sites.active.api
        return {
            "data": await api.request(
                "admin", "POST", f"/api/edit/Games/{game_id}/Scoreboard/Flush"
            )
        }

    @tool("List uploaded assets and reference counts", read=True)
    async def admin_files(
        count: Annotated[
            int, Field(ge=1, le=500, description="Maximum uploaded files in this page.")
        ] = 50,
        skip: Offset = 0,
    ) -> dict[str, Any]:
        """List site-wide asset hashes and reference counts with admin access. Check before and
        after admin_delete_file. Listed hashes alone do not grant new bindings. Use
        admin_upload_file for a new reference.
        """
        api = sites.active.api
        return {
            "data": await api.request(
                "admin", "GET", "/api/admin/Files", params={"count": count, "skip": skip}
            )
        }

    @tool("Remove one uploaded file reference", destructive=True)
    async def admin_delete_file(
        file_hash: Annotated[
            str,
            Field(
                pattern=r"^[0-9a-f]{64}$",
                description="Lowercase SHA256 from the active site's asset inventory.",
            ),
        ],
        dry_run: Annotated[
            bool,
            Field(
                description="True previews the effect locally. False requests removal of one reference."
            ),
        ] = True,
    ) -> dict[str, Any]:
        """Preview removal of one site-wide file reference as an admin. Executing clears local
        upload credits for that hash. Shared content may remain. Check `admin_files`
        afterward. To detach a challenge file use admin_set_attachment.
        """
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

    @tool("Get a team profile and members", read=True)
    async def get_team(team_id: TeamId) -> dict[str, Any]:
        """Get a team's current profile and membership as a player. Select a team with list_teams
        and use a returned member UUID for `team_action`. For an invitation code use
        `team_invite`.
        """
        api = sites.active.api
        return {"data": await api.request("player", "GET", f"/api/team/{team_id}")}

    @tool("Create or update a team profile", destructive=True)
    async def save_team(
        team: Annotated[
            TeamConfig,
            Field(
                description="Team profile. Always supply the intended name. Omit bio on update to keep its current value."
            ),
        ],
        team_id: Annotated[
            Id | None,
            Field(
                description="Omit to create. Supply a team ID from list_teams to edit that team."
            ),
        ] = None,
    ) -> dict[str, Any]:
        """Create or update a player team. Check get_team before editing and list_teams after an
        uncertain creation. Team membership uses `team_action`. Register the team for a
        competition separately with join_game.
        """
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

    @tool("Get the current team invitation code", read=True)
    async def team_invite(team_id: TeamId) -> dict[str, Any]:
        """Get the current invitation code for a team you manage without rotating it. Share only
        with intended members for `team_accept_invite`. To invalidate the old code use
        `team_rotate_invite`.
        """
        api = sites.active.api
        return {"data": await api.request("player", "GET", f"/api/team/{team_id}/Invite")}

    @tool("Replace the team invitation code", destructive=True)
    async def team_rotate_invite(team_id: TeamId) -> dict[str, Any]:
        """Rotate the invitation code of a team you manage. The previous code stops working. Use
        `team_invite` to read the current code without rotating it. Keep any returned code
        private.
        """
        api = sites.active.api
        return {"data": await api.request("player", "PUT", f"/api/team/{team_id}/Invite")}

    @tool("Join a team by invitation code")
    async def team_accept_invite(
        code: Annotated[
            str,
            Field(
                description="Current team invitation code supplied by the team manager. Game registration codes are separate."
            ),
        ],
    ) -> dict[str, Any]:
        """Join an existing team as the active player using its invitation code. Check list_teams
        afterward. This changes team membership. To enter a competition with that team use
        join_game.
        """
        api = sites.active.api
        return {"data": await api.request("player", "POST", "/api/team/Accept", json=code)}

    @tool("Manage team membership or captaincy", destructive=True)
    async def team_action(
        team_id: TeamId,
        action: Annotated[
            Literal["leave", "delete", "kick", "transfer"],
            Field(
                description="Leave the team, disband it, remove a member, or transfer captaincy."
            ),
        ],
        user_id: Annotated[
            UUID | None,
            Field(
                description="Member UUID from get_team, required for kick and transfer. Omit for leave and delete."
            ),
        ] = None,
    ) -> dict[str, Any]:
        """Change player membership or captaincy. Verify the team and target with get_team first.
        Deletion disbands the whole team and transfer changes control. To withdraw a
        registration while keeping the team use leave_game.
        """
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

    @tool("Upload a team avatar", destructive=True)
    async def team_avatar(
        team_id: TeamId,
        path: Annotated[
            str, Field(description="Team image inside GZCTF_WORKSPACE, at most 3 MiB.")
        ],
    ) -> dict[str, Any]:
        """Upload or replace the selected team's avatar as an authorized player. Confirm the team
        with get_team first. Use `save_team` to change the name or bio separately.
        """
        api = sites.active.api
        return {
            "data": await api.multipart(
                "player", "PUT", f"/api/team/{team_id}/Avatar", path, max_bytes=3 * 1024 * 1024
            )
        }

    @tool("Withdraw a game registration", destructive=True)
    async def leave_game(game_id: GameId) -> dict[str, Any]:
        """Withdraw the player's game registration while Pending or Rejected. Check get_game
        first because approved registrations cannot be withdrawn this way. Team membership is
        unchanged. Use `team_action` to leave a team.
        """
        api = sites.active.api
        return {"data": await api.request("player", "DELETE", f"/api/game/{game_id}")}

    @tool("Get my team's writeup status", read=True)
    async def writeup_status(game_id: GameId) -> dict[str, Any]:
        """Get the participating team's writeup submission state for one game. Check before
        replacing a file or to confirm a previous upload. Use submit_writeup to send the
        team's PDF.
        """
        api = sites.active.api
        return {"data": await api.request("player", "GET", f"/api/game/{game_id}/Writeup")}

    @tool("List game activity and events", read=True)
    async def admin_events(
        game_id: AdminGameId,
        count: Page = 50,
        skip: Offset = 0,
        hide_container: Annotated[
            bool,
            Field(description="Set true to exclude container activity from the returned events."),
        ] = False,
    ) -> dict[str, Any]:
        """List game activity for organizers. Use count and skip to page through events or
        hide_container to focus on other activity. For answer verdicts and result filters use
        `admin_submissions`.
        """
        api = sites.active.api
        return {
            "data": await api.request(
                "admin",
                "GET",
                f"/api/game/{game_id}/Events",
                params={"count": count, "skip": skip, "hideContainer": hide_container},
            )
        }

    @tool("List game submissions by verdict", read=True)
    async def admin_submissions(
        game_id: AdminGameId,
        count: Page = 50,
        skip: Offset = 0,
        result: Annotated[
            Literal["FlagSubmitted", "Accepted", "WrongAnswer", "CheatDetected", "NotFound"] | None,
            Field(
                description="Filter by the exact verdict. FlagSubmitted is pending. Omit to include every result."
            ),
        ] = None,
    ) -> dict[str, Any]:
        """List player submissions for one game with organizer access. Page with count and skip.
        Keep participant data private. Use admin_export_records for a full spreadsheet or
        `submission_status` for your own verdict.
        """
        api = sites.active.api
        params = {"count": count, "skip": skip}
        if result is not None:
            params["type"] = result
        return {
            "data": await api.request(
                "admin", "GET", f"/api/game/{game_id}/Submissions", params=params
            )
        }

    @tool("List running challenge containers", read=True)
    async def admin_instances() -> dict[str, Any]:
        """List running challenge instances across the site with admin access. Verify the game,
        team and instance UUID before admin_stop_instance. For this process's local
        connections use `proxy_list`.
        """
        api = sites.active.api
        return {"data": await api.request("admin", "GET", "/api/admin/Instances")}

    @tool("Stop one remote container instance", destructive=True)
    async def admin_stop_instance(
        instance_id: Annotated[
            UUID,
            Field(
                description="Remote instance UUID from the active site's admin inventory. Local proxy IDs are separate."
            ),
        ],
    ) -> dict[str, Any]:
        """Destroy one remote challenge instance as an admin and close its matching local proxy.
        Confirm the UUID with `admin_instances` first. Runtime state is lost. Use
        `proxy_close` for a local disconnect only.
        """
        api = sites.active.api
        data = await api.request("admin", "DELETE", f"/api/admin/Instances/{instance_id}")
        await sites.active.proxies.close_instance(instance_id)
        return {"data": data}

    @tool("Import a new game from a ZIP", destructive=True)
    async def admin_import_game(
        path: Annotated[
            str,
            Field(
                description="Official GZCTF game ZIP under GZCTF_WORKSPACE, typically from admin_export_game."
            ),
        ],
    ) -> dict[str, Any]:
        """Import a whole game archive as a new game with organizer access. Check
        admin_list_games before retrying an uncertain import. To add challenges to an existing
        game use admin_deploy_manifest_file or admin_deploy_batch.
        """
        api = sites.active.api
        import zipfile

        file = api.local_file(path)
        if file.suffix.lower() != ".zip" or not zipfile.is_zipfile(file):
            raise GZCTFError("Expected an official game ZIP archive")
        return {"data": await api.multipart("admin", "POST", "/api/edit/Games/Import", path)}

    @tool("Export a game as a reusable ZIP")
    async def admin_export_game(game_id: AdminGameId, filename: OutputFile) -> dict[str, Any]:
        """Export a full organizer game ZIP for admin_import_game. Choose a new .zip filename.
        Keep the author-only archive private. Returns path, size and SHA256. For standings or
        writeups use admin_export_records.
        """
        api = sites.active.api
        return await api.export_binary(
            "admin", "POST", f"/api/edit/Games/{game_id}/Export", filename
        )

    @tool("Export results or team writeups")
    async def admin_export_records(
        game_id: AdminGameId,
        kind: Annotated[
            Literal["scoreboard", "submissions", "writeups"],
            Field(
                description="scoreboard and submissions produce XLSX. writeups downloads a TAR of all team writeups."
            ),
        ],
        filename: OutputFile,
    ) -> dict[str, Any]:
        """Export one game's records to a new private file as an organizer. Choose an extension
        matching kind. Returns path, size and SHA256. Use admin_export_game for a reimportable
        game definition.
        """
        api = sites.active.api
        path = {
            "scoreboard": f"/api/game/{game_id}/ScoreboardSheet",
            "submissions": f"/api/game/{game_id}/SubmissionSheet",
            "writeups": f"/api/admin/Writeups/{game_id}/All",
        }[kind]
        return await api.export_binary("admin", "GET", path, filename)
