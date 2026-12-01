# Changelog

## 0.1.0 (2026-12-01)


### Features

* **edgar-mcp:** add find_company and list_filings (UN-16706) ([#1997](https://github.com/Unique-AG/connectors/issues/1997)) ([e19040b](https://github.com/Unique-AG/connectors/commit/e19040b1013f45b9b612808ffd97d5ec41fcb4b4))
* **edgar-mcp:** add get_beneficial_owners from Schedules 13D and 13G (UN-16706) ([#2005](https://github.com/Unique-AG/connectors/issues/2005)) ([fc2d3d6](https://github.com/Unique-AG/connectors/commit/fc2d3d6d192cbf4a598e5f3ea61e48c85a8f0fda))
* **edgar-mcp:** add get_fund_holdings from N-PORT-P reports (UN-16706) ([#2003](https://github.com/Unique-AG/connectors/issues/2003)) ([68083af](https://github.com/Unique-AG/connectors/commit/68083af93f644cffc0f6ed87e96e0589980a2568))
* **edgar-mcp:** add get_insider_transactions from Forms 3, 4 and 5 (UN-16706) ([#2004](https://github.com/Unique-AG/connectors/issues/2004)) ([be1d241](https://github.com/Unique-AG/connectors/commit/be1d24191d6b9392633ed3bd951568665f89bb26))
* **edgar-mcp:** add get_institutional_holdings from 13F-HR filings (UN-16706) ([#2002](https://github.com/Unique-AG/connectors/issues/2002)) ([75d43f0](https://github.com/Unique-AG/connectors/commit/75d43f075253ff362e276c96ab564d4021322c9b))
* **edgar-mcp:** add get_metric_across_companies over the SEC's frames (UN-16706) ([#2008](https://github.com/Unique-AG/connectors/issues/2008)) ([364f691](https://github.com/Unique-AG/connectors/commit/364f69135ed506136075ee05d526b1e31aa93e51))
* **edgar-mcp:** add search_filings and find filers without a ticker by name (UN-16706) ([#2001](https://github.com/Unique-AG/connectors/issues/2001)) ([b9f1876](https://github.com/Unique-AG/connectors/commit/b9f1876baa3dee90cc102f2d4c3d758f889f4f77))
* **edgar-mcp:** add statements, derived quarters and trailing twelve months to get_financials (UN-16706) ([#2007](https://github.com/Unique-AG/connectors/issues/2007)) ([f07393c](https://github.com/Unique-AG/connectors/commit/f07393c6e5e66a234d9473794f1131765886207c))
* **edgar-mcp:** answer get_financials live for companies that filed since the nightly file (UN-16706) ([#2009](https://github.com/Unique-AG/connectors/issues/2009)) ([103c5d7](https://github.com/Unique-AG/connectors/commit/103c5d7a02e5e0a32adf87b47482f617ffa7421f))
* **edgar-mcp:** load the SEC's companyfacts.zip into Postgres nightly (UN-16706) ([#1996](https://github.com/Unique-AG/connectors/issues/1996)) ([a61ff05](https://github.com/Unique-AG/connectors/commit/a61ff0540df8ab5392f41e78fb10efbd17b908eb))
* **edgar-mcp:** pace and cache every SEC request in Postgres (UN-16706) ([#1993](https://github.com/Unique-AG/connectors/issues/1993)) ([3a01ddc](https://github.com/Unique-AG/connectors/commit/3a01ddca3cd7f0a4ca99ed805be67c309a23a925))
* **edgar-mcp:** read the notes to the financial statements in get_filing (UN-16706) ([#2006](https://github.com/Unique-AG/connectors/issues/2006)) ([5d16e15](https://github.com/Unique-AG/connectors/commit/5d16e1551a72408f60f7655e82b1a9336ff03972))
* **main:** add edgar-mcp with Zitadel sign-in, SEC settings and its chart (UN-16706) ([#1992](https://github.com/Unique-AG/connectors/issues/1992)) ([be2fdf8](https://github.com/Unique-AG/connectors/commit/be2fdf8e0ea8086856006eb95c4c9335fa12e3e4))
