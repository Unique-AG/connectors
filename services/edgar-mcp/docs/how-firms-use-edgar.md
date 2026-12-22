# How banks, hedge funds and asset managers use EDGAR

Research notes, November 2026, from SEC and investor.gov pages, academic papers, law-firm
memos, training material and vendor documentation. Few firms publish how they work, so much of
this comes from training guides and vendors describing their customers' workflows. Read vendor
claims as marketing. Sources are listed at the end.

## What EDGAR is to these firms

EDGAR is the SEC's archive of every filing a US-registered company, fund, manager or insider
makes. It is free, and most commercial data terminals rebuild their company data from it. Firms
use it two ways: people read filings, and systems ingest the structured parts (XBRL financials,
Forms 3/4/5, 13F, N-PORT, and since December 2024 Schedules 13D and 13G).

Use is heavier than it looks. A study that matched EDGAR server logs to brokerage houses found
sell-side analysts open EDGAR in about 24% of their estimate updates, about eight filings each
time, and that those who do forecast more accurately than their peers. A study of hedge fund
downloads found the median fund-month pulls only four filings but the mean pulls 672: a few
funds read at industrial scale, and the funds that read filings at all earned higher abnormal
returns the following month.

## The filings that matter

| Filing | What it holds | When it arrives |
|---|---|---|
| 10-K | Annual report: business, risk factors (Item 1A), MD&A (Item 7), audited statements and notes, exhibits (contracts, subsidiaries in EX-21) | 60 to 90 days after fiscal year end, by filer size |
| 10-Q | Quarterly report: unaudited statements, MD&A, liquidity | 40 to 45 days after quarter end; no 10-Q for Q4 |
| 8-K | Current report on a listed event, by item code: 1.01 material agreement, 1.03 bankruptcy, 1.05 cyber incident, 2.02 results, 2.03 new debt, 2.04 acceleration, 4.01 auditor change, 4.02 non-reliance on past statements, 5.02 officer or director change, 5.07 vote results | Four business days after the event |
| NT 10-K / NT 10-Q | Notice that a periodic report will be late (Form 12b-25) | By the day after the deadline |
| DEF 14A | Proxy: executive pay, board, related-party transactions, ownership table | Before the annual meeting |
| DEFM14A, PREM14A, S-4, SC TO, SC 14D9 | Merger proxy and prospectus, tender offer and the target's response | During a deal |
| S-1, S-3, 424B | Registration statements and final prospectuses for new securities | At an offering |
| Forms 3, 4, 5 | Holdings and trades of officers, directors and 10% owners, with transaction codes (P purchase, S sale, A grant, M exercise, F tax withholding, G gift) | Form 4 within two business days |
| Form 144 | Notice of a planned sale of restricted or control stock | At the sale; filed electronically since 2023 |
| Schedule 13D / 13G | Holders above 5%; 13D for those who may seek to influence control, with their purpose in Item 4 | 13D within five business days of crossing 5%, amendments within two |
| 13F-HR | Long US-listed equity positions of managers with $100M or more under discretion | 45 days after each calendar quarter |
| N-PORT | A registered fund's full portfolio, including bonds and derivatives | Monthly data, only the third month of each quarter public, with a delay |
| XBRL financial data | Every tagged figure in 10-K, 10-Q, 20-F and 40-F statements and notes since about 2009 | Rebuilt nightly by the SEC; "frames" give one figure for every filer in a calendar period |
| Full-text search | Text of every filing and exhibit since 2001 | Phrases and Boolean terms, no natural language |

## The workflows, by role

### Equity research analyst (sell side and buy side)

1. **Annual 10-K read.** Analysts read out of order: risk factors first, then MD&A, then the
   statements and notes. In risk factors they look for what is new, reworded or removed since
   last year, which a training guide calls "often the most useful single signal in the entire
   filing". In MD&A they judge whether management quantifies its drivers and stays consistent
   with last year. In the notes they read revenue recognition, segments, tax, contingencies and
   stock compensation. A first read takes four to eight hours and a refresh two to three.
   Output: a list of disclosure changes against last year, questions for investor relations,
   and an updated thesis.
2. **Earnings season.** Each quarter the 8-K with Item 2.02 and its EX-99.1 press release
   arrives first, often with the call; the 10-Q follows with the full statements. Analysts
   update their model line by line, check revenue against cost growth, operating cash flow
   against net income, and the non-GAAP reconciliation.
3. **Peer comparison.** Margins, growth and leverage set against a peer group, from the same
   line items across several companies' filings.
