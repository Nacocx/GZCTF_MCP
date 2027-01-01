"""Sequential deployments with a durable, secret-free progress ledger.

The lock intentionally remains after a process crash: inspect upstream state before
removing it. An uncertain create/upload must be explicitly reconciled, never replayed.
"""

import hashlib
import re
from typing import Annotated, Any

from pydantic import Field

from .batch_state import (
    MAX_REFERENCES,
    Identifier,
    Key,
    fingerprint,
    load,
    locked,
    save,
    state_path,
)
from .client import GZCTFError
from .models import ChallengeManifest, Id, Model
from .parameters import AdminGameId, DeployPreview, StateName
from .workflow import challenge_path, deploy


class BatchItem(Model):
    key: Key
    manifest: ChallengeManifest
    challenge_id: Identifier | None = None


class BatchPlan(Model):
    items: list[BatchItem] = Field(min_length=1, max_length=100)


def load_plan(api, file):
    raw = api.local_file(file).read_bytes()
    plan = BatchPlan.model_validate_json(raw)
    if len({i.key for i in plan.items}) != len(plan.items):
        raise GZCTFError("Batch keys must be unique")
    if len({i.manifest.challenge.title for i in plan.items}) != len(plan.items):
        raise GZCTFError("Batch titles must be unique")
    ids = [item.challenge_id for item in plan.items if item.challenge_id is not None]
    if len(ids) != len(set(ids)):
        raise GZCTFError("Batch challenge IDs must be unique")
    digest = hashlib.sha256(raw)
    references = 0
    for item in plan.items:
        manifest = item.manifest
        references += bool(
            manifest.attachment_path
            or (manifest.attachment and manifest.attachment.attachment_type == "Local")
        )
        references += sum(f.attachment_type == "Local" for f in manifest.flags)
        if references > MAX_REFERENCES:
            raise GZCTFError(f"Batch exceeds the limit of {MAX_REFERENCES} attachment references")
        paths = [item.manifest.attachment_path] + [f.attachment_path for f in item.manifest.flags]
        for path in filter(None, paths):
            digest.update(hashlib.sha256(api.local_file(path).read_bytes()).digest())
    return plan, digest.hexdigest()


def creation_fingerprint(identity, item, challenge_id):
    challenge = item.manifest.challenge
    return fingerprint(identity, item.key, challenge_id, challenge.title, challenge.type)


def verify_plan(state, plan, digest):
    identity = state["identity"]
    if digest != identity["fingerprint"] or set(state["items"]) != {i.key for i in plan.items}:
        raise GZCTFError("Batch target/input fingerprint differs from saved state")
    for item in plan.items:
        entry = state["items"][item.key]
        if item.challenge_id is not None and (
            entry["createdByBatch"] or entry["challengeId"] != item.challenge_id
        ):
            raise GZCTFError("Existing challenge differs from recorded batch assignment")
        if entry["createdByBatch"] and entry["resourceFingerprint"] != creation_fingerprint(
            identity, item, entry["challengeId"]
        ):
            raise GZCTFError("Batch creation fingerprint mismatch")


