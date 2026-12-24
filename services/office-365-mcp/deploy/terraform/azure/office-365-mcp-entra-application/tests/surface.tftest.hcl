mock_provider "azuread" {
  override_data {
    target = data.azuread_application_published_app_ids.well_known
    values = {
      result = { MicrosoftGraph = "00000003-0000-0000-c000-000000000000" }
    }
  }

  override_data {
    target = data.azuread_service_principal.msgraph
    values = {
      client_id = "00000003-0000-0000-c000-000000000000"
      object_id = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
      oauth2_permission_scope_ids = {
        "User.Read"                        = "11111111-1111-1111-1111-111111111111"
        "Chat.Read"                        = "22222222-2222-2222-2222-222222222222"
        "Team.ReadBasic.All"               = "33333333-3333-3333-3333-333333333333"
        "Channel.ReadBasic.All"            = "44444444-4444-4444-4444-444444444444"
        "ChannelMessage.Read.All"          = "55555555-5555-5555-5555-555555555555"
        "ChatMessage.Send"                 = "e1111111-1111-1111-1111-111111111111"
        "ChannelMessage.Send"              = "e2222222-2222-2222-2222-222222222222"
        "OnlineMeetings.Read"              = "66666666-6666-6666-6666-666666666666"
        "OnlineMeetingTranscript.Read.All" = "77777777-7777-7777-7777-777777777777"
        "CallTranscripts.Read.All"         = "9a9a9a9a-9a9a-9a9a-9a9a-9a9a9a9a9a9a"
        "OnlineMeetingRecording.Read.All"  = "88888888-8888-8888-8888-888888888888"
        "ChannelMessage.ReadWrite"         = "e3333333-3333-3333-3333-333333333333"
        "Chat.ReadWrite"                   = "e4444444-4444-4444-4444-444444444444"
        "Chat.Create"                      = "e5555555-5555-5555-5555-555555555555"
        "ChatMember.ReadWrite"             = "e6666666-6666-6666-6666-666666666666"
        "OnlineMeetings.ReadWrite"         = "e7777777-7777-7777-7777-777777777777"
        "OnlineMeetingArtifact.Read.All"   = "e8888888-8888-8888-8888-888888888888"
        "Mail.Read"                        = "a1111111-1111-1111-1111-111111111111"
        "Mail.Read.Shared"                 = "a1111111-2222-2222-2222-222222222222"
        "User.ReadBasic.All"               = "a1111111-3333-3333-3333-333333333333"
        "People.Read"                      = "a2222222-2222-2222-2222-222222222222"
        "MailboxSettings.Read"             = "a3333333-3333-3333-3333-333333333333"
        "Mail.ReadWrite"                   = "a4444444-4444-4444-4444-444444444444"
        "Mail.ReadWrite.Shared"            = "a4444444-5555-5555-5555-555555555555"
        "Mail.Send"                        = "a5555555-5555-5555-5555-555555555555"
        "Mail.Send.Shared"                 = "a5555555-6666-6666-6666-666666666666"
        "Mail.ReadBasic"                   = "a6666666-6666-6666-6666-666666666666"
        "MailboxSettings.ReadWrite"        = "a7777777-7777-7777-7777-777777777777"
        "Calendars.Read"                   = "b1111111-1111-1111-1111-111111111111"
        "Calendars.Read.Shared"            = "b2222222-2222-2222-2222-222222222222"
        "Calendars.ReadBasic"              = "b2222222-3333-3333-3333-333333333333"
        "Calendars.ReadWrite"              = "b3333333-3333-3333-3333-333333333333"
        "Calendars.ReadWrite.Shared"       = "b4444444-4444-4444-4444-444444444444"
        "Files.Read.All"                   = "c1111111-1111-1111-1111-111111111111"
        "Files.ReadWrite.All"              = "c2222222-2222-2222-2222-222222222222"
        "Sites.Read.All"                   = "c3333333-3333-3333-3333-333333333333"
        "Sites.ReadWrite.All"              = "c4444444-4444-4444-4444-444444444444"
        "Notes.Read"                       = "d1111111-1111-1111-1111-111111111111"
        "Notes.Create"                     = "d2222222-2222-2222-2222-222222222222"
        "Notes.ReadWrite"                  = "d3333333-3333-3333-3333-333333333333"
        "Place.Read.All"                   = "f1111111-1111-1111-1111-111111111111"
        "Contacts.Read"                    = "f2222222-2222-2222-2222-222222222222"
        "Contacts.ReadWrite"               = "f3333333-3333-3333-3333-333333333333"
        "Tasks.Read"                       = "f6666666-6666-6666-6666-666666666666"
        "Tasks.ReadWrite"                  = "f5555555-5555-5555-5555-555555555555"
        "Group.Read.All"                   = "f4444444-4444-4444-4444-444444444444"
        "Notes.Read.All"                   = "d4444444-4444-4444-4444-444444444444"
      }
    }
  }

  override_resource {
    target = azuread_application.office_365_mcp
    values = {
      id        = "/applications/99999999-9999-9999-9999-999999999999"
      client_id = "99999999-9999-9999-9999-999999999999"
    }
  }

  override_resource {
    target = azuread_service_principal.office_365_mcp
    values = {
      object_id = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
    }
  }
}

mock_provider "azurerm" {}

mock_provider "time" {}