4. **Change detection.** Research on two decades of 10-Ks and 10-Qs found that companies that
   change their filing language underperform those that don't, by up to 22% a year in a
   long-short portfolio, and that changes to risk factors, litigation and management discussion
   carry most of the signal. Prices react only later, when the news surfaces. Many analysts
   paste consecutive years into a diff tool.

**Feeds:** estimates, ratings, price targets, the investment thesis.

### Credit analyst (bank lending, fixed income, high yield, private credit)

1. **Spreading.** Every commercial credit decision starts by mapping a borrower's statements
   into the bank's template. Vendors sell automated spreading of 10-K and 10-Q filings; one
   case study describes a large US bank's credit team re-keying borrower statements by hand.
2. **Debt and liquidity.** The debt footnote gives balances, rates and maturities; the 10-Q
   MD&A liquidity section is where management discusses covenant compliance, and SEC staff
   expect it to disclose a covenant measure when a breach is reasonably likely. Analysts look at
   maturities in the next 12 to 24 months, net debt to EBITDA, interest and fixed-charge
   coverage, pensions and leases.
3. **Documents.** The credit agreement (EX-10.x) and indenture (EX-4.x), filed with a 10-K, 10-Q
   or 8-K, give the defined terms and thresholds. High-yield bonds mostly carry incurrence
   tests, loans maintenance tests. Springing maturities can hide in the documents, not the
   schedule. An 8-K Item 1.01 or 2.03 announces a new facility; Item 2.04 an acceleration.
4. **Quarterly monitoring.** Leverage and coverage recalculated each quarter. Compliance
   certificates arrive 45 to 60 days after quarter end, so the 10-Q is often the first signal.

**Feeds:** credit approval and limits, internal rating, watch-list placement, pricing.

### Event-driven, merger-arbitrage and activist-tracking PM

1. **8-K monitoring.** Daily, by item code: 1.01 and 2.01 for deals, 5.02 for leadership
   change (one data vendor counted about 2,700 departures in four and a half months of 2026),
   1.05 for cyber incidents, 4.01 and 4.02 for auditor trouble, 1.03 for bankruptcy. Items
   often arrive bundled: a CFO departure in the same 8-K as results.
2. **Merger documents.** After the Item 1.01 announcement, arbitrageurs read the merger
   agreement exhibit, then the PREM14A and DEFM14A or S-4: deal terms, break fees, MAC clauses,
   conditions, and the "Background of the Merger", which shows who else bid and how the price
   moved. Tender offers come as SC TO and the target's SC 14D9.
3. **Activist filings.** A Schedule 13D tells the market an investor holds more than 5% and may
   push for change. Item 4, the purpose, is the part they read, though much of it is
   boilerplate; amendments now follow within two business days of a change. A study of
   2001–2006 found 7–8% abnormal returns around a 13D announcement by an activist hedge fund,
   with no reversal over the next year, and the largest for campaigns seeking a sale or a
   change of strategy.

**Feeds:** spread trades, position sizing, catalyst calendars, whether to follow or fade an
activist.

### Long/short and forensic analyst

Short sellers and forensic teams read the same filings for warning signs: related-party
transactions in the notes and the proxy, accounting-policy changes, material weaknesses, auditor
resignations (8-K Item 4.01), non-reliance (Item 4.02), late filings (NT 10-K), finance-leadership
departures (Item 5.02), receivables growing faster than revenue, and a widening gap between
earnings and operating cash flow. Full-text search finds phrases such as "going concern" or
"material weakness" across every filer.

**Feeds:** short ideas, position exits, questions to management.

### Insider-activity watcher (hedge funds, quant teams, private bankers)

Form 4s are scanned daily. Open-market purchases (code P) carry the information; grants,
option exercises and tax withholding mostly don't. Research found that trades by insiders who
trade in the same month every year predict nothing, while "opportunistic" trades predicted
returns of about 0.8% a month. Practitioners watch for cluster buys, two or more insiders buying
within days, and treat clusters of sales with more care. Since 2023 a Form 4 must show whether a
trade was under a Rule 10b5-1 plan, and Form 144 shows planned sales by affiliates.

**Feeds:** long ideas, confirmation of a thesis, red flags when management sells.

### Ownership and 13F monitoring (PMs, investor relations, capital-markets sales)

