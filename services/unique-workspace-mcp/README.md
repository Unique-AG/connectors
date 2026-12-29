# unique-workspace-mcp

An MCP server that gives an AI client four things from Unique, as the signed-in user:

- **The knowledge base, searchable and as a file system.** `search` finds passages by meaning and
  by words, in everything or below one folder. Around it are `ls`, `tree`, `find`, `stat`, `read_file`,
  `write_file`, `mkdir`, `move`, `copy`, `delete`, `upload_file`, `download_file`, `list_versions` and
  `restore_version`. `whoami` tells the client where it is: the user's home folder, the top folders
  and the spaces.
- **Every space the user can open as a subagent.** Each space is a tool of its own, `ask_…`,
  described by the space's own description. `list_spaces` and `ask_space` reach the rest, and
  `get_space_answer` picks up an answer that took longer than a call.
- **Scheduled tasks:** a prompt a space gets at set times. `list_scheduled_tasks`,
  `create_scheduled_task`, `update_scheduled_task`, which also pauses, and `delete_scheduled_task`.
- **What Unique remembers about the user**, while memory is switched on: `read_memory` and
  `write_memory`.

It also ships skills that tell the client how to use them: `unique-search`, `unique-files`,
`unique-spaces`, `unique-schedules`, `unique-memory` and the overview `unique-workspace-mcp`. They are served as `skill://<name>/SKILL.md`,
and by the tool `read_skill` for a client that does not load skills itself.

This is an experiment that runs only in the Azure LAB subscription. It has no Helm chart and no
releases. `kb-mcp` stays the production server for the knowledge base: it is read-only and has the
admin limits this one lacks. Whether the overlap in `search` and `read_file` stays is to be decided
before this service leaves the lab.

## Who it acts for

Users sign in with Zitadel. Each call to Unique carries the user id and company id of the token, so
Unique applies that user's own permissions. The server holds no access of its own and is
tied to no company: one deployment serves every company of the environment whose Zitadel and
unique-api it is configured with. It calls unique-api inside the cluster, not the public API.

## Spaces

The list of tools is built per user when the client asks for it: pinned spaces first, then the last
used, up to `SPACES_MAX_TOOLS`. Drafts are left out. A call to `ask_…` becomes a call to the one
`ask_space` tool.

A client that supports the tasks extension (`io.modelcontextprotocol/tasks`) gets a background task
with progress, and cancelling it asks Unique to stop the space. The task id names the
chat and message in Unique, and every check reads them there, so any replica can answer and a restart
loses nothing. Any other client waits up to
`SPACES_WAIT_SECONDS`, then gets a `chat_id` and `message_id` for `get_space_answer`.

A space that needs the user's approval waits for it in Unique. `SPACES_AUTO_APPROVE=true` turns
that off.

## Search

`search` asks Unique for the same combined search as `kb-mcp`, but takes a path where `kb-mcp` takes
folder ids. Files uploaded to a chat are left out. With `UPSTREAM_APP_URL`, each passage links to its
file in Unique. It has no counterpart to `kb-mcp`'s `content_metadata`, which lists the fields a
`metadata_filter` can use.

## Scheduled tasks

Unique saves a task even when it will never run: with the company's feature flag off, or in a space
the user cannot open. The tools check both first. The flag needs `UPSTREAM_FEATURE_FLAGS_URL`;
without it, tasks can be saved and say that their company's flag is unknown.

## Memory

A company can switch memory off with a feature flag, and a user in their settings. unique-api
enforces neither and creates a profile on the first read, so this server checks both before every
call. It asks the two services Unique's web app asks, set with `UPSTREAM_USER_SETTINGS_URL` and
`UPSTREAM_FEATURE_FLAGS_URL`. Without both, or when one does not answer, memory is left alone.

Unique's chat also has a switch per space. It does not apply here, because no space is involved.

## Uploads and downloads

MCP has no released standard for moving files. `upload_file` and `download_file` return a link to
this server, `/files/<key>`, and the bytes stream through it to or from Unique. The link opens a
small upload page in a browser and works with `curl` in a shell.

The key is random and says nothing about the user or the file. What the link is for, with the user's
sign-in, waits in Postgres, sealed so that it takes both the key and `TRANSFER_LINK_SECRET` to read
it. The first transfer uses the link up, also when it fails, and unused it expires after
`TRANSFER_LINK_TTL_SECONDS`, 75 minutes, the longest wait
[Claude's rules for file transfers](https://claude.com/docs/connectors/building/files) ask for.
Until then, whoever has the link can use it. With `UPSTREAM_SEND_ACCESS_TOKEN`, a link also ends
when the sign-in it was made with does.

## Limits

- Unique has no copy, so `copy` reads and stores each file again, at most 200 files and
  folders per call, and at most 100 of either directly in one folder.
- Unique cannot move a folder to the root, and files cannot be stored there.
- A failed upload leaves an unfinished file without content. Sending it again with `overwrite`
  completes it. It is not deleted, because another upload of the same name may be using it.
- Only files stored with versioning have earlier versions. Uploads through this server turn it on.

## Replicas

Every request can go to any replica: sign-ins and transfer links are in Postgres, task ids
carry their own state, and chats and answers are in Unique. Two things are per replica: the list of a
user's spaces, kept for `SPACES_CACHE_SECONDS`, and the rate limit, so N replicas allow N times the
calls.

## Outside the cluster

With `UPSTREAM_SEND_ACCESS_TOKEN=true` and the gateway as `UPSTREAM_API_URL`, each call carries the
signed-in user's own access token, and the gateway tells Unique who it is. The Zitadel application
must issue its access tokens as JWT. `deploy/deploy-lab.sh` runs the service this way in the Azure
LAB subscription, for demos against QA.

## Run it locally

```bash
uv sync
cp .env.example .env   # set ZITADEL_*, UPSTREAM_API_URL, TRANSFER_LINK_SECRET and DATABASE_URL
uv run alembic upgrade head
uv run unique-workspace-mcp
```

It serves on `http://127.0.0.1:8000/mcp`. `uv run poe ci` runs every check.