variables {
  display_name       = "Unique AI Office 365 MCP (test)"
  secret_name_prefix = "office-365-mcp-test"
  confidential_clients = {
    unique-qa = {
      public_base_url = "https://office-365.mcp.qa.unique.app"
      client_secret = {
        key_vault_id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-identity-001/providers/Microsoft.KeyVault/vaults/kv-uq-identity-001"
        end_date     = "2030-01-01T00:00:00Z"
      }
    }
  }
}

run "preset_teams_is_the_whole_surface" {
  variables {
    tools_preset = "teams"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,Chat.Read,Team.ReadBasic.All,Channel.ReadBasic.All,ChannelMessage.Read.All,OnlineMeetings.Read,OnlineMeetingTranscript.Read.All,OnlineMeetingRecording.Read.All"
    error_message = "teams composed ${join(",", local.permissions)}"
  }

  assert {
    condition     = length(local.tools) == 13
    error_message = "teams resolved ${length(local.tools)} tools: ${join(",", local.tools)}"
  }

  assert {
    condition     = join(",", local.admin_consent) == "ChannelMessage.Read.All,OnlineMeetingTranscript.Read.All,OnlineMeetingRecording.Read.All"
    error_message = "the widest surface costs an administrator ${join(",", local.admin_consent)}"
  }
}

run "preset_teams_chat_costs_no_administrator" {
  variables {
    tools_preset = "teams-chat"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,Chat.Read"
    error_message = "teams-chat composed ${join(",", local.permissions)}"
  }

  assert {
    condition     = length(local.admin_consent) == 0
    error_message = "teams-chat should need no administrator, needs ${join(",", local.admin_consent)}"
  }

  assert {
    condition     = join(" ", local.graph_scopes) == "https://graph.microsoft.com/User.Read https://graph.microsoft.com/Chat.Read"
    error_message = "the authorize request's spelling is ${join(" ", local.graph_scopes)}"
  }

  assert {
    condition     = can(regex("scope=[^&]*%20", output.admin_consent_url)) && !can(regex("scope=[^&]*\\+", output.admin_consent_url))
    error_message = "the scope separators in admin_consent_url are ${output.admin_consent_url}"
  }
}

run "several_presets_are_the_union_of_their_tools" {
  variables {
    tools_preset = "teams-chat,outlook-read"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,Chat.Read,Mail.Read,Mail.Read.Shared,User.ReadBasic.All,People.Read"
    error_message = "teams-chat,outlook-read composed ${join(",", local.permissions)}"
  }

  assert {
    condition     = length(local.tools) == 13
    error_message = "teams-chat,outlook-read resolved ${length(local.tools)} tools: ${join(",", local.tools)}"
  }

  assert {
    condition     = length(local.admin_consent) == 0
    error_message = "teams-chat,outlook-read should need no administrator, needs ${join(",", local.admin_consent)}"
  }
}

run "a_list_of_presets_resolves_like_the_comma_separated_string" {
  variables {
    tools_preset = ["teams-chat", "outlook-read"]
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,Chat.Read,Mail.Read,Mail.Read.Shared,User.ReadBasic.All,People.Read"
    error_message = "the list teams-chat, outlook-read composed ${join(",", local.permissions)}"
  }

  assert {
    condition     = length(local.tools) == 13
    error_message = "the list teams-chat, outlook-read resolved ${length(local.tools)} tools: ${join(",", local.tools)}"
  }

  assert {
    condition     = output.tool_surface.preset == "teams-chat,outlook-read"
    error_message = "tool_surface.preset is ${coalesce(output.tool_surface.preset, "null")}, not the comma-separated string the pod reads"
  }
}

run "a_list_of_one_preset_resolves" {
  variables {
    tools_preset = ["teams-chat"]
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,Chat.Read"
    error_message = "the list teams-chat composed ${join(",", local.permissions)}"
  }
}

run "a_string_with_spaces_resolves_like_a_list" {
  variables {
    tools_preset = "teams-chat, outlook-read "
  }

  assert {
    condition     = length(local.tools) == 13 && output.tool_surface.preset == "teams-chat,outlook-read"
    error_message = "teams-chat, outlook-read resolved ${length(local.tools)} tools and preset ${coalesce(output.tool_surface.preset, "null")}"
  }
}

run "every_preset_as_a_list_resolves_every_tool" {
  command = plan

  variables {
    tools_preset = [
      "teams",
      "teams-chat",
      "teams-messages",
      "teams-channels",
      "teams-transcripts",
      "teams-call-transcripts",
      "teams-recordings",
      "teams-meetings",
      "teams-write",
      "teams-write-files",
      "teams-edit",
      "teams-meetings-write",
      "teams-chat-admin",
      "teams-files",
      "teams-self",
      "outlook-read",
      "outlook-mailbox",
      "outlook-write",
      "outlook-delete",
      "outlook-send",
      "outlook-automate",
      "outlook-rules",
      "outlook-calendar",
      "outlook-calendar-write",
      "outlook-calendar-manage",
      "outlook-calendar-delegate",
      "outlook-calendar-rooms",
      "outlook-group-calendar",
      "outlook-contacts",
      "outlook-contacts-write",
      "outlook-tasks",
      "outlook-tasks-write",
      "outlook-tasks-delete",
      "sharepoint-search",
      "sharepoint-read",
      "sharepoint-write",
      "sharepoint-share",
      "sharepoint-sites",
      "sharepoint-lists",
      "sharepoint-lists-write",
      "sharepoint-lists-delete",
      "onenote-read",
      "onenote-write",
      "onenote-delete",
    ]
  }

  assert {
    condition     = length(local.tools) == length(local.tool_names)
    error_message = "every preset in a list resolved ${length(local.tools)} tools, not every tool of the registry"
  }
}

