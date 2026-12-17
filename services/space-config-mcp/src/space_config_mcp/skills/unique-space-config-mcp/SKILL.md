---
name: unique-space-config-mcp
description: How to change a Unique AI space safely with the space-config MCP tools. Covers reading before writing, what each write asks the user, how to preview and undo a change with snapshots and diff_snapshot, what a revert does not restore, and how to put an app you built in the space's side panel. Use whenever you read or change the configuration of the space you are chatting in, or show a page beside the chat, and the space-config tools are connected.
---

# Changing a Unique AI space

These tools configure **the space the chat is in**, as the user who is chatting. They cannot
create or delete spaces, and they cannot reach another one (Magic Table's `target_space_id` is
the one exception). Each tool documents its own parameters, so this page is the order to call
them in and what to expect.

## Read first, then write

Read the thing before you change it, so the change names real values rather than guesses.

| To change | Read with | Write with |
| --- | --- | --- |
| Name, instructions, model, alert, pinning, upload, `settings`, preset prompts, attached MCP servers | `get_space`, `list_language_models`, `list_mcp_servers` | `update_space` |
| The Conduct agent | `get_conduct_config` | `update_conduct_config` |
| Translator, Magic Table | `get_translator_config`, `get_magic_table_config` | `update_translator_config`, `update_magic_table_config` |
| Any other module | `list_modules`, `get_module` | `update_module_config` |
| Who can use the space | `get_space_access` | `add_space_access`, `delete_space_access` |
| The page beside the chat | `get_side_panel` | `set_side_panel` |

`update_space` merges the `settings` keys you pass into the ones already there.
`update_module_config` merges `config_patch` into the module's configuration, so send only the
keys you mean to change.

## The user is asked before most writes

Nine tools ask the user to approve first: `update_space`, `update_conduct_config`,
`update_module_config`, `add_space_access`, `delete_space_access`, `set_side_panel`,
`revert_space`, `import_space_config` and `delete_snapshots`. The user sees the question, not
your reasoning, so make the arguments say what you mean: the real values, never placeholders.

- **Declined means stop.** Nothing changed. Do not call again with the same arguments, and do
  not rephrase the call to get past the question. Ask the user what they want instead.
- **A client that cannot show the question is refused.** The tool says so. Tell the user; do not
  look for another route to the same change.
- A call that would change nothing, such as `set_side_panel` for the file already shown,
  writes nothing and asks nothing.

## Every write takes a snapshot first

Before it writes, a tool saves the current configuration, so the change can be undone. Where no
snapshot folder is configured, the write goes ahead with no snapshot. `snapshot_space` makes one
on demand, which is worth doing before a series of related changes.

Check `persisted` in a snapshot result. **`persisted: false` means that snapshot cannot be
restored.** Say so to the user instead of calling the change reversible.

## Preview, then undo

1. `list_snapshots` lists them, newest first, with a label and a time.
2. `diff_snapshot` shows what differs between a snapshot and the space now, field by field. It
   changes nothing. Read it before `revert_space`, and after a change to see what it really did.
3. `revert_space` puts the snapshot back. It takes a snapshot of the current state first, so a
   revert can itself be reverted.

Every difference carries `restored_by_revert`. **A revert does not restore** access
(`assistantAccess`), scope rules, a module that was added or removed, or the removal of an MCP
server attached since (`assistantMcpServers`): it switches the servers the snapshot lists on or
off as they were and attaches them again, but leaves the others. If `diff_snapshot` shows one of
those and the user wants it back, a revert will not do it: use the write tool for it.

A revert or import leaves out an MCP server or tool the company no longer has, and a server
restricted to other spaces. It names each in `mcp_servers_skipped`. It also leaves out a module the
space does not have, or has twice under one name, and names it in `modules_skipped`. Read both and
tell the user. A revert sets a module by its id and an import by its name. An alert or
explanation the snapshot has unset is cleared again.

`export_space_config` and `import_space_config` move a configuration as JSON. Read what you
export before you import it, and expect the same limits: access and scope rules are not imported.

Both check every module configuration before they write anything, so a malformed one changes
nothing. A write can still fail halfway, since the platform has no transaction. The error then
says what was written, what was not, and the snapshot to revert to: do not retry blindly, read it
and tell the user.

`delete_snapshots` removes every snapshot and version of the space, which is all the undo
history there is. Call it only when the user asks for exactly that.

## Show an app you built in the side panel

The side panel is a page every user of the space sees beside the chat. It shows one HTML file
from the knowledge base. A single self-contained `.html` file works, up to 7 MiB.

1. Build the page. Put the HTML, and the source it came from, in the knowledge base with
   `unique-cli upload`. It prints `Uploaded: <name> (cont_…) to <folder>`: keep that content ID.
2. `set_side_panel(content_id="cont_…")`. The user is asked, since every user of the space sees
   the new page. If `get_side_panel` showed a `file_path`, pass `clear_file_path=true`: the chat
   tries `filePath` before `contentId`.
3. Users see it after a reload.

**Updating the page needs no second call.** Upload the same file name to the same folder again.
That adds a version under the same content ID, and the panel follows the latest one. Call
`set_side_panel` again only to switch to a different file.

To go back: `get_side_panel` lists the file's older versions. `unique-cli restore-version
<version_id>` makes one the latest again and keeps the content ID, so the panel needs no change.
To show a different page altogether, call `set_side_panel` with that file's content ID.

If the panel does not open the page, call `get_side_panel` first: its `warnings` say what stops
it, such as a file that cannot be read or a `filePath` that wins over `contentId`. One cause is
reported but not yet confirmed for the panel: `unique-cli upload` ingests the file as a
document, and a page with little readable text, such as one that draws itself with script, can
end the ingestion as `FAILED_TOO_LESS_CONTENT` and then cannot be downloaded. If that is what
you see on the file in the knowledge base, tell the user instead of re-uploading it unchanged.

## Habits

- Treat a warning in a result as something to tell the user, not to skip.
- After a change, read it back (`get_space`, `get_module`, `get_side_panel`) and report what is
  now set, not what you asked for.
- One change per call when the user will be asked: a question about three changes at once is
  hard to answer yes or no to.
