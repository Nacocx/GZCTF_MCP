"""Recurring tool inputs. Keep constraints and descriptions together for FastMCP."""

from typing import Annotated, Literal

from pydantic import Field

from .models import Id

GameId = Annotated[Id, Field(description="Game ID from list_games on the active site.")]
AdminGameId = Annotated[Id, Field(description="Target game ID from admin_list_games on this site.")]
ChallengeId = Annotated[Id, Field(description="Challenge ID from list_challenges for this game.")]
AdminChallengeId = Annotated[
    Id, Field(description="Challenge ID from admin_list_challenges for the selected game.")
]
TeamId = Annotated[Id, Field(description="Player's team ID from list_teams.")]
SiteKey = Annotated[str, Field(description="Exact site alias or origin listed in this process.")]
ReadRole = Annotated[
    Literal["auto", "public", "player"],
    Field(
        description="auto selects a configured player, otherwise anonymous. public forces anonymous access. player requires login."
    ),
]
Page = Annotated[int, Field(ge=1, le=100, description="Maximum records to return in this page.")]
Offset = Annotated[int, Field(ge=0, description="Number of records to skip, starting at zero.")]
OutputFile = Annotated[
    str,
    Field(
        description="New filename inside workspace/downloads, without directories. Existing files are preserved."
    ),
]
DeployPreview = Annotated[
    bool,
    Field(
        description="True validates locally. Set false only after reviewing the plan to apply remote changes."
    ),
]
ResumeChallengeId = Annotated[
    Id | None,
    Field(
        description="Omit to create. To resume, supply a disabled challenge ID with the same title and type."
    ),
]
StateName = Annotated[
    str,
    Field(
        description="Batch identifier scoped to this site and workspace. Use 1–64 ASCII letters, digits, underscores or hyphens."
    ),
]
