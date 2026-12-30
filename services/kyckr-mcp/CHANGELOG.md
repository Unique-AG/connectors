# Changelog

## [0.1.3](https://github.com/Unique-AG/connectors/compare/kyckr-mcp@0.1.2...kyckr-mcp@0.1.3) (2026-12-30)


### Features

* **main:** add correlation ids and one default observability setup to mcp_observability (UN-30886) ([#2141](https://github.com/Unique-AG/connectors/issues/2141)) ([72551d7](https://github.com/Unique-AG/connectors/commit/72551d75c075f2ffd9b4db9b6ae58255134b2c43))
* **main:** add LOG_FORMAT=pretty for readable, coloured local console logs (UN-30885) ([#2165](https://github.com/Unique-AG/connectors/issues/2165)) ([f8fe5f3](https://github.com/Unique-AG/connectors/commit/f8fe5f3451c53285ec33994b66ebf1e538798672))
* **main:** let every connector with a database log in to Postgres with workload identity [UN-24478] ([#2506](https://github.com/Unique-AG/connectors/issues/2506)) ([01cc17e](https://github.com/Unique-AG/connectors/commit/01cc17ed945644765ca1ca3194c4e5c59db6efcf))


### Bug Fixes

* **ci,deps,packages:** fix the deps nightly and close open scan findings (UN-31353) ([#2185](https://github.com/Unique-AG/connectors/issues/2185)) ([918fa28](https://github.com/Unique-AG/connectors/commit/918fa283e32151b07c9f8aeb7dd9c93d301188c5))
* **main:** bump the base chart to 0.1.0-ae375d in every service chart (UN-31304) ([#2382](https://github.com/Unique-AG/connectors/issues/2382)) ([c349639](https://github.com/Unique-AG/connectors/commit/c349639527b4ab60b685a58b513e002b064f7c98))
* **main:** hold payload loggers at WARNING in mcp_observability, child loggers included (UN-30889) ([#2138](https://github.com/Unique-AG/connectors/issues/2138)) ([682812f](https://github.com/Unique-AG/connectors/commit/682812f999bd999c9f9efa9cdd10462d70cea7bd))
* **main:** redact log values by field name, and secret shapes by default (UN-30887) ([#2140](https://github.com/Unique-AG/connectors/issues/2140)) ([215a329](https://github.com/Unique-AG/connectors/commit/215a329508f67cb07ab1882956dcc8f262192451))
* **packages,deps:** read OpenAPI specs whose YAML keys are numbers (UN-31311) ([#2172](https://github.com/Unique-AG/connectors/issues/2172)) ([35ee014](https://github.com/Unique-AG/connectors/commit/35ee014c51a412bd7ee19e6003f09cf0dae6abab))
* **services,mcp-scaffold:** turn off the FastMCP update check in every MCP chart ([#2168](https://github.com/Unique-AG/connectors/issues/2168)) ([aa802bf](https://github.com/Unique-AG/connectors/commit/aa802bf65d39a9b5e8348198d8babf855b6bf7df))


### Dependencies

* **deps:** bump argcomplete from 3.8.0 to 3.9.1 ([#2296](https://github.com/Unique-AG/connectors/issues/2296)) ([c28d1dd](https://github.com/Unique-AG/connectors/commit/c28d1dd6eeebdf001e391b66a97efde2949ded8f))
* **deps:** bump argcomplete from 3.9.1 to 3.9.3 ([#2493](https://github.com/Unique-AG/connectors/issues/2493)) ([b4f237e](https://github.com/Unique-AG/connectors/commit/b4f237eddd04e00ed35b1e03bb56300bc04da09d))
* **deps:** bump black from 26.10.1 to 26.12.0 ([#2206](https://github.com/Unique-AG/connectors/issues/2206)) ([c6d8aaa](https://github.com/Unique-AG/connectors/commit/c6d8aaab385c6e794ad34d68d4a355102af1400e))
* **deps:** bump caio from 0.12.10 to 1.0.0 ([#2374](https://github.com/Unique-AG/connectors/issues/2374)) ([9b79a2c](https://github.com/Unique-AG/connectors/commit/9b79a2c4298d8e8c9ea478f82c694f139604cef6))
* **deps:** bump caio from 1.0.0 to 1.0.1 ([#2599](https://github.com/Unique-AG/connectors/issues/2599)) ([1527ffa](https://github.com/Unique-AG/connectors/commit/1527ffa68d259d6262e3f3df79c2f77472a18a27))
* **deps:** bump cyclopts from 5.7.3 to 5.7.4 ([#2297](https://github.com/Unique-AG/connectors/issues/2297)) ([254615d](https://github.com/Unique-AG/connectors/commit/254615d1cce833ce1e698411630c8665af6dae4b))
* **deps:** bump cyclopts from 5.7.4 to 5.7.5 ([#2318](https://github.com/Unique-AG/connectors/issues/2318)) ([2b3a4f5](https://github.com/Unique-AG/connectors/commit/2b3a4f5d24ca1e596fab7c4484cea755a5503cd1))
* **deps:** bump cyclopts from 5.7.4 to 5.8.0 ([#2423](https://github.com/Unique-AG/connectors/issues/2423)) ([1bd039c](https://github.com/Unique-AG/connectors/commit/1bd039c6fcfcfc35bb02932aa059b254e3e6dabb))
* **deps:** bump cyclopts from 5.8.0 to 5.8.1 ([#2468](https://github.com/Unique-AG/connectors/issues/2468)) ([5c94660](https://github.com/Unique-AG/connectors/commit/5c9466031cfed12a5749d03753326616161de120))
* **deps:** bump datamodel-code-generator from 0.113.0 to 0.114.0 ([#2458](https://github.com/Unique-AG/connectors/issues/2458)) ([e50b337](https://github.com/Unique-AG/connectors/commit/e50b33798126ea9e28823e942bde661801babe46))
* **deps:** bump datamodel-code-generator from 0.114.0 to 0.115.0 ([#2511](https://github.com/Unique-AG/connectors/issues/2511)) ([3b28811](https://github.com/Unique-AG/connectors/commit/3b2881117312cbc48423787987dfb1446951ab87))
* **deps:** bump datamodel-code-generator from 0.86.0 to 0.113.0 ([#2417](https://github.com/Unique-AG/connectors/issues/2417)) ([9d8dd91](https://github.com/Unique-AG/connectors/commit/9d8dd91f4822c8e9bdaaea9226a68da679d03a44))
* **deps:** bump fastmcp packages ([#2289](https://github.com/Unique-AG/connectors/issues/2289)) ([40aa4c9](https://github.com/Unique-AG/connectors/commit/40aa4c95c2cb2f8d2190a895d0a98d49758e8bd0))
* **deps:** bump fastmcp packages ([#2541](https://github.com/Unique-AG/connectors/issues/2541)) ([8965ade](https://github.com/Unique-AG/connectors/commit/8965aded8624ac52a88bded6f5b317cc6241e6a5))
* **deps:** bump grimp from 3.20 to 3.21 ([#2320](https://github.com/Unique-AG/connectors/issues/2320)) ([55b684b](https://github.com/Unique-AG/connectors/commit/55b684b245f6f85a208062a9b7f1c9868b85af6a))
* **deps:** bump httpx2 packages ([#2232](https://github.com/Unique-AG/connectors/issues/2232)) ([0236f29](https://github.com/Unique-AG/connectors/commit/0236f29df89c0909117cc6dd0d6f38cbabe1e4e9))
* **deps:** bump idna from 3.21 to 3.22 ([#2298](https://github.com/Unique-AG/connectors/issues/2298)) ([f614439](https://github.com/Unique-AG/connectors/commit/f6144391c87f310b9d08c8e81599d06f9046016f))
* **deps:** bump markdown-it-py from 4.3.0 to 4.4.0 ([#2412](https://github.com/Unique-AG/connectors/issues/2412)) ([dcfea35](https://github.com/Unique-AG/connectors/commit/dcfea352d29604613074a4086fbce98070c11ca6))
* **deps:** bump opentelemetry packages ([#2204](https://github.com/Unique-AG/connectors/issues/2204)) ([ee60c3f](https://github.com/Unique-AG/connectors/commit/ee60c3f0619b52fda5fa0b7ee2c8b4bc6bde55a4))
* **deps:** bump opentelemetry packages ([#2431](https://github.com/Unique-AG/connectors/issues/2431)) ([187ee58](https://github.com/Unique-AG/connectors/commit/187ee58b74f9acf2e3adb0efa8d51671556e28ba))
* **deps:** bump platformdirs from 4.14.10 to 4.16.0 ([#2426](https://github.com/Unique-AG/connectors/issues/2426)) ([004c296](https://github.com/Unique-AG/connectors/commit/004c296ad059da9b6a8d9d762166266e429d4b1e))
* **deps:** bump platformdirs from 4.14.9 to 4.14.10 ([#2276](https://github.com/Unique-AG/connectors/issues/2276)) ([16e9ef9](https://github.com/Unique-AG/connectors/commit/16e9ef9d359b2a17a8f6df7221db2a642925de99))
* **deps:** bump prometheus-client from 0.26.0 to 0.27.0 ([#2396](https://github.com/Unique-AG/connectors/issues/2396)) ([d628392](https://github.com/Unique-AG/connectors/commit/d628392c1a2833d2e38c27ff464edade9d0b1931))
* **deps:** bump protobuf from 7.36.2 to 7.37.0 ([#2277](https://github.com/Unique-AG/connectors/issues/2277)) ([17dfab2](https://github.com/Unique-AG/connectors/commit/17dfab216e5fde4c3bfc986767e5976b3597f023))
* **deps:** bump protobuf from 7.37.0 to 7.37.1 ([#2470](https://github.com/Unique-AG/connectors/issues/2470)) ([ff0b413](https://github.com/Unique-AG/connectors/commit/ff0b4135c690ed4213f4a25910749268caef85f2))
* **deps:** bump py-key-value-aio from 0.4.6 to 0.5.0 ([#2205](https://github.com/Unique-AG/connectors/issues/2205)) ([8c2fd1e](https://github.com/Unique-AG/connectors/commit/8c2fd1efce7fe03edc0d9c39545c5073e9e36ef0))
* **deps:** bump pygments from 2.21.0 to 2.21.1 ([#2547](https://github.com/Unique-AG/connectors/issues/2547)) ([845e62f](https://github.com/Unique-AG/connectors/commit/845e62f52e22236f5adf91fa09306e69492e436b))
* **deps:** bump python-multipart from 0.0.34 to 0.0.36 ([#2440](https://github.com/Unique-AG/connectors/issues/2440)) ([3146a5e](https://github.com/Unique-AG/connectors/commit/3146a5e62e2e8758f19a7249e01537c8b7804e77))
* **deps:** bump python-multipart from 0.0.36 to 0.0.37 ([#2471](https://github.com/Unique-AG/connectors/issues/2471)) ([2c71d39](https://github.com/Unique-AG/connectors/commit/2c71d393d271e574f664fbc8e590ecd81aa348b4))
* **deps:** bump pyyaml from 6.0.4 to 6.0.5 ([#2364](https://github.com/Unique-AG/connectors/issues/2364)) ([f70b549](https://github.com/Unique-AG/connectors/commit/f70b549c5dfa82508ea09677eaf26edf6fc31e2e))
* **deps:** bump ruff from 0.17.6 to 0.17.7 ([#2290](https://github.com/Unique-AG/connectors/issues/2290)) ([a79fe02](https://github.com/Unique-AG/connectors/commit/a79fe022a7d8e6c6c8510a23c90a0a5b82028765))
* **deps:** bump ruff from 0.17.7 to 0.17.8 ([#2433](https://github.com/Unique-AG/connectors/issues/2433)) ([4a569f2](https://github.com/Unique-AG/connectors/commit/4a569f2581ae6d64073452bf9510e8baaa7656b1))
* **deps:** bump sse-starlette from 3.7.1 to 3.7.2 ([#2334](https://github.com/Unique-AG/connectors/issues/2334)) ([61e966c](https://github.com/Unique-AG/connectors/commit/61e966cf3f39d23b98da1865b6b4162ec448ec89))
* **deps:** bump sse-starlette from 3.7.1 to 4.0.1 ([#2387](https://github.com/Unique-AG/connectors/issues/2387)) ([ac675ec](https://github.com/Unique-AG/connectors/commit/ac675ec3ef3917ab5a377e72afebfa09291cd264))
* **deps:** bump sse-starlette from 4.0.1 to 4.0.3 ([#2590](https://github.com/Unique-AG/connectors/issues/2590)) ([15a78e8](https://github.com/Unique-AG/connectors/commit/15a78e8fa067ad9de42538dfe0e9f642d77347df))
* **deps:** bump starlette from 1.10.0 to 1.11.1 ([#2459](https://github.com/Unique-AG/connectors/issues/2459)) ([411f95e](https://github.com/Unique-AG/connectors/commit/411f95e58176d2e7a15558ec0dfa6888735da515))
* **deps:** bump starlette from 1.11.1 to 1.11.2 ([#2489](https://github.com/Unique-AG/connectors/issues/2489)) ([f4d62c9](https://github.com/Unique-AG/connectors/commit/f4d62c9631aeb772eea18753c8b80622ac726640))
* **deps:** bump typeguard from 4.6.1 to 4.7.0 ([#2208](https://github.com/Unique-AG/connectors/issues/2208)) ([0605024](https://github.com/Unique-AG/connectors/commit/06050246d23066c9b54af9054a17e3402662faec))
* **deps:** bump uncalled-for from 0.6.4 to 0.7.0 ([#2381](https://github.com/Unique-AG/connectors/issues/2381)) ([ccf6070](https://github.com/Unique-AG/connectors/commit/ccf60709d87d12762ef8a0e3a5ab6d1d73c7d35e))
* **deps:** bump urllib3 from 2.8.0 to 2.8.1 ([#2398](https://github.com/Unique-AG/connectors/issues/2398)) ([2c832ee](https://github.com/Unique-AG/connectors/commit/2c832ee24eb24361cd4460b7ff9e8da2896a18da))
* **deps:** bump uvicorn from 0.55.0 to 0.58.0 ([#2401](https://github.com/Unique-AG/connectors/issues/2401)) ([b1f9a7d](https://github.com/Unique-AG/connectors/commit/b1f9a7ddf7acf7197f86dc2b22cc53ca12bede2a))
* **deps:** bump uvloop from 0.23.0 to 0.24.0 ([#2263](https://github.com/Unique-AG/connectors/issues/2263)) ([5d95857](https://github.com/Unique-AG/connectors/commit/5d958577f64aa11cf202b23240b3abd0d0a53a75))
* **main:** bump fastmcp packages ([#2306](https://github.com/Unique-AG/connectors/issues/2306)) ([82f4130](https://github.com/Unique-AG/connectors/commit/82f4130bcb0ea4c6af014b32e323cbb29789f0f9))
* **main:** bump import-linter from 2.17 to 2.18 ([#2439](https://github.com/Unique-AG/connectors/issues/2439)) ([06ed9fc](https://github.com/Unique-AG/connectors/commit/06ed9fcd2b8e74e15cfb4973399d6b908bce2ed1))
* **main:** bump python from 3.14-slim-trixie@03d49e06b761 to 3.14-slim-trixie@f184ac0582d6 ([#2484](https://github.com/Unique-AG/connectors/issues/2484)) ([4bfd186](https://github.com/Unique-AG/connectors/commit/4bfd1868c4805e23e35b81bf7471cfa3a638f6d7))
* **main:** bump python from 3.14-slim-trixie@f57c4c23b985 to 3.14-slim-trixie@03d49e06b761 ([#2304](https://github.com/Unique-AG/connectors/issues/2304)) ([925f15a](https://github.com/Unique-AG/connectors/commit/925f15ad40571912683ffb8af1bea4acb182c765))

## [0.1.2](https://github.com/Unique-AG/connectors/compare/kyckr-mcp@0.1.1...kyckr-mcp@0.1.2) (2026-12-08)


### Features

* **kyckr-mcp:** add mcpConfig.zitadel.clientId to the chart (UN-29516) ([#1892](https://github.com/Unique-AG/connectors/issues/1892)) ([770f565](https://github.com/Unique-AG/connectors/commit/770f565dd75a1f379285a2756e0e57c0e4e65740))
* **kyckr-mcp:** add the Key Vault secrets Terraform module (UN-29516) ([#1915](https://github.com/Unique-AG/connectors/issues/1915)) ([84dfe57](https://github.com/Unique-AG/connectors/commit/84dfe57faa8fe0e223a2593e01c5449361285ba9))
* **main:** move Zitadel sign-in into mcp-auth ([#1944](https://github.com/Unique-AG/connectors/issues/1944)) ([0386b85](https://github.com/Unique-AG/connectors/commit/0386b85c3415ab83c04399d3330aed3bf2b59bc9))
* **main:** replace the NestJS kyckr-mcp with one built on the MCP scaffold (UN-29515) ([#1709](https://github.com/Unique-AG/connectors/issues/1709)) ([70ea7ae](https://github.com/Unique-AG/connectors/commit/70ea7ae3e1c805c879faeadceedfb8cf0bb2483b))


### Dependencies

* **deps:** bump argcomplete from 3.7.2 to 3.8.0 ([#1900](https://github.com/Unique-AG/connectors/issues/1900)) ([d61b0c4](https://github.com/Unique-AG/connectors/commit/d61b0c4fbb073e9f77cde8728a27de700b20f3c9))
* **deps:** bump authlib from 1.9.7 to 1.9.10 ([#1901](https://github.com/Unique-AG/connectors/issues/1901)) ([9a0f122](https://github.com/Unique-AG/connectors/commit/9a0f122cfc6aa301d86e61284149427d3ece1463))
* **deps:** bump azurerm from 5.14.0 to 5.15.0 ([#1927](https://github.com/Unique-AG/connectors/issues/1927)) ([aa6838e](https://github.com/Unique-AG/connectors/commit/aa6838ee2abd419d48e77e13647ecd38409e35c8))
* **deps:** bump azurerm from 5.15.0 to 5.16.0 ([#2123](https://github.com/Unique-AG/connectors/issues/2123)) ([d58c576](https://github.com/Unique-AG/connectors/commit/d58c576c497703061cd1015361bd76a498f179f3))
* **deps:** bump certifi from 2026.10.23 to 2026.11.20 ([#1895](https://github.com/Unique-AG/connectors/issues/1895)) ([b7d827d](https://github.com/Unique-AG/connectors/commit/b7d827d8d5a014dc20c8841a7dd5cd4c2c55f5de))
* **deps:** bump charset-normalizer from 3.5.2 to 3.5.3 ([#2080](https://github.com/Unique-AG/connectors/issues/2080)) ([9fed188](https://github.com/Unique-AG/connectors/commit/9fed1888aae9d41ccaf9c5ff4e6986249a119dcd))
* **deps:** bump cyclopts from 5.5.1 to 5.5.2 ([#1902](https://github.com/Unique-AG/connectors/issues/1902)) ([6b9b451](https://github.com/Unique-AG/connectors/commit/6b9b45197066b6b7e436e4be7a1a15dc007121b2))
* **deps:** bump cyclopts from 5.5.2 to 5.7.2 ([#2119](https://github.com/Unique-AG/connectors/issues/2119)) ([9ebf529](https://github.com/Unique-AG/connectors/commit/9ebf529ad6a246c19a2b146ad79f9eb30a330699))
* **deps:** bump cyclopts from 5.7.2 to 5.7.3 ([#2163](https://github.com/Unique-AG/connectors/issues/2163)) ([87f1602](https://github.com/Unique-AG/connectors/commit/87f1602accca7f69b27504df97c4c5faf02a6977))
* **deps:** bump exceptiongroup from 1.3.1 to 1.3.2 ([#1903](https://github.com/Unique-AG/connectors/issues/1903)) ([f869dbc](https://github.com/Unique-AG/connectors/commit/f869dbc74657054737196077cfc2f54309a64185))
* **deps:** bump fastmcp packages ([#2153](https://github.com/Unique-AG/connectors/issues/2153)) ([1a830d8](https://github.com/Unique-AG/connectors/commit/1a830d847426121f3e357fded80e7bdb13f49eae))
* **deps:** bump filelock from 4.2.10 to 4.3.0 ([#1904](https://github.com/Unique-AG/connectors/issues/1904)) ([4a5e291](https://github.com/Unique-AG/connectors/commit/4a5e291583f7760f9f6f8e9f103a21000ad52888))
* **deps:** bump httpx2 from 2.16.2 to 2.17.1 ([#2116](https://github.com/Unique-AG/connectors/issues/2116)) ([a4814ea](https://github.com/Unique-AG/connectors/commit/a4814ea90600159b7570a6a0ff2314333b2c5c94))
* **deps:** bump httpx2 from 2.17.1 to 2.18.0 ([#2154](https://github.com/Unique-AG/connectors/issues/2154)) ([e522ec1](https://github.com/Unique-AG/connectors/commit/e522ec16606d47656db2cbebd51169bb22fbe377))
* **deps:** bump idna from 3.20 to 3.21 ([#2130](https://github.com/Unique-AG/connectors/issues/2130)) ([8ee7172](https://github.com/Unique-AG/connectors/commit/8ee7172789d869dbe99b9d5502102ec77a91f635))
* **deps:** bump import-linter from 2.16 to 2.17 ([#1905](https://github.com/Unique-AG/connectors/issues/1905)) ([70b419a](https://github.com/Unique-AG/connectors/commit/70b419a78918bd39957bae15139a1b6860ff42bf))
* **deps:** bump node to 26.13.1 security release ([#1642](https://github.com/Unique-AG/connectors/issues/1642)) ([407761d](https://github.com/Unique-AG/connectors/commit/407761d268c76b3a57f755f245fd7e08bb674278))
* **deps:** bump opentelemetry packages ([#2099](https://github.com/Unique-AG/connectors/issues/2099)) ([cbc4cfb](https://github.com/Unique-AG/connectors/commit/cbc4cfb9a9cf863637547e9336750ff4a2d07cf2))
* **deps:** bump packaging from 26.3 to 26.4 ([#2084](https://github.com/Unique-AG/connectors/issues/2084)) ([b787013](https://github.com/Unique-AG/connectors/commit/b787013c6cac61820477c9f45cc77ced5ee45bf2))
* **deps:** bump platformdirs from 4.14.5 to 4.14.8 ([#1906](https://github.com/Unique-AG/connectors/issues/1906)) ([b6c6a1e](https://github.com/Unique-AG/connectors/commit/b6c6a1eb694b5cacbb3dcf529d9700eea5b8ea5f))
* **deps:** bump platformdirs from 4.14.8 to 4.14.9 ([#2085](https://github.com/Unique-AG/connectors/issues/2085)) ([765dd87](https://github.com/Unique-AG/connectors/commit/765dd876f1ecf57b07cf60e15c62906392b29bc5))
* **deps:** bump pydantic-settings from 2.16.3 to 2.16.4 ([#2125](https://github.com/Unique-AG/connectors/issues/2125)) ([8320a0f](https://github.com/Unique-AG/connectors/commit/8320a0f4b5b296ae25d90f6a30be9440e9731f74))
* **deps:** bump pytest-asyncio from 1.4.1.post1 to 1.5.0 ([#1896](https://github.com/Unique-AG/connectors/issues/1896)) ([eff732b](https://github.com/Unique-AG/connectors/commit/eff732bfc6877a0506be086849bcc69c9edcedba))
* **deps:** bump python-multipart from 0.0.33 to 0.0.34 ([#1907](https://github.com/Unique-AG/connectors/issues/1907)) ([6a2df8d](https://github.com/Unique-AG/connectors/commit/6a2df8d0f1b75f8e052b9597e1e2d0b2527242a3))
* **deps:** bump pyyaml from 6.0.3 to 6.0.4 ([#1897](https://github.com/Unique-AG/connectors/issues/1897)) ([69f9b00](https://github.com/Unique-AG/connectors/commit/69f9b004e37a2bedfca0270c27957ca07c11b297))
* **deps:** bump regex from 2026.11.15 to 2026.11.19 ([#1908](https://github.com/Unique-AG/connectors/issues/1908)) ([8fba6ea](https://github.com/Unique-AG/connectors/commit/8fba6ea62cee7f4e6be785d7a5e55d6bc3137dd5))
* **deps:** bump sse-starlette from 3.7.0 to 3.7.1 ([#1909](https://github.com/Unique-AG/connectors/issues/1909)) ([a938777](https://github.com/Unique-AG/connectors/commit/a9387775399515a9c334552a70eefddd639f97cd))
* **deps:** bump typeguard from 4.6.0 to 4.6.1 ([#1910](https://github.com/Unique-AG/connectors/issues/1910)) ([f1fb71a](https://github.com/Unique-AG/connectors/commit/f1fb71a5a5b2683d7820eee09eb72d0fabcc4414))
* **deps:** bump uncalled-for from 0.6.1 to 0.6.2 ([#1911](https://github.com/Unique-AG/connectors/issues/1911)) ([d2db69d](https://github.com/Unique-AG/connectors/commit/d2db69db75e0fc78fa3985f63de7d953fba34bfa))
* **deps:** bump uncalled-for from 0.6.2 to 0.6.4 ([#2108](https://github.com/Unique-AG/connectors/issues/2108)) ([9e42a67](https://github.com/Unique-AG/connectors/commit/9e42a673d36bf8573ab37d615bb0313a4fc01ee7))
* **deps:** bump uvicorn from 0.54.0 to 0.55.0 ([#2071](https://github.com/Unique-AG/connectors/issues/2071)) ([fee817e](https://github.com/Unique-AG/connectors/commit/fee817ed993b189745acdb70fbd8accb6f04a59a))
* **main:** bump @proventuslabs/nestjs-zod from 2.0.0 to 2.2.0 ([#1390](https://github.com/Unique-AG/connectors/issues/1390)) ([023787c](https://github.com/Unique-AG/connectors/commit/023787cc8c364d1c192d06192a1541940fa77b9e))
* **main:** bump fastmcp packages ([#2062](https://github.com/Unique-AG/connectors/issues/2062)) ([e51a3c3](https://github.com/Unique-AG/connectors/commit/e51a3c3fa723b54a01be22d05642e0c42fd92aa8))
* **main:** bump python from 3.14-slim-trixie@9aaa474097d0 to 3.14-slim-trixie@f57c4c23b985 ([#2014](https://github.com/Unique-AG/connectors/issues/2014)) ([33c059a](https://github.com/Unique-AG/connectors/commit/33c059a9203e48279cbe744c27c9c1abfbe5dff5))
