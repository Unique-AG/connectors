---
name: unique-workspace-mcp
description: What the unique-workspace-mcp tools can do and which one to start with. The user's Unique knowledge base as a file system that can be searched, and their Unique spaces as subagents. Use whenever the user mentions documents, files, folders, knowledge, spaces or assistants in Unique and these tools are connected.
---

# Working in Unique

Every tool acts as the signed-in user, with that user's access and nothing more.

| The user wants | Start with | Read more |
| --- | --- | --- |
| an answer from documents | `search` | skill `unique-search` |
| to see which files and folders there are | `ls`, `tree`, `find` | skill `unique-files` |
| to read, write, move or delete files | `read_file`, `write_file`, `upload_file` | skill `unique-files` |
| a job done by one of their assistants | the space's `ask_…` tool | skill `unique-spaces` |

`read_skill` returns each of these skills. Read the one for the job before its first call.

Paths start at the root: `/Finance/Reports/q3.pdf`. Every tool that takes the path of something that
exists also takes its id, `scope_…` for a folder and `cont_…` for a file.

## Search or a space

- `search` returns passages and you write the answer. Take it for facts, quotes and comparisons.
- A space runs its owner's own instructions, tools and data. Take it when its description covers
  the job, or when the user names it. It is slower and costs more.

## Together

- **Answer from documents:** `search`, then `read_file` for the files that matter, then cite them.
- **Have a space work on a local file:** `upload_file`, wait until `stat` says `FINISHED`, then ask
  the space and name the path.
- **Keep a result:** `write_file` it into the folder the user names.
