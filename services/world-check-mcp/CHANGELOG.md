# Changelog

## [0.1.3](https://github.com/Unique-AG/connectors/compare/world-check-mcp@0.1.2...world-check-mcp@0.1.3) (2026-12-30)


### Features

* **main:** add correlation ids and one default observability setup to mcp_observability (UN-30886) ([#2141](https://github.com/Unique-AG/connectors/issues/2141)) ([72551d7](https://github.com/Unique-AG/connectors/commit/72551d75c075f2ffd9b4db9b6ae58255134b2c43))
* **main:** add LOG_FORMAT=pretty for readable, coloured local console logs (UN-30885) ([#2165](https://github.com/Unique-AG/connectors/issues/2165)) ([f8fe5f3](https://github.com/Unique-AG/connectors/commit/f8fe5f3451c53285ec33994b66ebf1e538798672))
* **main:** let every connector with a database log in to Postgres with workload identity [UN-24478] ([#2506](https://github.com/Unique-AG/connectors/issues/2506)) ([01cc17e](https://github.com/Unique-AG/connectors/commit/01cc17ed945644765ca1ca3194c4e5c59db6efcf))
* **services:** add the otelTraces dependency to the other six MCP charts (UN-30415) ([#2181](https://github.com/Unique-AG/connectors/issues/2181)) ([5b3dcc4](https://github.com/Unique-AG/connectors/commit/5b3dcc484559850bdb5bee733bd34faeff692aae))


### Bug Fixes

* **ci,deps,packages:** fix the deps nightly and close open scan findings (UN-31353) ([#2185](https://github.com/Unique-AG/connectors/issues/2185)) ([918fa28](https://github.com/Unique-AG/connectors/commit/918fa283e32151b07c9f8aeb7dd9c93d301188c5))
* **main:** bump the base chart to 0.1.0-ae375d in every service chart (UN-31304) ([#2382](https://github.com/Unique-AG/connectors/issues/2382)) ([c349639](https://github.com/Unique-AG/connectors/commit/c349639527b4ab60b685a58b513e002b064f7c98))
* **main:** hold payload loggers at WARNING in mcp_observability, child loggers included (UN-30889) ([#2138](https://github.com/Unique-AG/connectors/issues/2138)) ([682812f](https://github.com/Unique-AG/connectors/commit/682812f999bd999c9f9efa9cdd10462d70cea7bd))
* **packages,deps:** read OpenAPI specs whose YAML keys are numbers (UN-31311) ([#2172](https://github.com/Unique-AG/connectors/issues/2172)) ([35ee014](https://github.com/Unique-AG/connectors/commit/35ee014c51a412bd7ee19e6003f09cf0dae6abab))
* **world-check-mcp:** pseudonymise case ids in spans and logs (UN-30170) ([#2030](https://github.com/Unique-AG/connectors/issues/2030)) ([7ab99ea](https://github.com/Unique-AG/connectors/commit/7ab99eac2bd7d8e1aed6274edb42f9efd43a8982))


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

## [0.1.2](https://github.com/Unique-AG/connectors/compare/world-check-mcp@0.1.1...world-check-mcp@0.1.2) (2026-12-08)


### Features

* **mcp-elicitation:** add the package that asks a person, with Unique's confirmation protocol (UN-27224) ([#1887](https://github.com/Unique-AG/connectors/issues/1887)) ([e742ef7](https://github.com/Unique-AG/connectors/commit/e742ef7306b8233d17b57aff473b2d8b8fc2423a))
* **world-check-mcp:** sign in through mcp-auth ([#1947](https://github.com/Unique-AG/connectors/issues/1947)) ([f440ccd](https://github.com/Unique-AG/connectors/commit/f440ccdff9c87b89834263b36c487dacf07da70a))


### Bug Fixes

* **services,mcp-scaffold:** turn off the FastMCP update check in every MCP chart ([#2168](https://github.com/Unique-AG/connectors/issues/2168)) ([aa802bf](https://github.com/Unique-AG/connectors/commit/aa802bf65d39a9b5e8348198d8babf855b6bf7df))


### Dependencies

* **deps:** bump azurerm from 5.15.0 to 5.16.0 ([#2123](https://github.com/Unique-AG/connectors/issues/2123)) ([d58c576](https://github.com/Unique-AG/connectors/commit/d58c576c497703061cd1015361bd76a498f179f3))
* **deps:** bump charset-normalizer from 3.5.2 to 3.5.3 ([#2080](https://github.com/Unique-AG/connectors/issues/2080)) ([9fed188](https://github.com/Unique-AG/connectors/commit/9fed1888aae9d41ccaf9c5ff4e6986249a119dcd))
* **deps:** bump cyclopts from 5.5.2 to 5.7.2 ([#2119](https://github.com/Unique-AG/connectors/issues/2119)) ([9ebf529](https://github.com/Unique-AG/connectors/commit/9ebf529ad6a246c19a2b146ad79f9eb30a330699))
* **deps:** bump cyclopts from 5.7.2 to 5.7.3 ([#2163](https://github.com/Unique-AG/connectors/issues/2163)) ([87f1602](https://github.com/Unique-AG/connectors/commit/87f1602accca7f69b27504df97c4c5faf02a6977))
* **deps:** bump fastmcp packages ([#2153](https://github.com/Unique-AG/connectors/issues/2153)) ([1a830d8](https://github.com/Unique-AG/connectors/commit/1a830d847426121f3e357fded80e7bdb13f49eae))
* **deps:** bump httpx2 from 2.16.2 to 2.17.1 ([#2116](https://github.com/Unique-AG/connectors/issues/2116)) ([a4814ea](https://github.com/Unique-AG/connectors/commit/a4814ea90600159b7570a6a0ff2314333b2c5c94))
* **deps:** bump httpx2 from 2.17.1 to 2.18.0 ([#2154](https://github.com/Unique-AG/connectors/issues/2154)) ([e522ec1](https://github.com/Unique-AG/connectors/commit/e522ec16606d47656db2cbebd51169bb22fbe377))
* **deps:** bump idna from 3.20 to 3.21 ([#2130](https://github.com/Unique-AG/connectors/issues/2130)) ([8ee7172](https://github.com/Unique-AG/connectors/commit/8ee7172789d869dbe99b9d5502102ec77a91f635))
* **deps:** bump opentelemetry packages ([#2099](https://github.com/Unique-AG/connectors/issues/2099)) ([cbc4cfb](https://github.com/Unique-AG/connectors/commit/cbc4cfb9a9cf863637547e9336750ff4a2d07cf2))
* **deps:** bump packaging from 26.3 to 26.4 ([#2084](https://github.com/Unique-AG/connectors/issues/2084)) ([b787013](https://github.com/Unique-AG/connectors/commit/b787013c6cac61820477c9f45cc77ced5ee45bf2))
* **deps:** bump platformdirs from 4.14.8 to 4.14.9 ([#2085](https://github.com/Unique-AG/connectors/issues/2085)) ([765dd87](https://github.com/Unique-AG/connectors/commit/765dd876f1ecf57b07cf60e15c62906392b29bc5))
* **deps:** bump pydantic-settings from 2.16.3 to 2.16.4 ([#2125](https://github.com/Unique-AG/connectors/issues/2125)) ([8320a0f](https://github.com/Unique-AG/connectors/commit/8320a0f4b5b296ae25d90f6a30be9440e9731f74))
* **deps:** bump uncalled-for from 0.6.2 to 0.6.4 ([#2108](https://github.com/Unique-AG/connectors/issues/2108)) ([9e42a67](https://github.com/Unique-AG/connectors/commit/9e42a673d36bf8573ab37d615bb0313a4fc01ee7))
* **deps:** bump uvicorn from 0.54.0 to 0.55.0 ([#2071](https://github.com/Unique-AG/connectors/issues/2071)) ([fee817e](https://github.com/Unique-AG/connectors/commit/fee817ed993b189745acdb70fbd8accb6f04a59a))
* **main:** bump fastmcp packages ([#2062](https://github.com/Unique-AG/connectors/issues/2062)) ([e51a3c3](https://github.com/Unique-AG/connectors/commit/e51a3c3fa723b54a01be22d05642e0c42fd92aa8))

## [0.1.1](https://github.com/Unique-AG/connectors/compare/world-check-mcp@0.1.0...world-check-mcp@0.1.1) (2026-12-02)


### Bug Fixes

* **main:** allow Mcp-Method and Mcp-Name in the CORS settings (UN-30376) ([#1875](https://github.com/Unique-AG/connectors/issues/1875)) ([d1af265](https://github.com/Unique-AG/connectors/commit/d1af2657aaf475f097629f23fd3a60bbb89c60ac))
* **world-check-mcp:** cite a World-Check profile by name with its source page (UN-30123, UN-30576) ([#1772](https://github.com/Unique-AG/connectors/issues/1772)) ([8a6ac15](https://github.com/Unique-AG/connectors/commit/8a6ac156b966b889448e4090138e345d05d2dd3f))
* **world-check-mcp:** link results to their World-Check One pages (UN-30170) ([#2029](https://github.com/Unique-AG/connectors/issues/2029)) ([a1e8745](https://github.com/Unique-AG/connectors/commit/a1e8745f2f4471b41bf24d930c3b6fcf7f279ab9))


### Dependencies

* **deps:** bump argcomplete from 3.7.2 to 3.8.0 ([#1900](https://github.com/Unique-AG/connectors/issues/1900)) ([d61b0c4](https://github.com/Unique-AG/connectors/commit/d61b0c4fbb073e9f77cde8728a27de700b20f3c9))
* **deps:** bump authlib from 1.9.6 to 1.9.8 ([#1794](https://github.com/Unique-AG/connectors/issues/1794)) ([a737049](https://github.com/Unique-AG/connectors/commit/a737049e13c4ee3c25efbb95b9df7dcfd2284bd0))
* **deps:** bump authlib from 1.9.8 to 1.9.9 ([#1813](https://github.com/Unique-AG/connectors/issues/1813)) ([c636a65](https://github.com/Unique-AG/connectors/commit/c636a6566c10edf37b3400988aedb43c13c92e4e))
* **deps:** bump authlib from 1.9.9 to 1.9.10 ([#1862](https://github.com/Unique-AG/connectors/issues/1862)) ([ea4325a](https://github.com/Unique-AG/connectors/commit/ea4325aea22e772767b2f89ed0d72a5cca62a8ba))
* **deps:** bump azurerm from 5.14.0 to 5.15.0 ([#1927](https://github.com/Unique-AG/connectors/issues/1927)) ([aa6838e](https://github.com/Unique-AG/connectors/commit/aa6838ee2abd419d48e77e13647ecd38409e35c8))
* **deps:** bump certifi from 2026.10.23 to 2026.11.20 ([#1856](https://github.com/Unique-AG/connectors/issues/1856)) ([60055c9](https://github.com/Unique-AG/connectors/commit/60055c929bca28cda5f34b0226b6fb27133f41a8))
* **deps:** bump cyclopts from 5.5.0 to 5.5.2 ([#1780](https://github.com/Unique-AG/connectors/issues/1780)) ([cac9f6f](https://github.com/Unique-AG/connectors/commit/cac9f6f1c2e94970c861c1fd128e8f0754769cb4))
* **deps:** bump exceptiongroup from 1.3.1 to 1.3.2 ([#1846](https://github.com/Unique-AG/connectors/issues/1846)) ([970d246](https://github.com/Unique-AG/connectors/commit/970d246a26f26d76124591cb6ce89f00cfdd51f2))
* **deps:** bump filelock from 4.2.10 to 4.2.12 ([#1814](https://github.com/Unique-AG/connectors/issues/1814)) ([c4780b7](https://github.com/Unique-AG/connectors/commit/c4780b79c308be60bb5abfff535e99a8dd9c9b4f))
* **deps:** bump filelock from 4.2.10 to 4.3.0 ([#1904](https://github.com/Unique-AG/connectors/issues/1904)) ([4a5e291](https://github.com/Unique-AG/connectors/commit/4a5e291583f7760f9f6f8e9f103a21000ad52888))
* **deps:** bump httpx2 from 2.16.0 to 2.16.2 ([#1785](https://github.com/Unique-AG/connectors/issues/1785)) ([9613d9a](https://github.com/Unique-AG/connectors/commit/9613d9a5b39d60fcd92c0b6ad1f87a53e489c136))
* **deps:** bump import-linter from 2.16 to 2.17 ([#1833](https://github.com/Unique-AG/connectors/issues/1833)) ([d152dfa](https://github.com/Unique-AG/connectors/commit/d152dfa30f9c0f2bce9a6d66c9c667869b8d6e36))
* **deps:** bump numpy from 2.5.4 to 2.5.5 ([#1763](https://github.com/Unique-AG/connectors/issues/1763)) ([d5410b6](https://github.com/Unique-AG/connectors/commit/d5410b620f844177b4c6e6abb935da3350c3c4aa))
* **deps:** bump platformdirs from 4.14.5 to 4.14.7 ([#1816](https://github.com/Unique-AG/connectors/issues/1816)) ([cee2479](https://github.com/Unique-AG/connectors/commit/cee247999c44f0ffc1a43a113a3b29560b02d1f5))
* **deps:** bump platformdirs from 4.14.7 to 4.14.8 ([#1863](https://github.com/Unique-AG/connectors/issues/1863)) ([78ee019](https://github.com/Unique-AG/connectors/commit/78ee0194e356ee61525506a55305f863a3050e85))
* **deps:** bump pydantic packages ([#1842](https://github.com/Unique-AG/connectors/issues/1842)) ([a9659e6](https://github.com/Unique-AG/connectors/commit/a9659e6843c18fb2c353f0fa352949b9abf32ade))
* **deps:** bump python-multipart from 0.0.33 to 0.0.34 ([#1795](https://github.com/Unique-AG/connectors/issues/1795)) ([e9308f1](https://github.com/Unique-AG/connectors/commit/e9308f15747922a00562d05a9bae9b0c084af7cc))
* **deps:** bump pyyaml from 6.0.3 to 6.0.4 ([#1857](https://github.com/Unique-AG/connectors/issues/1857)) ([75520d0](https://github.com/Unique-AG/connectors/commit/75520d05afea62069dddb286aff9a1a75b89fa34))
* **deps:** bump regex from 2026.11.15 to 2026.11.19 ([#1834](https://github.com/Unique-AG/connectors/issues/1834)) ([b8f54b6](https://github.com/Unique-AG/connectors/commit/b8f54b635559c9fa8e275082a95f0ba733f40ba1))
* **deps:** bump regex from 2026.11.9 to 2026.11.15 ([#1764](https://github.com/Unique-AG/connectors/issues/1764)) ([89a3c6a](https://github.com/Unique-AG/connectors/commit/89a3c6a7bdd760577bfb4cd981a7aec075d23d4c))
* **deps:** bump ruff from 0.17.5 to 0.17.6 ([#1843](https://github.com/Unique-AG/connectors/issues/1843)) ([fa24435](https://github.com/Unique-AG/connectors/commit/fa24435438cc76b09838093786de2230efb61925))
* **deps:** bump sse-starlette from 3.7.0 to 3.7.1 ([#1909](https://github.com/Unique-AG/connectors/issues/1909)) ([a938777](https://github.com/Unique-AG/connectors/commit/a9387775399515a9c334552a70eefddd639f97cd))
* **deps:** bump typeguard from 4.6.0 to 4.6.1 ([#1847](https://github.com/Unique-AG/connectors/issues/1847)) ([e647809](https://github.com/Unique-AG/connectors/commit/e647809318dac0687c6ec2566edc27910a96e410))
* **deps:** bump uncalled-for from 0.6.1 to 0.6.2 ([#1836](https://github.com/Unique-AG/connectors/issues/1836)) ([c4011cd](https://github.com/Unique-AG/connectors/commit/c4011cd1972f26dfb44ac7b21c4991ed48c404f5))
* **deps:** bump unique packages ([#1858](https://github.com/Unique-AG/connectors/issues/1858)) ([683a223](https://github.com/Unique-AG/connectors/commit/683a223a44216b110e873b2aec88ae47ffb35440))
* **main:** bump python from 3.14-slim-trixie@9aaa474097d0 to 3.14-slim-trixie@f57c4c23b985 ([#2014](https://github.com/Unique-AG/connectors/issues/2014)) ([33c059a](https://github.com/Unique-AG/connectors/commit/33c059a9203e48279cbe744c27c9c1abfbe5dff5))

## 0.1.0 (2026-11-19)


### Features

* **services:** request offline_access from Zitadel for refresh tokens ([#1752](https://github.com/Unique-AG/connectors/issues/1752)) ([1894889](https://github.com/Unique-AG/connectors/commit/189488935ac0ff3a3184067b57f3a3660ceb2823))
* **world-check-mcp,ci,mcp-openapi,mcp-configs:** add the World-Check One MCP ([#1257](https://github.com/Unique-AG/connectors/issues/1257)) ([3ab2f3c](https://github.com/Unique-AG/connectors/commit/3ab2f3c945291f2674792a6fc303804ae768cf9d))
* **world-check-mcp:** add a Terraform module for the LSEG credential secrets ([#1578](https://github.com/Unique-AG/connectors/issues/1578)) ([f07e25a](https://github.com/Unique-AG/connectors/commit/f07e25a209f4baac44d3f22ceb878ffdf117b918))
* **world-check-mcp:** store sign-in and approval state in Postgres instead of Redis ([#1526](https://github.com/Unique-AG/connectors/issues/1526)) ([07199c2](https://github.com/Unique-AG/connectors/commit/07199c2398647ec65105206ad7504f2687229c59))


### Bug Fixes

* **world-check-mcp:** fall back to the resolved caseSystemId in get_case (UN-28955) ([#1610](https://github.com/Unique-AG/connectors/issues/1610)) ([5d6a0b0](https://github.com/Unique-AG/connectors/commit/5d6a0b0439bafd25e145fef98534603a27eeb301))
* **world-check-mcp:** fix the findings of an MCP review before the first release ([#1737](https://github.com/Unique-AG/connectors/issues/1737)) ([8ba4693](https://github.com/Unique-AG/connectors/commit/8ba4693fb872823fda521ab23e52c5183d977c55))
* **world-check-mcp:** raise UpstreamError for a malformed LSEG token response (UN-28956) ([#1608](https://github.com/Unique-AG/connectors/issues/1608)) ([03d1724](https://github.com/Unique-AG/connectors/commit/03d1724446f2b923961794381725de53d29bf4af))
* **world-check-mcp:** refuse an overlapping approved write on one case (UN-28951) ([#1617](https://github.com/Unique-AG/connectors/issues/1617)) ([142aaf3](https://github.com/Unique-AG/connectors/commit/142aaf3e419155346458871b53549339d81da835))
* **world-check-mcp:** reject future date of birth and malformed case_id in passport_check (UN-28963) ([#1607](https://github.com/Unique-AG/connectors/issues/1607)) ([1280220](https://github.com/Unique-AG/connectors/commit/12802209d7fd5bf74a6877e01d4be7e12628e7f3))
* **world-check-mcp:** report ongoing screening enabled when LSEG lists no failure (UN-28954) ([#1609](https://github.com/Unique-AG/connectors/issues/1609)) ([c3ce856](https://github.com/Unique-AG/connectors/commit/c3ce85684472c2a33ec74274a68c60b488c3498e))
* **world-check-mcp:** seal request_state with a key shared by every replica (UN-28949) ([#1613](https://github.com/Unique-AG/connectors/issues/1613)) ([2513c1d](https://github.com/Unique-AG/connectors/commit/2513c1d680bcd6ce6d944dd3697f47c15f525b74))
* **world-check-mcp:** serve stateful sessions so approvals work (UN-28950) ([#1619](https://github.com/Unique-AG/connectors/issues/1619)) ([8a04f32](https://github.com/Unique-AG/connectors/commit/8a04f320a010157a507bb7b374258fa1bef36055))
* **world-check-mcp:** skip OGS update rows without caseSystemId (UN-28958) ([#1611](https://github.com/Unique-AG/connectors/issues/1611)) ([8e8d2a8](https://github.com/Unique-AG/connectors/commit/8e8d2a83b8665d086752b5ed4d0ccfe5ca54bab5))


### Dependencies

* **deps:** bump anyio from 4.15.1 to 4.16.0 ([#1505](https://github.com/Unique-AG/connectors/issues/1505)) ([cd5f757](https://github.com/Unique-AG/connectors/commit/cd5f757849718d28a60a918814b8f67c28e961cc))
* **deps:** bump asgiref from 3.12.1 to 3.13.0 ([#1506](https://github.com/Unique-AG/connectors/issues/1506)) ([fbdd22c](https://github.com/Unique-AG/connectors/commit/fbdd22c46778d2901f70708e891e567af0759f9b))
* **deps:** bump authlib from 1.9.1 to 1.9.5 ([#1564](https://github.com/Unique-AG/connectors/issues/1564)) ([970fd93](https://github.com/Unique-AG/connectors/commit/970fd930ee2a9e14a0039158602384dd54772466))
* **deps:** bump authlib from 1.9.5 to 1.9.6 ([#1748](https://github.com/Unique-AG/connectors/issues/1748)) ([8c32dc1](https://github.com/Unique-AG/connectors/commit/8c32dc11ed0da23f0249d5698d8f3ff3e9da2afa))
* **deps:** bump azurerm from 5.12.0 to 5.13.0 ([#1572](https://github.com/Unique-AG/connectors/issues/1572)) ([697230b](https://github.com/Unique-AG/connectors/commit/697230b664bd3098f2a4902e2ae66c5cc028c478))
* **deps:** bump azurerm from 5.13.0 to 5.14.0 ([#1719](https://github.com/Unique-AG/connectors/issues/1719)) ([66e2f41](https://github.com/Unique-AG/connectors/commit/66e2f41280a3f3b1c491119fc3436689cc53abca))
* **deps:** bump caio from 0.12.9 to 0.12.10 ([#1508](https://github.com/Unique-AG/connectors/issues/1508)) ([ef5b307](https://github.com/Unique-AG/connectors/commit/ef5b30773b7688bb0da6312a2f8bd1af7067cf89))
* **deps:** bump certifi from 2026.10.19 to 2026.10.23 ([#1488](https://github.com/Unique-AG/connectors/issues/1488)) ([6e68315](https://github.com/Unique-AG/connectors/commit/6e6831529a6b2a01b2e8c2bfc328337a7f22b264))
* **deps:** bump click from 8.5.0 to 8.5.1 ([#1594](https://github.com/Unique-AG/connectors/issues/1594)) ([6b63621](https://github.com/Unique-AG/connectors/commit/6b636210023b5042d1431856495d42ea4e41bfac))
* **deps:** bump cyclopts from 5.2.0 to 5.3.3 ([#1509](https://github.com/Unique-AG/connectors/issues/1509)) ([2e82f58](https://github.com/Unique-AG/connectors/commit/2e82f58d7147237e1fe5d76884ca42b104097322))
* **deps:** bump cyclopts from 5.3.3 to 5.4.0 ([#1640](https://github.com/Unique-AG/connectors/issues/1640)) ([fb15e80](https://github.com/Unique-AG/connectors/commit/fb15e80557f0e19c6dfbcdaece0075f225f0b370))
* **deps:** bump cyclopts from 5.3.3 to 5.4.2 ([#1698](https://github.com/Unique-AG/connectors/issues/1698)) ([fc38cc2](https://github.com/Unique-AG/connectors/commit/fc38cc21ded9e058430d43ef2bd833dd4259be17))
* **deps:** bump cyclopts from 5.4.2 to 5.5.0 ([#1749](https://github.com/Unique-AG/connectors/issues/1749)) ([537e27b](https://github.com/Unique-AG/connectors/commit/537e27be4b64c3c51a281a9f8bbab455529dd1e0))
* **deps:** bump dnspython from 2.9.0 to 2.9.2 ([#1533](https://github.com/Unique-AG/connectors/issues/1533)) ([a7972c0](https://github.com/Unique-AG/connectors/commit/a7972c0eae54fc0dbcb801dc61b39b02c55e1998))
* **deps:** bump email-validator from 2.3.0 to 2.4.0 ([#1750](https://github.com/Unique-AG/connectors/issues/1750)) ([79df80f](https://github.com/Unique-AG/connectors/commit/79df80f6ed1ba3d9a7e52c7cae5efc0f7c0e32b6))
* **deps:** bump fastmcp packages ([#1530](https://github.com/Unique-AG/connectors/issues/1530)) ([eee2af2](https://github.com/Unique-AG/connectors/commit/eee2af2eb2ff4943ac89016ac463f86c192c5a67))
* **deps:** bump filelock from 4.2.4 to 4.2.9 ([#1547](https://github.com/Unique-AG/connectors/issues/1547)) ([e5e9b82](https://github.com/Unique-AG/connectors/commit/e5e9b82d43fa25487ff00cbbb609c8091ef107de))
* **deps:** bump filelock from 4.2.9 to 4.2.10 ([#1661](https://github.com/Unique-AG/connectors/issues/1661)) ([3a24a96](https://github.com/Unique-AG/connectors/commit/3a24a965bc6d139df14257504d03bcfd24233da4))
* **deps:** bump googleapis-common-protos from 1.75.5 to 1.76.0 ([#1512](https://github.com/Unique-AG/connectors/issues/1512)) ([6c1ad4d](https://github.com/Unique-AG/connectors/commit/6c1ad4da5a14018ff6c5b102185b3e445bb355dd))
* **deps:** bump griffelib from 2.4.0 to 2.4.1 ([#1513](https://github.com/Unique-AG/connectors/issues/1513)) ([39e3a63](https://github.com/Unique-AG/connectors/commit/39e3a6344f5bbaad9d97f4de81b70305132e2520))
* **deps:** bump grimp from 3.17 to 3.19 ([#1588](https://github.com/Unique-AG/connectors/issues/1588)) ([8e14f3a](https://github.com/Unique-AG/connectors/commit/8e14f3a4a6072c40162bbcb76132eecd7c983e05))
* **deps:** bump grimp from 3.19 to 3.20 ([#1728](https://github.com/Unique-AG/connectors/issues/1728)) ([eb121d2](https://github.com/Unique-AG/connectors/commit/eb121d291511143386941435c79ed3ed64610389))
* **deps:** bump hf-xet from 1.7.0 to 1.8.0 ([#1515](https://github.com/Unique-AG/connectors/issues/1515)) ([36def7c](https://github.com/Unique-AG/connectors/commit/36def7c41c67f3f20b79d2469f0fb8155cae8ba4))
* **deps:** bump import-linter from 2.15 to 2.16 ([#1595](https://github.com/Unique-AG/connectors/issues/1595)) ([999a723](https://github.com/Unique-AG/connectors/commit/999a723a80cc9486be995318e3ba3a32a6312c5a))
* **deps:** bump jiter from 0.17.0 to 0.19.0 ([#1589](https://github.com/Unique-AG/connectors/issues/1589)) ([7e02e08](https://github.com/Unique-AG/connectors/commit/7e02e08611f18bc9cb6cfd2d2bc34075041b10d1))
* **deps:** bump joserfc from 1.7.7 to 1.8.0 ([#1538](https://github.com/Unique-AG/connectors/issues/1538)) ([70bf11d](https://github.com/Unique-AG/connectors/commit/70bf11d7a2115d25496f8c56e8344296e1da7d02))
* **deps:** bump markdown-it-py from 4.2.0 to 4.3.0 ([#1668](https://github.com/Unique-AG/connectors/issues/1668)) ([de3ce06](https://github.com/Unique-AG/connectors/commit/de3ce068a0c8fb84db5f555da324b8ee2f8cc315))
* **deps:** bump multidict from 7.1.0 to 7.2.1 ([#1517](https://github.com/Unique-AG/connectors/issues/1517)) ([992c0b3](https://github.com/Unique-AG/connectors/commit/992c0b32acfc8bb481a2bca1f75ffc029e4a1cbd))
* **deps:** bump mypy-extensions from 1.1.0 to 1.2.0 ([#1539](https://github.com/Unique-AG/connectors/issues/1539)) ([b273eb8](https://github.com/Unique-AG/connectors/commit/b273eb82f74c5e38b3411ca9f4b7d0e22374eda1))
* **deps:** bump opentelemetry packages ([#1490](https://github.com/Unique-AG/connectors/issues/1490)) ([dc2cb18](https://github.com/Unique-AG/connectors/commit/dc2cb181b0be706ff0ad537f1da83430271cc6fd))
* **deps:** bump platformdirs from 4.13.5 to 4.14.5 ([#1548](https://github.com/Unique-AG/connectors/issues/1548)) ([1afb94c](https://github.com/Unique-AG/connectors/commit/1afb94c03fd6fb2c3a5b86a07a4ebdc7351ae096))
* **deps:** bump pycparser from 3.11 to 3.12 ([#1519](https://github.com/Unique-AG/connectors/issues/1519)) ([44aa69d](https://github.com/Unique-AG/connectors/commit/44aa69d12306b18060721dd581caae679012d151))
* **deps:** bump pydantic packages ([#1563](https://github.com/Unique-AG/connectors/issues/1563)) ([53901f0](https://github.com/Unique-AG/connectors/commit/53901f05119b7baf41e3936a84dfdeb4f4c04808))
* **deps:** bump pydantic-settings from 2.16.1 to 2.16.2 ([#1492](https://github.com/Unique-AG/connectors/issues/1492)) ([9732e7f](https://github.com/Unique-AG/connectors/commit/9732e7f5e0c50a454aa760412e69e852089bbda4))
* **deps:** bump pydantic-settings from 2.16.2 to 2.16.3 ([#1720](https://github.com/Unique-AG/connectors/issues/1720)) ([1d248c1](https://github.com/Unique-AG/connectors/commit/1d248c177601907f67d3bb0af5721cf4fe5e0da5))
* **deps:** bump pytest-asyncio from 1.4.1 to 1.4.1.post1 ([#1493](https://github.com/Unique-AG/connectors/issues/1493)) ([5e485ee](https://github.com/Unique-AG/connectors/commit/5e485ee64194e632f29887a66b8a54befc6df56d))
* **deps:** bump pytest-asyncio from 1.4.1.post1 to 1.5.0 ([#1701](https://github.com/Unique-AG/connectors/issues/1701)) ([aaf83d7](https://github.com/Unique-AG/connectors/commit/aaf83d711cb601fb1e93f9c6507bc2af2c4a13b0))
* **deps:** bump python-dateutil from 3.0.0 to 4.0.0 ([#1520](https://github.com/Unique-AG/connectors/issues/1520)) ([e243faa](https://github.com/Unique-AG/connectors/commit/e243faac0768c779af46e7f46f600627d53ebbb3))
* **deps:** bump python-multipart from 0.0.32 to 0.0.33 ([#1521](https://github.com/Unique-AG/connectors/issues/1521)) ([943daac](https://github.com/Unique-AG/connectors/commit/943daacfae613f953827de571661bf7295a0de04))
* **deps:** bump pytz from 2026.5 to 2026.6 ([#1522](https://github.com/Unique-AG/connectors/issues/1522)) ([92549c5](https://github.com/Unique-AG/connectors/commit/92549c56b55fde7104171c3b93801de109892623))
* **deps:** bump regex from 2026.11.7 to 2026.11.9 ([#1641](https://github.com/Unique-AG/connectors/issues/1641)) ([eb9ed19](https://github.com/Unique-AG/connectors/commit/eb9ed19fb498191a20c530d1beb178244565a85a))
* **deps:** bump regex from 2026.9.29 to 2026.11.7 ([#1596](https://github.com/Unique-AG/connectors/issues/1596)) ([2438875](https://github.com/Unique-AG/connectors/commit/2438875c516222430e8849996f4f17f5099a014c))
* **deps:** bump ruff from 0.17.3 to 0.17.4 ([#1573](https://github.com/Unique-AG/connectors/issues/1573)) ([7aad996](https://github.com/Unique-AG/connectors/commit/7aad99614439067376d84c4b79c0085a5a213b25))
* **deps:** bump ruff from 0.17.4 to 0.17.5 ([#1702](https://github.com/Unique-AG/connectors/issues/1702)) ([ead00ca](https://github.com/Unique-AG/connectors/commit/ead00cafd35fde6016e2d0f614575ae2e83ef1df))
* **deps:** bump sse-starlette from 3.5.0 to 3.7.0 ([#1601](https://github.com/Unique-AG/connectors/issues/1601)) ([0205d12](https://github.com/Unique-AG/connectors/commit/0205d12bd183e60b7655137546e9f7482c747226))
* **deps:** bump typing-inspection from 0.4.4 to 0.4.5 ([#1561](https://github.com/Unique-AG/connectors/issues/1561)) ([b5ba8b6](https://github.com/Unique-AG/connectors/commit/b5ba8b6a22630bdf68c55628c3ab5d3c8e258140))
* **deps:** bump tzdata from 2026.5 to 2026.6 ([#1494](https://github.com/Unique-AG/connectors/issues/1494)) ([459bd3b](https://github.com/Unique-AG/connectors/commit/459bd3b4adae20250df78c70eec33dda7df492db))
* **deps:** bump uncalled-for from 0.4.1 to 0.6.0 ([#1565](https://github.com/Unique-AG/connectors/issues/1565)) ([952417d](https://github.com/Unique-AG/connectors/commit/952417dd3595afbc4e4d73f893b7fa675775c936))
* **deps:** bump uncalled-for from 0.6.0 to 0.6.1 ([#1671](https://github.com/Unique-AG/connectors/issues/1671)) ([040c049](https://github.com/Unique-AG/connectors/commit/040c0493a01443a0ee87604114402bac7999719f))
* **deps:** bump unique packages ([#1585](https://github.com/Unique-AG/connectors/issues/1585)) ([bfeb189](https://github.com/Unique-AG/connectors/commit/bfeb189616648042eade65dcce8f4d6f5ae12c42))
* **deps:** bump unique packages ([#1692](https://github.com/Unique-AG/connectors/issues/1692)) ([44717f1](https://github.com/Unique-AG/connectors/commit/44717f16b84c1fd7c55dca389fb0c7e6069c71be))
* **deps:** bump websockets from 17.3 to 17.4 ([#1524](https://github.com/Unique-AG/connectors/issues/1524)) ([0ed6b78](https://github.com/Unique-AG/connectors/commit/0ed6b787007e2aa6a30ce592daa4af21954bb6fc))
* **deps:** bump wrapt from 2.5.1 to 2.5.2 ([#1525](https://github.com/Unique-AG/connectors/issues/1525)) ([a1f2779](https://github.com/Unique-AG/connectors/commit/a1f2779d6e097fb462f0d9c548b80ef3593441e7))
* **main:** align the python base image digest in every Dockerfile ([#1628](https://github.com/Unique-AG/connectors/issues/1628)) ([39e8acc](https://github.com/Unique-AG/connectors/commit/39e8accc2659fc07af97f2c23ea5910d984dcb7b))
* **world-check-mcp:** pin chart to base 0.1.0-3aa55e (UN-28952) ([#1612](https://github.com/Unique-AG/connectors/issues/1612)) ([3f3d9e7](https://github.com/Unique-AG/connectors/commit/3f3d9e7d1635b70cbff08640316c82a5cca9224f))