async def batch_deploy(api, game_id, plan_file, name, dry_run=True):
    plan, digest = load_plan(api, plan_file)
    path = state_path(api, name)
    identity = {
        "origin": api.settings.base_url,
        "gameId": game_id,
        "workspace": str(api.settings.workspace),
        "stateName": name,
        "planFile": str(api.local_file(plan_file).relative_to(api.settings.workspace)),
        "fingerprint": digest,
    }
    if dry_run:
        return {
            "dryRun": True,
            **identity,
            "statePath": str(path),
            "items": [
                {
                    "key": i.key,
                    "challengeId": i.challenge_id,
                    "publish": i.manifest.publish,
                    "flagCount": len(i.manifest.flags),
                }
                for i in plan.items
            ],
        }
    with locked(path):
        if path.exists():
            state = load(api, path, name)
            if state["identity"] != identity:
                raise GZCTFError("Batch target/input fingerprint differs from saved state")
            verify_plan(state, plan, digest)
        else:
            state = {
                "version": 1,
                "identity": identity,
                "items": {
                    i.key: {
                        "stage": "ready",
                        "challengeId": i.challenge_id,
                        "createdByBatch": False,
                        "uploadedHashes": [],
                        "uploadReferences": {},
                    }
                    for i in plan.items
                },
            }
            save(path, state)
        for item in plan.items:
            entry = state["items"][item.key]
            if entry["stage"] in ("deleting", "deleted"):
                raise GZCTFError("Cleaned batch cannot be deployed again; use a new state name")
            if entry["stage"] == "complete":
                continue
            if entry["stage"] in ("creating", "uploading"):
                return {
                    "completed": False,
                    "blockedKey": item.key,
                    "stage": entry["stage"],
                    "nextTool": "admin_batch_reconcile",
                    "statePath": str(path),
                }
            references = entry["uploadReferences"]

            def checkpoint(stage, challenge_id, digest=None, slot=None, entry=entry, item=item):
                if stage == "created":
                    entry["createdByBatch"] = True
                    entry["resourceFingerprint"] = creation_fingerprint(
                        identity, item, challenge_id
                    )
                entry.update(stage=stage, challengeId=challenge_id)
                if digest and stage == "uploaded":
                    entry["uploadedHashes"].append(digest)
                if stage == "uploading":
                    entry["uncertainHash"] = digest
                    entry["uncertainSlot"] = slot
                else:
                    entry.pop("uncertainHash", None)
                    entry.pop("uncertainSlot", None)
                save(path, state)

            entry["stage"] = "configuring" if entry["challengeId"] else "creating"
            save(path, state)
            result = await deploy(
                api, game_id, item.manifest, False, entry["challengeId"], checkpoint, references
            )
            if result["completed"]:
                entry.update(stage="complete", challengeId=result["challengeId"])
            elif entry["stage"] not in ("creating", "uploading"):
                entry["stage"] = "incomplete"
            save(path, state)
            if not result["completed"]:
                return {
                    "completed": False,
                    "key": item.key,
                    "result": result,
                    "statePath": str(path),
                }
        return {"completed": True, "statePath": str(path), "items": state["items"]}


