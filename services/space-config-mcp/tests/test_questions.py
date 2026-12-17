"""What each question tells the user."""

from space_config_mcp.mcp.questions import access_grant_question
from space_config_mcp.mcp.questions import access_removal_question
from space_config_mcp.mcp.questions import conduct_question
from space_config_mcp.mcp.questions import import_question
from space_config_mcp.mcp.questions import module_question
from space_config_mcp.mcp.questions import revert_question
from space_config_mcp.mcp.questions import snapshots_deletion_question
from space_config_mcp.mcp.questions import space_question
from space_config_mcp.shared import AccessEntry
from space_config_mcp.shared import AccessEntryParam


def _grant(number: int) -> AccessEntryParam:
    return AccessEntryParam(entity_id=f"usr_{number}", entity_type="USER", type="USE")


class TestAccessQuestions:
    def test_names_each_person_and_the_level_they_would_get(self) -> None:
        question = access_grant_question([_grant(1), _grant(2)])
        assert "- user usr_1: USE" in question
        assert "- user usr_2: USE" in question

    def test_cuts_a_long_list_short_and_says_how_many_more(self) -> None:
        question = access_grant_question([_grant(number) for number in range(20)])
        assert "usr_14" in question
        assert "usr_15" not in question
        assert "- and 5 more" in question

    def test_names_who_loses_access_and_says_a_revert_cannot_restore_it(self) -> None:
        entry = AccessEntry(id="acc_1", entity_id="grp_1", entity_type="GROUP", type="MANAGE")
        question = access_removal_question(entries=[entry], unknown_ids=["acc_gone"])
        assert "- group grp_1: MANAGE" in question
        assert "the entry acc_gone, which is not in the current list" in question
        assert "cannot restore it" in question


class TestSnapshotQuestions:
    def test_says_how_many_versions_would_go_and_that_it_cannot_be_undone(self) -> None:
        question = snapshots_deletion_question(count=3)
        assert "all 3 stored versions" in question
        assert "cannot be undone" in question

    def test_says_when_there_is_nothing_to_delete(self) -> None:
        assert "there are none now" in snapshots_deletion_question(count=0)

    def test_names_the_snapshot_a_revert_would_restore(self) -> None:
        question = revert_question(
            snapshot_id="cver_2",
            label="before-migration",
            captured_at="2026-12-01T10:00:00Z",
            mcp_servers=[],
        )
        assert "'before-migration', taken 2026-12-01T10:00:00Z" in question
        assert "access list is not restored" in question

    def test_falls_back_to_the_id_when_the_snapshot_is_not_listed(self) -> None:
        question = revert_question(
            snapshot_id="cver_9", label=None, captured_at=None, mcp_servers=[]
        )
        assert "snapshot cver_9" in question

    def test_a_revert_names_the_mcp_servers_it_sets_and_that_a_new_one_stays(self) -> None:
        question = revert_question(
            snapshot_id="cver_2",
            label=None,
            captured_at=None,
            mcp_servers=["Docs (on)", "Mail (off)"],
        )
        assert "these MCP servers as the snapshot had them: Docs (on), Mail (off)" in question
        assert "A server attached since stays attached." in question

    def test_a_revert_without_mcp_servers_does_not_mention_them(self) -> None:
        question = revert_question(
            snapshot_id="cver_2", label=None, captured_at=None, mcp_servers=[]
        )
        assert "MCP" not in question

    def test_lists_what_an_import_sets_and_which_modules_it_configures(self) -> None:
        question = import_question(
            {"name": "X", "settings": {}, "modules": [{"name": "TranslatorV2"}, {"id": "no name"}]}
        )
        assert "It sets: modules, name, settings." in question
        assert "configuration of: TranslatorV2." in question

    def test_an_import_lists_only_the_keys_it_applies(self) -> None:
        question = import_question(
            {"name": "X", "id": "assistant_1", "createdAt": "2026-12-01", "uiType": "CHAT"}
        )
        assert "It sets: name." in question

    def test_an_import_says_that_access_and_scope_rules_are_not_imported(self) -> None:
        question = import_question({"name": "X", "assistantAccess": [], "scopeRules": []})
        assert "Its access list and scope rules are not imported." in question

    def test_an_import_without_them_does_not_say_so(self) -> None:
        assert "not imported" not in import_question({"name": "X"})

    def test_an_import_without_modules_names_none(self) -> None:
        assert "configuration of" not in import_question({"name": "X"})

    def test_an_import_names_the_mcp_servers_it_attaches_or_switches(self) -> None:
        question = import_question(
            {
                "assistantMcpServers": [
                    {"name": "Docs", "mcpServerId": "srv_docs", "isEnabled": True},
                    {"mcpServerId": "srv_mail", "isEnabled": False},
                ]
            }
        )
        assert "attaches or switches these MCP servers: Docs (on), srv_mail (off)." in question

    def test_an_import_reads_a_hand_written_mcp_servers_key_too(self) -> None:
        question = import_question({"mcpServers": [{"mcpServerId": "srv_docs"}]})
        assert "MCP servers: srv_docs (on)." in question

    def test_an_import_without_mcp_servers_does_not_mention_them(self) -> None:
        assert "MCP" not in import_question({"name": "X"})


class TestConfigurationQuestions:
    def test_shows_a_sensitive_value_and_cuts_a_long_text_short(self) -> None:
        question = conduct_question(
            {"enable_code_execution": True, "system_prompt_override": "word " * 200}
        )
        assert "- enable_code_execution: True" in question
        assert "…" in question
        assert len(question) < 600

    def test_lists_every_change_the_call_makes(self) -> None:
        question = space_question(
            {
                "explanation": "Be brief.",
                "mcp_servers": ["mcp_1", "mcp_2"],
                "settings": {"b": 1, "a": 2},
            }
        )
        assert '- explanation: "Be brief."' in question
        assert "- mcp_servers: mcp_1, mcp_2" in question
        assert "- settings: a, b" in question

    def test_says_none_when_every_server_would_be_detached(self) -> None:
        assert "- mcp_servers: none" in space_question({"mcp_servers": []})

    def test_names_the_module_and_the_keys_written_without_a_schema_check(self) -> None:
        question = module_question(module_name="RfpAgent", module_id="mod_1", keys=["b", "a"])
        assert "RfpAgent module (mod_1)" in question
        assert "without a schema check: a, b" in question
