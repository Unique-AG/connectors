# Changelog

## [0.2.0](https://github.com/Unique-AG/connectors/compare/referrals-mcp@0.1.0...referrals-mcp@0.2.0) (2026-12-21)


### ⚠ BREAKING CHANGES

* **referrals-mcp:** serve several OAuth clients and spread research over a pool of Unique users ([#2414](https://github.com/Unique-AG/connectors/issues/2414))

### Features

* **referrals-mcp:** serve several OAuth clients and spread research over a pool of Unique users ([#2414](https://github.com/Unique-AG/connectors/issues/2414)) ([ea4e051](https://github.com/Unique-AG/connectors/commit/ea4e05199f4285ecf040d5d12786a7cb6e623bc4))


### Dependencies

* **deps:** bump python-multipart from 0.0.34 to 0.0.36 ([#2440](https://github.com/Unique-AG/connectors/issues/2440)) ([3146a5e](https://github.com/Unique-AG/connectors/commit/3146a5e62e2e8758f19a7249e01537c8b7804e77))
* **deps:** bump ruff from 0.17.7 to 0.17.8 ([#2433](https://github.com/Unique-AG/connectors/issues/2433)) ([4a569f2](https://github.com/Unique-AG/connectors/commit/4a569f2581ae6d64073452bf9510e8baaa7656b1))

## [0.1.0](https://github.com/Unique-AG/connectors/compare/referrals-mcp@0.0.1...referrals-mcp@0.1.0) (2026-12-18)


### ⚠ BREAKING CHANGES

* **referrals-mcp:** keep each sign-in's research to itself and limit how many run [UN-31869] ([#2353](https://github.com/Unique-AG/connectors/issues/2353))

### Bug Fixes

* **main:** bump the base chart to 0.1.0-ae375d in every service chart (UN-31304) ([#2382](https://github.com/Unique-AG/connectors/issues/2382)) ([c349639](https://github.com/Unique-AG/connectors/commit/c349639527b4ab60b685a58b513e002b064f7c98))
* **referrals-mcp:** keep each sign-in's research to itself and limit how many run [UN-31869] ([#2353](https://github.com/Unique-AG/connectors/issues/2353)) ([98d88f8](https://github.com/Unique-AG/connectors/commit/98d88f8f08727822a18cef6104bf684c59584854))
* **referrals-mcp:** stop naming a specific agent and shorten AGENTS.md ([#2350](https://github.com/Unique-AG/connectors/issues/2350)) ([a17d37c](https://github.com/Unique-AG/connectors/commit/a17d37c75002f2dd15f562a94218b21636265df9))


### Dependencies

* **deps:** bump python from 3.14-slim-trixie@f57c4c23b985 to 3.14-slim-trixie@03d49e06b761 ([#2343](https://github.com/Unique-AG/connectors/issues/2343)) ([a852638](https://github.com/Unique-AG/connectors/commit/a852638cf4436a371b572be98049e79edd9cff68))

## 0.0.1 (2026-12-16)


### ⚠ BREAKING CHANGES

* **referrals-mcp:** read a network from its knowledge-base file, page its people and drop research_person ([#2342](https://github.com/Unique-AG/connectors/issues/2342))

### Features

* **main:** add referrals-mcp, which runs a public-source due-diligence prompt in a Unique space ([#2242](https://github.com/Unique-AG/connectors/issues/2242)) ([47e3ee4](https://github.com/Unique-AG/connectors/commit/47e3ee44969af86de607498bf657d2b338f0656e))
* **referrals-mcp:** add the network tools, a progress view and a network map ([#2323](https://github.com/Unique-AG/connectors/issues/2323)) ([d206e74](https://github.com/Unique-AG/connectors/commit/d206e74c3eb8c855705c4b9dacafd006c1a0cc5b))
* **referrals-mcp:** let a deployment override the research prompt ([#2321](https://github.com/Unique-AG/connectors/issues/2321)) ([86efd69](https://github.com/Unique-AG/connectors/commit/86efd69122ecf4d543311dce7d138d0fd4934be3))
* **referrals-mcp:** read a network from its knowledge-base file, page its people and drop research_person ([#2342](https://github.com/Unique-AG/connectors/issues/2342)) ([c0aedaf](https://github.com/Unique-AG/connectors/commit/c0aedaf5e69e29fa231f2f0c9ce089afe864c15d))


### Bug Fixes

* **referrals-mcp:** create the client secret as a manual- Key Vault placeholder [UN-31869] ([#2336](https://github.com/Unique-AG/connectors/issues/2336)) ([2612a8d](https://github.com/Unique-AG/connectors/commit/2612a8dcfe06fe9d0d7055e5a9fb0ad952c4ac6e))
