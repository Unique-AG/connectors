# Plan 2 (hypothetical): a Swiss wealth graph behind Remy

Status: **hypothetical, for discussion.** This belongs to the wealth graph project, not to this
repository. Nothing in public-sources-mcp is built on it: `map_referrals`
([`referral-plan.md`](referral-plan.md)) works without it. The graph only makes Remy's answers
better, behind the scenes. The HTML explainer [`referral-plan.html`](referral-plan.html) shows
both plans.

Naming: the monorepo already uses "wealth graph" for Casey's per-client source-of-wealth graph,
which is built from an RM narrative (`WEALTH_GRAPH_EXTRACTION`, `remy-sow-narrative-graph`). The
graph in this plan is a different thing: a shared graph of people, companies and roles. The
project should pick a name that cannot be confused with that one.

## The goal, end to end

1. **Connect.** Someone working in Claude adds Unique's MCP as a connector, with the same
   OAuth sign-in as today.
2. **Ask.** "Who could introduce me to Anna Keller in Zurich?" Claude calls `map_referrals`.
3. **Pick.** If the name fits several people, the user picks the one they mean (plan 1).
4. **Research, behind the scenes.** Remy researches that person. It first reads the
   **Swiss wealth graph**:
   - which companies, boards and foundations the person sits on, and since when;
   - who sat there with them;
   - which liquidity events are on record.

   Then it uses **web search** to add press, events and other public context, and to check
   what the graph says.
5. **Rank.** Remy ranks the people **most likely to know the person well enough to introduce
   you**. For each one it shows:
   - the connection path ("both on the board of Alpenrand Logistics, 2016–2022");
   - why now;
   - where the facts come from.
6. **Follow up.** The tool's result suggests the next step, and Claude offers it: *"Shall I
   draft an email to Marco Steiner asking for an introduction?"* Claude writes the draft. If the
   user has an email connector, such as our Outlook MCP, it can save the draft there. **It is
   only ever a draft:** nothing is sent without the user.

The MCP side does not change for this. `map_referrals` returns the same graph and list. Each
reason can now name its source as "register" (from the wealth graph) or "web".

## Why a graph, and why Switzerland first

- **Remy maps networks from the web today.** It does this one page at a time: Moneyhouse,
  business-monitor.ch, press, LinkedIn snippets. A run takes 20–50 minutes. Board and signatory
  overlaps are rebuilt from scratch every time, and two runs can disagree.
- **Swiss company data is public and structured.** The commercial register publishes every
  appointment and departure of board members and signatories in the Swiss Official Gazette of
  Commerce (SOGC/SHAB), with dates. Companies have a public id, the UID (`CHE-…`). That is
  enough for a dated graph of who sat on which board with whom.
- **What the graph gives Remy:**
  - **Faster runs:** the network is seeded in seconds and not discovered page by page.
  - **Better disambiguation:** candidates carry a stable graph id. A user's pick in plan 1 then
    becomes a person id that Remy can drill down on, which today it cannot.
  - **Warmth based on evidence:** "seven years on the same board" is a stronger link than
    "named on the same page".

## What the graph holds

| Kind | Examples | Comes from |
|---|---|---|
| **Person** | name, place of origin, residence (municipality), roles over time | SOGC entries |
| **Organisation** | company, foundation, association; UID, legal form, seat, capital, status | SOGC, Zefix, UID register |
| **Role** (edge, dated) | board member, chair, managing director, signatory, founder, liquidator | SOGC mutations |
| **Derived link** (edge, dated) | sat on the same board (overlap in years), co-founded, succeeded | computed from roles |
| **Event** | founding, capital increase, merger, liquidation, sale reported in press | SOGC, press via web search |
| **Wealth signal** | founder or major role at an exited company, published rich-list entry | events, licensed lists (if allowed) |
| **Source** | publication id, date, verbatim excerpt, URL | every fact carries one |

**Rules:**

- **Every fact is grounded.** It carries a source, a date and a verbatim excerpt, the same
  rule as Casey's narrative graph.
- **Nothing is inferred as fact.** Family ties come only from explicit public statements.
- **Excluded at the start:** tax registers, land registers, private social profiles and any
  source the legal review does not clear.

## How Remy uses it (monorepo, behind the scenes)

1. **Graph access for Remy.** A read-only service with a `wealth-graph` skill and CLI, used the
   way Remy uses `unique-cli web-search` today. It offers four operations:
   - `resolve(name, location)` → candidates with graph ids. This is also usable by plan 1's
     identify step.
   - `profile(person_id)` → the person's roles, events and wealth signals, with sources.
   - `neighbourhood(person_id, depth ≤ 2, since)` → the connected people, each with a path and
     its strength.
   - `paths(a, b)` → how two people are connected.
2. **A `graph` job first in `referral-run`.** It runs before `career`. It seeds the people list
   from `neighbourhood`, and the web jobs (deal, school, peers, person) then enrich and check it.
   A person seen in both the graph and the web counts as confirmed.
