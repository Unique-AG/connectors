from pydantic import BaseModel
from pydantic import Field


class SidePanelFileVersion(BaseModel):
    """One archived version of the file the side panel shows."""

    version_id: str = Field(
        description=(
            "Knowledge-base content version ID. Pass it to `unique-cli restore-version` "
            "to roll the file back to this version."
        )
    )
    version_number: int = Field(description="Version number. A higher number is newer.")
    archived_at: str = Field(description="ISO 8601 time this version was replaced by a newer one.")
    size_bytes: int = Field(description="Size of this version in bytes.")


class SidePanelFile(BaseModel):
    """The knowledge-base file the side panel points at."""

    content_id: str = Field(description="Knowledge-base content ID (`cont_...`) of the file.")
    name: str = Field(description="The file's title, or its key when it has no title.")
    mime_type: str = Field(description="MIME type of the live version.")
    size_bytes: int = Field(description="Size of the live version in bytes.")
    archived_versions: list[SidePanelFileVersion] = Field(
        description=(
            "Older versions of the file, newest first, at most 50. The live version is not "
            "listed. Empty when the file has no version history."
        )
    )


class SidePanel(BaseModel):
    """The space's side panel setting and the file it shows."""

    enabled: bool = Field(
        description="Whether the chat opens the side panel. False when the setting is absent."
    )
    content_id: str | None = Field(
        description="Content ID of the file the panel shows for every user. Null when unset."
    )
    file_path: str | None = Field(
        description=(
            "A knowledge-base path the panel tries before content_id, with `$HOME` and "
            "`$UNIQUE_HOME` expanded per user. Null when unset."
        )
    )
    fullscreen: bool | None = Field(
        description="Whether the panel opens full screen. Null when the setting does not say."
    )
    file: SidePanelFile | None = Field(
        description=(
            "The file content_id points at. Null when content_id is unset or the file cannot "
            "be read, in which case warnings says why."
        )
    )
    warnings: list[str] = Field(
        description="Things that stop the panel from showing what content_id names."
    )
