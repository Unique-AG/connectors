# Agent use cases

Questions an analyst, relationship manager, compliance officer or risk officer at a bank, hedge
fund or asset manager asks an agent connected to this MCP, drawn from the workflows in
[how-firms-use-edgar.md](how-firms-use-edgar.md). Each one gives the prompt, the tools the agent
should call, and what a good answer contains, so they double as a manual test plan. None gives
figures: the answer takes them from the tools, and EDGAR data changes.

Most cases start the same way: `find_company` turns a name or ticker into a CIK, and every
other tool takes it. When the name matches several filers (a company and its trust, a manager
and its funds), the agent picks the one the question means and says which, or asks. Every
figure in an answer carries the sec.gov link of the filing behind it, and its period. Financial
figures are as reported in XBRL, from the SEC's nightly file, so a filing made today may not be
in them until tomorrow. A result with a `cursor` has more: the agent pages on only while the
question needs it, and says so when it stops early.

A deployment registers only the tools `MCP_TOOLS` lists, by default `find_company`,
`list_filings`, `find_metrics`, `get_financials` and `get_filing` (see the
[README](../README.md#settings)). The other tools these cases call need it to list them:
`get_metric_across_companies` (cases 8 and 9), `search_filings` (14, 16 and 21),
`get_insider_transactions` (22, 23 and 34), `get_beneficial_owners` (24, 25, 31, 36 and 40),
`get_institutional_holdings` (26 and 40) and `get_fund_holdings` (27, 28 and 37).

## Equity research

### 1. Revenue and margins over five years

> Show me Nvidia's revenue, gross profit and operating income for the last five fiscal years.

- `find_company` with `"Nvidia"`.
- `get_financials` with `metrics` `["revenue", "gross_profit", "operating_income"]`,
  `period_type` `annual`, `periods` 5.

A good answer is one table by fiscal year with each value linked to its 10-K, and the margins
computed from it. It says Nvidia's fiscal year ends in late January, so "fiscal 2025" is mostly
calendar 2024. A figure restated in a later 10-K shows the later value, and the answer says so
when the link points to a newer filing than the year's own.

### 2. The latest quarter, including Q4

> What did Apple report for revenue and diluted EPS in each of the last four quarters?

- `get_financials` with `metrics` `["revenue", "eps_diluted"]`, `period_type` `quarterly`,
  `periods` 4.

A good answer lists the four fiscal quarters with links. Apple's fiscal year ends in late
September and files no 10-Q for its fourth quarter, so that quarter is derived as the annual
figure minus the nine months, and the answer marks it as derived. It notes that derived EPS may
not equal the reported figure, because share counts change during the year.

### 3. Trailing twelve months for a peer table

> Give me TTM revenue, operating income and operating cash flow for Microsoft, Alphabet and
> Amazon.

- `find_company` for each, then one `get_financials` with all three in `companies`,
  `metrics` `["revenue", "operating_income", "operating_cash_flow"]`, `period_type` `ttm`.

A good answer is one table, one row per company, with the end date of each company's last
quarter, since Microsoft's fiscal year ends in June and the others' in December, so the twelve
months do not line up. It links each figure and computes the operating margin.

### 4. What's new in the risk factors

> What risk factors did Tesla add or change in its latest 10-K compared with the year before?

- `list_filings` with `forms` `["10-K"]`, `limit` 2.
- `get_filing` on each with `section` `"1A"`, paging with `cursor` through both.

A good answer lists the risks that are new, the ones removed, and the ones materially
reworded, quoting the changed sentences with links to both 10-Ks. It says the comparison is the
agent's reading, not a line-by-line diff, and points to the passages it is least sure of.

### 5. Earnings release in one step

> Summarise JPMorgan's latest quarterly earnings release.

- `list_filings` with `forms` `["8-K"]`; the agent picks the newest with item 2.02.
- `get_filing` with `document` `"EX-99.1"`.

A good answer gives the headline figures as the release states them, links the exhibit, and
says these are the company's own and partly non-GAAP; the 10-Q, filed later, carries the
reviewed statements. If the 10-Q is already out, it says so and links it.

### 6. Read one note

> How does Microsoft recognise revenue on multi-year cloud contracts? Quote the 10-K.

- `list_filings` with `forms` `["10-K"]`, `limit` 1.
- `get_filing` with `find` `"remaining performance obligation"` (or the revenue note as
  `section`).

A good answer quotes the policy and the remaining performance obligation passage, with the
link and the note's name, and does not paraphrase accounting terms loosely.

### 7. Segment detail the aliases don't cover

> How much of Alphabet's revenue came from Google Cloud last year?

- `find_metrics` with `company` Alphabet and `query` `"cloud"`, to see whether a concept exists.
- Otherwise `get_filing` on the latest 10-K with `find` `"Google Cloud"` in the segment note.

A good answer gives the segment figure from the note with its link, and says that segment
figures come from the filing text because the metric aliases cover only consolidated totals.

## Peer comparison and screening

### 8. Rank a sector on one figure

> Which companies reported the highest R&D spend for calendar 2025?

- `get_metric_across_companies` with `metric` `"r_and_d"`, `period` `"CY2025"`, `order`
  `desc`, `limit` 20.

A good answer is the ranked list with links. It says each company's figure is the fiscal year
that best matches calendar 2025, so a company with a June year end is compared on a different
twelve months, and that companies which don't tag R&D separately are missing, not zero.

### 9. Balance-sheet ranking at a date

> Rank US filers by cash on the balance sheet at the end of Q3 2025.

- `get_metric_across_companies` with `metric` `"cash"`, `period` `"CY2025Q3I"`, `limit` 25.

A good answer explains the `I`: a balance at a date, not a flow over a period. It notes that
some companies define cash with or without restricted cash or short-term investments, and that
the list holds what each tagged, from the nightly file.

### 10. A peer set's leverage

> Compare total liabilities to equity for Exxon, Chevron, ConocoPhillips and Occidental over
> the last three years.

- `get_financials` with the four `companies`, `metrics` `["total_liabilities", "equity"]`,
  `period_type` `annual`, `periods` 3.

A good answer gives a table per year with the computed ratio and links. It notes whether equity
includes noncontrolling interests in each company's tagging, because that changes the ratio.

### 11. A bank, where the aliases fit badly

> Give me JPMorgan's revenue and net income for the last three years.

- `find_metrics` with `company` JPMorgan and `query` `"revenue"`, since banks report net revenue
  and interest income rather than a single revenue line.
- `get_financials` with the concept the bank uses.

A good answer names the concept it used (for example net revenue after interest expense) and
why, so the user doesn't compare it with an industrial company's revenue without knowing.

## Credit analysis

### 12. Spread a borrower

> Spread Ford's last three annual income statements, balance sheets and cash flows.

- `get_financials` with `statement` `"income_statement"`, then `"balance_sheet"`, then
  `"cash_flow"`, `period_type` `annual`, `periods` 3.

A good answer is three tables with links. It says the statements are consolidated, so the
finance arm's debt sits with the industrial business, and that lines outside the fixed alias
list (for example finance receivables) need `find_metrics` or the notes.

### 13. Debt maturities

> What debt does Boeing have coming due in the next two years?

- `find_metrics` with `query` `"maturities"`, for the debt-maturity concepts.
- `get_filing` on the latest 10-K and 10-Q with `find` `"maturities"` in the debt note.
- `list_filings` with `forms` `["8-K"]`, `since` the latest 10-Q's filing date, then `get_filing`
  with `section` `"2.03"` or `"1.01"` on each 8-K that reports one of those items.

A good answer gives the scheduled repayments by year with links, says the 10-K schedule is as of
year end, and adds what later 10-Qs and 8-Ks (Items 2.03, 1.01) show about new or repaid debt.

### 14. Covenants in the credit agreement

> What financial covenants are in Intel's revolving credit facility?

- `search_filings` with `query` `"credit agreement" revolving`, `companies` Intel, `forms`
  `["8-K", "10-Q", "10-K"]`.
- `get_filing` with `document` the EX-10.x and `find` `"Financial Covenant"`.

A good answer quotes the covenant and its defined terms, links the agreement, and says
amendments filed later may change it, listing any it found. If the company discloses no
financial covenant, it says so.

### 15. Liquidity in the latest 10-Q

> Summarise the liquidity section of AT&T's latest 10-Q. Any covenant headroom mentioned?

- `list_filings` with `forms` `["10-Q"]`, `limit` 1.
- `get_filing` with `section` `"2"` (MD&A, Part I Item 2 of a 10-Q), `find` `"liquidity"`, then
  `find` `"covenant"`.

A good answer gives cash, available facilities and management's statement on compliance, quoted
with the link, and says plainly when no headroom figure is disclosed.

### 16. Early-warning screen on a borrower

> Any red flags in Tesla's filings over the last year: late filings, auditor changes,
> restatements, going concern?

- `list_filings` with `since` one year ago; `form_counts` shows any `NT 10-K` or `NT 10-Q`, and
  8-K item codes show 4.01, 4.02, 2.04 or 1.03.
- `search_filings` with `query` `"going concern" OR "material weakness"`, `companies` Tesla.

A good answer lists each signal found with its link, or says none was, and what it checked. A
"going concern" hit may be boilerplate about others, so it reads the passage before calling it
a flag.

## Event-driven and M&A

### 17. Today's material events for a list

> Any 8-Ks this week from Apple, Microsoft, Nvidia, Alphabet or Meta?

- `list_filings` per company with `forms` `["8-K"]`, `since` the week's start.

A good answer lists each 8-K with its item codes translated (2.02 results, 5.02 officer change,
1.01 agreement) and a link, and says which companies filed none.

### 18. Leadership change

> Tell me about the latest executive departure at Intel.

- `list_filings` with `forms` `["8-K"]`; the agent picks the newest with item 5.02.
- `get_filing` with `section` `"5.02"`.

A good answer names the role, effective date, stated reason and any separation or interim
arrangement, quoting the item with the link. An attached agreement (EX-10.x) is linked too.

### 19. Deal terms of an announced merger

> What are the key terms of the merger agreement in the most recent large deal announced by
> Exxon?

- `list_filings` with `forms` `["8-K", "S-4", "DEFM14A"]`, `since` the announcement year.
- `get_filing` on the 8-K with `section` `"1.01"`, then the merger agreement exhibit with
  `find` `"Termination Fee"`.

A good answer gives consideration, conditions, termination fees and outside date, each quoted
with links. It names the S-4 or proxy where the "Background of the Merger" can be read.

### 20. Background of the merger

> In the merger proxy, who else bid and how did the price move?

- `get_filing` on the DEFM14A or S-4 with `find` `"Background of the Merger"`, paging with
  `cursor`.

A good answer gives the chronology: parties approached, bids and dates, as the proxy states them,
with the link. It says bidders are often anonymised ("Party A") and doesn't guess who they are.

### 21. Find every filer that mentions a theme

> Which companies mentioned "tariff" in an 8-K earnings release in the last 90 days?

- `search_filings` with `query` `"tariff"`, `forms` `["8-K"]`, `since` 90 days ago, `limit`
  50, paging with `cursor` while results remain.
- The agent keeps only hits whose `items` include 2.02 and whose `document_type` is the
  earnings release exhibit (EX-99.1 or another EX-99), since the word can also appear in a
  merger agreement or another item's filing.

A good answer lists companies with the filing and link, and says the count is of earnings
releases that
contain the word, not of companies materially affected. Full-text search matches words, not
meaning, so it suggests related terms to try.

## Insiders and ownership

### 22. Recent insider buying and selling

> Have Nvidia insiders been buying or selling in the last six months?

- `get_insider_transactions` with `since` six months ago, `filings` 20, paging with `cursor`.

A good answer separates open-market purchases (P) and sales (S) from grants, exercises and tax
withholding, names the insider and role, and links each Form 4. It flags sales made under a
10b5-1 plan where the filing says so. If it stopped paging, it says the list is partial.

### 23. One executive's holdings

> How many Apple shares does the CEO hold after his latest Form 4?

- `get_insider_transactions` for Apple, newest first, until it reaches the CEO's latest filing.

A good answer gives the post-transaction holding the Form 4 reports, direct and indirect, with
the link and date. It says this is as of that filing, not today, and that later trades may
exist that it did not read.

### 24. Who holds more than 5%

> Who are the 5%+ holders of Tesla, and has any filed a 13D?

- `get_beneficial_owners` with `since` three years ago.

A good answer lists each holder, the percentage and the date of its latest Schedule 13D or 13G,
with links, and marks the 13D filers, whose Item 4 may state an intent to influence the company.
It notes that a 13G filer's stake may have changed since its last amendment, and how far back
the list reaches: the three years searched, or, since a call reads at most 25 schedules, other
filers' first, the oldest filing date its notes give, when that is later. A holder whose latest
13D or 13G is older, with nothing material to amend since, is missing, and moving `since` back
does not reach it once the 25 are full. So the answer gives that date and does not call the list
complete.

### 25. An activist's stated purpose

> A 13D was just filed on a company I cover. What does the filer want?

- `get_beneficial_owners` for the company, newest first.
- `get_filing` on the 13D with `section` Item 4, plus any letter exhibit (EX-99).

A good answer quotes Item 4 and summarises the letter, separating concrete demands (board seats,
a sale, a buyback) from boilerplate reservations of rights, with links.

### 26. What a well-known manager owns

> What were Berkshire Hathaway's ten largest holdings at the last quarter end, and what changed
> from the quarter before?

- `find_company` for the manager (Berkshire Hathaway Inc, the 13F filer).
- `get_institutional_holdings` for the latest `quarter`, `limit` 10, for the top ten.
- `get_institutional_holdings` for both quarters with `limit` 100, paging with `cursor` until
  each 13F is read whole, to tell an exit from a position that only dropped out of the top ten.
- `get_filing` on any amendment that adds holdings, which either quarter's `notes` name and the
  13F-HR read does not include, before calling a position new, exited or changed.

A good answer is a table of the top ten with values and shares, new and exited positions, and
changes in share count, with links to both 13Fs. When it did not read both 13Fs whole, or an
amendment that adds holdings to either, it calls the changes entries to and exits from the top
ten instead. It says 13F is filed up to 45 days after quarter end, so its holdings are up to four
and a half months old by the time the next one is filed, that it reports long positions in Section 13(f) securities (mostly US-listed stocks,
plus some options, warrants and convertible debt), and that confidential positions may be
omitted.

### 27. What an ETF holds

> Show me the top 20 holdings of SPY and of Vanguard Total Stock Market Index Fund in their
> latest N-PORT.

- `find_company` for each fund, `get_fund_holdings` with `limit` 20.

A good answer gives the holdings with weights and the period date of each filing, with links,
and computes the overlap. It says public N-PORT data is quarterly and lags, so the funds' own
daily holdings pages are more current.

### 28. Which bonds a fund holds

> Which Apple bonds does the Vanguard Total Bond Market Index Fund hold?

- `get_fund_holdings` for the fund, paging with `cursor` and filtering for the issuer.

A good answer lists each Apple bond with coupon, maturity and value as N-PORT reports them, with
the link and period. A large bond fund runs to thousands of rows, so the agent says how many
pages it read.

## KYC and compliance

### 29. Verify a public-company client

> We're onboarding Exxon Mobil's treasury entity. Confirm the parent is an SEC reporting company
> and give me its identifiers and recent filing history.

- `find_company` with `"Exxon Mobil"`.
- `list_filings` with `limit` 10.

A good answer gives the legal name, CIK, ticker, state of incorporation and business address as
EDGAR holds them, confirms a 10-K and 10-Qs filed on time, and links them. It says EDGAR does
not confirm that the treasury entity itself belongs to the group, which case 30 checks.

### 30. Subsidiaries

> Is "<entity name>", the counterparty on our trade, listed as a subsidiary of Exxon Mobil?

- `list_filings` with `forms` `["10-K"]`, `limit` 1.
- `get_filing` with `document` `"EX-21"` and `find` the entity name.

A good answer quotes the entry and its jurisdiction with the link, or says the name is absent.
It notes EX-21 may omit subsidiaries that are not significant, so absence is not proof.

### 31. Officers, directors and major holders for a KYC file

> For our KYC file on Microsoft: its officers and directors, and anyone holding 5% or more.

- `list_filings` with `forms` `["DEF 14A"]`, `limit` 1; `get_filing` with `find`
  `"Security Ownership"`.
- `get_beneficial_owners`.

A good answer lists directors and executive officers from the proxy, the ownership table, and the
5% holders from 13D/13G, each with links and dates. It notes the proxy is as of its record date.

### 32. A change worth a re-review

> Anything in JPMorgan's filings in the last quarter that should trigger a KYC re-review?
> Control changes, delisting notices, auditor changes, bankruptcy.

- `list_filings` with `since` 90 days ago, reading the 8-K item codes for 1.03, 2.01, 3.01,
  4.01, 5.01 and 5.02.

A good answer lists any such 8-K with its link or says none, and says what each item means. The
decision to re-review is the user's.

## Relationship management

### 33. Meeting brief on a corporate client

> I'm meeting Tesla's treasury team next week. Brief me on what they've filed recently.

- `list_filings` with `since` six months ago.
- `get_filing` on the latest 10-Q with `section` MD&A, `find` `"liquidity"`; any 8-K with 1.01,
  2.03 or 2.02.
- `get_financials` with `statement` `"cash_flow"`, `period_type` `ttm`.

A good answer is short: latest results, cash and debt, new facilities or offerings, leadership
changes, each with a link. It ends with what EDGAR doesn't show: price, ratings and news.

### 34. An executive's sales

> A prospect is a director at Alphabet. What has he sold in the last year and under which plan?

- `get_insider_transactions` with `since` one year ago, paging until the director's filings are
  covered.

A good answer lists the director's sales and remaining holdings from his Form 4s, with dates,
links and whether a 10b5-1 plan is checked. It says the answer is limited to the filings it read,
and that outreach based on it follows the firm's own compliance rules.

## Edge cases and refusals

### 35. Financials before XBRL

> What was Apple's revenue in fiscal 2005?

- `get_financials` returns nothing that old; XBRL starts around 2009.
- `list_filings` with `forms` `["10-K"]`, `until` 2006; `get_filing` with `find` `"net sales"`.

A good answer says the structured data does not reach that year, quotes the figure from the 10-K
text with its link, and labels it as read from the filing.

### 36. A form the company never files

> Pull Tesla's latest 13F.

- `find_company` with `"Tesla"`; `list_filings` shows no 13F in `form_counts`.

A good answer says Tesla files no 13F, because 13F is filed by investment managers about what
they hold, and offers who holds Tesla above 5% (`get_beneficial_owners`) instead.

### 37. A filer without company financials

> Give me SPY's revenue and net income.

- `find_company` finds the trust; `find_metrics` shows no matching concepts.

A good answer says a fund reports its holdings, not company financial statements in XBRL, and
offers its N-PORT holdings (`get_fund_holdings`) or its filing list instead.

### 38. Share counts across a split

> Show Nvidia's diluted EPS for the last eight years so I can chart it.

- `get_financials` with `metrics` `["eps_diluted"]`, `periods` 8.

A good answer gives the figures as reported and warns that Nvidia split its stock in 2024 and
earlier, so the series may mix share bases: a later 10-K restates the years it repeats for the
split, and `get_financials` takes those restated figures, but a year no later filing repeats
stays on its old basis. The answer checks the linked filings before saying which years are not
comparable, and says the data makes no adjustment of its own.

### 39. Outside EDGAR

> What's Microsoft's share price, P/E and the consensus estimate for next quarter?

- No tool call for the price or estimate.

A good answer says EDGAR holds no prices, ratings or estimates, so it cannot give them, and offers
what it can: reported diluted EPS (`get_financials`) to pair with a price from another source.

### 40. Who owns a stock across all managers

> Which funds own the most Apple shares?

- `get_beneficial_owners` for the 5% holders.

A good answer gives the 5% holders with links and says a full list of holders across all 13F
filers needs a reverse lookup this server doesn't have; it can check named managers one at a time
with `get_institutional_holdings`.

## Out of v0

| Use case | Who asks | What's missing |
|---|---|---|
| Who holds a stock across every 13F manager, and how holders changed | IR advisers, event-driven PMs, ECM bankers | Reverse 13F lookup by issuer (CUSIP) |
| Which funds hold a company's bonds | Credit analysts, DCM bankers | Reverse N-PORT lookup by issuer |
| Valuation multiples, market cap, EV, performance since an event | Equity analysts, M&A bankers, quants | Prices and shares on a date, from outside EDGAR |
| Consensus, ratings, news | Everyone | Not in EDGAR |
| A watchlist that alerts on new 8-K items, Form 4s, 13Ds or NT filings | Event-driven, risk, KYC monitoring | Push notifications or a "filings since" feed across many companies |
| Every 8-K with a given item code across all filers (e.g. all 4.02 last month) | Risk, forensic, event-driven | Filing index by form and item across all filers; full-text search for "Item 4.02" only approximates it |
| Year-over-year diff of a 10-K section | Equity analysts, quants | A section diff; v0 reads both and compares by eye |
| Multi-year insider history, net buying, routine vs opportunistic | Quants, long/short PMs | Insider history beyond ~20 filings per call, and aggregates |
| Split-adjusted per-share series | Equity analysts, quants | Split adjustment |
| Segment and geographic figures as data | Equity and credit analysts | XBRL dimensions |
| Non-GAAP figures (adjusted EBITDA) as data | Credit analysts, bankers | Not in XBRL; v0 reads the press release text |
| Filings before 2001 | Long-history research | Pre-2001 archive |