run "preset_teams_messages" {
  variables {
    tools_preset = "teams-messages"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,Chat.Read,ChannelMessage.Read.All"
    error_message = "teams-messages composed ${join(",", local.permissions)}"
  }
}

run "preset_teams_channels" {
  variables {
    tools_preset = "teams-channels"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,Team.ReadBasic.All,Channel.ReadBasic.All,ChannelMessage.Read.All"
    error_message = "teams-channels composed ${join(",", local.permissions)}"
  }
}

run "preset_teams_transcripts" {
  variables {
    tools_preset = "teams-transcripts"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,Chat.Read,OnlineMeetings.Read,OnlineMeetingTranscript.Read.All"
    error_message = "teams-transcripts composed ${join(",", local.permissions)}"
  }
}

run "preset_teams_call_transcripts" {
  variables {
    tools_preset = "teams-call-transcripts"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,Chat.Read,CallTranscripts.Read.All"
    error_message = "teams-call-transcripts composed ${join(",", local.permissions)}"
  }
}

run "preset_teams_recordings" {
  variables {
    tools_preset = "teams-recordings"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,Chat.Read,OnlineMeetings.Read,OnlineMeetingRecording.Read.All"
    error_message = "teams-recordings composed ${join(",", local.permissions)}"
  }
}

run "preset_teams_meetings" {
  variables {
    tools_preset = "teams-meetings"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,Chat.Read,OnlineMeetings.Read,OnlineMeetingTranscript.Read.All,OnlineMeetingRecording.Read.All"
    error_message = "teams-meetings composed ${join(",", local.permissions)}"
  }
}

run "preset_teams_write" {
  variables {
    tools_preset = "teams-write"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,Chat.Read,Team.ReadBasic.All,Channel.ReadBasic.All,ChatMessage.Send,ChannelMessage.Send"
    error_message = "teams-write composed ${join(",", local.permissions)}"
  }

  assert {
    condition     = length(local.tools) == 9
    error_message = "teams-write resolved ${length(local.tools)} tools: ${join(",", local.tools)}"
  }

  assert {
    condition     = length(local.admin_consent) == 0
    error_message = "teams-write should need no administrator, needs ${join(",", local.admin_consent)}"
  }
}

run "preset_teams_write_files" {
  variables {
    tools_preset = "teams-write-files"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,Chat.Read,Team.ReadBasic.All,Channel.ReadBasic.All,ChatMessage.Send,ChannelMessage.Send,Files.Read.All"
    error_message = "teams-write-files composed ${join(",", local.permissions)}"
  }

  assert {
    condition     = length(local.tools) == 14
    error_message = "teams-write-files resolved ${length(local.tools)} tools: ${join(",", local.tools)}"
  }

  assert {
    condition     = local.admin_consent == ["Files.Read.All"]
    error_message = "teams-write-files costs an administrator only for Files.Read.All, and this needs ${join(",", local.admin_consent)}"
  }
}

run "preset_teams_edit" {
  variables {
    tools_preset = "teams-edit"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,Chat.Read,Team.ReadBasic.All,Channel.ReadBasic.All,ChannelMessage.Read.All,ChatMessage.Send,ChannelMessage.Send,Chat.ReadWrite,ChannelMessage.ReadWrite"
    error_message = "teams-edit composed ${join(",", local.permissions)}"
  }

  assert {
    condition     = length(local.tools) == 13
    error_message = "teams-edit resolved ${length(local.tools)} tools: ${join(",", local.tools)}"
  }

  assert {
    condition     = length(local.admin_consent) == 2
    error_message = "teams-edit needs an administrator for ChannelMessage.Read.All and ChannelMessage.ReadWrite only, and this needs ${join(",", local.admin_consent)}"
  }
}

run "preset_teams_meetings_write" {
  variables {
    tools_preset = "teams-meetings-write"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,Chat.Read,OnlineMeetings.Read,OnlineMeetingArtifact.Read.All,OnlineMeetings.ReadWrite"
    error_message = "teams-meetings-write composed ${join(",", local.permissions)}"
  }

  assert {
    condition     = length(local.tools) == 7
    error_message = "teams-meetings-write resolved ${length(local.tools)} tools: ${join(",", local.tools)}"
  }

  assert {
    condition     = length(local.admin_consent) == 0
    error_message = "teams-meetings-write needs no administrator, and this needs ${join(",", local.admin_consent)}"
  }
}

run "preset_teams_chat_admin" {
  variables {
    tools_preset = "teams-chat-admin"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,Chat.Read,Chat.Create,ChatMember.ReadWrite,Chat.ReadWrite"
    error_message = "teams-chat-admin composed ${join(",", local.permissions)}"
  }

  assert {
    condition     = length(local.tools) == 7
    error_message = "teams-chat-admin resolved ${length(local.tools)} tools: ${join(",", local.tools)}"
  }

  assert {
    condition     = length(local.admin_consent) == 1
    error_message = "teams-chat-admin needs an administrator for ChatMember.ReadWrite only, and this needs ${join(",", local.admin_consent)}"
  }
}

run "preset_teams_self" {
  variables {
    tools_preset = "teams-self"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,ChatMessage.Send"
    error_message = "teams-self composed ${join(",", local.permissions)}"
  }

  assert {
    condition     = join(",", local.tools) == "get_me,teams_send_to_self"
    error_message = "teams-self resolved ${join(",", local.tools)}"
  }

  assert {
    condition     = length(local.admin_consent) == 0
    error_message = "teams-self needs no administrator, and this needs ${join(",", local.admin_consent)}"
  }
}