1. **Following other managers.** Every quarter, about 45 days after quarter end, investors read
   well-known managers' 13Fs (Berkshire Hathaway's above all) for new, added and sold
   positions, as idea generation rather than a trade signal: a 13F is filed up to 45 days after
   the quarter, so the latest holdings can be four and a half months old before the next one,
   it shows long positions only, in Section 13(f) securities (mostly US-listed stocks, plus some
   options, warrants and convertible debt), and it misses trades opened and closed within the
   quarter.
2. **Shareholder base.** Investor-relations teams, and the bankers who advise them, use 13F
   data to see who owns a stock and to target funds that hold peers but not the issuer. 13D and
   13G show the 5% holders between 13F dates.
3. **Fund holdings.** N-PORT shows one fund's whole portfolio, bonds and derivatives included,
   which managers use for competitor analysis and portfolio overlap, and credit desks for who
   holds which bonds. Only the third month of each quarter is public.

**Feeds:** idea lists, investor targeting, roadshow planning, crowding checks.

### Quant and screening

Quant teams take XBRL financial data in bulk (the SEC's nightly company-facts file and the
financial statement data sets) to build factor and screening universes, and the frames API to
get one figure for every filer in a calendar period. Frames align different fiscal years to the
nearest calendar period, and figures are as reported, not normalized across companies, so teams
map concepts themselves. Text teams parse 10-K sections for tone and change. Form 4 and 13F feeds
drive insider and crowding signals.

**Feeds:** systematic signals, universes, risk models.

### M&A and capital-markets banker

Comparable-company analysis starts from a peer set of similar size, growth and margins, with
figures from 10-Ks, 10-Qs, 8-Ks and proxies. Precedent transactions take deal values from press
releases, merger proxies, S-4s and 8-Ks, using only public data. Equity and debt bankers read
S-1, S-3 and 424B prospectuses of recent deals, and competitors' merger agreements for terms.
Pitch books cite the filings behind every figure.

**Feeds:** valuation ranges, pitch books, deal terms.

### Compliance, KYC and onboarding

1. **Public-company clients.** Many KYC rules let a bank simplify beneficial-ownership checks
   for a company listed on a regulated exchange, but the bank must still identify its customer.
   EDGAR confirms that the client is a reporting company, its legal name, CIK, state of
   incorporation and address, its officers and directors (10-K, proxy, Forms 3/4), its 5%
   holders (13D/13G), and its subsidiaries (EX-21, which lists names and jurisdictions but
   rarely the ownership chain).
2. **Ongoing review.** 8-Ks on control changes, bankruptcy, delisting notices (Item 3.01) or
   auditor changes prompt a re-review.
3. **The firm's own ownership.** A bank or manager aggregates positions across desks and
   affiliates against the 5% (13D/G) and 10% (Section 16) thresholds and files its own 13F.
   Its compliance team checks its filings against what EDGAR shows.
4. **Control room.** Watch and restricted lists track issuers where the firm has inside
   information; public announcements on EDGAR mark when information became public.

**Feeds:** onboarding approval, periodic-review outcomes, regulatory filings.

### Relationship manager and private banker

1. **Meeting preparation.** Before meeting a corporate client or an executive, a quick read of
   the latest 10-K business section, recent 8-Ks and results.
2. **Executive clients.** Officers and directors of public companies often hold concentrated
   stock. Their Forms 4 and 144 and the proxy ownership table show what they hold and sell,
   whether under a 10b5-1 plan, and pay in the proxy; leaving the company is a common trigger to
   diversify. Banks sell 10b5-1 plan administration and concentrated-stock solutions on this
   basis, and outreach must follow the firm's compliance rules.
3. **Corporate clients.** New debt (8-K 2.03), acquisitions (2.01) and offerings (S-3, 424B) are
   openings for lending, hedging or advisory.

**Feeds:** call agendas, prospect lists, cross-sell.

### Counterparty and credit risk

Risk teams keep watch lists of counterparties whose default risk has risen and review them at
least quarterly, more often for the largest. The filing signals they watch: going-concern
language in the audit opinion, NT 10-K and NT 10-Q, 8-K Items 2.04 (acceleration), 4.01 and
4.02, 1.03 (bankruptcy) and 3.01 (delisting), falling coverage and liquidity in the latest 10-Q,
and debt maturing within a year. A going-concern note is one of the clearest triggers for
distress disclosure.

**Feeds:** limit cuts, collateral calls, watch-list status.

## Common threads

- **Two speeds.** Event filings (8-K, Form 4, 13D) are watched daily; periodic filings (10-K,
  10-Q, 13F, N-PORT) are worked through in seasons after each quarter.