def register_batch(tool, sites):
    @tool("Deploy multiple challenges from a batch plan", destructive=True)
    async def admin_deploy_batch(
        game_id: AdminGameId,
        plan_file: Annotated[
            str,
            Field(
                description="Workspace JSON plan with 1–100 items. Each needs a unique key and a manifest with a unique title."
            ),
        ],
        state_name: StateName,
        dry_run: DeployPreview = True,
    ) -> dict[str, Any]:
        """Preview an organizer plan for multiple challenges in one game. For a single JSON
        manifest use admin_deploy_manifest_file. Execution records progress and stops at the
        first failure. Resume with identical inputs and state_name. Inspect
        `admin_batch_status` before resolving uncertain writes.
        """
        api = sites.active.api
        return await batch_deploy(api, game_id, plan_file, state_name, dry_run)

    @tool("Reconcile an uncertain batch operation", destructive=True)
    async def admin_batch_reconcile(
        state_name: StateName,
        key: Annotated[
            str, Field(description="Exact key of the incomplete item in the local batch ledger.")
        ],
        challenge_id: Annotated[
            Id,
            Field(
                description="Verified disabled challenge ID from admin_get_challenge for this item."
            ),
        ],
        uploaded_hashes: Annotated[
            list[str],
            Field(
                description="One confirmed unused lowercase SHA256 in a list. Use [] for creation or to confirm an uncertain upload never happened."
            ),
        ],
        reference_slot: Annotated[
            str | None,
            Field(
                description="Use attachment or flag:<index>. Defaults to the recorded uncertain slot."
            ),
        ] = None,
    ) -> dict[str, Any]:
        """Repair one incomplete batch record after checking the remote challenge, attachment
        ownership and reference counts. Updates the local ledger without deploying. Review
        `admin_batch_status` first, then resume with admin_deploy_batch. An adopted ID is
        excluded from cleanup.
        """
        api = sites.active.api
        path = state_path(api, state_name)
        with locked(path):
            state = load(api, path, state_name)
            verify_plan(state, *load_plan(api, state["identity"]["planFile"]))
            if any(not re.fullmatch(r"[0-9a-f]{64}", h) for h in uploaded_hashes):
                raise GZCTFError("Expected lowercase SHA256 hashes")
            current = await api.request(
                "admin", "GET", challenge_path(state["identity"]["gameId"], challenge_id)
            )
            if current.get("isEnabled"):
                raise GZCTFError("Inspect and disable the challenge before reconciliation")
            entry = state["items"][key]
            if entry["stage"] in ("complete", "deleting", "deleted"):
                raise GZCTFError("Only incomplete deployment items can be reconciled")
            if entry.get("challengeId") not in (None, challenge_id):
                raise GZCTFError("Cannot reassign an existing item's challenge ID")
            slot = reference_slot or entry.get("uncertainSlot")
            references = entry["uploadReferences"]
            if uploaded_hashes:
                if len(uploaded_hashes) != 1 or slot not in references:
                    raise GZCTFError("Confirm one previously recorded upload slot at a time")
                previous = references[slot]
                if previous["hash"] != uploaded_hashes[0] or previous["state"] == "bound":
                    raise GZCTFError("Upload must match an unbound recorded slot")
                references[slot] = {"hash": uploaded_hashes[0], "state": "uploaded"}
            elif slot:
                if slot not in references or references[slot]["state"] != "uploading":
                    raise GZCTFError("Only an unconfirmed upload can be marked as not applied")
                del references[slot]
            entry.update(challengeId=challenge_id, stage="incomplete")
            entry.pop("uncertainHash", None)
            entry.pop("uncertainSlot", None)
            save(path, state)
        return {"reconciled": True, "key": key, "challengeId": challenge_id}

    @tool("Get local deployment progress", read=True)
    async def admin_batch_status(state_name: StateName) -> dict[str, Any]:
        """Read an existing deployment ledger for this site and workspace. Returns local item
        stages, IDs and upload references without contacting GZCTF. Inspect before resuming
        admin_deploy_batch or using `admin_batch_reconcile`.
        """
        api = sites.active.api
        path = state_path(api, state_name)
        return load(api, path, state_name)

    @tool("Delete confirmed batch creations", destructive=True)
    async def admin_cleanup_batch(
        state_name: StateName,
        dry_run: Annotated[
            bool,
            Field(
                description="True lists proposed and skipped IDs. False verifies remote identity and permanently deletes confirmed creations."
            ),
        ] = True,
    ) -> dict[str, Any]:
        """Preview cleanup of challenges created by one organizer batch. Check challengeIds and
        skippedChallengeIds against `admin_batch_status` first. Keep the plan and attachments
        unchanged. Execution skips existing or adopted IDs. Inspect `admin_files` separately
        for leftover assets.
        """
        api = sites.active.api
        path = state_path(api, state_name)
        with locked(path):
            state = load(api, path, state_name)
            identity = state["identity"]
            verify_plan(state, *load_plan(api, identity["planFile"]))
            game_id = identity["gameId"]
            targets = {
                key: entry
                for key, entry in state["items"].items()
                if entry["createdByBatch"] and entry["stage"] != "deleted"
            }
            summary = {
                "gameId": game_id,
                "challengeIds": [e["challengeId"] for e in targets.values()],
                "skippedChallengeIds": [
                    e["challengeId"]
                    for e in state["items"].values()
                    if e["challengeId"] and not e["createdByBatch"]
                ],
            }
            if dry_run:
                return {"dryRun": True, **summary}
            # A missing challenge is only meaningful after proving access to its parent.
            if targets:
                game = await api.request("admin", "GET", f"/api/edit/Games/{game_id}")
                if (
                    not isinstance(game, dict)
                    or type(game.get("id")) is not int
                    or game["id"] != game_id
                ):
                    raise GZCTFError("Unexpected parent game; cleanup stopped")
            for key, entry in targets.items():
                cid = entry["challengeId"]
                endpoint = challenge_path(game_id, cid)
                missing = False
                if entry["stage"] == "deleting":
                    remaining = await api.request("admin", "GET", challenge_path(game_id))
                    if not isinstance(remaining, list) or any(
                        not isinstance(c, dict) or type(c.get("id")) is not int or c["id"] <= 0
                        for c in remaining
                    ):
                        raise GZCTFError("Invalid challenge inventory; cleanup stopped")
                    missing = not any(c["id"] == cid for c in remaining)
                if not missing:
                    current = await api.request("admin", "GET", endpoint)
                    if not isinstance(current, dict) or entry["resourceFingerprint"] != fingerprint(
                        identity, key, current.get("id"), current.get("title"), current.get("type")
                    ):
                        raise GZCTFError("Remote challenge identity changed; cleanup stopped")
                    entry["stage"] = "deleting"
                    save(path, state)
                    await api.request("admin", "DELETE", endpoint)
                await sites.active.proxies.close_for(game_id, cid)
                entry["stage"] = "deleted"
                save(path, state)
            return {"completed": True, **summary, "blobCleanup": "inspect admin_files"}