run "preset_teams_files" {
  variables {
    tools_preset = "teams-files"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,Team.ReadBasic.All,Channel.ReadBasic.All,Files.Read.All"
    error_message = "teams-files composed ${join(",", local.permissions)}"
  }

  assert {
    condition     = length(local.tools) == 8
    error_message = "teams-files resolved ${length(local.tools)} tools: ${join(",", local.tools)}"
  }

  assert {
    condition     = local.admin_consent == ["Files.Read.All"]
    error_message = "teams-files costs an administrator only for Files.Read.All, and this needs ${join(",", local.admin_consent)}"
  }
}

run "the_mock_covers_every_requestable_permission" {
  variables {
    tools_preset = "teams"
  }

  assert {
    condition = length(setsubtract(
      toset(local.requestable_permissions),
      toset(keys(data.azuread_service_principal.msgraph.oauth2_permission_scope_ids)),
    )) == 0
    error_message = "the azuread mock has no scope id for ${join(", ", sort(setsubtract(toset(local.requestable_permissions), toset(keys(data.azuread_service_principal.msgraph.oauth2_permission_scope_ids)))))} — every other run that names one fails with a bare `Invalid index` on main.tf, which does not say the mock is what is short."
  }
}

run "preset_outlook_read" {
  variables {
    tools_preset = "outlook-read"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,Mail.Read,Mail.Read.Shared,User.ReadBasic.All,People.Read"
    error_message = "outlook-read composed ${join(",", local.permissions)}"
  }
}

run "preset_outlook_mailbox" {
  variables {
    tools_preset = "outlook-mailbox"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,MailboxSettings.Read"
    error_message = "outlook-mailbox composed ${join(",", local.permissions)}"
  }

  assert {
    condition     = length(local.tools) == 4
    error_message = "outlook-mailbox resolved ${length(local.tools)} tools: ${join(",", local.tools)}"
  }
}

run "preset_outlook_write" {
  variables {
    tools_preset = "outlook-write"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,Mail.Read,Mail.Read.Shared,User.ReadBasic.All,People.Read,Mail.ReadWrite,Mail.ReadWrite.Shared"
    error_message = "outlook-write composed ${join(",", local.permissions)}"
  }
}

run "preset_outlook_delete" {
  variables {
    tools_preset = "outlook-delete"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,Mail.Read,Mail.Read.Shared,User.ReadBasic.All,People.Read,Mail.ReadWrite,Mail.ReadWrite.Shared"
    error_message = "outlook-delete composed ${join(",", local.permissions)}"
  }

  assert {
    condition     = length(local.tools) == 22
    error_message = "outlook-delete resolved ${length(local.tools)} tools: ${join(",", local.tools)}"
  }
}

run "preset_outlook_send" {
  variables {
    tools_preset = "outlook-send"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,Mail.Read,Mail.Read.Shared,User.ReadBasic.All,People.Read,Mail.ReadWrite,Mail.ReadWrite.Shared,Mail.Send,Mail.ReadBasic,Mail.Send.Shared"
    error_message = "outlook-send composed ${join(",", local.permissions)}"
  }
}

run "preset_outlook_automate" {
  variables {
    tools_preset = "outlook-automate"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,MailboxSettings.Read,MailboxSettings.ReadWrite"
    error_message = "outlook-automate composed ${join(",", local.permissions)}"
  }
}

run "preset_outlook_rules" {
  variables {
    tools_preset = "outlook-rules"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,MailboxSettings.Read,MailboxSettings.ReadWrite,Mail.ReadBasic"
    error_message = "outlook-rules composed ${join(",", local.permissions)}"
  }

  assert {
    condition     = length(local.tools) == 11
    error_message = "outlook-rules resolved ${length(local.tools)} tools: ${join(",", local.tools)}"
  }
}

run "preset_outlook_calendar" {
  variables {
    tools_preset = "outlook-calendar"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,Calendars.Read,Calendars.Read.Shared,Calendars.ReadBasic"
    error_message = "outlook-calendar composed ${join(",", local.permissions)}"
  }

  assert {
    condition     = length(local.tools) == 13
    error_message = "outlook-calendar resolved ${length(local.tools)} tools: ${join(",", local.tools)}"
  }
}

run "preset_outlook_calendar_write" {
  variables {
    tools_preset = "outlook-calendar-write"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,MailboxSettings.Read,Calendars.Read,Calendars.Read.Shared,Calendars.ReadBasic,Calendars.ReadWrite"
    error_message = "outlook-calendar-write composed ${join(",", local.permissions)}"
  }

  assert {
    condition     = length(local.tools) == 18
    error_message = "outlook-calendar-write resolved ${length(local.tools)} tools: ${join(",", local.tools)}"
  }
}

run "preset_outlook_calendar_manage" {
  variables {
    tools_preset = "outlook-calendar-manage"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,MailboxSettings.Read,Calendars.Read,Calendars.Read.Shared,Calendars.ReadBasic,Calendars.ReadWrite"
    error_message = "outlook-calendar-manage composed ${join(",", local.permissions)}"
  }

  assert {
    condition     = length(local.tools) == 23
    error_message = "outlook-calendar-manage resolved ${length(local.tools)} tools: ${join(",", local.tools)}"
  }

  assert {
    condition     = length(local.admin_consent) == 0
    error_message = "every delegated Calendars permission is AdminConsentRequired: No, and this needs ${join(",", local.admin_consent)}"
  }
}