3. **Ranking.**
   - `warmth` gains connection strength: the path type, years of overlap, how recent it is, and
     the number of shared contexts.
   - `wealth` and `trigger` gain the graph's events.
   - The map's `why` texts name the path.
4. **Sources.** Graph facts appear in `leads.json` and the map as sources with
   `type: "register"`, beside web sources.
5. **No trace still holds.** Graph calls are reads. The graph service logs no query subjects,
   only tenant, operation and request id, so plan 1's no-trace mode holds with the graph too.
6. **Follow-up email.** `map_referrals` adds to its result a `next_step`: "Offer to draft an
   introduction email to the top-ranked person; never send it". The MCP App gets a
   "Draft intro email" button on each person, which asks the host to put that request into the
   chat (the MCP Apps `ui/message` request, if the host supports it).

## Plan: build the Swiss wealth graph

### W0. Legal and data protection (blocks everything)

- **Assessment under the revised Swiss FADP:** profiling (possibly high-risk profiling),
  purpose, the duty to inform, data subject rights (access, correction, objection), retention,
  and a DPIA.
- **Terms and licence of each source:** SOGC, Zefix, UID register, rich lists, and the
  commercial aggregators Remy reads today (Moneyhouse, business-monitor.ch).
- **Customer side:** whether banks may use it for referrals, and any outsourcing rules for the
  banks that use it.
- **Who may query it:** per tenant, logged without subjects.

### W1. Sources and ingestion

- **SOGC commercial register publications:**
  - backfill as far back as the source offers;
  - then a daily feed;
  - in German, French and Italian.
- **Zefix and the UID register:** company master data and status.
- **Foundation lists** from the supervisory authorities, for philanthropy links.
- **Press:** liquidity events (sales, IPOs, successions), through the existing web-search
  pipeline. These are stored as events with URLs.
- **Rich lists:** only if licensed. Otherwise they are read live by Remy and not stored.

### W2. Extraction

- An LLM extraction of each SOGC mutation into role events: who, which role, which signature
  right, appointed or left, and when. Each event keeps its verbatim excerpt, in the style of the
  narrative-graph method.
- Deterministic parsing first, where the text is formulaic. The LLM handles the rest. A sample
  is reviewed by people.

### W3. Entity resolution

- **Organisations:** by UID (exact).
- **People:** there is no public id. They are matched on name, place of origin, residence and
  shared organisations, with a confidence score.
- Matches with low confidence stay separate, and a review queue handles them. Merging two
  namesakes would be the worst failure for referrals.

### W4. Store and API

- **Store:** a graph store with dated edges. Options are Postgres with recursive queries, or a
  graph database; to decide. Each tenant gets read-only access.
- **API:** the four operations above, each answer with its sources.
- **Corrections and deletion:** a correction and deletion workflow (data subject requests) that
  reaches derived links too.

### W5. Derived links and scores

- **Same-board overlap:** in years. Other links: co-founded, successor/predecessor, and
  foundation co-members.
- **Connection strength** and **wealth signals**, each documented and explainable in one
  sentence. Remy shows that sentence.

### W6. Remy integration

- The `wealth-graph` skill and CLI.
- The `graph` job in `referral-run`.
- The ranking changes and the register sources.
- The intro-email `next_step`.
- A feature flag per space.

### W7. Quality

- **A golden set** of known Swiss board networks:
  - public figures;
  - internal volunteers with consent.

  It measures edge precision and recall, and resolution errors (especially false merges).
- **Referral usefulness:** RM feedback on the top 5 ("would you ask this person?"), with and
  without the graph.

### W8. Operations

- A daily refresh, with monitoring of ingestion lag and extraction failures.
- A cost budget for LLM extraction (backfill, then daily).
- Later countries: UK Companies House, the German Handelsregister and others, each its own
  source adapter.

### Milestones

| Milestone | What |
|---|---|
| M0 | Legal go/no-go and the source licences settled |
| M1 | Role graph for one canton (e.g. Zurich) from SOGC + Zefix, with entity resolution and an API |
| M2 | All of Switzerland, daily feed, derived links and scores, golden-set evaluation |
| M3 | Remy integration behind a flag: `graph` job, ranking, register sources |
| M4 | End-to-end demo in Claude: ask → pick → ranked likely connectors → intro-email draft |

## Open questions

1. **Ownership:** who owns the wealth graph (team, repo, runtime)? Is it a platform service or
   a Remy-only component?
2. **Legal scope** (W0): is high-risk profiling acceptable for this purpose? Must data subjects
   be informed?
3. **Source licences:** may we store SOGC-derived person data and rich-list data, or only read
   them live?
4. **Store choice:** Postgres or a graph database, given the query patterns (2 hops, dated
   overlaps).
5. **Plan 1's identify step:** should it use `resolve` from the graph once it exists, so that
   Swiss candidates come with graph ids?
6. **The follow-up email:** drafted in the conversation only, or also saved through an email
   connector (Outlook MCP) as a draft? The draft is the user's own record, outside the
   platform's no-trace promise.