- **Sections, not documents.** Nobody reads a 10-K end to end. Each role goes to two or three
  items, a note, or one exhibit.
- **Change matters more than level.** What is new in the risk factors, which holder added, which
  insider bought, what moved since last quarter.
- **Every figure is cited.** Pitch books, credit memos and KYC files keep the filing behind each
  number.
- **Known gaps in the data.** 13F is late and long-only; N-PORT is quarterly and partial; Form 4
  reflects transactions, not intent; XBRL is as reported, fiscal years differ, and Q4 is not
  filed separately; nothing in EDGAR gives prices, estimates or ratings.

## Sources

- [Analyst Information Acquisition via EDGAR](https://pubsonline.informs.org/doi/fpi/10.1287/mnsc.2019.3465) (Management Science)
- [Doing your homework does lead to better investing returns](https://www.cnbc.com/2018/03/20/doing-your-homework-does-lead-to-better-investing-returns.html) (CNBC, on hedge fund EDGAR downloads)
- [Hedge fund use of public information, working paper](https://www.nber.org/system/files/working_papers/w24801/revisions/w24801.rev0.pdf) (NBER w24801)
- [EDGAR server log data](https://sraf.nd.edu/data/edgar-server-log/) (Notre Dame SRAF)
- [Reading a 10-K like an equity research analyst](https://info.nyif.com/blog/how-to-read-a-10-k/) (NYIF)
- [Public company filings](https://corporatefinanceinstitute.com/resources/data/public-company-filings/) (CFI)
- [Lazy Prices](https://www.nber.org/papers/w25084) (NBER w25084; Journal of Finance 2020)
- [Decoding Inside Information](https://www.nber.org/papers/w16454) and [NBER Digest summary](https://www.nber.org/digest/apr11/decoding-inside-information)
- [The Returns to Hedge Fund Activism](https://corpgov.law.harvard.edu/wp-content/uploads/2008/03/hedge_fund_activism-final.pdf)
- [How to read an 8-K](https://www.investor.gov/introduction-investing/investing-basics/glossary/how-read-8-k) (investor.gov)
- [Insider transactions and Forms 3, 4 and 5](https://www.investor.gov/news-alerts/investor-bulletins/investor-bulletin-insider-transactions-forms-3-4-5) (investor.gov) and [SEC fast answer](https://www.sec.gov/fast-answers/answersform345htm.html)
- [Mergers fast answer](https://www.sec.gov/fast-answers/answersmergershtm.html) (SEC)
- [Beneficial ownership amendments fact sheet](https://www.sec.gov/files/33-11253-fact-sheet.pdf) (SEC, 2023)
- [EDGAR full-text search FAQ](https://www.sec.gov/EDGAR/SEARCH/efts-faq.html) (SEC)
- [EDGAR APIs, including XBRL frames](https://www.sec.gov/page/sec-api-documentation) (SEC)
- [Form N-PORT data sets](https://www.sec.gov/data-research/sec-markets-data/form-n-port-data-sets) (SEC)
- [13F vs N-PORT](https://www.dakota.com/resources/blog/13f-vs-n-port) (Dakota)
- [13F rulemaking petition](https://corpgov.law.harvard.edu/2024/09/23/13f-rulemaking-petition) (Harvard Law School Forum, 2024)
- [Form 13F filing practices](https://www.bwl.uni-mannheim.de/media/Lehrstuehle/bwl/Area_Finance/Finance_Area_Seminar/HWS2018/Christoffersen_Paper.pdf) (working paper on filing delays)
- [Superinvestor portfolio changes](https://rationalwalk.com/superinvestor-portfolio-changes-q3/)
- [Peer targeting case study](https://www.spglobal.com/marketintelligence/en/mi/Info/0423/peer-targeting-case-study.html) (S&P Global) and [Finding new shareholders](https://irmagazine.com/shareholder-targeting-id/going-beyond-data) (IR Magazine)
- [SEC reporting obligations under Sections 13 and 16](https://www.paulhastings.com/insights/client-alerts/sec-reporting-obligations-under-section-13-and-section-16-of-the-exchange) (Paul Hastings)
- [Checkpoints: crossing ownership thresholds](https://hklaw.com/-/media/files/insights/publications/2024/01/checkpointsmemo2024.pdf) (Holland & Knight, 2024)
- [Special issues under Sections 13(d) and 16 for hedge funds](https://www.proskauer.com/uploads/special-issues-under-sections-13d-and-16-for-hedge-funds) (Proskauer)
- [Merger filings explained](https://www.wallstreetprep.com/knowledge/deal-documents-go-find-information-ma-transactions/) (Wall Street Prep)
- [Practical tips for the Background of the Merger](https://www.debevoise.com/insights/publications/2026/07/practical-tips-for-preparing-the-background-of-the) (Debevoise, 2026)
- [Precedent transactions analysis](https://corporatefinanceinstitute.com/resources/valuation/pitchbook-precedent-transactions-analysis/) (CFI) and [How public comps work](https://pitchbook.com/blog/how-public-comps-work) (PitchBook)
- [Credit agreement covenants and non-GAAP measures](https://dart.deloitte.com/USDART/home/accounting/sec/sec-reporting-interpretations-manual/roadmap-non-gaap-financial-measures/chapter-4-non-gaap-measures-that/4-14-credit-agreement-covenants) (Deloitte DART)
- [Credit risk analysis: covenants and metrics](https://www.wallstreetprep.com/knowledge/credit-risk-analysis-debt-covenants-credit-metrics/) (Wall Street Prep)
- [Covenant compliance monitoring](https://www.kore1.com/covenant-compliance-monitoring-contract-analysts/) (KORE1) and [Financial covenants in private credit](https://www.sidley.com/en/insights/newsupdates/2026/03/financial-covenants-in-private-credit-transactions) (Sidley, 2026)
- [Leveraged finance 101: a covenant handbook](https://www.stblaw.com/docs/default-source/Publications/leveraged-finance-101---a-covenant-handbook) (Simpson Thacher)
- [Automated spreading](https://www.ncino.com/solutions/automated-spreading) (nCino) and [Automating financial spreading for a commercial bank](https://coforge.com/what-we-do/success-stories/automating-financial-spreading-for-a-commercial-bank-30-staff-savings-99.5-accuracy) (Coforge)
- [Annual report red flag guide](https://hudson-labs.com/blog/annual-report-10-k-red-flag-guide-part-i) and [Executive departures from US public companies](https://hudson-labs.com/research/executive-departures-from-us-public-companies/report/r1fc60z7) (Hudson Labs)
- [Disclosure regarding financial distress](https://hunton.com/insights/publications/disclosure-to-investors-regarding-financial-distress) (Hunton)
- [Steps to take when facing a change in accountant](https://www.sidley.com/-/media/publications/down-for-the-account-steps-to-take-when-facing-a-change-in-accountant-w.pdf) (Sidley)
- [Counterparty watch-list process, custody bank 10-K FY2022](https://www.sec.gov/Archives/edgar/data/93751/000009375123000489/stt-20221231.htm)
- [Lessons learned: one year of Form 8-K Item 1.05](https://www.debevoise.com/-/media/files/insights/publications/2025/02/lessons-learned-one-year-of-form-8k-material.pdf) (Debevoise, 2025)
- [What is a proxy statement](https://www.dfinsolutions.com/knowledge-hub/blog/what-is-proxy-statement) (DFIN) and [Proxy statements and proxy solicitation](https://perkinscoie.com/public-company-handbook-chapter-7-proxy-statements-and-proxy-solicitation) (Perkins Coie)
- [Beneficial ownership transparency and listed companies](https://www.openownership.org/en/publications/beneficial-ownership-transparency-and-listed-companies/introduction-and-recommendations/) (Open Ownership)
- [Rule 10b5-1 plans](https://www.cooley.com/news/insight/2021/2021-12-22-frosty-proposal-from-the-sec-on-10b5-1-plans-and-related-disclosures) (Cooley) and [10b5-1 FAQs](https://williamblair.com/-/media/downloads/pwm/williamblair-ces_10b5-1-faqs.pdf)
- [The impact of holding a concentrated stock position](https://www.jpmorgan.com/insights/markets/markets/the-impact-of-holding-a-concentrated-stock-position) and [Concentrated stock positions](https://www.privatebank.bankofamerica.com/articles/concentrated-stock-positions.html) (private bank guides)
- [Insider buying signals](https://www.heygotrade.com/en/blog/insider-buying-bullish-signal-how-to-track-without-bloomberg/) and [Multiple insiders filed Form 4 the same week](https://dev.to/vicchen/multiple-insiders-filed-form-4-the-same-week-heres-why-thats-not-automatically-bearish-k7m)
- [Control room compliance](https://www.acaglobal.com/control-room-compliance/) (ACA)
- [Sample Exhibit 21 subsidiary list](https://www.sec.gov/Archives/edgar/data/1767258/000176725821000014/a202010-kexhibit211.htm)