run "preset_outlook_calendar_delegate" {
  variables {
    tools_preset = "outlook-calendar-delegate"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,MailboxSettings.Read,Calendars.Read,Calendars.Read.Shared,Calendars.ReadBasic,Calendars.ReadWrite,Calendars.ReadWrite.Shared"
    error_message = "outlook-calendar-delegate composed ${join(",", local.permissions)}"
  }

  assert {
    condition     = length(local.tools) == 19
    error_message = "outlook-calendar-delegate resolved ${length(local.tools)} tools: ${join(",", local.tools)}"
  }

  assert {
    condition     = length(local.admin_consent) == 0
    error_message = "every delegated Calendars permission is AdminConsentRequired: No, and this needs ${join(",", local.admin_consent)}"
  }
}

run "preset_outlook_calendar_rooms" {
  variables {
    tools_preset = "outlook-calendar-rooms"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,MailboxSettings.Read,Calendars.Read,Calendars.Read.Shared,Calendars.ReadBasic,Place.Read.All,Calendars.ReadWrite"
    error_message = "outlook-calendar-rooms composed ${join(",", local.permissions)}"
  }

  assert {
    condition     = length(local.tools) == 19
    error_message = "outlook-calendar-rooms resolved ${length(local.tools)} tools: ${join(",", local.tools)}"
  }

  assert {
    condition     = local.admin_consent == ["Place.Read.All"]
    error_message = "Microsoft marks the delegated Place.Read.All as AdminConsentRequired: Yes, and no Calendars permission needs an administrator; this composed ${join(",", local.admin_consent)}"
  }
}

run "preset_outlook_group_calendar" {
  variables {
    tools_preset = "outlook-group-calendar"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,Team.ReadBasic.All,Group.Read.All"
    error_message = "outlook-group-calendar composed ${join(",", local.permissions)}"
  }

  assert {
    condition     = length(local.tools) == 3
    error_message = "outlook-group-calendar resolved ${length(local.tools)} tools: ${join(",", local.tools)}"
  }

  assert {
    condition     = local.admin_consent == ["Group.Read.All"]
    error_message = "Microsoft marks the delegated Group.Read.All as AdminConsentRequired: Yes, and the group calendar view needs no other administrator permission; this composed ${join(",", local.admin_consent)}"
  }
}

run "preset_outlook_contacts" {
  variables {
    tools_preset = "outlook-contacts"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,Contacts.Read"
    error_message = "outlook-contacts composed ${join(",", local.permissions)}"
  }

  assert {
    condition     = length(local.tools) == 3
    error_message = "outlook-contacts resolved ${length(local.tools)} tools: ${join(",", local.tools)}"
  }

  assert {
    condition     = length(local.admin_consent) == 0
    error_message = "Microsoft marks the delegated Contacts.Read as AdminConsentRequired: No, and this composed ${join(",", local.admin_consent)}"
  }
}

run "preset_outlook_contacts_write" {
  variables {
    tools_preset = "outlook-contacts-write"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,Contacts.Read,Contacts.ReadWrite"
    error_message = "outlook-contacts-write composed ${join(",", local.permissions)}"
  }

  assert {
    condition     = length(local.tools) == 5
    error_message = "outlook-contacts-write resolved ${length(local.tools)} tools: ${join(",", local.tools)}"
  }

  assert {
    condition     = length(local.admin_consent) == 0
    error_message = "Microsoft marks the delegated Contacts.ReadWrite as AdminConsentRequired: No, and this composed ${join(",", local.admin_consent)}"
  }
}

run "preset_outlook_tasks" {
  variables {
    tools_preset = "outlook-tasks"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,Tasks.Read"
    error_message = "outlook-tasks composed ${join(",", local.permissions)}"
  }

  assert {
    condition     = length(local.tools) == 5
    error_message = "outlook-tasks resolved ${length(local.tools)} tools: ${join(",", local.tools)}"
  }

  assert {
    condition     = length(local.admin_consent) == 0
    error_message = "Microsoft marks the delegated Tasks.Read as AdminConsentRequired: No, and this composed ${join(",", local.admin_consent)}"
  }
}

run "preset_outlook_tasks_write" {
  variables {
    tools_preset = "outlook-tasks-write"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,Tasks.Read,Tasks.ReadWrite"
    error_message = "outlook-tasks-write composed ${join(",", local.permissions)}"
  }

  assert {
    condition     = length(local.tools) == 13
    error_message = "outlook-tasks-write resolved ${length(local.tools)} tools: ${join(",", local.tools)}"
  }

  assert {
    condition     = length(local.admin_consent) == 0
    error_message = "Microsoft marks the delegated Tasks.ReadWrite as AdminConsentRequired: No, and this composed ${join(",", local.admin_consent)}"
  }
}

run "preset_outlook_tasks_delete" {
  variables {
    tools_preset = "outlook-tasks-delete"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,Tasks.Read,Tasks.ReadWrite"
    error_message = "outlook-tasks-delete composed ${join(",", local.permissions)}"
  }

  assert {
    condition     = length(local.tools) == 18
    error_message = "outlook-tasks-delete resolved ${length(local.tools)} tools: ${join(",", local.tools)}"
  }

  assert {
    condition     = length(local.admin_consent) == 0
    error_message = "Microsoft marks the delegated Tasks.ReadWrite as AdminConsentRequired: No, and this composed ${join(",", local.admin_consent)}"
  }
}

