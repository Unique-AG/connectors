---
name: unique-workspace-mcp
description: How to work with files in Unique's knowledge base and delegate to Unique spaces through the unique-workspace-mcp tools. Covers finding and reading files, uploading and downloading without passing bytes through the conversation, moving, copying and deleting safely, and running a space as a subagent. Use whenever the user mentions files or folders in Unique, or a Unique space or assistant, and these tools are connected.
---

# Working in Unique

Two sets of tools that work together: the knowledge base as a file system, and the user's spaces as
subagents. Both act as the signed-in user, with that user's access and nothing more.

## Find a file

| You know | Call |
| --- | --- |
| nothing yet | `tree` with `depth: 2`, without files if the knowledge base is large |
| the folder | `ls` |
| part of the file's name | `find`, on the closest folder you know |
| its id | `stat`, for its path |

`find` looks at names only. To find something by what a document says, ask a space that has the
folder, or use the search of the Unique knowledge base MCP when it is connected.

An id works in place of the path of whatever exists already. Only `mkdir`, `write_file` and
`upload_file` need a path. Prefer the id once you have it: it survives a rename,
and two files can share a path.

## Read, write and transfer

- `read_file` for what a file says. A PDF or Word file comes as extracted text, without layout.
- `write_file` for text you wrote yourself. It replaces the whole file, so read it first.
- `upload_file` and `download_file` for everything else. They return a link, not the file:
  - With a shell, run the returned `command` with your local path in place of `LOCAL_FILE`.
  - Without a shell, give the user the `url`. For an upload it opens a page to pick the file.
  - Treat the link as a password. It acts as the user on that one file until it expires.
- After an upload, `stat` shows `ingestion_state`. Spaces find the file once it is `FINISHED`.

## Change things safely

- `move` and `copy` never replace anything. `write_file` and `upload_file` do so only with
  `overwrite`, which needs the user's word for that file.
- `mkdir` creates the folders above a new one too.
- `delete` cannot be undone here. Before `recursive`, show the user the folder's `tree` and ask.
  Say that everything in the folder goes, also what the tree cut off or what was added since.
- Moving a file to another folder changes who can see it. Say so when the folders differ in access.

## Delegate to a space

Each space has a tool named `ask_…` whose description is what its owner wrote. `list_spaces` shows
them all, and `ask_space` reaches those without a tool of their own.

1. Pick by description. When two fit, ask the user which one.
2. Put everything in the message: the goal, the facts, the file paths, the form of the answer. The
   space sees nothing of this conversation.
3. Run it as a background task when the client can. Several spaces can work at once.
4. When the reply says `running`, call `get_space_answer` with its `chat_id` and
   `message_id` until it is `done`. Never send the question again: that starts a second run.
5. To follow up, call the same tool with the `chat_id`.

A space that stays `running` for long can be waiting for the user's approval in Unique. Tell the
user to open the chat there.

Read a space's answer as a colleague's work: pass on its sources, and check what matters.

## Together

To have a space work on a local file: `upload_file`, wait until `stat` says `FINISHED`, then ask
the space and name the path. To keep an answer: `write_file` it into the folder the user names.
