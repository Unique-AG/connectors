# Changelog

## [3.3.0](https://github.com/Unique-AG/connectors/compare/confluence-connector@3.2.0...confluence-connector@3.3.0) (2026-12-24)


### Features

* **services:** add the otelTraces dependency to the other six MCP charts (UN-30415) ([#2181](https://github.com/Unique-AG/connectors/issues/2181)) ([5b3dcc4](https://github.com/Unique-AG/connectors/commit/5b3dcc484559850bdb5bee733bd34faeff692aae))


### Bug Fixes

* **main:** bump the base chart to 0.1.0-ae375d in every service chart (UN-31304) ([#2382](https://github.com/Unique-AG/connectors/issues/2382)) ([c349639](https://github.com/Unique-AG/connectors/commit/c349639527b4ab60b685a58b513e002b064f7c98))


### Dependencies

* **deps:** bump @golevelup/ts-vitest from 4.0.1 to 4.0.2 ([#2485](https://github.com/Unique-AG/connectors/issues/2485)) ([ea1aa93](https://github.com/Unique-AG/connectors/commit/ea1aa9364fb56a956b189c79607b2a12c726bf07))
* **deps:** bump node from 26.14.0-trixie@7cac8c49096b to 26.15.0-trixie@dbb2466ce931 ([#2267](https://github.com/Unique-AG/connectors/issues/2267)) ([a6f6b22](https://github.com/Unique-AG/connectors/commit/a6f6b22068508b9d2caf5df61b84c355bdb8772c))
* **deps:** bump node from 26.15.0-trixie@dbb2466ce931 to 26.15.1-trixie@92161bd46fb9 ([#2483](https://github.com/Unique-AG/connectors/issues/2483)) ([c444a45](https://github.com/Unique-AG/connectors/commit/c444a458e3aa40e3823403fa349ce9f9488356f5))
* **main:** bump @biomejs/biome from 2.6.10 to 2.6.11 ([#2329](https://github.com/Unique-AG/connectors/issues/2329)) ([6dfeb92](https://github.com/Unique-AG/connectors/commit/6dfeb92f2c2cb7dc8a6dc80189453036ea7b02ac))

## [3.2.0](https://github.com/Unique-AG/connectors/compare/confluence-connector@3.1.0...confluence-connector@3.2.0) (2026-12-08)


### Features

* **confluence-connector:** rebuild Grafana dashboard around sync health ([#1622](https://github.com/Unique-AG/connectors/issues/1622)) ([ece21d8](https://github.com/Unique-AG/connectors/commit/ece21d858d0039143de9e0c697d5272b98647515))


### Bug Fixes

* **confluence-connector,ci:** count failed syncs and items, and alert on them ([#1621](https://github.com/Unique-AG/connectors/issues/1621)) ([b19c72f](https://github.com/Unique-AG/connectors/commit/b19c72fb15928981a23e36a67cf306c8d97e7920))
* **confluence-connector:** point Unique API error alert at emitted metrics ([#1620](https://github.com/Unique-AG/connectors/issues/1620)) ([56ebf68](https://github.com/Unique-AG/connectors/commit/56ebf68a3dd91833c7c124b708dd1350a1a9429e))


### Dependencies

* **deps:** bump azurerm from 5.13.0 to 5.14.0 ([#1719](https://github.com/Unique-AG/connectors/issues/1719)) ([66e2f41](https://github.com/Unique-AG/connectors/commit/66e2f41280a3f3b1c491119fc3436689cc53abca))
* **deps:** bump azurerm from 5.14.0 to 5.15.0 ([#1927](https://github.com/Unique-AG/connectors/issues/1927)) ([aa6838e](https://github.com/Unique-AG/connectors/commit/aa6838ee2abd419d48e77e13647ecd38409e35c8))
* **deps:** bump azurerm from 5.15.0 to 5.16.0 ([#2123](https://github.com/Unique-AG/connectors/issues/2123)) ([d58c576](https://github.com/Unique-AG/connectors/commit/d58c576c497703061cd1015361bd76a498f179f3))
* **deps:** bump node from 26.13.1-trixie@e18c3ccdf7d7 to 26.13.1-trixie@f8e5d4bb28fa ([#1960](https://github.com/Unique-AG/connectors/issues/1960)) ([e21ada2](https://github.com/Unique-AG/connectors/commit/e21ada2cab541f754755298b08f8025674dfb90e))
* **deps:** bump node from 26.13.1-trixie@f8e5d4bb28fa to 26.14.0-trixie@7cac8c49096b ([#2149](https://github.com/Unique-AG/connectors/issues/2149)) ([70ead78](https://github.com/Unique-AG/connectors/commit/70ead78b7971e1071baf7d8f247bca8f85dc9a80))

## [3.1.0](https://github.com/Unique-AG/connectors/compare/confluence-connector@3.0.4...confluence-connector@3.1.0) (2026-11-12)


### Features

* **ci,main:** gate releases, scan images nightly, and update dependencies nightly ([#1305](https://github.com/Unique-AG/connectors/issues/1305)) ([b3b274c](https://github.com/Unique-AG/connectors/commit/b3b274cf0ab3cecc3a1dece3eff5c116d24d9418))
* **confluence-connector:** redact the deployment's secrets from every log line ([#1445](https://github.com/Unique-AG/connectors/issues/1445)) ([464b934](https://github.com/Unique-AG/connectors/commit/464b934b666cd93d79646ad54daf613648cc21e2))


### Bug Fixes

* **architecture-demo-mcp,backstop-mcp,confluence-connector,hello-mcp,kb-mcp,main,mcp-scaffold,office-365-mcp,outlook-semantic-mcp,sharepoint-connector,teams-mcp,with-intelligence-mcp:** run migrations as argo cd sync hooks after the database ([#1360](https://github.com/Unique-AG/connectors/issues/1360)) ([5264f9f](https://github.com/Unique-AG/connectors/commit/5264f9f14505bbc57d01fe676946daaf63e261f3))


### Dependencies

* **deps:** bump azurerm from 5.11.0 to 5.12.0 ([#1395](https://github.com/Unique-AG/connectors/issues/1395)) ([582a096](https://github.com/Unique-AG/connectors/commit/582a09693c5656b9b016ea8e42a1317f0fd090de))
* **deps:** bump azurerm from 5.12.0 to 5.13.0 ([#1572](https://github.com/Unique-AG/connectors/issues/1572)) ([697230b](https://github.com/Unique-AG/connectors/commit/697230b664bd3098f2a4902e2ae66c5cc028c478))
* **deps:** bump node from 26.12.1-trixie@a98e6fda54fd to 26.13.0-trixie@6d2c7d5d074b ([#1430](https://github.com/Unique-AG/connectors/issues/1430)) ([72e4fc2](https://github.com/Unique-AG/connectors/commit/72e4fc26b28c855225a14e83c57ce575f8d77ff4))
* **deps:** bump node from 26.13.0-trixie@6d2c7d5d074b to 26.13.0-trixie@438603bbb5cd ([#1580](https://github.com/Unique-AG/connectors/issues/1580)) ([2e26f6b](https://github.com/Unique-AG/connectors/commit/2e26f6b75e6692aa38e4f7e423d758547c87c72b))
* **deps:** bump node to 26.13.1 security release ([#1642](https://github.com/Unique-AG/connectors/issues/1642)) ([407761d](https://github.com/Unique-AG/connectors/commit/407761d268c76b3a57f755f245fd7e08bb674278))
* **main:** bump @proventuslabs/nestjs-zod from 2.0.0 to 2.2.0 ([#1390](https://github.com/Unique-AG/connectors/issues/1390)) ([023787c](https://github.com/Unique-AG/connectors/commit/023787cc8c364d1c192d06192a1541940fa77b9e))

## [3.0.4](https://github.com/Unique-AG/connectors/compare/confluence-connector@3.0.3...confluence-connector@3.0.4) (2026-10-28)


### Bug Fixes

* **architecture-demo-mcp,backstop-mcp,confluence-connector,hello-mcp,kb-mcp,office-365-mcp,outlook-semantic-mcp,sharepoint-connector,teams-mcp,with-intelligence-mcp:** bump base chart for network policy sync-wave ordering ([#1307](https://github.com/Unique-AG/connectors/issues/1307)) ([8e9eba5](https://github.com/Unique-AG/connectors/commit/8e9eba588c9052ef87a356a0bd9c575170848ca2))


### Dependencies

* **main:** refresh dependencies and drop unneeded overrides ([#1322](https://github.com/Unique-AG/connectors/issues/1322)) ([a4f2390](https://github.com/Unique-AG/connectors/commit/a4f239000fc35b5809f6c7b50c920ac3c8419ef9))

## [3.0.3](https://github.com/Unique-AG/connectors/compare/confluence-connector@3.0.2...confluence-connector@3.0.3) (2026-10-23)


### Bug Fixes

* **confluence-connector,kyckr-mcp,outlook-semantic-mcp,sharepoint-connector,teams-mcp,temenos-mcp:** bump node to 26.12.1 security release ([#1269](https://github.com/Unique-AG/connectors/issues/1269)) ([c57480f](https://github.com/Unique-AG/connectors/commit/c57480fbd576cbae8a53d35975e01db345f65c7b))


### Dependencies

* bump node in /services/*/deploy ([#1142](https://github.com/Unique-AG/connectors/issues/1142)) ([336dd69](https://github.com/Unique-AG/connectors/commit/336dd694053576d07366c6f0adbf30f45ed95988))
* bump node in /services/*/deploy ([#1232](https://github.com/Unique-AG/connectors/issues/1232)) ([fd0e934](https://github.com/Unique-AG/connectors/commit/fd0e934ec3ad1e9d9cb38a2e5003d6bfae46a4b2))

## [3.0.2](https://github.com/Unique-AG/connectors/compare/confluence-connector@3.0.1...confluence-connector@3.0.2) (2026-09-25)


### Bug Fixes

* **backstop-mcp,confluence-connector,hello-mcp,kb-mcp,office-365-mcp,outlook-semantic-mcp,sharepoint-connector,teams-mcp:** bump base chart dependency to 0.1.0-87990c ([#915](https://github.com/Unique-AG/connectors/issues/915)) ([1bc27a7](https://github.com/Unique-AG/connectors/commit/1bc27a713ab7e2a5bf36671fa1f1f294497c649e))


### Dependencies

* bump node from 26.7.0-trixie-slim to 26.8.1-trixie-slim in /services/confluence-connector/deploy ([#920](https://github.com/Unique-AG/connectors/issues/920)) ([b074c5a](https://github.com/Unique-AG/connectors/commit/b074c5a386ff33c0026f2a264986a10b7233a048))
* bump node in /services/*/deploy ([#1061](https://github.com/Unique-AG/connectors/issues/1061)) ([900cf1d](https://github.com/Unique-AG/connectors/commit/900cf1da2c09c5ccf86724b16472405d7c4e8c11))
* bump node in /services/confluence-connector/deploy ([#996](https://github.com/Unique-AG/connectors/issues/996)) ([0b051f4](https://github.com/Unique-AG/connectors/commit/0b051f4a54096b2b91e9e5f2bea8e41d52444855))
* **deps,ci,main:** update 67 pnpm dependencies within their current majors ([#862](https://github.com/Unique-AG/connectors/issues/862)) ([bef205f](https://github.com/Unique-AG/connectors/commit/bef205f33962020c7a94879c98858fe847aa53a6))
* **deps:** align Node engines, CI, and types with Docker Node 26 ([#849](https://github.com/Unique-AG/connectors/issues/849)) ([0b053a9](https://github.com/Unique-AG/connectors/commit/0b053a99f4540463d5385665c4fe1320ca3ff647))
* **deps:** bump the service-base-images group across 8 directories with 3 updates ([#788](https://github.com/Unique-AG/connectors/issues/788)) ([7187ed7](https://github.com/Unique-AG/connectors/commit/7187ed758f2a1d4114a01e8dd2e414936ea3b5e4))
* put every dependency in the right group, name what was missing, and hold shared versions in the pnpm catalog ([#958](https://github.com/Unique-AG/connectors/issues/958)) ([794092f](https://github.com/Unique-AG/connectors/commit/794092faa348052eddf2be580ed61fc771684b6f))
* remove pnpm from the Node runtime images ([#1035](https://github.com/Unique-AG/connectors/issues/1035)) ([5ad580a](https://github.com/Unique-AG/connectors/commit/5ad580abb79f72f60d4e68a461c301c816692fcd))
* stop shipping dev dependencies in the service images ([#978](https://github.com/Unique-AG/connectors/issues/978)) ([29c1613](https://github.com/Unique-AG/connectors/commit/29c1613b89b5dd0edb0cd2dd92bdf921bf26c18a))
* upgrade biome to 2.5.12 and fix what its new rules flag ([#967](https://github.com/Unique-AG/connectors/issues/967)) ([02bb1dc](https://github.com/Unique-AG/connectors/commit/02bb1dc03307689255d8bbf647fd8b1c611dac67))
* upgrade js-yaml to 5.4.1 ([#961](https://github.com/Unique-AG/connectors/issues/961)) ([47d59cc](https://github.com/Unique-AG/connectors/commit/47d59cc29679027de2d02160b3fac5203780d779))
* upgrade vitest to 5.0.0 and migrate the mocks it breaks ([#970](https://github.com/Unique-AG/connectors/issues/970)) ([9474b72](https://github.com/Unique-AG/connectors/commit/9474b72bc43b99f6e2bf996794145c0aad84f519))

## [3.0.1](https://github.com/Unique-AG/connectors/compare/confluence-connector@3.0.0...confluence-connector@3.0.1) (2026-08-13)


### Bug Fixes

* **confluence-connector,outlook-semantic-mcp,sharepoint-connector,teams-mcp:** allow azurerm v4 or v5 (&gt;= 4, &lt; 6) in remaining modules ([#768](https://github.com/Unique-AG/connectors/issues/768)) ([dcdd34f](https://github.com/Unique-AG/connectors/commit/dcdd34f521aac36ffa7d388c0478b7e4e8237368))
* **confluence-connector:** resolve basic auth username from env references ([#774](https://github.com/Unique-AG/connectors/issues/774)) ([061a714](https://github.com/Unique-AG/connectors/commit/061a71427fa3a167ee4766b7282cce9fc490802d))

## [3.0.0](https://github.com/Unique-AG/connectors/compare/confluence-connector@2.2.0...confluence-connector@3.0.0) (2026-07-07)


### ⚠ BREAKING CHANGES

* **confluence-connector,sharepoint-connector,teams-mcp,outlook-semantic-mcp:** The `values.yaml` structure for all four charts was reorganised in #658. The `connector:` and `server:` alias namespaces were removed; all values now live at the top level under the five-domain layout. Existing `values.yaml` overrides must be updated accordingly.

### Features

* **confluence-connector,sharepoint-connector,teams-mcp,outlook-semantic-mcp,ci,scripts:** migrate helm charts to base library ([#658](https://github.com/Unique-AG/connectors/issues/658)) ([2ff907f](https://github.com/Unique-AG/connectors/commit/2ff907fb3b6793622fe236f33caf37874651e4ec))
* **confluence-connector,sharepoint-connector,teams-mcp,outlook-semantic-mcp:** mark helm chart base-library migration as breaking change ([#680](https://github.com/Unique-AG/connectors/issues/680)) ([4343627](https://github.com/Unique-AG/connectors/commit/4343627911371db4107376a9c2a0fbd2d57aaf1b))


### Bug Fixes

* **confluence-connector:** make mermaid diagrams publishable ([#665](https://github.com/Unique-AG/connectors/issues/665)) ([04f5c32](https://github.com/Unique-AG/connectors/commit/04f5c32025a094ee1ec48059cf145cbe71ecf4dc))
* **deps:** address pnpm audit vulnerabilities ([#650](https://github.com/Unique-AG/connectors/issues/650)) ([f7cbc71](https://github.com/Unique-AG/connectors/commit/f7cbc71e8ada8778548d8f1d064753ca5355dc25))

## [2.2.0](https://github.com/Unique-AG/connectors/compare/confluence-connector@2.1.0...confluence-connector@2.2.0) (2026-06-17)


### Features

* **ci,sharepoint-connector,confluence-connector:** publish helm charts to getunique ([#606](https://github.com/Unique-AG/connectors/issues/606)) ([72823c7](https://github.com/Unique-AG/connectors/commit/72823c73e4916ee084e24103684c24a4e803f935))
* **confluence-connector,deps,main:** inline page image attachments as base64 data URIs ([#563](https://github.com/Unique-AG/connectors/issues/563)) ([fb39e72](https://github.com/Unique-AG/connectors/commit/fb39e72792109752446f5f2b52742619e0b4b755))

## [2.1.0](https://github.com/Unique-AG/connectors/compare/confluence-connector@2.0.1...confluence-connector@2.1.0) (2026-06-03)


### Features

* **confluence-connector:** add HTTP Basic auth for data-center ([#597](https://github.com/Unique-AG/connectors/issues/597)) ([75b8beb](https://github.com/Unique-AG/connectors/commit/75b8beb714f2b61ebe510c895f3a82754e705849))

## [2.0.1](https://github.com/Unique-AG/connectors/compare/confluence-connector@2.0.0...confluence-connector@2.0.1) (2026-06-03)


### Bug Fixes

* **confluence-connector:** include release name in ConfigMap names ([#596](https://github.com/Unique-AG/connectors/issues/596)) ([722c6f6](https://github.com/Unique-AG/connectors/commit/722c6f6caa894383f18b48c06e6a60286f72379e))

## [2.0.0](https://github.com/Unique-AG/connectors/compare/confluence-connector@2.0.0-alpha.8...confluence-connector@2.0.0) (2026-05-15)


### Bug Fixes

* **confluence-connector:** bump to 2.0.0 ([#551](https://github.com/Unique-AG/connectors/issues/551)) ([ebe5b74](https://github.com/Unique-AG/connectors/commit/ebe5b74573106de785129b470bb795e3341b143d))
* **confluence-connector:** release as 2.0.0 ([#553](https://github.com/Unique-AG/connectors/issues/553)) ([85d72b7](https://github.com/Unique-AG/connectors/commit/85d72b7c1b508b7a027f1e8813989a5f38d6fb3a))


### Tests

* **confluence-connector:** cover parseScopeExternalId prefix-only input ([#555](https://github.com/Unique-AG/connectors/issues/555)) ([4d2e4bf](https://github.com/Unique-AG/connectors/commit/4d2e4bf31c117981cce062b92abd6a6a44900d3d))

## [2.0.0-alpha.8](https://github.com/Unique-AG/connectors/compare/confluence-connector@2.0.0-alpha.7...confluence-connector@2.0.0-alpha.8) (2026-05-15)


### Features

* **confluence-connector,unique-api,main:** migrate child scopes when root scopeId changes ([#506](https://github.com/Unique-AG/connectors/issues/506)) ([ad4c9ac](https://github.com/Unique-AG/connectors/commit/ad4c9ac20aa6f5d40ca4d53585960e91ae6085ec))


### Bug Fixes

* **confluence-connector,unique-api,utils,logger,deps:** sanitize errors in logging ([#488](https://github.com/Unique-AG/connectors/issues/488)) ([74044db](https://github.com/Unique-AG/connectors/commit/74044db824bf0e792395502beed2e80b473e2ce7))

## [2.0.0-alpha.7](https://github.com/Unique-AG/connectors/compare/confluence-connector@2.0.0-alpha.6...confluence-connector@2.0.0-alpha.7) (2026-04-29)


### ⚠ BREAKING CHANGES

* **confluence-connector,unique-api:** `ingestion.attachments.allowedExtensions` has been renamed to `ingestion.attachments.allowedMimeTypes` and now expects MIME type strings instead of file extensions. Operators with custom values in their tenant YAML must migrate. Default values are now MIME types covering PDF, DOCX, XLSX, PPTX, plain text, CSV, HTML, PNG, and JPEG. Legacy `.ppt` (Office 97-2003, `application/vnd.ms-powerpoint`) is no longer in defaults; it was previously matched by extension but rejected by `node-ingestion`'s public API gate, so it was already non-functional end-to-end. The connector is still alpha (`prerelease: true`), so no compatibility shim is provided.

### Features

* **confluence-connector,deps:** add /health endpoint with sync, connectivity, and Unique API indicators ([#493](https://github.com/Unique-AG/connectors/issues/493)) ([e41c707](https://github.com/Unique-AG/connectors/commit/e41c70723dcd9104e3432b6cfa0c1aa852618f40))
* **confluence-connector,unique-api:** implement content cleanup for deleted tenants ([#370](https://github.com/Unique-AG/connectors/issues/370)) ([0fbcbdf](https://github.com/Unique-AG/connectors/commit/0fbcbdf0e4ecaeef4bf86aa7f4562efc315a7162))
* **confluence-connector,unique-api:** ingest images and switch attachment filter to MIME types ([#494](https://github.com/Unique-AG/connectors/issues/494)) ([530caee](https://github.com/Unique-AG/connectors/commit/530caeeb4735ef19bda8e246ec2c9b0811eb29de))


### Bug Fixes

* **confluence-connector:** downgrade noisy skip logs to debug level ([#481](https://github.com/Unique-AG/connectors/issues/481)) ([8233745](https://github.com/Unique-AG/connectors/commit/82337452a50fbc4986ddd04be3a67c5443f5ce5a))
* **confluence-connector:** improve observability during long syncs ([#482](https://github.com/Unique-AG/connectors/issues/482)) ([cb5310e](https://github.com/Unique-AG/connectors/commit/cb5310e877a8b9024859dcff073aaf6d696a5a4d))
* **confluence-connector:** namespace dashboard configmap key to avoid sidecar file collision ([#483](https://github.com/Unique-AG/connectors/issues/483)) ([c45627a](https://github.com/Unique-AG/connectors/commit/c45627ae82521df46a9299973cd8331cb2656a55))
* **confluence-connector:** request JSON from DC applinks manifest endpoint ([#484](https://github.com/Unique-AG/connectors/issues/484)) ([bd3cd23](https://github.com/Unique-AG/connectors/commit/bd3cd23233881d66ba0b823c7062dac4ebeef4e6))

## [2.0.0-alpha.6](https://github.com/Unique-AG/connectors/compare/confluence-connector@2.0.0-alpha.5...confluence-connector@2.0.0-alpha.6) (2026-04-17)


### Bug Fixes

* **confluence-connector:** add typeid-js dependency required by @unique-ag/utils/zod ([#480](https://github.com/Unique-AG/connectors/issues/480)) ([6370be9](https://github.com/Unique-AG/connectors/commit/6370be948ffefbdde5b2920c1b5b08a2cb903d40))

## [2.0.0-alpha.5](https://github.com/Unique-AG/connectors/compare/confluence-connector@2.0.0-alpha.4...confluence-connector@2.0.0-alpha.5) (2026-04-17)


### Features

* **confluence-connector,utils,deps:** add HTTP proxy support ([#394](https://github.com/Unique-AG/connectors/issues/394)) ([ddee2ca](https://github.com/Unique-AG/connectors/commit/ddee2ca32c6474f1d0c2fa4ac4bf8908ab1ee6df))
* **confluence-connector:** add metrics and Grafana dashboard ([#395](https://github.com/Unique-AG/connectors/issues/395)) ([cb765d5](https://github.com/Unique-AG/connectors/commit/cb765d5a6897073cc566eed3a6a7e6676e625ef1))
* **confluence-connector:** set external ID on root scope and validate instance ownership ([#435](https://github.com/Unique-AG/connectors/issues/435)) ([2ffeb74](https://github.com/Unique-AG/connectors/commit/2ffeb74c29dd9fb7b009c647eb48ed083af60c28))


### Bug Fixes

* **confluence-connector:** allow deletion guard to pass when new files are being added ([#368](https://github.com/Unique-AG/connectors/issues/368)) ([b57683c](https://github.com/Unique-AG/connectors/commit/b57683c27d13c32c847758cb77be52c65a00dcfa))
* **confluence-connector:** clean up orphaned files and scopes when spaces are removed ([#421](https://github.com/Unique-AG/connectors/issues/421)) ([b72b99d](https://github.com/Unique-AG/connectors/commit/b72b99d70e07b6e568680173dabc74d54c05f18c))
* **confluence-connector:** clean up registered content after failed upload or finalization ([#381](https://github.com/Unique-AG/connectors/issues/381)) ([b78cebb](https://github.com/Unique-AG/connectors/commit/b78cebb2017726f653901392a2561b618399d6a1))
* **confluence-connector:** remove os_authType=basic from Data Center API URLs ([#457](https://github.com/Unique-AG/connectors/issues/457)) ([542ff07](https://github.com/Unique-AG/connectors/commit/542ff074aa8ce4b050bede6092a62e350763d292))
* **deps:** enable stripLeadingPaths in SWC builder for all services ([#458](https://github.com/Unique-AG/connectors/issues/458)) ([caa3abc](https://github.com/Unique-AG/connectors/commit/caa3abc26b9aea44dede0ce89101df64b3f97b77))
* **deps:** resolve Dependabot security alerts for multiple transitive dependencies ([#449](https://github.com/Unique-AG/connectors/issues/449)) ([c800b51](https://github.com/Unique-AG/connectors/commit/c800b51439145282cababd491a6fba1a84a748a9))
* **deps:** resolve Dependabot security alerts for undici, path-to-regexp, orval, minimatch, and brace-expansion ([#432](https://github.com/Unique-AG/connectors/issues/432)) ([5cd9c0f](https://github.com/Unique-AG/connectors/commit/5cd9c0fdc3230de591b28574fccabb7df2cd2cce))
* **deps:** resolve Dependabot security alerts related to jsonwebtoken, js-yaml and @nestjs/ libraries ([#446](https://github.com/Unique-AG/connectors/issues/446)) ([44835ec](https://github.com/Unique-AG/connectors/commit/44835ec851589e2288fd2e1551ca22edb148190e))
* **deps:** upgrade nestjs-otel to v8 to resolve systeminformation CVEs ([#471](https://github.com/Unique-AG/connectors/issues/471)) ([ec584a9](https://github.com/Unique-AG/connectors/commit/ec584a95427b3a9989387c548d654c8b4fbbd775))

## [2.0.0-alpha.4](https://github.com/Unique-AG/connectors/compare/confluence-connector@2.0.0-alpha.3...confluence-connector@2.0.0-alpha.4) (2026-03-17)


### Features

* **confluence-connector:** file attachment ingestion ([#358](https://github.com/Unique-AG/connectors/issues/358)) ([69cdaff](https://github.com/Unique-AG/connectors/commit/69cdaff68bd972ec84e09e21d1cbc630239e3d42))

## [2.0.0-alpha.3](https://github.com/Unique-AG/connectors/compare/confluence-connector@2.0.0-alpha.2...confluence-connector@2.0.0-alpha.3) (2026-03-16)


### Bug Fixes

* **confluence-connector:** align v2 with v1 for DC space types, label sorting, and blog posts ([#350](https://github.com/Unique-AG/connectors/issues/350)) ([73698f3](https://github.com/Unique-AG/connectors/commit/73698f31b707e0f9cd56305bf9ad10acb667199b))
* **confluence-connector:** bring in the totalFilesInUnique deletion guard logic from sharepoint-connector ([#347](https://github.com/Unique-AG/connectors/issues/347)) ([af98e39](https://github.com/Unique-AG/connectors/commit/af98e390dad18624987d086e9d3e18909a294e2e))

## [2.0.0-alpha.2](https://github.com/Unique-AG/connectors/compare/confluence-connector@2.0.0-alpha.1...confluence-connector@2.0.0-alpha.2) (2026-03-10)


### Bug Fixes

* **confluence-connector:** correctWriteUrl when using cluster_local ([#345](https://github.com/Unique-AG/connectors/issues/345)) ([2bde377](https://github.com/Unique-AG/connectors/commit/2bde37745f499c1d2b88ffbe9ad8e7439e12ff09))

## [2.0.0-alpha.1](https://github.com/Unique-AG/connectors/compare/confluence-connector@2.0.0-alpha.0...confluence-connector@2.0.0-alpha.1) (2026-03-10)


### ⚠ BREAKING CHANGES

* **sharepoint-connector,outlook-mcp,factset-mcp:** all git tags no longer include the version 'v'. In a future version, all releases will also not include the v anymore.

### Features

* **confluence-connector,ci,main,deps:** scaffold NestJS project with tenant configuration loading ([#258](https://github.com/Unique-AG/connectors/issues/258)) ([63713b7](https://github.com/Unique-AG/connectors/commit/63713b7dc0d260ceb5e29ceb32196adc4147e717))
* **confluence-connector,deps:** implement multi-tenancy and confluence scanning for DC and Cloud ([#284](https://github.com/Unique-AG/connectors/issues/284)) ([e0f8703](https://github.com/Unique-AG/connectors/commit/e0f87038caf4825d390d51307a8270019183b501))
* **confluence-connector,unique-api,utils,deps:** implement ingestion pipeline ([#305](https://github.com/Unique-AG/connectors/issues/305)) ([7d2c64c](https://github.com/Unique-AG/connectors/commit/7d2c64c1f4248e06a822a7d827715c4ae001eeec))
* **confluence-connector:** add Terraform module for Key Vault secret provisioning ([#339](https://github.com/Unique-AG/connectors/issues/339)) ([ce2241e](https://github.com/Unique-AG/connectors/commit/ce2241ebb8614640f3c7cdb5a6e35a2f17c344a3))
* **sharepoint-connector,outlook-mcp,factset-mcp:** remove v in tags ([#168](https://github.com/Unique-AG/connectors/issues/168)) ([2f56700](https://github.com/Unique-AG/connectors/commit/2f5670000c968d8bf0e0051eeb47766f586c84cc))
