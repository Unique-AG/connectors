"""What unique-api answers, with only the fields the contexts read."""

from datetime import datetime
from typing import ClassVar

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic.alias_generators import to_camel


class UniqueUser(BaseModel):
    """Whom a call acts for. Unique applies this user's own permissions."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    company_id: str
    user_id: str
    # The user's own sign-in at Zitadel, kept only where the upstream is reached with it.
    access_token: str | None = Field(default=None, repr=False)


class _Answer(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class FolderInfo(_Answer):
    id: str
    name: str
    parent_id: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class FolderPage(_Answer):
    folder_infos: list[FolderInfo]
    total_count: int


class FolderPath(_Answer):
    folder_path: str


class CreatedFolders(_Answer):
    created_folders: list[FolderInfo]


class FolderMove(_Answer):
    scope_id: str


class FailedFolder(_Answer):
    id: str | None = None
    name: str | None = None
    path: str | None = None
    fail_reason: str | None = None


class FolderDeletion(_Answer):
    failed_folders: list[FailedFolder] = Field(default_factory=list)


class ContentInfo(_Answer):
    id: str
    key: str
    title: str | None = None
    owner_id: str | None = None
    mime_type: str | None = None
    byte_size: int | None = None
    ingestion_state: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class ContentPage(_Answer):
    content_infos: list[ContentInfo]
    total_count: int


class ContentLookup(_Answer):
    content_info: list[ContentInfo]


class UploadTarget(_Answer):
    id: str
    read_url: str | None = None
    write_url: str | None = None


class ContentChunk(_Answer):
    text: str
    order: int | None = None
    start_page: int | None = None
    end_page: int | None = None


class ContentText(_Answer):
    id: str
    chunks: list[ContentChunk] = Field(default_factory=list)


class ContentVersion(_Answer):
    id: str
    version_number: int
    title: str | None = None
    key: str
    byte_size: int | None = None
    owner_id: str
    archived_at: datetime


class ContentVersions(_Answer):
    data: list[ContentVersion]


class UserDetails(_Answer):
    display_name: str | None = None
    email: str | None = None


class ScheduledTaskInfo(_Answer):
    id: str
    name: str | None = None
    cron_expression: str
    timezone: str | None = None
    assistant_id: str | None = None
    assistant_name: str | None = None
    chat_id: str | None = None
    prompt: str
    enabled: bool
    last_run_at: datetime | None = None
    blocked_reason: str | None = None


class ScheduledTaskInfos(_Answer):
    data: list[ScheduledTaskInfo]


class ContextMemory(_Answer):
    document: str


class GraphQLAnswer(_Answer):
    data: dict[str, object] | None = None
    errors: list[object] = []


class EvaluatedFlag(_Answer):
    key: str
    enabled: bool


class EvaluatedFlags(_Answer):
    evaluate_flags: list[EvaluatedFlag]


class ConfiguredUser(_Answer):
    user_metadata: dict[str, object]


class UserSettings(_Answer):
    current_user_with_configuration: ConfiguredUser


class SearchHit(_Answer):
    """A passage of a file that fits a search. Its `id` is the file's."""

    id: str
    key: str
    title: str | None = None
    text: str
    start_page: int | None = None
    end_page: int | None = None
    metadata: dict[str, object] | None = None


class SearchHits(_Answer):
    data: list[SearchHit]


class Deleted(_Answer):
    pass


class SpaceInfo(_Answer):
    id: str
    name: str
    title: str | None = None
    subtitle: str | None = None
    explanation: str | None = None
    is_draft: bool = False
    is_pinned: bool = False
    last_used_at: datetime | None = None


class SpacePage(_Answer):
    data: list[SpaceInfo]


class Chat(_Answer):
    id: str


class Reference(_Answer):
    name: str
    url: str | None = None
    sequence_number: float


class Message(_Answer):
    id: str
    role: str
    text: str | None = None
    created_at: datetime | None = None
    completed_at: datetime | None = None
    stopped_streaming_at: datetime | None = None
    user_aborted_at: datetime | None = None
    turn_interruption_reason: str | None = None
    previous_message_id: str | None = None
    response_turn_id: str | None = None
    segment_index: float | None = None
    segment_kind: str | None = None
    references: list[Reference] | None = None


class SentMessage(_Answer):
    id: str


class MessagePage(_Answer):
    messages: list[Message]
