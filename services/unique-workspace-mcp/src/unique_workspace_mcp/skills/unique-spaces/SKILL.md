---
name: unique-spaces
description: How to delegate work to Unique spaces, the user's configured assistants, through the ask_… tools of unique-workspace-mcp. Covers choosing a space, briefing it, running several at once, picking up late answers and following up. Use when the user names a Unique space or assistant, or when a space's description fits the task better than doing it yourself.
---

# Delegate to a space

Each space has a tool named `ask_…` whose description is what its owner wrote. `list_spaces` shows
them all, and `ask_space` reaches those without a tool of their own.

1. **Pick by description.** When two fit, ask the user which one.
2. **Put everything in the message:** the goal, the facts, the file paths, the form of the answer.
   The space sees nothing of this conversation.
3. **Run it as a background task** when the client can. Several spaces can work at once.
4. **Wait, never repeat.** When the reply says `running`, call `get_space_answer` with its `chat_id`
   and `message_id` until it is `done`. Sending the question again starts a second run.
5. **Follow up in the same chat:** call the same tool with the `chat_id`. Leave it out for a new
   topic.

A space that stays `running` for long can be waiting for the user's approval in Unique. Tell the
user to open the chat there.

## A good message

> Compare the notice periods in `/Legal/Contracts/acme.pdf` and `/Legal/Contracts/globex.pdf`.
> Both are supplier contracts under Swiss law. Answer with a table: party, period, page.

## Use the answer

Read it as a colleague's work: check what matters, with `search` or `read_file` where you can. Keep
its sources and pass them on. Add nothing it did not say. If the space failed or was stopped, say
so instead of answering in its place.
