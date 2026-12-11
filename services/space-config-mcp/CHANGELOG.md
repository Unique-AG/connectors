# Changelog

## 0.1.0 (2026-12-11)


### Features

* **main:** add LOG_FORMAT=pretty for readable, coloured local console logs (UN-30885) ([#2165](https://github.com/Unique-AG/connectors/issues/2165)) ([f8fe5f3](https://github.com/Unique-AG/connectors/commit/f8fe5f3451c53285ec33994b66ebf1e538798672))
* **main:** add space-config-mcp service and QA deployment config ([#1382](https://github.com/Unique-AG/connectors/issues/1382)) ([b1222aa](https://github.com/Unique-AG/connectors/commit/b1222aa588da6cea91bdc9684264f2642c4a8f4e))


### Bug Fixes

* **ci,deps,packages:** fix the deps nightly and close open scan findings (UN-31353) ([#2185](https://github.com/Unique-AG/connectors/issues/2185)) ([918fa28](https://github.com/Unique-AG/connectors/commit/918fa283e32151b07c9f8aeb7dd9c93d301188c5))
* **main:** hold payload loggers at WARNING in mcp_observability, child loggers included (UN-30889) ([#2138](https://github.com/Unique-AG/connectors/issues/2138)) ([682812f](https://github.com/Unique-AG/connectors/commit/682812f999bd999c9f9efa9cdd10462d70cea7bd))
* **packages,deps:** read OpenAPI specs whose YAML keys are numbers (UN-31311) ([#2172](https://github.com/Unique-AG/connectors/issues/2172)) ([35ee014](https://github.com/Unique-AG/connectors/commit/35ee014c51a412bd7ee19e6003f09cf0dae6abab))
* **services,mcp-scaffold:** turn off the FastMCP update check in every MCP chart ([#2168](https://github.com/Unique-AG/connectors/issues/2168)) ([aa802bf](https://github.com/Unique-AG/connectors/commit/aa802bf65d39a9b5e8348198d8babf855b6bf7df))


### Dependencies

* **deps:** bump certifi from 2026.10.23 to 2026.11.20 ([#1928](https://github.com/Unique-AG/connectors/issues/1928)) ([ebd19a5](https://github.com/Unique-AG/connectors/commit/ebd19a53bfa1e4ba947a49bfd50f2a366edcdb2c))
* **deps:** bump charset-normalizer from 3.5.2 to 3.5.3 ([#2080](https://github.com/Unique-AG/connectors/issues/2080)) ([9fed188](https://github.com/Unique-AG/connectors/commit/9fed1888aae9d41ccaf9c5ff4e6986249a119dcd))
* **deps:** bump cyclopts from 5.5.2 to 5.7.2 ([#2119](https://github.com/Unique-AG/connectors/issues/2119)) ([9ebf529](https://github.com/Unique-AG/connectors/commit/9ebf529ad6a246c19a2b146ad79f9eb30a330699))
* **deps:** bump cyclopts from 5.7.2 to 5.7.3 ([#2163](https://github.com/Unique-AG/connectors/issues/2163)) ([87f1602](https://github.com/Unique-AG/connectors/commit/87f1602accca7f69b27504df97c4c5faf02a6977))
* **deps:** bump fastmcp packages ([#2153](https://github.com/Unique-AG/connectors/issues/2153)) ([1a830d8](https://github.com/Unique-AG/connectors/commit/1a830d847426121f3e357fded80e7bdb13f49eae))
* **deps:** bump filelock from 4.2.12 to 4.3.2 ([#2082](https://github.com/Unique-AG/connectors/issues/2082)) ([2ab3693](https://github.com/Unique-AG/connectors/commit/2ab3693fbace55ed839ab208b1a11df72d60b39c))
* **deps:** bump filelock from 4.3.2 to 4.3.3 ([#2164](https://github.com/Unique-AG/connectors/issues/2164)) ([74f5fd1](https://github.com/Unique-AG/connectors/commit/74f5fd19b6bffa21308f2452e41d3b6946f19f3d))
* **deps:** bump httpx2 from 2.16.0 to 2.16.2 ([#1929](https://github.com/Unique-AG/connectors/issues/1929)) ([cbba931](https://github.com/Unique-AG/connectors/commit/cbba9313cb2d203f9537ee3ddd1bed515e56ccac))
* **deps:** bump httpx2 from 2.16.2 to 2.17.1 ([#2116](https://github.com/Unique-AG/connectors/issues/2116)) ([a4814ea](https://github.com/Unique-AG/connectors/commit/a4814ea90600159b7570a6a0ff2314333b2c5c94))
* **deps:** bump httpx2 from 2.17.1 to 2.18.0 ([#2154](https://github.com/Unique-AG/connectors/issues/2154)) ([e522ec1](https://github.com/Unique-AG/connectors/commit/e522ec16606d47656db2cbebd51169bb22fbe377))
* **deps:** bump idna from 3.20 to 3.21 ([#2130](https://github.com/Unique-AG/connectors/issues/2130)) ([8ee7172](https://github.com/Unique-AG/connectors/commit/8ee7172789d869dbe99b9d5502102ec77a91f635))
* **deps:** bump lxml from 6.1.3 to 6.2.1 ([#2083](https://github.com/Unique-AG/connectors/issues/2083)) ([1b8bd84](https://github.com/Unique-AG/connectors/commit/1b8bd8402e6f378a608d784ff8ddfd21064eafd5))
* **deps:** bump opentelemetry packages ([#2099](https://github.com/Unique-AG/connectors/issues/2099)) ([cbc4cfb](https://github.com/Unique-AG/connectors/commit/cbc4cfb9a9cf863637547e9336750ff4a2d07cf2))
* **deps:** bump packaging from 26.3 to 26.4 ([#2084](https://github.com/Unique-AG/connectors/issues/2084)) ([b787013](https://github.com/Unique-AG/connectors/commit/b787013c6cac61820477c9f45cc77ced5ee45bf2))
* **deps:** bump platformdirs from 4.14.8 to 4.14.9 ([#2085](https://github.com/Unique-AG/connectors/issues/2085)) ([765dd87](https://github.com/Unique-AG/connectors/commit/765dd876f1ecf57b07cf60e15c62906392b29bc5))
* **deps:** bump pydantic from 2.14.1 to 2.14.4 ([#1930](https://github.com/Unique-AG/connectors/issues/1930)) ([67ae5f5](https://github.com/Unique-AG/connectors/commit/67ae5f5f527a980c3e389ab5dd16c0559ee424d3))
* **deps:** bump pydantic-settings from 2.16.1 to 2.16.3 ([#1931](https://github.com/Unique-AG/connectors/issues/1931)) ([6957905](https://github.com/Unique-AG/connectors/commit/69579059f362f4bf1e39a52a83f01ed148d6145d))
* **deps:** bump pydantic-settings from 2.16.3 to 2.16.4 ([#2125](https://github.com/Unique-AG/connectors/issues/2125)) ([8320a0f](https://github.com/Unique-AG/connectors/commit/8320a0f4b5b296ae25d90f6a30be9440e9731f74))
* **deps:** bump pytest-asyncio from 1.4.1 to 1.5.0 ([#1932](https://github.com/Unique-AG/connectors/issues/1932)) ([4c1febc](https://github.com/Unique-AG/connectors/commit/4c1febc99817d6605984b5ab8dd09f237ff67de4))
* **deps:** bump pyyaml from 6.0.3 to 6.0.4 ([#2069](https://github.com/Unique-AG/connectors/issues/2069)) ([eef880f](https://github.com/Unique-AG/connectors/commit/eef880f094e1f9b2099071740cb77577d945243d))
* **deps:** bump rapidfuzz from 3.14.6 to 3.14.7 ([#2102](https://github.com/Unique-AG/connectors/issues/2102)) ([78e95b9](https://github.com/Unique-AG/connectors/commit/78e95b94a96c87f07fc0360b003dbd84b4562b3c))
* **deps:** bump regex from 2026.11.19 to 2026.12.2 ([#2107](https://github.com/Unique-AG/connectors/issues/2107)) ([75b06f4](https://github.com/Unique-AG/connectors/commit/75b06f452d7f5da56945257b62d3a579a0acf296))
* **deps:** bump ruff from 0.17.3 to 0.17.6 ([#1933](https://github.com/Unique-AG/connectors/issues/1933)) ([64a6648](https://github.com/Unique-AG/connectors/commit/64a66489d5fc3298eb1757fbd1183e54a5a611d7))
* **deps:** bump sse-starlette from 3.7.0 to 3.7.1 ([#1942](https://github.com/Unique-AG/connectors/issues/1942)) ([384dcff](https://github.com/Unique-AG/connectors/commit/384dcffdfd6e32c42adebcf4b5183ec1d4a7011f))
* **deps:** bump uncalled-for from 0.6.2 to 0.6.4 ([#2108](https://github.com/Unique-AG/connectors/issues/2108)) ([9e42a67](https://github.com/Unique-AG/connectors/commit/9e42a673d36bf8573ab37d615bb0313a4fc01ee7))
* **deps:** bump unique packages ([#1934](https://github.com/Unique-AG/connectors/issues/1934)) ([cef43c9](https://github.com/Unique-AG/connectors/commit/cef43c9b599d56a77aae74fc3221de2160cf5d92))
* **deps:** bump unique packages ([#2070](https://github.com/Unique-AG/connectors/issues/2070)) ([52ecab0](https://github.com/Unique-AG/connectors/commit/52ecab036a179f91a3fea3355d2cd2c54bb58c9d))
* **deps:** bump unique packages ([#2156](https://github.com/Unique-AG/connectors/issues/2156)) ([10249be](https://github.com/Unique-AG/connectors/commit/10249bed6932b85021aaec8ea3c5b2b3f61e7b7e))
* **deps:** bump uvicorn from 0.54.0 to 0.55.0 ([#2071](https://github.com/Unique-AG/connectors/issues/2071)) ([fee817e](https://github.com/Unique-AG/connectors/commit/fee817ed993b189745acdb70fbd8accb6f04a59a))
* **main:** bump fastmcp packages ([#2062](https://github.com/Unique-AG/connectors/issues/2062)) ([e51a3c3](https://github.com/Unique-AG/connectors/commit/e51a3c3fa723b54a01be22d05642e0c42fd92aa8))
* **main:** bump python from 3.14-slim-trixie@9aaa474097d0 to 3.14-slim-trixie@f57c4c23b985 ([#2014](https://github.com/Unique-AG/connectors/issues/2014)) ([33c059a](https://github.com/Unique-AG/connectors/commit/33c059a9203e48279cbe744c27c9c1abfbe5dff5))
