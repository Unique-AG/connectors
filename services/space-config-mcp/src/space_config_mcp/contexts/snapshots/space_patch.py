from collections.abc import Mapping
from typing import cast, Literal

import unique_sdk

from space_config_mcp.shared import SpaceConfigError

WRITTEN_FIELDS = frozenset(
    {
        "name",
        "explanation",
        "alert",
        "languageModel",
        "allowModelSwitching",
        "isPinned",
        "settings",
        "switchableLanguageModels",
        "chatUpload",
        "assistantPrompts",
    }
)
_APPLIED_BESIDES = frozenset({"modules", "assistantMcpServers", "mcpServers"})


def space_patch(config: Mapping[str, object]) -> unique_sdk.Space.UpdateParams:
    """The space's own fields, which `revert_space` and `import_space_config` both write back.

    A space with no alert or explanation reads back as `null`, which the API takes as clearing it.
    """
    patch: unique_sdk.Space.UpdateParams = {}
    name = config.get("name")
    if isinstance(name, str):
        patch["name"] = name
    if "explanation" in config and isinstance(config["explanation"], str | None):
        patch["explanation"] = config["explanation"]
    if "alert" in config and isinstance(config["alert"], str | None):
        patch["alert"] = config["alert"]
    language_model = config.get("languageModel")
    if isinstance(language_model, str):
        patch["languageModel"] = language_model
    allow_model_switching = config.get("allowModelSwitching")
    if isinstance(allow_model_switching, bool):
        patch["allowModelSwitching"] = allow_model_switching
    is_pinned = config.get("isPinned")
    if isinstance(is_pinned, bool):
        patch["isPinned"] = is_pinned
    settings = config.get("settings")
    if isinstance(settings, dict):
        patch["settings"] = cast(dict[str, object], settings)
    switchable = config.get("switchableLanguageModels")
    if isinstance(switchable, list):
        patch["switchableLanguageModels"] = cast(
            list[unique_sdk.Space.SwitchableLanguageModel], switchable
        )
    chat_upload = config.get("chatUpload")
    if chat_upload in {"ENABLED", "DISABLED"}:
        patch["chatUpload"] = cast(Literal["ENABLED", "DISABLED"], chat_upload)
    if config.get("assistantPrompts") is not None:
        patch["assistantPrompts"] = _prompts(config["assistantPrompts"])
    return patch


def applied_fields(config: Mapping[str, object]) -> list[str]:
    """The keys of a configuration that an import acts on, sorted."""
    return sorted(key for key in config if key in WRITTEN_FIELDS | _APPLIED_BESIDES)


def _prompts(raw: object) -> list[unique_sdk.Space.AssistantPromptParams]:
    """The prompts as the API takes them: a read adds an `object` key that a newer API refuses."""
    if not isinstance(raw, list):
        raise SpaceConfigError("assistantPrompts must be a list.")
    prompts: list[unique_sdk.Space.AssistantPromptParams] = []
    for index, item in enumerate(cast(list[object], raw)):
        row = cast(dict[str, object], item) if isinstance(item, dict) else {}
        title, text = row.get("title"), row.get("prompt")
        if not isinstance(title, str) or not title or not isinstance(text, str) or not text:
            raise SpaceConfigError(f"assistantPrompts[{index}] needs a title and a prompt.")
        prompt: unique_sdk.Space.AssistantPromptParams = {"title": title, "prompt": text}
        if isinstance(row.get("id"), str):
            prompt["id"] = cast(str, row["id"])
        order = row.get("order")
        if isinstance(order, int) and not isinstance(order, bool):
            prompt["order"] = order
        prompts.append(prompt)
    return prompts