run "preset_sharepoint_search" {
  variables {
    tools_preset = "sharepoint-search"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,Files.Read.All"
    error_message = "sharepoint-search composed ${join(",", local.permissions)}"
  }

  assert {
    condition     = local.admin_consent == ["Files.Read.All"]
    error_message = "the Microsoft Search API takes no permission below Files.Read.All for driveItem, and that one needs an administrator; this composed ${join(",", local.admin_consent)}"
  }
}

run "preset_sharepoint_read" {
  variables {
    tools_preset = "sharepoint-read"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,Files.Read.All"
    error_message = "sharepoint-read composed ${join(",", local.permissions)}"
  }

  assert {
    condition     = local.admin_consent == ["Files.Read.All"]
    error_message = "reading a file costs no permission beyond the one the search already needs; this composed ${join(",", local.admin_consent)}"
  }
}

run "preset_sharepoint_write" {
  variables {
    tools_preset = "sharepoint-write"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,Files.Read.All,Files.ReadWrite.All"
    error_message = "sharepoint-write composed ${join(",", local.permissions)}"
  }

  assert {
    condition     = local.admin_consent == ["Files.Read.All", "Files.ReadWrite.All"]
    error_message = "Files.ReadWrite.All needs an administrator, as Files.Read.All does. This preset composed ${join(",", local.admin_consent)}"
  }
}

run "preset_sharepoint_share" {
  variables {
    tools_preset = "sharepoint-share"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,Files.Read.All,Files.ReadWrite.All"
    error_message = "sharepoint-share composed ${join(",", local.permissions)}"
  }

  assert {
    condition     = local.admin_consent == ["Files.Read.All", "Files.ReadWrite.All"]
    error_message = "A sharing link and an invitation need no permission that sharepoint-write does not have. This preset composed ${join(",", local.admin_consent)}"
  }
}

run "preset_sharepoint_sites" {
  variables {
    tools_preset = "sharepoint-sites"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,Files.Read.All,Sites.Read.All"
    error_message = "sharepoint-sites composed ${join(",", local.permissions)}"
  }

  assert {
    condition     = local.admin_consent == ["Files.Read.All", "Sites.Read.All"]
    error_message = "Sites.Read.All needs an administrator, as Files.Read.All does. This preset composed ${join(",", local.admin_consent)}"
  }
}

run "preset_sharepoint_lists" {
  variables {
    tools_preset = "sharepoint-lists"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,Sites.Read.All"
    error_message = "sharepoint-lists composed ${join(",", local.permissions)}"
  }

  assert {
    condition     = local.admin_consent == ["Sites.Read.All"]
    error_message = "Sites.Read.All needs an administrator. This preset composed ${join(",", local.admin_consent)}"
  }
}

run "preset_sharepoint_lists_write" {
  variables {
    tools_preset = "sharepoint-lists-write"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,Sites.Read.All,Sites.ReadWrite.All"
    error_message = "sharepoint-lists-write composed ${join(",", local.permissions)}"
  }

  assert {
    condition     = local.admin_consent == ["Sites.Read.All", "Sites.ReadWrite.All"]
    error_message = "Sites.Read.All and Sites.ReadWrite.All need an administrator. This preset composed ${join(",", local.admin_consent)}"
  }
}

run "preset_sharepoint_lists_delete" {
  variables {
    tools_preset = "sharepoint-lists-delete"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,Sites.Read.All,Sites.ReadWrite.All"
    error_message = "sharepoint-lists-delete composed ${join(",", local.permissions)}"
  }

  assert {
    condition     = local.admin_consent == ["Sites.Read.All", "Sites.ReadWrite.All"]
    error_message = "Sites.Read.All and Sites.ReadWrite.All need an administrator. This preset composed ${join(",", local.admin_consent)}"
  }
}

run "preset_onenote_read" {
  variables {
    tools_preset = "onenote-read"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,Notes.Read,Notes.Read.All"
    error_message = "onenote-read composed ${join(",", local.permissions)}"
  }

  assert {
    condition     = local.admin_consent == []
    error_message = "every delegated Notes.* permission Microsoft publishes needs no administrator, so onenote-read asks for none; this composed ${join(",", local.admin_consent)}"
  }
}

run "preset_onenote_write" {
  variables {
    tools_preset = "onenote-write"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,Notes.Read,Notes.Create,Notes.ReadWrite,Notes.Read.All"
    error_message = "onenote-write composed ${join(",", local.permissions)}"
  }

  assert {
    condition     = local.admin_consent == []
    error_message = "every delegated Notes.* permission Microsoft publishes needs no administrator, so onenote-write asks for none even with three of them; this composed ${join(",", local.admin_consent)}"
  }
}

run "preset_onenote_delete" {
  variables {
    tools_preset = "onenote-delete"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,Notes.Read,Notes.Create,Notes.ReadWrite,Notes.Read.All"
    error_message = "onenote-delete composed ${join(",", local.permissions)}"
  }

  assert {
    condition     = local.admin_consent == []
    error_message = "every delegated Notes.* permission Microsoft publishes needs no administrator, so onenote-delete asks for none even with three of them; this composed ${join(",", local.admin_consent)}"
  }
}

run "the_order_is_the_registrys_and_never_the_callers" {
  variables {
    tools_enabled = ["teams_read_message", "teams_list_chats"]
  }

  assert {
    condition     = join(",", local.tools) == "get_me,teams_list_chats,teams_read_message"
    error_message = "caller order leaked into the tool list: ${join(",", local.tools)}"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,Chat.Read,ChannelMessage.Read.All"
    error_message = "caller order leaked into the scope list: ${join(",", local.permissions)}"
  }
}

