"""Private, versioned batch ledgers shared by deployment, resume and cleanup."""

import hashlib
import json
import os
import re
from contextlib import contextmanager
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .client import GZCTFError
from .private_files import app_directory, check_private_file, private_directory

KEY = r"^[a-zA-Z0-9_-]{1,64}$"
Key = Annotated[str, Field(pattern=KEY)]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Slot = Annotated[str, Field(pattern=r"^(attachment|flag:[0-9]{1,9})$")]
Identifier = Annotated[int, Field(gt=0, strict=True)]
MAX_LEDGER_BYTES = 16 * 1024 * 1024
MAX_REFERENCES = 10000


class _Record(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class _Identity(_Record):
    origin: str
    gameId: Identifier
    workspace: str
    stateName: Key
    planFile: str = Field(min_length=1)
    fingerprint: Digest


class _Reference(_Record):
    hash: Digest
    state: Literal["uploading", "uploaded", "binding", "bound"]


class _Entry(_Record):
    stage: Literal[
        "ready",
        "creating",
        "created",
        "configuring",
        "uploading",
        "uploaded",
        "binding",
        "bound",
        "incomplete",
        "complete",
        "deleting",
        "deleted",
    ]
    challengeId: Identifier | None
    createdByBatch: bool
    resourceFingerprint: Digest | None = None
    uploadedHashes: list[Digest] = Field(max_length=MAX_REFERENCES)
    uploadReferences: dict[Slot, _Reference] = Field(max_length=MAX_REFERENCES)
    uncertainHash: Digest | None = None
    uncertainSlot: Slot | None = None

    @model_validator(mode="after")
    def check_ownership(self):
        if self.createdByBatch != (self.resourceFingerprint is not None):
            raise ValueError("Missing or unexpected creation fingerprint")
        if self.stage in ("created", "deleting", "deleted") and not self.createdByBatch:
            raise ValueError("Stage requires confirmed creation")
        if self.stage in ("ready", "creating") and self.createdByBatch:
            raise ValueError("Unexpected creation record")
        if self.stage == "creating" and self.challengeId is not None:
            raise ValueError("Cannot create an assigned challenge")
        if self.stage not in ("ready", "creating") and self.challengeId is None:
            raise ValueError("Stage requires a challenge ID")
        if self.stage == "uploading":
            ref = self.uploadReferences.get(self.uncertainSlot)
            if not ref or ref.state != "uploading" or ref.hash != self.uncertainHash:
                raise ValueError("Unconfirmed upload differs from recorded reference")
        return self


class _Ledger(_Record):
    version: int = Field(ge=1, le=1)
    identity: _Identity
    items: dict[Key, _Entry] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def unique_ids(self):
        ids = [entry.challengeId for entry in self.items.values() if entry.challengeId is not None]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate challenge ID")
        return self


def fingerprint(*parts):
    data = json.dumps(parts, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(data).hexdigest()


def state_path(api, name):
    if not re.fullmatch(KEY, name):
        raise GZCTFError("State name must be a simple identifier")
    workspace = api.settings.workspace
    home = app_directory()
    if home.is_relative_to(workspace) or workspace.is_relative_to(home):
        raise GZCTFError(
            "Choose a dedicated GZCTF_WORKSPACE separate from private application state"
        )
    private_directory(home)
    root = private_directory(home / "batches")
    scope = fingerprint(api.settings.base_url, str(workspace))
    path = private_directory(root / scope) / f"batch-{name}.json"
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise GZCTFError("Expected a regular private batch ledger")
    if not path.exists() and (workspace / ".mcp-state" / f"{name}.json").exists():
        raise GZCTFError(
            "Legacy workspace ledger has no trusted creation history. Inspect the original "
            "game and use a new state name with explicit existing IDs for recovery."
        )
    return path


def load(api, path, name):
    if not path.is_file():
        raise GZCTFError("No private batch ledger for this site, workspace and name")
    check_private_file(path)
    with path.open("rb") as source:
        raw = source.read(MAX_LEDGER_BYTES + 1)
    if len(raw) > MAX_LEDGER_BYTES:
        raise GZCTFError("Batch ledger exceeds size limit")
    try:
        ledger = _Ledger.model_validate_json(raw)
    except ValidationError:
        raise GZCTFError("Invalid or unsupported batch ledger") from None
    identity = ledger.identity
    if (
        identity.origin != api.settings.base_url
        or identity.workspace != str(api.settings.workspace)
        or identity.stateName != name
    ):
        raise GZCTFError("Saved batch target differs from current site, workspace or name")
    return ledger.model_dump(exclude_unset=True)


def save(path, value):
    try:
        ledger = _Ledger.model_validate(value)
    except ValidationError:
        raise GZCTFError("Invalid batch progress; inspect the original game") from None
    data = ledger.model_dump_json(exclude_unset=True).encode()
    if len(data) > MAX_LEDGER_BYTES:
        raise GZCTFError("Batch ledger exceeds size limit")
    temporary = path.with_suffix(".tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as output:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


@contextmanager
def locked(path):
    lock = path.with_suffix(".lock")
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        raise GZCTFError(
            "Batch locked. If the process crashed, inspect remote state before removing .lock"
        ) from None
    try:
        os.write(fd, str(os.getpid()).encode())
        yield
    finally:
        os.close(fd)
        lock.unlink(missing_ok=True)
