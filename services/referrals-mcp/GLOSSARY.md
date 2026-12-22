# Referrals MCP

Researches the referral network around a person through a Unique space, running each research as
one of a pool of Unique users.

## Language

**Pool user**:
One of the Unique users the MCP runs research as. Unique runs all of one user's chats in a single
sandbox pod.
_Avoid_: Service user, worker

**Job**:
One research request the MCP carries out for a client, from its **Lease** to the deletion of its
chat. Its id is what the client follows it by.
_Avoid_: Task (the client's background call, which may wrap a job)

**Run**:
The space working on one question in a chat, from the question being asked until its answer is
final or the space stops.

**Lease**:
A **Pool user**'s place for one **Run**, held from when it is reserved until the **Run** ends. Only
leases count toward the caps.
_Avoid_: Lock, slot

**Person id**:
A `cw-…` client id or `nc-…` candidate id a **Run**'s answer gives, to name a person by in a
later request. The space keeps it in the files of the **Pool user** that ran it, so every later
**Job** about that person leases that user.
_Avoid_: Client id (for both kinds)

**Credits**:
What a client prepays and each priced tool call uses up. An account of them belongs to one OAuth
client.
_Avoid_: Tokens (OAuth's), balance (for the unit)

**Top-up**:
One purchase of **Credits** through Stripe, by the client or automatically from its saved card.
_Avoid_: Recharge (outside the code), refill

**Chat record**:
The note of a chat the MCP opened as a **Pool user**, kept until the MCP deletes that chat.
Deleting a chat needs no **Lease**.
_Avoid_: Lease (for a chat whose run has ended)