run "get_me_joins_every_selection" {
  variables {
    tools_enabled = ["teams_list_my_teams"]
  }

  assert {
    condition     = join(",", local.tools) == "get_me,teams_list_my_teams"
    error_message = "ALWAYS_ON was not joined: ${join(",", local.tools)}"
  }

  assert {
    condition     = join(",", local.permissions) == "User.Read,Team.ReadBasic.All"
    error_message = "resolved ${join(",", local.permissions)}"
  }
}

run "naming_the_always_on_tool_explicitly_is_accepted" {
  variables {
    tools_enabled = ["get_me", "teams_list_chats"]
  }

  assert {
    condition     = join(",", local.tools) == "get_me,teams_list_chats"
    error_message = "resolved ${join(",", local.tools)}"
  }
}

run "the_registration_is_signable_in_through" {
  variables {
    tools_preset = "teams-chat"
  }

  assert {
    condition     = contains(local.redirect_uris, "https://office-365.mcp.qa.unique.app/auth/callback")
    error_message = "no callback URI was derived: ${join(", ", local.redirect_uris)}"
  }

  assert {
    condition     = local.api_scope == "api://99999999-9999-9999-9999-999999999999/access_as_user"
    error_message = "the API scope is ${local.api_scope}"
  }

  assert {
    condition     = azuread_application_identifier_uri.api.identifier_uri == "api://99999999-9999-9999-9999-999999999999"
    error_message = "the Application ID URI is ${azuread_application_identifier_uri.api.identifier_uri}"
  }

  assert {
    condition     = one(azuread_application.office_365_mcp.api).requested_access_token_version == 2
    error_message = "a v1 access token carries the sts.windows.net issuer, which this service's issuer check rejects for one tenant and for every tenant alike"
  }
}

run "a_trailing_slash_does_not_produce_a_double_slash" {
  variables {
    tools_preset = "teams-chat"
    confidential_clients = {
      unique-qa = {
        public_base_url = "https://office-365.mcp.qa.unique.app/"
        client_secret = {
          key_vault_id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-identity-001/providers/Microsoft.KeyVault/vaults/kv-uq-identity-001"
          end_date     = "2030-01-01T00:00:00Z"
        }
      }
    }
  }

  assert {
    condition     = contains(local.redirect_uris, "https://office-365.mcp.qa.unique.app/auth/callback")
    error_message = "Entra matches a redirect URI byte-for-byte, and this registered ${join(", ", local.redirect_uris)}"
  }
}

run "a_customer_tenant_can_own_its_own_consent" {
  variables {
    tools_preset                    = "teams-chat"
    service_principal_configuration = null
  }

  assert {
    condition     = length(azuread_service_principal.office_365_mcp) == 0
    error_message = "service_principal_configuration = null must skip the service principal and its tenant-wide grant"
  }

  assert {
    condition     = length(azuread_service_principal_delegated_permission_grant.office_365_mcp_graph) == 0
    error_message = "the AllPrincipals grant was created for a tenant that manages its own consent"
  }
}

run "neither_selection_is_refused" {
  command         = plan
  expect_failures = [var.tools_enabled]
}

run "both_selections_are_refused" {
  command = plan

  variables {
    tools_preset  = "teams"
    tools_enabled = ["teams_list_chats"]
  }

  expect_failures = [var.tools_enabled]
}

run "an_empty_selection_is_refused" {
  command = plan

  variables {
    tools_enabled = []
  }

  expect_failures = [var.tools_enabled]
}

run "an_unknown_tool_is_refused" {
  command = plan

  variables {
    tools_enabled = ["teams_list_chats", "read_transcripts"]
  }

  expect_failures = [var.tools_enabled]
}

run "the_comma_separated_env_var_form_is_refused" {
  command = plan

  variables {
    tools_enabled = ["teams_list_chats,teams_read_message"]
  }

  expect_failures = [var.tools_enabled]
}

run "an_unknown_preset_is_refused" {
  command = plan

  variables {
    tools_preset = "outlook"
  }

  expect_failures = [var.tools_preset]
}

run "one_unknown_preset_in_a_list_is_refused" {
  command = plan

  variables {
    tools_preset = "teams-chat,outlook"
  }

  expect_failures = [var.tools_preset]
}

run "an_empty_preset_in_a_list_is_refused" {
  command = plan

  variables {
    tools_preset = "teams-chat,"
  }

  expect_failures = [var.tools_preset]
}

run "a_public_base_url_with_a_path_is_refused" {
  command = plan

  variables {
    tools_preset = "teams-chat"
    confidential_clients = {
      unique-qa = {
        public_base_url = "https://office-365.mcp.qa.unique.app/office-365"
        client_secret = {
          key_vault_id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-identity-001/providers/Microsoft.KeyVault/vaults/kv-uq-identity-001"
          end_date     = "2030-01-01T00:00:00Z"
        }
      }
    }
  }

  expect_failures = [var.confidential_clients]
}

run "a_key_vault_name_instead_of_its_resource_id_is_refused" {
  command = plan

  variables {
    tools_preset = "teams-chat"
    confidential_clients = {
      unique-qa = {
        public_base_url = "https://office-365.mcp.qa.unique.app"
        client_secret = {
          key_vault_id = "kv-uq-identity-001"
          end_date     = "2030-01-01T00:00:00Z"
        }
      }
    }
  }

  expect_failures = [var.confidential_clients]
}

