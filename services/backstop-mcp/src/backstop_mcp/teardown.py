"""Releasing what the cached providers hold, and dropping every one of them.

Separate from `dependencies.py` so the feature-owned providers can be imported at module level.
`features/<f>/dependencies.py` imports `backstop_mcp.dependencies`, so the root module importing
those features back would be an import cycle — the shape rules 1 and 2 in `tests/test_layering.py`
exist to keep out. Nothing under `features/` imports this module, so the direction stays one-way.

`PROVIDERS` is the whole of what a teardown clears. Adding a cached provider and forgetting to
list it here leaks a stale singleton into the next `create_app` — and, in the suite, into the
next test. `tests/test_teardown.py` fails when the two disagree.
"""

from typing import Protocol

from backstop_mcp.dependencies import (
    get_activity_history_config,
    get_app_config,
    get_auth_config,
    get_auth_provider,
    get_backstop_client_factory,
    get_backstop_config,
    get_database_config,
    get_elicitation,
    get_elicitation_settings,
    get_encryption_config,
    get_encryption_key,
    get_engine,
    get_logging_settings,
    get_product_investors_config,
    get_search_config,
    get_session_factory,
    get_tenant_guidance_config,
)
from backstop_mcp.features.accounts import (
    get_accounts_for_product_query_factory,
    get_capital_flows_query_factory,
    get_holdings_query_factory,
    get_latest_account_values_query_factory,
    get_product_investors_query_factory,
    get_time_series_query_factory,
    search_products_query_factory,
)
from backstop_mcp.features.activity_history import (
    get_activity_detail_query_factory,
    get_activity_history_query_factory,
    get_activity_history_settings,
    get_last_activity_for_parties_query_factory,
    get_meeting_attendees_query_factory,
    get_search_activities_query_factory,
)
from backstop_mcp.features.activity_tags import get_activity_tags_service
from backstop_mcp.features.activity_writes import (
    get_attach_document_command_factory,
    get_attach_email_command_factory,
    get_attach_file_command_factory,
    get_delete_activity_command_factory,
    get_log_activity_command_factory,
    get_log_meeting_or_call_command_factory,
    get_log_note_command_factory,
    get_log_task_command_factory,
    get_update_activity_command_factory,
    get_update_document_command_factory,
    get_update_email_command_factory,
    get_update_meeting_or_call_command_factory,
    get_update_note_command_factory,
    get_update_task_command_factory,
)
from backstop_mcp.features.contact_categories import get_list_contact_categories_query_factory
from backstop_mcp.features.contact_sources import get_list_contact_sources_query_factory
from backstop_mcp.features.custom_fields import (
    get_custom_field_groups_service,
    get_custom_fields_service,
    get_update_custom_field_values_command_factory,
)
from backstop_mcp.features.data_hygiene import get_employment_index_factory, get_employment_rules
from backstop_mcp.features.opportunities import (
    get_map_opportunity_to_response_util_factory,
    get_opportunities_by_ids_query_factory,
    get_opportunities_query_factory,
    get_opportunity_stages_service_factory,
    get_search_opportunities_query_factory,
    get_stage_history_query_factory,
)
from backstop_mcp.features.opportunity_writes import (
    get_backfill_opportunity_stage_history_command_factory,
    get_create_opportunity_command_factory,
    get_delete_opportunity_command_factory,
    get_update_opportunity_command_factory,
)
from backstop_mcp.features.org_people import (
    get_organization_query_factory,
    get_people_for_organization_query_factory,
    get_person_query_factory,
    get_search_organizations_query_factory,
    get_search_people_query_factory,
)
from backstop_mcp.features.org_people_writes import (
    get_create_employment_command_factory,
    get_create_organization_command_factory,
    get_create_person_command_factory,
    get_delete_party_with_locations_command_factory,
    get_end_employment_command_factory,
    get_entity_relationship_types_service_factory,
    get_modify_contact_location_command_factory,
    get_update_organization_command_factory,
    get_update_person_command_factory,
)
from backstop_mcp.features.party_resolver import (
    get_party_name_query_factory,
    get_resolve_party_query_factory,
)
from backstop_mcp.features.reports import get_report_run_cache, get_run_report_query_factory
from backstop_mcp.features.system_users import get_system_users_service
from backstop_mcp.features.tasks import get_tasks_for_party_query_factory
from backstop_mcp.features.time_zones import get_time_zones_service
from backstop_mcp.features.ui_links import (
    get_build_entity_link_util_factory,
    get_parse_entity_link_util_factory,
)


