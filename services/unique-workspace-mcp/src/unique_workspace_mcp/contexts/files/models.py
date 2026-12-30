from datetime import datetime
from typing import ClassVar, Literal, Self

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field

from unique_workspace_mcp.upstream import ContentInfo
from unique_workspace_mcp.upstream import FolderInfo


class Folder(BaseModel):
    """A folder a path resolved to. The root has no id: Unique has no folder for it."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    id: str | None
    name: str
    path: str
    parent_id: str | None = None

    @property
    def scope_id(self) -> str:
        assert self.id is not None, "the root has no id"
        return self.id


ROOT = Folder(id=None, name="/", path="/")


class StoredFile(BaseModel):
    """A file a path resolved to."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    folder: Folder
    info: ContentInfo

    @property
    def id(self) -> str:
        return self.info.id

    @property
    def name(self) -> str:
        return shown_name(self.info)

    @property
    def path(self) -> str:
        return join(self.folder.path, self.name)


class Entry(BaseModel):
    """A file or folder of the knowledge base."""

    kind: Literal["folder", "file"] = Field(description="Whether this is a folder or a file.")
    id: str = Field(
        description="The Unique id, `scope_…` for a folder and `cont_…` for a file. Every tool "
        "takes it in place of a path."
    )
    name: str = Field(description="The name, the last part of the path.")
    path: str = Field(description="The full path from the root.")
    size_bytes: int | None = Field(
        default=None, description="A file's size. Null for a folder or when it is unknown."
    )
    mime_type: str | None = Field(default=None, description="A file's type. Null for a folder.")
    ingestion_state: str | None = Field(
        default=None,
        description="How far Unique is with making a file searchable: FINISHED once it is, a "
        "state starting with FAILED when it could not. Null for a folder.",
    )
    modified_at: datetime | None = Field(default=None, description="When it was last changed.")

    @classmethod
    def of_folder(cls, info: FolderInfo, parent_path: str) -> Self:
        return cls(
            kind="folder",
            id=info.id,
            name=info.name,
            path=join(parent_path, info.name),
            modified_at=info.updated_at,
        )

    @classmethod
    def of_file(cls, info: ContentInfo, folder_path: str) -> Self:
        name = shown_name(info)
        return cls(
            kind="file",
            id=info.id,
            name=name,
            path=join(folder_path, name),
            size_bytes=info.byte_size,
            mime_type=info.mime_type,
            ingestion_state=info.ingestion_state,
            modified_at=info.updated_at,
        )


def shown_name(info: ContentInfo) -> str:
    return info.title or info.key


def join(folder_path: str, name: str) -> str:
    return f"{folder_path.rstrip('/')}/{name}"
