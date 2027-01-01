from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic.alias_generators import to_camel

Id = Annotated[int, Field(gt=0)]
Category = Literal[
    "Misc",
    "Crypto",
    "Pwn",
    "Web",
    "Reverse",
    "Blockchain",
    "Forensics",
    "Hardware",
    "Mobile",
    "PPC",
    "AI",
    "Pentest",
    "OSINT",
]
ChallengeType = Literal[
    "StaticAttachment", "StaticContainer", "DynamicAttachment", "DynamicContainer"
]


class Model(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")

    def payload(self):
        return self.model_dump(by_alias=True, exclude_unset=True, mode="json")


class ChallengeCreate(Model):
    title: str = Field(
        min_length=1, description="Challenge name, also checked when resuming a deployment."
    )
    category: Category = Field(default="Misc", description="Category shown to participants.")
    type: ChallengeType = Field(
        default="StaticAttachment",
        description="Fixed delivery and answer model chosen at creation.",
    )


class ChallengeUpdate(Model):
    title: str | None = Field(
        default=None,
        min_length=1,
        description="New display name. In a manifest it must match challenge.title.",
    )
    content: str | None = Field(default=None, description="Participant-facing problem statement.")
    flag_template: str | None = Field(
        default=None,
        max_length=120,
        description="DynamicContainer answer template. The site validates its placeholders.",
    )
    category: Category | None = Field(default=None, description="Category for the challenge list.")
    hints: list[str] | None = Field(
        default=None, description="Replacement list of hints shown to participants."
    )
    is_enabled: bool | None = Field(
        default=None,
        description="Publish or disable an existing challenge. In a manifest use publish.",
    )
    file_name: str | None = Field(
        default=None, description="Download filename, required to publish a DynamicAttachment."
    )
    deadline_utc: datetime | None = Field(
        default=None,
        description="Submission cutoff with time zone. Omit to preserve or use clearDeadline to remove.",
    )
    clear_deadline: bool = Field(
        default=False, description="Remove deadline using the upstream epoch sentinel."
    )
    submission_limit: int | None = Field(
        default=None,
        ge=0,
        le=10000,
        description="Answer attempts allowed per team. Zero removes the limit.",
    )
    container_image: str | None = Field(
        default=None, description="Image reference required to publish a container challenge."
    )
    memory_limit: int | None = Field(
        default=None, ge=32, le=1048576, description="Memory limit in MB."
    )
    cpu_count: int | None = Field(
        default=None,
        ge=1,
        le=1024,
        description="CPU limit in tenths of a core. Use 10 for one core.",
    )
    storage_limit: int | None = Field(
        default=None, ge=0, le=1048576, description="Storage limit in MB."
    )
    expose_port: int | None = Field(
        default=None, ge=1, le=65535, description="Service port inside the container."
    )
    network_mode: Literal["Open", "Isolated", "Custom"] | None = Field(
        default=None, description="Container network policy on supported sites."
    )
    enable_traffic_capture: bool | None = Field(
        default=None, description="Request traffic recording for a container challenge."
    )
    disable_blood_bonus: bool | None = Field(
        default=None, description="Exclude this challenge from first-solve bonuses."
    )
    original_score: int | None = Field(
        default=None, ge=0, description="Initial point value before score decay."
    )
    min_score_rate: float | None = Field(
        default=None,
        ge=0,
        le=1,
        allow_inf_nan=False,
        description="Fraction of originalScore used as the scoring floor.",
    )
    difficulty: float | None = Field(
        default=None,
        gt=0,
        allow_inf_nan=False,
        description="Positive coefficient for the dynamic scoring curve.",
    )

    @model_validator(mode="after")
    def check_deadline(self):
        if self.file_name is not None and not self.file_name.strip():
            raise ValueError("fileName must not be empty or whitespace")
        if self.deadline_utc is not None and self.deadline_utc.utcoffset() is None:
            raise ValueError("Use a timezone-aware deadlineUtc")
        if self.clear_deadline and self.deadline_utc is not None:
            raise ValueError("Use clearDeadline or deadlineUtc, not both")
        if (
            "deadline_utc" in self.model_fields_set
            and self.deadline_utc is None
            and not self.clear_deadline
        ):
            raise ValueError("Use clearDeadline=true to remove a deadline")
        return self

    def payload(self):
        body = super().payload()
        body.pop("clearDeadline", None)
        if self.clear_deadline:
            body["deadlineUtc"] = "1970-01-01T00:00:00Z"
        return body


class Attachment(Model):
    attachment_type: Literal["None", "Local", "Remote"] = Field(
        default="None",
        description="None for no attachment, Local for an upload or Remote for a link.",
    )
    file_hash: str | None = Field(
        default=None,
        description="Lowercase SHA256 from admin_upload_file. Each new Local binding consumes one session upload.",
    )
    remote_url: str | None = Field(
        default=None, description="HTTP(S) link without credentials, required for Remote."
    )

    @model_validator(mode="after")
    def check_attachment(self):
        import re
        from urllib.parse import urlsplit

        if (
            self.attachment_type == "Local"
            and not getattr(self, "attachment_path", None)
            and not re.fullmatch("[0-9a-f]{64}", self.file_hash or "")
        ):
            raise ValueError("Local attachment requires a 64-character lowercase SHA256 fileHash")
        if self.attachment_type == "Remote":
            url = urlsplit(self.remote_url or "")
            if url.scheme not in ("http", "https") or not url.hostname or url.username:
                raise ValueError("Remote attachment requires an HTTP(S) URL without credentials")
        return self


class Flag(Attachment):
    attachment_path: str | None = Field(
        default=None,
        description="Workspace file for a Local flag in a deployment manifest. Omit fileHash.",
    )
    flag: str = Field(
        min_length=1, max_length=127, description="Exact answer for this record. Keep it private."
    )

    @model_validator(mode="after")
    def check_path(self):
        if self.attachment_path and (self.attachment_type != "Local" or self.file_hash is not None):
            raise ValueError("Per-flag attachmentPath needs attachmentType=Local and no fileHash")
        return self

    def wire(self):
        return self.model_dump(by_alias=True, exclude_none=True, exclude={"attachment_path"})


class ChallengeManifest(Model):
    challenge: ChallengeCreate = Field(description="Draft title, category and fixed type.")
    configuration: ChallengeUpdate = Field(
        default_factory=ChallengeUpdate,
        description="Fields to apply to the draft before publication. Omit isEnabled.",
    )
    flags: list[Flag] = Field(
        default_factory=list,
        description="Unique answer records. DynamicContainer uses flagTemplate instead.",
    )
    attachment_path: str | None = Field(
        default=None, description="Upload a shared workspace file. Omit attachment."
    )
    attachment: Attachment | None = Field(
        default=None,
        description="Shared link or uploaded asset. DynamicAttachment uses per-flag files.",
    )
    publish: bool = Field(
        default=False, description="Enable only after configuration and attachments succeed."
    )

    @model_validator(mode="after")
    def validate_workflow(self):
        if self.configuration.is_enabled is not None:
            raise ValueError("Use publish instead of configuration.isEnabled")
        if self.attachment and self.attachment_path:
            raise ValueError("Use attachment or attachmentPath, not both")
        if (
            self.configuration.title is not None
            and self.configuration.title != self.challenge.title
        ):
            raise ValueError(
                "configuration.title must match challenge.title for resumable deployment"
            )
        kind = self.challenge.type
        if self.configuration.enable_traffic_capture and "Container" not in kind:
            raise ValueError("Traffic capture requires a container challenge")
        if len({f.flag for f in self.flags}) != len(self.flags):
            raise ValueError("Duplicate flag strings in manifest")
        if kind == "DynamicContainer" and self.flags:
            raise ValueError("DynamicContainer uses flagTemplate, not manually added flags")
        if kind == "DynamicAttachment" and self.publish:
            if any(f.attachment_type == "None" for f in self.flags):
                raise ValueError("Each dynamic flag must reference its own attachment")
            if not self.configuration.file_name:
                raise ValueError("DynamicAttachment requires a unified fileName")
        if kind == "DynamicAttachment" and (self.attachment_path or self.attachment):
            raise ValueError("DynamicAttachment binds each attachment through its Flag record")
        if self.publish:
            if kind != "DynamicContainer" and not self.flags:
                raise ValueError("Publishing this challenge requires flags")
            if "Container" in kind and not self.configuration.container_image:
                raise ValueError("Publishing a container challenge requires containerImage")
            if kind == "DynamicContainer" and not self.configuration.flag_template:
                raise ValueError("Publishing a dynamic container requires flagTemplate")
        return self


class GameCreate(Model):
    title: str = Field(min_length=1, description="Name displayed for the game.")
    start: datetime = Field(description="Start timestamp including the time zone.")
    end: datetime = Field(description="Time-zone-aware end timestamp, later than start.")
    hidden: bool = Field(default=True, description="Hide the game from public listings.")
    summary: str = Field(default="", description="Short description for the game listing.")
    content: str = Field(default="", description="Full game description and rules.")
    accept_without_review: bool = Field(
        default=False,
        description="Allow registration without organizer approval, subject to division rules.",
    )
    practice_mode: bool = Field(
        default=True, description="Keep the game accessible for practice after it ends."
    )
    team_member_count_limit: int = Field(
        default=0, ge=0, description="Maximum members per team. Zero allows any team size."
    )
    container_count_limit: int = Field(
        default=3, ge=0, description="Maximum concurrent containers per team."
    )
    invite_code: str | None = Field(
        default=None, max_length=32, description="Optional game registration code."
    )
    writeup_required: bool = Field(
        default=False,
        description="Require participants to submit a writeup and set writeupDeadline.",
    )
    writeup_deadline: datetime | None = Field(
        default=None,
        description="Writeup cutoff with time zone. Required when writeupRequired is true.",
    )
    writeup_note: str = Field(default="", description="Submission instructions for participants.")
    blood_bonus: int = Field(
        default=(50 << 20) | (30 << 10) | 10,
        ge=0,
        le=(1 << 30) - 1,
        description="Pack per-mille bonuses as (first << 20) | (second << 10) | third. Use 50 for 5%.",
    )

    @model_validator(mode="after")
    def check_dates(self):
        if any((self.blood_bonus >> shift) & 1023 > 1000 for shift in (0, 10, 20)):
            raise ValueError("Packed blood bonus entries must be <=1000 per mille")
        if self.start.tzinfo is None or self.end.tzinfo is None:
            raise ValueError("Use timezone-aware start/end timestamps")
        if self.end <= self.start:
            raise ValueError("end must be later than start")
        if self.writeup_deadline is not None and self.writeup_deadline.tzinfo is None:
            raise ValueError("Use a timezone-aware writeupDeadline")
        if self.writeup_required and not self.writeup_deadline:
            raise ValueError("writeupRequired needs writeupDeadline")
        return self


class BloodBonus(Model):
    """Early-solve bonuses in parts per thousand. Use 50 for 5%."""

    first: int = Field(
        default=50, ge=0, le=1000, description="First solve bonus in parts per thousand."
    )
    second: int = Field(
        default=30, ge=0, le=1000, description="Second solve bonus in parts per thousand."
    )
    third: int = Field(
        default=10, ge=0, le=1000, description="Third solve bonus in parts per thousand."
    )

    def packed(self):
        return (self.first << 20) | (self.second << 10) | self.third


class GamePatch(Model):
    title: str | None = Field(
        default=None, min_length=1, description="Name displayed for the game."
    )
    start: datetime | None = Field(
        default=None, description="Start timestamp including the time zone."
    )
    end: datetime | None = Field(
        default=None, description="Time-zone-aware end timestamp, later than start."
    )
    hidden: bool | None = Field(default=None, description="Hide the game from public listings.")
    summary: str | None = Field(default=None, description="Short description for the game listing.")
    content: str | None = Field(default=None, description="Full game description and rules.")
    accept_without_review: bool | None = Field(
        default=None,
        description="Allow registration without organizer approval, subject to division rules.",
    )
    practice_mode: bool | None = Field(
        default=None, description="Keep the game accessible for practice after it ends."
    )
    team_member_count_limit: int | None = Field(
        default=None, ge=0, description="Maximum members per team. Zero allows any team size."
    )
    container_count_limit: int | None = Field(
        default=None, ge=0, description="Maximum concurrent containers per team."
    )
    invite_code: str | None = Field(
        default=None,
        max_length=32,
        description="Set the game registration code, pass null to clear it or omit to preserve.",
    )
    writeup_required: bool | None = Field(
        default=None,
        description="Require participants to submit a writeup and set writeupDeadline.",
    )
    writeup_deadline: datetime | None = Field(
        default=None,
        description="Writeup cutoff with time zone. Required when writeupRequired is true.",
    )
    writeup_note: str | None = Field(
        default=None, description="Submission instructions for participants."
    )
    blood_bonus: BloodBonus | None = Field(
        default=None, description="Replace all three early-solve bonuses using per-mille values."
    )

    @model_validator(mode="after")
    def check_patch(self):
        for name in self.model_fields_set:
            value = getattr(self, name)
            if value is None and name != "invite_code":
                raise ValueError("Only inviteCode may be null")
            if isinstance(value, datetime) and value.utcoffset() is None:
                raise ValueError("Dates must include timezone")
        return self

    def payload(self):
        data = super().payload()
        if self.blood_bonus is not None:
            data["bloodBonus"] = self.blood_bonus.packed()
        return data


Permission = Literal[
    "All",
    "JoinGame",
    "RankOverall",
    "RequireReview",
    "ViewChallenge",
    "SubmitFlags",
    "GetScore",
    "GetBlood",
    "AffectDynamicScore",
]
PERMISSIONS = {
    "All": 2147483647,
    "JoinGame": 1,
    "RankOverall": 2,
    "RequireReview": 4,
    "ViewChallenge": 256,
    "SubmitFlags": 512,
    "GetScore": 1024,
    "GetBlood": 2048,
    "AffectDynamicScore": 4096,
}


def permission_mask(names):
    result = 0
    for name in names:
        result |= PERMISSIONS[name]
    return result


class DivisionChallenge(Model):
    challenge_id: Id = Field(
        description="Unique challenge ID from admin_list_challenges in this game."
    )
    permissions: list[Permission] = Field(
        default_factory=lambda: ["All"],
        description="Override permissions for this challenge. An empty list denies all.",
    )

    def payload(self):
        return {"challengeId": self.challenge_id, "permissions": permission_mask(self.permissions)}


class DivisionConfig(Model):
    # Required on updates too: upstream's omitted-name default is an empty string.
    name: str = Field(
        min_length=1,
        max_length=31,
        description="Division name, required even when preserving it on update.",
    )
    invite_code: str | None = Field(
        default=None,
        max_length=32,
        description="Empty string clears the invitation code. Omit or pass null to keep it.",
    )
    default_permissions: list[Permission] | None = Field(
        default=None,
        description="Combine the listed permissions. All includes review. An empty list denies all.",
    )
    challenge_configs: list[DivisionChallenge] | None = Field(
        default=None,
        description="Replace every challenge override. Omit to preserve or pass [] to clear.",
    )

    @model_validator(mode="after")
    def unique_challenges(self):
        if self.challenge_configs is not None:
            ids = [c.challenge_id for c in self.challenge_configs]
            if len(ids) != len(set(ids)):
                raise ValueError("Duplicate challenge IDs in division overrides")
        return self

    def payload(self):
        data = super().payload()
        if self.default_permissions is not None:
            data["defaultPermissions"] = permission_mask(self.default_permissions)
        if self.challenge_configs is not None:
            data["challengeConfigs"] = [c.payload() for c in self.challenge_configs]
        return data


class TeamConfig(Model):
    name: str = Field(
        min_length=1,
        max_length=20,
        description="Team display name, required for creation and edits.",
    )
    bio: str | None = Field(
        default=None,
        max_length=72,
        description="Team description. Omit to retain the current bio when editing.",
    )