class CachedProvider(Protocol):
    """What a teardown needs of an `@lru_cache(maxsize=1)` provider."""

    def cache_clear(self) -> None: ...


PROVIDERS: tuple[CachedProvider, ...] = (
    get_app_config,
    get_logging_settings,
    get_backstop_config,
    get_database_config,
    get_encryption_config,
    get_auth_config,
    get_activity_history_config,
    get_elicitation_settings,
    get_elicitation,
    get_search_config,
    get_product_investors_config,
    get_tenant_guidance_config,
    get_engine,
    get_session_factory,
    get_encryption_key,
    get_backstop_client_factory,
    get_auth_provider,
    get_activity_history_settings,
    get_activity_detail_query_factory,
    get_activity_history_query_factory,
    get_meeting_attendees_query_factory,
    get_search_activities_query_factory,
    get_last_activity_for_parties_query_factory,
    get_log_activity_command_factory,
    get_log_note_command_factory,
    get_log_meeting_or_call_command_factory,
    get_log_task_command_factory,
    get_attach_file_command_factory,
    get_attach_document_command_factory,
    get_attach_email_command_factory,
    get_update_activity_command_factory,
    get_update_note_command_factory,
    get_update_meeting_or_call_command_factory,
    get_update_task_command_factory,
    get_update_email_command_factory,
    get_update_document_command_factory,
    get_delete_activity_command_factory,
    get_activity_tags_service,
    get_list_contact_categories_query_factory,
    get_list_contact_sources_query_factory,
    get_system_users_service,
    get_time_zones_service,
    get_custom_fields_service,
    get_custom_field_groups_service,
    get_update_custom_field_values_command_factory,
    get_employment_index_factory,
    get_employment_rules,
    get_opportunity_stages_service_factory,
    get_update_opportunity_command_factory,
    get_create_opportunity_command_factory,
    get_delete_opportunity_command_factory,
    get_backfill_opportunity_stage_history_command_factory,
    get_stage_history_query_factory,
    get_map_opportunity_to_response_util_factory,
    get_opportunities_query_factory,
    get_opportunities_by_ids_query_factory,
    get_search_opportunities_query_factory,
    get_tasks_for_party_query_factory,
    get_person_query_factory,
    get_organization_query_factory,
    get_people_for_organization_query_factory,
    get_search_organizations_query_factory,
    get_search_people_query_factory,
    get_party_name_query_factory,
    get_resolve_party_query_factory,
    get_modify_contact_location_command_factory,
    get_create_person_command_factory,
    get_create_organization_command_factory,
    get_create_employment_command_factory,
    get_update_person_command_factory,
    get_update_organization_command_factory,
    get_delete_party_with_locations_command_factory,
    get_end_employment_command_factory,
    get_entity_relationship_types_service_factory,
    get_accounts_for_product_query_factory,
    get_capital_flows_query_factory,
    get_holdings_query_factory,
    get_latest_account_values_query_factory,
    get_product_investors_query_factory,
    search_products_query_factory,
    get_time_series_query_factory,
    get_build_entity_link_util_factory,
    get_parse_entity_link_util_factory,
    get_report_run_cache,
    get_run_report_query_factory,
)


async def close_singletons() -> None:
    """Release the pooled resources, then drop every cached provider."""
    try:
        await _release_pools()
    finally:
        for provider in PROVIDERS:
            provider.cache_clear()


async def _release_pools() -> None:
    """Close the client factory's connection pool, then the engine's.

    Each is closed only if it was ever built: constructing one here just to close it would read
    configuration a test may never have set. The engine is disposed even when closing the factory
    fails — an undisposed pool bound to a dead event loop is what the next `create_app` (or the
    next test) trips over, so it must not depend on the first close succeeding.
    """
    try:
        if get_backstop_client_factory.cache_info().currsize:
            await get_backstop_client_factory().aclose()
    finally:
        if get_engine.cache_info().currsize:
            await get_engine().dispose()