run "an_empty_confidential_clients_map_is_refused" {
  command = plan

  variables {
    tools_preset         = "teams-chat"
    confidential_clients = {}
  }

  expect_failures = [var.confidential_clients]
}

run "an_api_scope_id_that_is_not_a_uuid_is_refused" {
  command = plan

  variables {
    tools_preset = "teams-chat"
    api_scope_id = "access-as-user"
  }

  expect_failures = [var.api_scope_id]
}

run "a_secret_name_prefix_in_the_wrong_charset_is_refused" {
  command = plan

  variables {
    tools_preset       = "teams-chat"
    secret_name_prefix = "Office_365_MCP"
  }

  expect_failures = [var.secret_name_prefix]
}

run "a_secret_name_prefix_naming_another_service_is_refused" {
  command = plan

  variables {
    tools_preset       = "teams-chat"
    secret_name_prefix = "teams-mcp"
  }

  expect_failures = [var.secret_name_prefix]
}

run "two_clients_on_one_base_url_are_refused" {
  command = plan

  variables {
    tools_preset = "teams-chat"
    confidential_clients = {
      one = {
        public_base_url = "https://office-365.mcp.qa.unique.app"
        client_secret = {
          key_vault_id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.KeyVault/vaults/kv"
          end_date     = "2027-11-14T10:00:00Z"
        }
      }
      two = {
        public_base_url = "https://office-365.mcp.qa.unique.app/"
        client_secret = {
          key_vault_id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.KeyVault/vaults/kv"
          end_date     = "2027-11-14T10:00:00Z"
        }
      }
    }
  }

  expect_failures = [var.confidential_clients]
}

run "a_composed_secret_name_over_127_characters_is_refused" {
  command = plan

  variables {
    tools_preset = "teams-chat"
    confidential_clients = {
      unique-qa-in-an-environment-whose-name-is-long-enough-to-push-the-composed-secret-name-past-the-limit = {
        public_base_url = "https://office-365.mcp.qa.unique.app"
        client_secret = {
          key_vault_id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-identity-001/providers/Microsoft.KeyVault/vaults/kv-uq-identity-001"
          end_date     = "2030-01-01T00:00:00Z"
        }
      }
    }
  }

  expect_failures = [var.secret_name_prefix]
}

run "registrations_may_share_a_display_name" {
  variables {
    tools_preset = "teams-chat"
  }

  assert {
    condition     = azuread_application.office_365_mcp.prevent_duplicate_names != true
    error_message = "a second registration with the same display name must not be refused"
  }
}

run "a_blank_display_name_is_refused" {
  command = plan

  variables {
    tools_preset = "teams-chat"
    display_name = " "
  }

  expect_failures = [var.display_name]
}

run "an_end_date_that_is_not_rfc3339_is_refused" {
  command = plan

  variables {
    tools_preset = "teams-chat"
    confidential_clients = {
      unique-qa = {
        public_base_url = "https://office-365.mcp.qa.unique.app"
        client_secret = {
          key_vault_id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-identity-001/providers/Microsoft.KeyVault/vaults/kv-uq-identity-001"
          end_date     = "2030-01-01"
        }
      }
    }
  }

  expect_failures = [var.confidential_clients]
}

run "an_unsupported_sign_in_audience_is_refused" {
  command = plan

  variables {
    tools_preset     = "teams-chat"
    sign_in_audience = "AzureADandPersonalMicrosoftAccount"
  }

  expect_failures = [var.sign_in_audience]
}

run "the_overlay_gets_the_tools_as_a_list" {
  variables {
    tools_preset = "teams-chat"
  }

  assert {
    condition     = output.deployment_env["unique-qa"].mcpConfig.tools.enabled == local.tools
    error_message = "the overlay carries ${jsonencode(output.deployment_env["unique-qa"].mcpConfig.tools.enabled)} as its tools, not the list of tool names that the registration resolved"
  }
}

run "a_single_tenant_registration_emits_a_tenant_id" {
  variables {
    tools_preset = "teams-chat"
  }

  assert {
    condition     = output.deployment_env["unique-qa"].mcpConfig.entra.tenantId != null
    error_message = "the overlay for a single-tenant registration carries no tenant id"
  }
}

run "a_multi_tenant_registration_emits_the_organizations_authority" {
  variables {
    tools_preset     = "teams-chat"
    sign_in_audience = "AzureADMultipleOrgs"
  }

  assert {
    condition     = output.deployment_env["unique-qa"].mcpConfig.entra.tenantId == "organizations"
    error_message = "the customer-tenant overlay carries ${coalesce(output.deployment_env["unique-qa"].mcpConfig.entra.tenantId, "null")} as its tenant id, not the organizations authority the pod validates every tenant's tokens under"
  }
}

run "a_list_with_an_unknown_preset_is_refused" {
  command = plan

  variables {
    tools_preset = ["teams-chat", "outlook"]
  }

  expect_failures = [var.tools_preset]
}

run "an_empty_list_of_presets_is_refused" {
  command = plan

  variables {
    tools_preset = []
  }

  expect_failures = [var.tools_preset]
}

run "a_comma_separated_string_inside_a_list_is_refused" {
  command = plan

  variables {
    tools_preset = ["teams-chat,outlook-read"]
  }

  expect_failures = [var.tools_preset]
}

run "a_list_of_presets_and_tools_enabled_are_refused_together" {
  command = plan

  variables {
    tools_preset  = ["teams-chat"]
    tools_enabled = ["teams_list_chats"]
  }

  expect_failures = [var.tools_enabled]
}
