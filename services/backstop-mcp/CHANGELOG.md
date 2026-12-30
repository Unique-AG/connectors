# Changelog

## [4.2.0](https://github.com/Unique-AG/connectors/compare/backstop-mcp@4.1.0...backstop-mcp@4.2.0) (2026-12-30)


### Features

* **main:** add correlation ids and one default observability setup to mcp_observability (UN-30886) ([#2141](https://github.com/Unique-AG/connectors/issues/2141)) ([72551d7](https://github.com/Unique-AG/connectors/commit/72551d75c075f2ffd9b4db9b6ae58255134b2c43))
* **main:** add LOG_FORMAT=pretty for readable, coloured local console logs (UN-30885) ([#2165](https://github.com/Unique-AG/connectors/issues/2165)) ([f8fe5f3](https://github.com/Unique-AG/connectors/commit/f8fe5f3451c53285ec33994b66ebf1e538798672))
* **main:** let every connector with a database log in to Postgres with workload identity [UN-24478] ([#2506](https://github.com/Unique-AG/connectors/issues/2506)) ([01cc17e](https://github.com/Unique-AG/connectors/commit/01cc17ed945644765ca1ca3194c4e5c59db6efcf))
* **services:** add the otelTraces dependency to the other six MCP charts (UN-30415) ([#2181](https://github.com/Unique-AG/connectors/issues/2181)) ([5b3dcc4](https://github.com/Unique-AG/connectors/commit/5b3dcc484559850bdb5bee733bd34faeff692aae))


### Bug Fixes

* **ci,deps,packages:** fix the deps nightly and close open scan findings (UN-31353) ([#2185](https://github.com/Unique-AG/connectors/issues/2185)) ([918fa28](https://github.com/Unique-AG/connectors/commit/918fa283e32151b07c9f8aeb7dd9c93d301188c5))
* **main:** bump the base chart to 0.1.0-ae375d in every service chart (UN-31304) ([#2382](https://github.com/Unique-AG/connectors/issues/2382)) ([c349639](https://github.com/Unique-AG/connectors/commit/c349639527b4ab60b685a58b513e002b064f7c98))
* **main:** hold payload loggers at WARNING in mcp_observability, child loggers included (UN-30889) ([#2138](https://github.com/Unique-AG/connectors/issues/2138)) ([682812f](https://github.com/Unique-AG/connectors/commit/682812f999bd999c9f9efa9cdd10462d70cea7bd))


### Dependencies

* **deps:** bump asgiref from 3.13.0 to 3.14.0 ([#2394](https://github.com/Unique-AG/connectors/issues/2394)) ([f846600](https://github.com/Unique-AG/connectors/commit/f8466007d767d3c2bc89477f6c7c626510dc787f))
* **deps:** bump caio from 0.12.10 to 1.0.0 ([#2374](https://github.com/Unique-AG/connectors/issues/2374)) ([9b79a2c](https://github.com/Unique-AG/connectors/commit/9b79a2c4298d8e8c9ea478f82c694f139604cef6))
* **deps:** bump caio from 1.0.0 to 1.0.1 ([#2599](https://github.com/Unique-AG/connectors/issues/2599)) ([1527ffa](https://github.com/Unique-AG/connectors/commit/1527ffa68d259d6262e3f3df79c2f77472a18a27))
* **deps:** bump cyclopts from 5.7.3 to 5.7.4 ([#2297](https://github.com/Unique-AG/connectors/issues/2297)) ([254615d](https://github.com/Unique-AG/connectors/commit/254615d1cce833ce1e698411630c8665af6dae4b))
* **deps:** bump cyclopts from 5.7.4 to 5.7.5 ([#2318](https://github.com/Unique-AG/connectors/issues/2318)) ([2b3a4f5](https://github.com/Unique-AG/connectors/commit/2b3a4f5d24ca1e596fab7c4484cea755a5503cd1))
* **deps:** bump cyclopts from 5.7.4 to 5.8.0 ([#2423](https://github.com/Unique-AG/connectors/issues/2423)) ([1bd039c](https://github.com/Unique-AG/connectors/commit/1bd039c6fcfcfc35bb02932aa059b254e3e6dabb))
* **deps:** bump cyclopts from 5.8.0 to 5.8.1 ([#2468](https://github.com/Unique-AG/connectors/issues/2468)) ([5c94660](https://github.com/Unique-AG/connectors/commit/5c9466031cfed12a5749d03753326616161de120))
* **deps:** bump fastmcp packages ([#2289](https://github.com/Unique-AG/connectors/issues/2289)) ([40aa4c9](https://github.com/Unique-AG/connectors/commit/40aa4c95c2cb2f8d2190a895d0a98d49758e8bd0))
* **deps:** bump fastmcp packages ([#2541](https://github.com/Unique-AG/connectors/issues/2541)) ([8965ade](https://github.com/Unique-AG/connectors/commit/8965aded8624ac52a88bded6f5b317cc6241e6a5))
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
* **deps:** bump soupsieve from 4.1.4 to 4.1.5 ([#2333](https://github.com/Unique-AG/connectors/issues/2333)) ([51c9497](https://github.com/Unique-AG/connectors/commit/51c9497b5b6e1038657ae3f79876e506966af06f))
* **deps:** bump soupsieve from 4.1.5 to 4.1.6 ([#2495](https://github.com/Unique-AG/connectors/issues/2495)) ([87fa785](https://github.com/Unique-AG/connectors/commit/87fa785bc3f77f84cfb4a3e6fa7db901408ecf46))
* **deps:** bump sse-starlette from 3.7.1 to 3.7.2 ([#2334](https://github.com/Unique-AG/connectors/issues/2334)) ([61e966c](https://github.com/Unique-AG/connectors/commit/61e966cf3f39d23b98da1865b6b4162ec448ec89))
* **deps:** bump sse-starlette from 3.7.1 to 4.0.1 ([#2387](https://github.com/Unique-AG/connectors/issues/2387)) ([ac675ec](https://github.com/Unique-AG/connectors/commit/ac675ec3ef3917ab5a377e72afebfa09291cd264))
* **deps:** bump sse-starlette from 4.0.1 to 4.0.3 ([#2590](https://github.com/Unique-AG/connectors/issues/2590)) ([15a78e8](https://github.com/Unique-AG/connectors/commit/15a78e8fa067ad9de42538dfe0e9f642d77347df))
* **deps:** bump starlette from 1.10.0 to 1.11.1 ([#2459](https://github.com/Unique-AG/connectors/issues/2459)) ([411f95e](https://github.com/Unique-AG/connectors/commit/411f95e58176d2e7a15558ec0dfa6888735da515))
* **deps:** bump starlette from 1.11.1 to 1.11.2 ([#2489](https://github.com/Unique-AG/connectors/issues/2489)) ([f4d62c9](https://github.com/Unique-AG/connectors/commit/f4d62c9631aeb772eea18753c8b80622ac726640))
* **deps:** bump uncalled-for from 0.6.4 to 0.7.0 ([#2381](https://github.com/Unique-AG/connectors/issues/2381)) ([ccf6070](https://github.com/Unique-AG/connectors/commit/ccf60709d87d12762ef8a0e3a5ab6d1d73c7d35e))
* **deps:** bump urllib3 from 2.8.0 to 2.8.1 ([#2398](https://github.com/Unique-AG/connectors/issues/2398)) ([2c832ee](https://github.com/Unique-AG/connectors/commit/2c832ee24eb24361cd4460b7ff9e8da2896a18da))
* **deps:** bump uvicorn from 0.55.0 to 0.58.0 ([#2401](https://github.com/Unique-AG/connectors/issues/2401)) ([b1f9a7d](https://github.com/Unique-AG/connectors/commit/b1f9a7ddf7acf7197f86dc2b22cc53ca12bede2a))
* **deps:** bump uvloop from 0.23.0 to 0.24.0 ([#2263](https://github.com/Unique-AG/connectors/issues/2263)) ([5d95857](https://github.com/Unique-AG/connectors/commit/5d958577f64aa11cf202b23240b3abd0d0a53a75))
* **main:** bump fastmcp packages ([#2306](https://github.com/Unique-AG/connectors/issues/2306)) ([82f4130](https://github.com/Unique-AG/connectors/commit/82f4130bcb0ea4c6af014b32e323cbb29789f0f9))
* **main:** bump python from 3.14-slim-trixie@03d49e06b761 to 3.14-slim-trixie@f184ac0582d6 ([#2484](https://github.com/Unique-AG/connectors/issues/2484)) ([4bfd186](https://github.com/Unique-AG/connectors/commit/4bfd1868c4805e23e35b81bf7471cfa3a638f6d7))
* **main:** bump python from 3.14-slim-trixie@f57c4c23b985 to 3.14-slim-trixie@03d49e06b761 ([#2304](https://github.com/Unique-AG/connectors/issues/2304)) ([925f15a](https://github.com/Unique-AG/connectors/commit/925f15ad40571912683ffb8af1bea4acb182c765))

## [4.1.0](https://github.com/Unique-AG/connectors/compare/backstop-mcp@4.0.0...backstop-mcp@4.1.0) (2026-12-08)


### Features

* **backstop-mcp,mcp-elicitation:** ask for confirmation through mcp-elicitation and the UN-27224 protocol (UN-30566) ([#2090](https://github.com/Unique-AG/connectors/issues/2090)) ([1c0f0e5](https://github.com/Unique-AG/connectors/commit/1c0f0e553a07f76e65a99c3476eeadea9607c142))


### Bug Fixes

* **services,mcp-scaffold:** turn off the FastMCP update check in every MCP chart ([#2168](https://github.com/Unique-AG/connectors/issues/2168)) ([aa802bf](https://github.com/Unique-AG/connectors/commit/aa802bf65d39a9b5e8348198d8babf855b6bf7df))


### Dependencies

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
* **deps:** bump soupsieve from 4.1.3 to 4.1.4 ([#2103](https://github.com/Unique-AG/connectors/issues/2103)) ([65baafa](https://github.com/Unique-AG/connectors/commit/65baafa50ebc333d28797d5d23934bca955a6e1d))
* **deps:** bump sqlalchemy from 2.1.9 to 2.1.10 ([#2155](https://github.com/Unique-AG/connectors/issues/2155)) ([deaa1f4](https://github.com/Unique-AG/connectors/commit/deaa1f4113ffa973ca34985a44849bbe83e3bd2c))
* **deps:** bump tomlkit from 0.15.2 to 0.15.3 ([#2088](https://github.com/Unique-AG/connectors/issues/2088)) ([7a28516](https://github.com/Unique-AG/connectors/commit/7a28516edf3f938dde6186ecf4241f220112b51f))
* **deps:** bump uncalled-for from 0.6.2 to 0.6.4 ([#2108](https://github.com/Unique-AG/connectors/issues/2108)) ([9e42a67](https://github.com/Unique-AG/connectors/commit/9e42a673d36bf8573ab37d615bb0313a4fc01ee7))
* **deps:** bump uvicorn from 0.54.0 to 0.55.0 ([#2071](https://github.com/Unique-AG/connectors/issues/2071)) ([fee817e](https://github.com/Unique-AG/connectors/commit/fee817ed993b189745acdb70fbd8accb6f04a59a))
* **deps:** pin pyyaml 6.0.4 in backstop-mcp and with-intelligence-mcp ([#2059](https://github.com/Unique-AG/connectors/issues/2059)) ([b241016](https://github.com/Unique-AG/connectors/commit/b241016016f107cf433753043e4b4048c41e2dda))
* **main:** bump fastmcp packages ([#2062](https://github.com/Unique-AG/connectors/issues/2062)) ([e51a3c3](https://github.com/Unique-AG/connectors/commit/e51a3c3fa723b54a01be22d05642e0c42fd92aa8))

## [4.0.0](https://github.com/Unique-AG/connectors/compare/backstop-mcp@3.1.0...backstop-mcp@4.0.0) (2026-12-02)


### ⚠ BREAKING CHANGES

* **mcp-credential-auth,backstop-mcp,with-intelligence-mcp:** accept only known redirect hosts and show where the login is sent ([#1338](https://github.com/Unique-AG/connectors/issues/1338))

### Bug Fixes

* **backstop-mcp,with-intelligence-mcp:** configure the redirect allowlist through the same mcpConfig.auth values (UN-30837) ([#2031](https://github.com/Unique-AG/connectors/issues/2031)) ([8c30362](https://github.com/Unique-AG/connectors/commit/8c3036210a2e01cae4bb7e3e53b517ea4e810ee9))
* **backstop-mcp:** cite Backstop records by name with their CRM page (UN-30123, UN-30570) ([#1776](https://github.com/Unique-AG/connectors/issues/1776)) ([0027bff](https://github.com/Unique-AG/connectors/commit/0027bfffe816bdf0f1dfc4c0748a7e2e0d6ca08d))
* **backstop-mcp:** make accounts, capital flows and last activity citable, stop citing websites (UN-30123) ([#2042](https://github.com/Unique-AG/connectors/issues/2042)) ([3732cfb](https://github.com/Unique-AG/connectors/commit/3732cfbc7a14371c4641de72aed6dbe4c18061af))
* **mcp-credential-auth,backstop-mcp,with-intelligence-mcp:** accept only known redirect hosts and show where the login is sent ([#1338](https://github.com/Unique-AG/connectors/issues/1338)) ([c2ccdec](https://github.com/Unique-AG/connectors/commit/c2ccdec7ef2f238ec6d533101321ed2fe2e92b69))


### Dependencies

* **deps:** bump authlib from 1.9.5 to 1.9.6 ([#1748](https://github.com/Unique-AG/connectors/issues/1748)) ([8c32dc1](https://github.com/Unique-AG/connectors/commit/8c32dc11ed0da23f0249d5698d8f3ff3e9da2afa))
* **deps:** bump authlib from 1.9.6 to 1.9.8 ([#1794](https://github.com/Unique-AG/connectors/issues/1794)) ([a737049](https://github.com/Unique-AG/connectors/commit/a737049e13c4ee3c25efbb95b9df7dcfd2284bd0))
* **deps:** bump authlib from 1.9.8 to 1.9.9 ([#1813](https://github.com/Unique-AG/connectors/issues/1813)) ([c636a65](https://github.com/Unique-AG/connectors/commit/c636a6566c10edf37b3400988aedb43c13c92e4e))
* **deps:** bump authlib from 1.9.9 to 1.9.10 ([#1862](https://github.com/Unique-AG/connectors/issues/1862)) ([ea4325a](https://github.com/Unique-AG/connectors/commit/ea4325aea22e772767b2f89ed0d72a5cca62a8ba))
* **deps:** bump certifi from 2026.10.23 to 2026.11.20 ([#1856](https://github.com/Unique-AG/connectors/issues/1856)) ([60055c9](https://github.com/Unique-AG/connectors/commit/60055c929bca28cda5f34b0226b6fb27133f41a8))
* **deps:** bump cyclopts from 5.3.3 to 5.4.2 ([#1698](https://github.com/Unique-AG/connectors/issues/1698)) ([fc38cc2](https://github.com/Unique-AG/connectors/commit/fc38cc21ded9e058430d43ef2bd833dd4259be17))
* **deps:** bump cyclopts from 5.4.2 to 5.5.0 ([#1749](https://github.com/Unique-AG/connectors/issues/1749)) ([537e27b](https://github.com/Unique-AG/connectors/commit/537e27be4b64c3c51a281a9f8bbab455529dd1e0))
* **deps:** bump cyclopts from 5.5.0 to 5.5.2 ([#1780](https://github.com/Unique-AG/connectors/issues/1780)) ([cac9f6f](https://github.com/Unique-AG/connectors/commit/cac9f6f1c2e94970c861c1fd128e8f0754769cb4))
* **deps:** bump email-validator from 2.3.0 to 2.4.0 ([#1750](https://github.com/Unique-AG/connectors/issues/1750)) ([79df80f](https://github.com/Unique-AG/connectors/commit/79df80f6ed1ba3d9a7e52c7cae5efc0f7c0e32b6))
* **deps:** bump exceptiongroup from 1.3.1 to 1.3.2 ([#1846](https://github.com/Unique-AG/connectors/issues/1846)) ([970d246](https://github.com/Unique-AG/connectors/commit/970d246a26f26d76124591cb6ce89f00cfdd51f2))
* **deps:** bump httpx2 from 2.16.0 to 2.16.2 ([#1785](https://github.com/Unique-AG/connectors/issues/1785)) ([9613d9a](https://github.com/Unique-AG/connectors/commit/9613d9a5b39d60fcd92c0b6ad1f87a53e489c136))
* **deps:** bump markdown-it-py from 4.2.0 to 4.3.0 ([#1668](https://github.com/Unique-AG/connectors/issues/1668)) ([de3ce06](https://github.com/Unique-AG/connectors/commit/de3ce068a0c8fb84db5f555da324b8ee2f8cc315))
* **deps:** bump markdownify from 1.2.3 to 1.2.4 ([#1824](https://github.com/Unique-AG/connectors/issues/1824)) ([20e4071](https://github.com/Unique-AG/connectors/commit/20e40719518910b6bed6597d451cabfec6a6db03))
* **deps:** bump platformdirs from 4.14.5 to 4.14.7 ([#1816](https://github.com/Unique-AG/connectors/issues/1816)) ([cee2479](https://github.com/Unique-AG/connectors/commit/cee247999c44f0ffc1a43a113a3b29560b02d1f5))
* **deps:** bump platformdirs from 4.14.7 to 4.14.8 ([#1863](https://github.com/Unique-AG/connectors/issues/1863)) ([78ee019](https://github.com/Unique-AG/connectors/commit/78ee0194e356ee61525506a55305f863a3050e85))
* **deps:** bump pydantic packages ([#1842](https://github.com/Unique-AG/connectors/issues/1842)) ([a9659e6](https://github.com/Unique-AG/connectors/commit/a9659e6843c18fb2c353f0fa352949b9abf32ade))
* **deps:** bump pydantic-settings from 2.16.2 to 2.16.3 ([#1720](https://github.com/Unique-AG/connectors/issues/1720)) ([1d248c1](https://github.com/Unique-AG/connectors/commit/1d248c177601907f67d3bb0af5721cf4fe5e0da5))
* **deps:** bump pytest-asyncio from 1.4.1.post1 to 1.5.0 ([#1701](https://github.com/Unique-AG/connectors/issues/1701)) ([aaf83d7](https://github.com/Unique-AG/connectors/commit/aaf83d711cb601fb1e93f9c6507bc2af2c4a13b0))
* **deps:** bump python-multipart from 0.0.33 to 0.0.34 ([#1795](https://github.com/Unique-AG/connectors/issues/1795)) ([e9308f1](https://github.com/Unique-AG/connectors/commit/e9308f15747922a00562d05a9bae9b0c084af7cc))
* **deps:** bump pyyaml from 6.0.3 to 6.0.4 ([#1857](https://github.com/Unique-AG/connectors/issues/1857)) ([75520d0](https://github.com/Unique-AG/connectors/commit/75520d05afea62069dddb286aff9a1a75b89fa34))
* **deps:** bump ruff from 0.17.4 to 0.17.5 ([#1702](https://github.com/Unique-AG/connectors/issues/1702)) ([ead00ca](https://github.com/Unique-AG/connectors/commit/ead00cafd35fde6016e2d0f614575ae2e83ef1df))
* **deps:** bump ruff from 0.17.5 to 0.17.6 ([#1843](https://github.com/Unique-AG/connectors/issues/1843)) ([fa24435](https://github.com/Unique-AG/connectors/commit/fa24435438cc76b09838093786de2230efb61925))
* **deps:** bump soupsieve from 4.0.1 to 4.1 ([#1662](https://github.com/Unique-AG/connectors/issues/1662)) ([773214b](https://github.com/Unique-AG/connectors/commit/773214b821d7b3395b7ced58f18594d828044629))
* **deps:** bump soupsieve from 4.1 to 4.1.1 ([#1751](https://github.com/Unique-AG/connectors/issues/1751)) ([02654b3](https://github.com/Unique-AG/connectors/commit/02654b3033cf4f20183e73f26206e903fcd93a18))
* **deps:** bump soupsieve from 4.1.1 to 4.1.2 ([#1835](https://github.com/Unique-AG/connectors/issues/1835)) ([844fabe](https://github.com/Unique-AG/connectors/commit/844fabef22e4fb3d1513c96ba864c8b4b23d2d74))
* **deps:** bump soupsieve from 4.1.2 to 4.1.3 ([#1864](https://github.com/Unique-AG/connectors/issues/1864)) ([8889283](https://github.com/Unique-AG/connectors/commit/8889283d00b409e849eb245acb7084d3cbbe86c2))
* **deps:** bump sqlalchemy from 2.1.8 to 2.1.9 ([#1786](https://github.com/Unique-AG/connectors/issues/1786)) ([9e0efdc](https://github.com/Unique-AG/connectors/commit/9e0efdc77b846a9b0531fafe37745b96a4f05b01))
* **deps:** bump sse-starlette from 3.7.0 to 3.7.1 ([#1909](https://github.com/Unique-AG/connectors/issues/1909)) ([a938777](https://github.com/Unique-AG/connectors/commit/a9387775399515a9c334552a70eefddd639f97cd))
* **deps:** bump uncalled-for from 0.6.0 to 0.6.1 ([#1671](https://github.com/Unique-AG/connectors/issues/1671)) ([040c049](https://github.com/Unique-AG/connectors/commit/040c0493a01443a0ee87604114402bac7999719f))
* **deps:** bump uncalled-for from 0.6.1 to 0.6.2 ([#1836](https://github.com/Unique-AG/connectors/issues/1836)) ([c4011cd](https://github.com/Unique-AG/connectors/commit/c4011cd1972f26dfb44ac7b21c4991ed48c404f5))
* **main:** bump python from 3.14-slim-trixie@9aaa474097d0 to 3.14-slim-trixie@f57c4c23b985 ([#2014](https://github.com/Unique-AG/connectors/issues/2014)) ([33c059a](https://github.com/Unique-AG/connectors/commit/33c059a9203e48279cbe744c27c9c1abfbe5dff5))

## [3.1.0](https://github.com/Unique-AG/connectors/compare/backstop-mcp@3.0.0...backstop-mcp@3.1.0) (2026-11-12)


### Features

* **backstop-mcp,kb-mcp,office-365-mcp,outlook-semantic-mcp,teams-mcp,with-intelligence-mcp:** advertise the new server icon in serverInfo ([#1377](https://github.com/Unique-AG/connectors/issues/1377)) ([19e8a00](https://github.com/Unique-AG/connectors/commit/19e8a009ff76826a0d606c241197cea432cfcebe))
* **backstop-mcp:** redact the deployment's secrets and each caller's tokens from every log line ([#1331](https://github.com/Unique-AG/connectors/issues/1331)) ([4013788](https://github.com/Unique-AG/connectors/commit/40137881f0e793831195241dec8e33ff0982c435))
* **mcp-server-module,mcp-observability:** rate-limit MCP tool calls per user ([#1358](https://github.com/Unique-AG/connectors/issues/1358)) ([bbe4bc0](https://github.com/Unique-AG/connectors/commit/bbe4bc07bde6b67cecee762e25a16cfeac6cc67a))


### Bug Fixes

* **architecture-demo-mcp,backstop-mcp,confluence-connector,hello-mcp,kb-mcp,main,mcp-scaffold,office-365-mcp,outlook-semantic-mcp,sharepoint-connector,teams-mcp,with-intelligence-mcp:** run migrations as argo cd sync hooks after the database ([#1360](https://github.com/Unique-AG/connectors/issues/1360)) ([5264f9f](https://github.com/Unique-AG/connectors/commit/5264f9f14505bbc57d01fe676946daaf63e261f3))
* **backstop-mcp,mcp-credential-auth,with-intelligence-mcp:** keep oauth clients that signed in once ([#1367](https://github.com/Unique-AG/connectors/issues/1367)) ([4cdd25f](https://github.com/Unique-AG/connectors/commit/4cdd25f8da0a1b6fc090c694231f1a057defde8a))
* **backstop-mcp,with-intelligence-mcp,kb-mcp,office-365-mcp:** mask unexpected tool error details ([#1344](https://github.com/Unique-AG/connectors/issues/1344)) ([5144918](https://github.com/Unique-AG/connectors/commit/5144918b0f113a024e7e19237832a315d97febce))
* **backstop-mcp,with-intelligence-mcp:** add upstream FQDN egress rules to Helm charts ([#1349](https://github.com/Unique-AG/connectors/issues/1349)) ([1849d59](https://github.com/Unique-AG/connectors/commit/1849d59d7f11562df90c71df0c55e3f701fc0477))
* deny egress to RFC1918 and link-local ranges in every MCP chart ([#1353](https://github.com/Unique-AG/connectors/issues/1353)) ([5949e66](https://github.com/Unique-AG/connectors/commit/5949e6698615dfd7de48116cd09c0550467485f1))
* **teams-mcp,outlook-semantic-mcp,kb-mcp,backstop-mcp,with-intelligence-mcp,kyckr-mcp,temenos-mcp:** mark upstream content as untrusted in tool descriptions ([#1355](https://github.com/Unique-AG/connectors/issues/1355)) ([8aeef96](https://github.com/Unique-AG/connectors/commit/8aeef9675771f2f121e2dafae722d8bfdc4b294b))


### Dependencies

* **deps:** bump anyio from 4.15.1 to 4.16.0 ([#1458](https://github.com/Unique-AG/connectors/issues/1458)) ([2b73dd3](https://github.com/Unique-AG/connectors/commit/2b73dd33d14cf060ab83a3460e29ecd23d6dc563))
* **deps:** bump authlib from 1.9.1 to 1.9.2 ([#1472](https://github.com/Unique-AG/connectors/issues/1472)) ([4643f78](https://github.com/Unique-AG/connectors/commit/4643f78a9015c7e90937357387c3644b3361a05f))
* **deps:** bump authlib from 1.9.1 to 1.9.5 ([#1564](https://github.com/Unique-AG/connectors/issues/1564)) ([970fd93](https://github.com/Unique-AG/connectors/commit/970fd930ee2a9e14a0039158602384dd54772466))
* **deps:** bump click from 8.5.0 to 8.5.1 ([#1594](https://github.com/Unique-AG/connectors/issues/1594)) ([6b63621](https://github.com/Unique-AG/connectors/commit/6b636210023b5042d1431856495d42ea4e41bfac))
* **deps:** bump cyclopts from 5.2.0 to 5.3.3 ([#1509](https://github.com/Unique-AG/connectors/issues/1509)) ([2e82f58](https://github.com/Unique-AG/connectors/commit/2e82f58d7147237e1fe5d76884ca42b104097322))
* **deps:** bump cyclopts from 5.3.3 to 5.4.0 ([#1640](https://github.com/Unique-AG/connectors/issues/1640)) ([fb15e80](https://github.com/Unique-AG/connectors/commit/fb15e80557f0e19c6dfbcdaece0075f225f0b370))
* **deps:** bump dnspython from 2.9.0 to 2.9.1 ([#1420](https://github.com/Unique-AG/connectors/issues/1420)) ([34b87f1](https://github.com/Unique-AG/connectors/commit/34b87f1602afb436aa18a969a61b8e4b74c8fdd8))
* **deps:** bump dnspython from 2.9.0 to 2.9.2 ([#1533](https://github.com/Unique-AG/connectors/issues/1533)) ([a7972c0](https://github.com/Unique-AG/connectors/commit/a7972c0eae54fc0dbcb801dc61b39b02c55e1998))
* **deps:** bump fastmcp packages ([#1469](https://github.com/Unique-AG/connectors/issues/1469)) ([87007fa](https://github.com/Unique-AG/connectors/commit/87007fa84170bfd31d4840de0054648ebbb4af04))
* **deps:** bump fastmcp packages ([#1530](https://github.com/Unique-AG/connectors/issues/1530)) ([eee2af2](https://github.com/Unique-AG/connectors/commit/eee2af2eb2ff4943ac89016ac463f86c192c5a67))
* **deps:** bump joserfc from 1.7.7 to 1.8.0 ([#1538](https://github.com/Unique-AG/connectors/issues/1538)) ([70bf11d](https://github.com/Unique-AG/connectors/commit/70bf11d7a2115d25496f8c56e8344296e1da7d02))
* **deps:** bump opentelemetry packages ([#1397](https://github.com/Unique-AG/connectors/issues/1397)) ([c21a413](https://github.com/Unique-AG/connectors/commit/c21a41371d79e6297883de2a261e031b5ad93159))
* **deps:** bump platformdirs from 4.13.5 to 4.14.5 ([#1548](https://github.com/Unique-AG/connectors/issues/1548)) ([1afb94c](https://github.com/Unique-AG/connectors/commit/1afb94c03fd6fb2c3a5b86a07a4ebdc7351ae096))
* **deps:** bump platformdirs from 4.13.7 to 4.14.3 ([#1464](https://github.com/Unique-AG/connectors/issues/1464)) ([cdbdc5a](https://github.com/Unique-AG/connectors/commit/cdbdc5a7db6193e9f5be8752043a2e01270b36bb))
* **deps:** bump pydantic packages ([#1453](https://github.com/Unique-AG/connectors/issues/1453)) ([34b557d](https://github.com/Unique-AG/connectors/commit/34b557d1e2ab15c11b8352b2e53742be333cf147))
* **deps:** bump pydantic packages ([#1563](https://github.com/Unique-AG/connectors/issues/1563)) ([53901f0](https://github.com/Unique-AG/connectors/commit/53901f05119b7baf41e3936a84dfdeb4f4c04808))
* **deps:** bump pydantic-settings from 2.16.1 to 2.16.2 ([#1399](https://github.com/Unique-AG/connectors/issues/1399)) ([934dbf8](https://github.com/Unique-AG/connectors/commit/934dbf81de0c317803914e8925181f0198ad38f7))
* **deps:** bump pytest-asyncio from 1.4.1 to 1.4.1.post1 ([#1470](https://github.com/Unique-AG/connectors/issues/1470)) ([60b236e](https://github.com/Unique-AG/connectors/commit/60b236e3aa2bf21a0be755b13a37b9869ce415ed))
* **deps:** bump python-multipart from 0.0.32 to 0.0.33 ([#1425](https://github.com/Unique-AG/connectors/issues/1425)) ([d7f3c58](https://github.com/Unique-AG/connectors/commit/d7f3c582cf0e4dc891ebd0857a7a436af2eca1da))
* **deps:** bump ruff from 0.17.3 to 0.17.4 ([#1573](https://github.com/Unique-AG/connectors/issues/1573)) ([7aad996](https://github.com/Unique-AG/connectors/commit/7aad99614439067376d84c4b79c0085a5a213b25))
* **deps:** bump soupsieve from 3.0.4 to 4.0.1 ([#1549](https://github.com/Unique-AG/connectors/issues/1549)) ([888e78b](https://github.com/Unique-AG/connectors/commit/888e78b10f5e981271bd652bc1fe034879d28c63))
* **deps:** bump sqlalchemy from 2.1.6 to 2.1.8 ([#1543](https://github.com/Unique-AG/connectors/issues/1543)) ([8b81423](https://github.com/Unique-AG/connectors/commit/8b814234d8263d5f2ec3edc09868c4a22be32dbf))
* **deps:** bump sse-starlette from 3.5.0 to 3.7.0 ([#1601](https://github.com/Unique-AG/connectors/issues/1601)) ([0205d12](https://github.com/Unique-AG/connectors/commit/0205d12bd183e60b7655137546e9f7482c747226))
* **deps:** bump typing-inspection from 0.4.4 to 0.4.5 ([#1561](https://github.com/Unique-AG/connectors/issues/1561)) ([b5ba8b6](https://github.com/Unique-AG/connectors/commit/b5ba8b6a22630bdf68c55628c3ab5d3c8e258140))
* **deps:** bump uncalled-for from 0.4.1 to 0.6.0 ([#1565](https://github.com/Unique-AG/connectors/issues/1565)) ([952417d](https://github.com/Unique-AG/connectors/commit/952417dd3595afbc4e4d73f893b7fa675775c936))
* **deps:** bump websockets from 17.3 to 17.4 ([#1428](https://github.com/Unique-AG/connectors/issues/1428)) ([2781cd5](https://github.com/Unique-AG/connectors/commit/2781cd5e512f40f900442bdffda2c5c029b4a1ef))
* **deps:** bump wrapt from 2.5.1 to 2.5.2 ([#1429](https://github.com/Unique-AG/connectors/issues/1429)) ([3d2d6de](https://github.com/Unique-AG/connectors/commit/3d2d6dec00baa79a1d87c5a1e38317b7ccf94ad3))
* **main:** align the python base image digest in every Dockerfile ([#1628](https://github.com/Unique-AG/connectors/issues/1628)) ([39e8acc](https://github.com/Unique-AG/connectors/commit/39e8accc2659fc07af97f2c23ea5910d984dcb7b))

## [3.0.0](https://github.com/Unique-AG/connectors/compare/backstop-mcp@2.0.0...backstop-mcp@3.0.0) (2026-10-29)


### ⚠ BREAKING CHANGES

* **backstop-mcp,mcp-configs,mcp-observability,architecture-demo-mcp,mcp-scaffold:** keep exception text out of logs and set library log levels ([#1311](https://github.com/Unique-AG/connectors/issues/1311))

### Features

* **backstop-mcp,mcp-configs,mcp-observability,architecture-demo-mcp,mcp-scaffold:** keep exception text out of logs and set library log levels ([#1311](https://github.com/Unique-AG/connectors/issues/1311)) ([1a69e3d](https://github.com/Unique-AG/connectors/commit/1a69e3dfe881dd98830e9e7722aa992f6e4d2313))
* **backstop-mcp,mcp-observability,architecture-demo-mcp,mcp-scaffold:** turn on tracing and cut exception text from spans ([#1312](https://github.com/Unique-AG/connectors/issues/1312)) ([a03f4df](https://github.com/Unique-AG/connectors/commit/a03f4df9a4ca49de4e464cb37f05dea13bdbbace))
* **backstop-mcp,mcp-observability,architecture-demo-mcp:** declare traced arguments with decorators and log each tool call ([#1313](https://github.com/Unique-AG/connectors/issues/1313)) ([b03f5de](https://github.com/Unique-AG/connectors/commit/b03f5dee047bc7284745f6b77e0cfe3835db68a1))
* **backstop-mcp,mcp-observability:** log and trace every call site through the abstractions ([#1321](https://github.com/Unique-AG/connectors/issues/1321)) ([1be4097](https://github.com/Unique-AG/connectors/commit/1be4097e7f60ecf344b518c5026c71bcfe374cc9))
* **backstop-mcp,mcp-observability:** trace each Backstop request and declare its failure level ([#1314](https://github.com/Unique-AG/connectors/issues/1314)) ([bf8cd4c](https://github.com/Unique-AG/connectors/commit/bf8cd4c79ba12839540c7c62672615f801dc7751))
* **backstop-mcp:** bound the readiness check and log only its transitions ([#1315](https://github.com/Unique-AG/connectors/issues/1315)) ([203e654](https://github.com/Unique-AG/connectors/commit/203e654897c2c00f1d363cba90833e126d5519d9))


### Bug Fixes

* **architecture-demo-mcp,backstop-mcp,confluence-connector,hello-mcp,kb-mcp,office-365-mcp,outlook-semantic-mcp,sharepoint-connector,teams-mcp,with-intelligence-mcp:** bump base chart for network policy sync-wave ordering ([#1307](https://github.com/Unique-AG/connectors/issues/1307)) ([8e9eba5](https://github.com/Unique-AG/connectors/commit/8e9eba588c9052ef87a356a0bd9c575170848ca2))
* **main:** vulna squash MAJOR VERSION BUMP pillow 12.3.0 to 13.0.0 ([#1296](https://github.com/Unique-AG/connectors/issues/1296)) ([1704f7c](https://github.com/Unique-AG/connectors/commit/1704f7c9a36082c6deff1615b1dfbf3a55b48ac0))


### Dependencies

* **architecture-demo-mcp,backstop-mcp,ci,exp-kyckr-mcp,exp-tiingo-mcp,hello-mcp,kb-mcp,mcp-openapi,mcp-scaffold,office-365-mcp,with-intelligence-mcp:** pin one version of each shared dependency ([#1291](https://github.com/Unique-AG/connectors/issues/1291)) ([a5cfdb8](https://github.com/Unique-AG/connectors/commit/a5cfdb8fc888e64a212fdf6dbe0457a453737ccf))
* **architecture-demo-mcp,backstop-mcp,exp-kyckr-mcp,exp-tiingo-mcp,hello-mcp,kb-mcp,main,mcp-configs,mcp-credential-auth,mcp-observability,mcp-openapi,mcp-scaffold,office-365-mcp,with-intelligence-mcp:** give every Python project the same poe tasks ([#1292](https://github.com/Unique-AG/connectors/issues/1292)) ([71547e7](https://github.com/Unique-AG/connectors/commit/71547e7c1f447d8eefe270b076f91129514cd96c))
* **architecture-demo-mcp,backstop-mcp,exp-kyckr-mcp,exp-tiingo-mcp,hello-mcp,kb-mcp,mcp-architecture,mcp-configs,mcp-credential-auth,mcp-observability,mcp-openapi,mcp-scaffold,office-365-mcp,with-intelligence-mcp:** require Python 3.14 and resolve one version of every package in every lock ([#1293](https://github.com/Unique-AG/connectors/issues/1293)) ([8f0a04b](https://github.com/Unique-AG/connectors/commit/8f0a04b87a2c33a0b0cb191dbee7f74286b2d1f1))
* bump sqlalchemy[asyncio] in /services/backstop-mcp ([#1279](https://github.com/Unique-AG/connectors/issues/1279)) ([20a0493](https://github.com/Unique-AG/connectors/commit/20a049381f043dc295ce22434483c0ab28c5a672))
* **main:** refresh dependencies and drop unneeded overrides ([#1322](https://github.com/Unique-AG/connectors/issues/1322)) ([a4f2390](https://github.com/Unique-AG/connectors/commit/a4f239000fc35b5809f6c7b50c920ac3c8419ef9))

## [2.0.0](https://github.com/Unique-AG/connectors/compare/backstop-mcp@1.0.1...backstop-mcp@2.0.0) (2026-10-23)


### ⚠ BREAKING CHANGES

* **backstop-mcp,with-intelligence-mcp:** verify database certificates against the CloudNativePG CA ([#1219](https://github.com/Unique-AG/connectors/issues/1219))
* **backstop-mcp:** per-client chart settings move to `mcpConfig`. Set `mcpConfig.app.publicBaseUrl`, `mcpConfig.backstop.baseUrl`, `mcpConfig.backstop.uiBaseUrl`, `mcpConfig.employment.*` and `mcpConfig.tenantGuidance` instead of the matching `env:` keys and the top-level `tenantGuidance`. The top-level `tenantGuidance` is removed; a value left there is ignored. Relationship type ids must be quoted strings (`["1042"]`). A value under `mcpConfig` overrides the same variable under `env:`. Tenant guidance now reaches the pod through the container `env` list instead of the env ConfigMap, so the first deploy rolls the pod.

### Features

* **backstop-mcp:** move per-client Helm settings into typed mcpConfig values ([#1217](https://github.com/Unique-AG/connectors/issues/1217)) ([169aac6](https://github.com/Unique-AG/connectors/commit/169aac6413140409ad04fe3ab95a552c4a22225b))


### Bug Fixes

* **backstop-mcp,kb-mcp,office-365-mcp,with-intelligence-mcp,exp-kyckr-mcp,exp-tiingo-mcp,mcp-credential-auth:** drop compromised eMudhra CA roots ([#1268](https://github.com/Unique-AG/connectors/issues/1268)) ([1f81406](https://github.com/Unique-AG/connectors/commit/1f814060865c9af03a60957b8a57242d9f08d422))
* **backstop-mcp,with-intelligence-mcp:** verify database certificates against the CloudNativePG CA ([#1219](https://github.com/Unique-AG/connectors/issues/1219)) ([4f26e36](https://github.com/Unique-AG/connectors/commit/4f26e36e8e96a9770c9f17d29e61a193928c4ed6))


### Dependencies

* bump asyncpg in /* ([#1240](https://github.com/Unique-AG/connectors/issues/1240)) ([23628b0](https://github.com/Unique-AG/connectors/commit/23628b0de199bbf5ff4f60d8c27c112c68c3d28c))
* bump python in /services/*/deploy ([#1229](https://github.com/Unique-AG/connectors/issues/1229)) ([c5e1f49](https://github.com/Unique-AG/connectors/commit/c5e1f49ff2c9fce8ef01561463d193b6f627c81b))
* bump ruff in /packages/* ([#1241](https://github.com/Unique-AG/connectors/issues/1241)) ([fe61f41](https://github.com/Unique-AG/connectors/commit/fe61f410134445384ce6f5de5ed25edbb249c34e))
* bump sqlalchemy[asyncio] in /services/* ([#1239](https://github.com/Unique-AG/connectors/issues/1239)) ([25d653e](https://github.com/Unique-AG/connectors/commit/25d653e7dd014bd964bc4fc043585e70b9d5599f))
* bump uvicorn[standard] in /services/* ([#1242](https://github.com/Unique-AG/connectors/issues/1242)) ([28f9743](https://github.com/Unique-AG/connectors/commit/28f9743dfa4dbdcc6d9c57a7e09cd432f7d0036f))

## [1.0.1](https://github.com/Unique-AG/connectors/compare/backstop-mcp@1.0.0...backstop-mcp@1.0.1) (2026-10-12)


### Dependencies

* **deps:** refresh all transitive dependencies ([#1201](https://github.com/Unique-AG/connectors/issues/1201)) ([68a747d](https://github.com/Unique-AG/connectors/commit/68a747dc8df80f05ba8a5dc5a5caacf111af446f))

## [1.0.0](https://github.com/Unique-AG/connectors/compare/backstop-mcp@0.0.8...backstop-mcp@1.0.0) (2026-10-12)


### ⚠ BREAKING CHANGES

* **backstop-mcp:** `continuous_since` is removed in favour of `tenure_runs`. Default get_product_investors responses now include investors who have left.

### Features

* **backstop-mcp:** publish every tenure run and list investors who have left ([2eaad1f](https://github.com/Unique-AG/connectors/commit/2eaad1fe5486784fa3aac46f76caaf50a40d3d1e))


### Dependencies

* bump basedpyright in /* ([#1192](https://github.com/Unique-AG/connectors/issues/1192)) ([5c0cf09](https://github.com/Unique-AG/connectors/commit/5c0cf0965c6d476057e2f63373b753385b81d218))
* bump cryptography in /* ([#1189](https://github.com/Unique-AG/connectors/issues/1189)) ([b2f3689](https://github.com/Unique-AG/connectors/commit/b2f3689c6f4c342bc2e05b4795bf9f552196e572))
* bump fastmcp in /* ([#1144](https://github.com/Unique-AG/connectors/issues/1144)) ([10ce668](https://github.com/Unique-AG/connectors/commit/10ce668ea5ff78da123896db216975cc4f60b513))
* bump fastmcp in /* ([#1198](https://github.com/Unique-AG/connectors/issues/1198)) ([9108152](https://github.com/Unique-AG/connectors/commit/9108152e00405dcb49e1ccf4d17a703a7e4acb79))
* bump mako from 1.3.12 to 1.4.2 in /services/backstop-mcp ([#1183](https://github.com/Unique-AG/connectors/issues/1183)) ([9c7327d](https://github.com/Unique-AG/connectors/commit/9c7327de1b1b86f750bf93bc6aec739206e212a4))
* bump mcp in /* ([#1191](https://github.com/Unique-AG/connectors/issues/1191)) ([576fcad](https://github.com/Unique-AG/connectors/commit/576fcad8912cef078f6241f78d13620377e0d159))
* bump multidict from 6.7.1 to 6.9.1 in /services/backstop-mcp ([#1184](https://github.com/Unique-AG/connectors/issues/1184)) ([02687ea](https://github.com/Unique-AG/connectors/commit/02687ea2243d32157fc2c523b7e36e403c091ff5))
* bump python in /services/*/deploy ([#1140](https://github.com/Unique-AG/connectors/issues/1140)) ([ecc36dc](https://github.com/Unique-AG/connectors/commit/ecc36dc232dfbfbaba7dd093cf2aa587cacb2297))
* bump ruff in /* ([#1151](https://github.com/Unique-AG/connectors/issues/1151)) ([daf766a](https://github.com/Unique-AG/connectors/commit/daf766a00884e17a13b5277e80a7ce24657212f8))
* bump ruff in /* ([#1193](https://github.com/Unique-AG/connectors/issues/1193)) ([ac0d4c2](https://github.com/Unique-AG/connectors/commit/ac0d4c21318fe86aec8317a8215fd823250f6fe7))
* bump sqlalchemy[asyncio] in /services/* ([#1148](https://github.com/Unique-AG/connectors/issues/1148)) ([f9632ce](https://github.com/Unique-AG/connectors/commit/f9632cebd8a12fdd0c13e4fc9a3751ffd04f1c34))
* bump starlette in /* ([#1150](https://github.com/Unique-AG/connectors/issues/1150)) ([0ad00a1](https://github.com/Unique-AG/connectors/commit/0ad00a11bba43d2953d7900253b29409eb85b5d6))
* **deps:** move pinned vulnerable dependencies to patched versions ([#1200](https://github.com/Unique-AG/connectors/issues/1200)) ([531d6e0](https://github.com/Unique-AG/connectors/commit/531d6e0d8625cd25014ea8b056475f550af27902))

## [0.0.8](https://github.com/Unique-AG/connectors/compare/backstop-mcp@0.0.7...backstop-mcp@0.0.8) (2026-10-08)


### Features

* **backstop-mcp:** answer the September feedback prompts the way the CRM does ([#1162](https://github.com/Unique-AG/connectors/issues/1162)) ([d1a2c47](https://github.com/Unique-AG/connectors/commit/d1a2c47fd3cff57b85efbe2b29696aa2c1426e6a))
* **backstop-mcp:** deliver tenant guidance with the tool descriptions ([#1163](https://github.com/Unique-AG/connectors/issues/1163)) ([ec487fb](https://github.com/Unique-AG/connectors/commit/ec487fb542baf0be057d114a966068a5a3ab4a18))
* **backstop-mcp:** keep cold reports building past the tool timeout, and page searches by position ([#1175](https://github.com/Unique-AG/connectors/issues/1175)) ([153a8eb](https://github.com/Unique-AG/connectors/commit/153a8ebd821e159dff83802439c0265e5a7e982e))
* **backstop-mcp:** search activities, investors, and organizations the way the CRM does ([#1160](https://github.com/Unique-AG/connectors/issues/1160)) ([6b91f91](https://github.com/Unique-AG/connectors/commit/6b91f91a94f4d4285a4125350c69ddd57557da9d))


### Bug Fixes

* **backstop-mcp:** align tool descriptions with what the tools actually do ([#1161](https://github.com/Unique-AG/connectors/issues/1161)) ([7a26d6c](https://github.com/Unique-AG/connectors/commit/7a26d6c1c791d03e31c01216ea2fbba09796dbe0))


### Dependencies

* bump fastmcp in /* ([#1102](https://github.com/Unique-AG/connectors/issues/1102)) ([1cf61e2](https://github.com/Unique-AG/connectors/commit/1cf61e2c3cd7b0258e82f4be391cafca1f742bab))
* bump hatchling in /* ([#1108](https://github.com/Unique-AG/connectors/issues/1108)) ([776e037](https://github.com/Unique-AG/connectors/commit/776e037be020704fb437c471c548c16db863c2fc))
* bump ruff in /* ([#1107](https://github.com/Unique-AG/connectors/issues/1107)) ([9953c11](https://github.com/Unique-AG/connectors/commit/9953c118eeac82f79cd1eacc6038f8a35bc2569c))
* bump sqlalchemy[asyncio] in /services/* ([#1105](https://github.com/Unique-AG/connectors/issues/1105)) ([2a55838](https://github.com/Unique-AG/connectors/commit/2a55838cf09455dc9cf769bf6714f393e284dd41))
* **with-intelligence-mcp,backstop-mcp,hello-mcp,kb-mcp,office-365-mcp,ci,scripts,deps:** add deployment and release ([#988](https://github.com/Unique-AG/connectors/issues/988)) ([55f48cd](https://github.com/Unique-AG/connectors/commit/55f48cd2e2676601c5f3d6590a8990c6986c5132))

## [0.0.7](https://github.com/Unique-AG/connectors/compare/backstop-mcp@0.0.6...backstop-mcp@0.0.7) (2026-09-21)


### Dependencies

* bump uvicorn[standard] in /services/* ([#1067](https://github.com/Unique-AG/connectors/issues/1067)) ([3b93279](https://github.com/Unique-AG/connectors/commit/3b93279c15e729feb9c62ce807134fd762f86432))

## [0.0.6](https://github.com/Unique-AG/connectors/compare/backstop-mcp@0.0.5...backstop-mcp@0.0.6) (2026-09-21)


### Features

* **backstop-mcp,ci,mcp-credential-auth,with-intelligence-mcp:** add OAuth and WI sessions ([#986](https://github.com/Unique-AG/connectors/issues/986)) ([ef85dca](https://github.com/Unique-AG/connectors/commit/ef85dcaa9acb3cd18b989552756984b4c53af8da))
* **backstop-mcp,main:** add opportunity, party, and custom-field write tools ([#1039](https://github.com/Unique-AG/connectors/issues/1039)) ([fc4723c](https://github.com/Unique-AG/connectors/commit/fc4723c6854a45e45c206ab1b1fbf780178236eb))
* **backstop-mcp:** add CRM deep links and run_report ([#1058](https://github.com/Unique-AG/connectors/issues/1058)) ([3e95ba7](https://github.com/Unique-AG/connectors/commit/3e95ba70b7738e67a419d5f57ef1aa2c5b07b8f0))


### Bug Fixes

* **backstop-mcp,hello-mcp,kb-mcp,office-365-mcp:** align the Python image build layouts ([#1038](https://github.com/Unique-AG/connectors/issues/1038)) ([ecdffb6](https://github.com/Unique-AG/connectors/commit/ecdffb656c2f9ed98217c2f4215b33bb9751efd9))
* **backstop-mcp:** remove the trailing comma CodeQL cannot parse ([#1051](https://github.com/Unique-AG/connectors/issues/1051)) ([afaffb9](https://github.com/Unique-AG/connectors/commit/afaffb9897e2abf30eddcd15e1bbacdb6257b77d))


### Dependencies

* **backstop-mcp,hello-mcp,kb-mcp,office-365-mcp:** remove pip from the Python images ([#1033](https://github.com/Unique-AG/connectors/issues/1033)) ([3c0c51f](https://github.com/Unique-AG/connectors/commit/3c0c51f0feb886f41fcc7c6728cea9c040e30741))
* bump alembic in /services/backstop-mcp ([#1005](https://github.com/Unique-AG/connectors/issues/1005)) ([2448752](https://github.com/Unique-AG/connectors/commit/2448752f98b386e9f14334a2f247d6e1d5d461d3))
* bump alembic in /services/backstop-mcp ([#1029](https://github.com/Unique-AG/connectors/issues/1029)) ([3956589](https://github.com/Unique-AG/connectors/commit/3956589ff84c8bed9234ab4a3873876e09992844))
* bump basedpyright in /packages/mcp-credential-auth ([#1026](https://github.com/Unique-AG/connectors/issues/1026)) ([61f0ddd](https://github.com/Unique-AG/connectors/commit/61f0dddee8a171e7d8f0398c5f23ada73f7a8b2f))
* bump mcp in /services/backstop-mcp ([#1024](https://github.com/Unique-AG/connectors/issues/1024)) ([f0f626f](https://github.com/Unique-AG/connectors/commit/f0f626fda57d873a783d7eac16e67e23f3393c02))
* bump ruff in /packages/mcp-credential-auth ([#1028](https://github.com/Unique-AG/connectors/issues/1028)) ([bb44f5a](https://github.com/Unique-AG/connectors/commit/bb44f5a5fce11f7022bb67d12f647a25336dddb4))
* bump sqlalchemy[asyncio] in /services/backstop-mcp ([#1066](https://github.com/Unique-AG/connectors/issues/1066)) ([298cff0](https://github.com/Unique-AG/connectors/commit/298cff01b18b4b175b186a70f9e8993e627c0446))
* bump starlette in /services/backstop-mcp ([#1007](https://github.com/Unique-AG/connectors/issues/1007)) ([5f680b5](https://github.com/Unique-AG/connectors/commit/5f680b52b18891b35875a04d37acd0ad2e5ab49b))
* bump unique-mcp in /services/backstop-mcp ([#1030](https://github.com/Unique-AG/connectors/issues/1030)) ([1573360](https://github.com/Unique-AG/connectors/commit/1573360b00cdcaaf3911375e24654730efe0f503))
* pin lxml to 6.1.3, bump kiota ([#1050](https://github.com/Unique-AG/connectors/issues/1050)) ([122c820](https://github.com/Unique-AG/connectors/commit/122c820f8a4a0e150318d4c58c587bd4cd0b8919))

## [0.0.5](https://github.com/Unique-AG/connectors/compare/backstop-mcp@0.0.4...backstop-mcp@0.0.5) (2026-09-14)


### Features

* **backstop-mcp,main:** log, correct and delete Backstop activities from the agent ([#994](https://github.com/Unique-AG/connectors/issues/994)) ([e75931a](https://github.com/Unique-AG/connectors/commit/e75931a6cf83584b8abffef958ae5a1ca4715410))


### Bug Fixes

* **backstop-mcp,confluence-connector,hello-mcp,kb-mcp,office-365-mcp,outlook-semantic-mcp,sharepoint-connector,teams-mcp:** bump base chart dependency to 0.1.0-87990c ([#915](https://github.com/Unique-AG/connectors/issues/915)) ([1bc27a7](https://github.com/Unique-AG/connectors/commit/1bc27a713ab7e2a5bf36671fa1f1f294497c649e))


### Dependencies

* **backstop-mcp,hello-mcp,kb-mcp,office-365-mcp:** run the Python services on 3.14 ([#866](https://github.com/Unique-AG/connectors/issues/866)) ([7f2321a](https://github.com/Unique-AG/connectors/commit/7f2321afffb27bcd13e566eea12b0f4c6ceaecc1))
* **backstop-mcp:** build and run on one interpreter ([#899](https://github.com/Unique-AG/connectors/issues/899)) ([9185ed6](https://github.com/Unique-AG/connectors/commit/9185ed6d8469cd977acf62585c669aa0b026cdf0))
* bump pydantic[email] from 2.13.4 to 2.13.5 in /services/backstop-mcp ([#929](https://github.com/Unique-AG/connectors/issues/929)) ([d0b8dc0](https://github.com/Unique-AG/connectors/commit/d0b8dc04718b3a023aee8313627894621cdf3d89))
* bump ruff from 0.16.4 to 0.16.5 in /services/backstop-mcp ([#930](https://github.com/Unique-AG/connectors/issues/930)) ([f5f71cc](https://github.com/Unique-AG/connectors/commit/f5f71cc296302354bb2ce4cb1c0618219d8a7766))
* bump ruff in /services/backstop-mcp ([#953](https://github.com/Unique-AG/connectors/issues/953)) ([3222aa2](https://github.com/Unique-AG/connectors/commit/3222aa2cf86c70f960674f48771f610d13eaf425))
* bump unique-mcp from 2026.34.3 to 2026.36.1 in /services/backstop-mcp ([#928](https://github.com/Unique-AG/connectors/issues/928)) ([cb85b77](https://github.com/Unique-AG/connectors/commit/cb85b77ef7b60c3933cdc7da6d038260d64d76d9))
* put every dependency in the right group, name what was missing, and hold shared versions in the pnpm catalog ([#958](https://github.com/Unique-AG/connectors/issues/958)) ([794092f](https://github.com/Unique-AG/connectors/commit/794092faa348052eddf2be580ed61fc771684b6f))
* upgrade backstop-mcp and kb-mcp to fastmcp 4.0.3 ([#971](https://github.com/Unique-AG/connectors/issues/971)) ([569f04c](https://github.com/Unique-AG/connectors/commit/569f04c1a6c3a1b046e36c5c70fb5319949c139b))
* upgrade uv to 0.12.10 in the Python images ([#975](https://github.com/Unique-AG/connectors/issues/975)) ([8fe0852](https://github.com/Unique-AG/connectors/commit/8fe08523405ddcacfd3fd616758bb8a306855079))

## [0.0.4](https://github.com/Unique-AG/connectors/compare/backstop-mcp@0.0.3...backstop-mcp@0.0.4) (2026-08-28)


### Features

* **backstop-mcp,main:** add agent-explore scripts and combined API/docs skill ([#840](https://github.com/Unique-AG/connectors/issues/840)) ([4aafd4a](https://github.com/Unique-AG/connectors/commit/4aafd4adea74454b97b7933a82e1cdb4c761f719))
* **backstop-mcp:** surface custom fields on opportunities and add get_opportunities_by_ids ([#867](https://github.com/Unique-AG/connectors/issues/867)) ([ee83f4c](https://github.com/Unique-AG/connectors/commit/ee83f4c069180fd0d7f54fc868954c12aef85d5c))


### Bug Fixes

* **backstop-mcp:** stop spurious 401s revoking sessions, and bound the ambiguity elicitation ([#852](https://github.com/Unique-AG/connectors/issues/852)) ([0aa0d79](https://github.com/Unique-AG/connectors/commit/0aa0d7905dc5331ebb03927588ecbefa7eb12c49))

## [0.0.3](https://github.com/Unique-AG/connectors/compare/backstop-mcp@0.0.2...backstop-mcp@0.0.3) (2026-08-21)


### Features

* **backstop-mcp,main:** cover remaining CRM question axes with dedicated tools ([#832](https://github.com/Unique-AG/connectors/issues/832)) ([2444db4](https://github.com/Unique-AG/connectors/commit/2444db42d34a4f9d87dfb32f7631469767230c99))

## [0.0.2](https://github.com/Unique-AG/connectors/compare/backstop-mcp@0.0.1...backstop-mcp@0.0.2) (2026-08-19)


### Features

* **backstop-mcp,main:** pull contact details and opportunities, and describe what we return ([#809](https://github.com/Unique-AG/connectors/issues/809)) ([b1157f8](https://github.com/Unique-AG/connectors/commit/b1157f8b8d3378faf062d0aea556dccb68abafe5))
* **backstop-mcp:** add `get_product_positions` and `get_accounts_for_party` ([#812](https://github.com/Unique-AG/connectors/issues/812)) ([fcd0e26](https://github.com/Unique-AG/connectors/commit/fcd0e26929a2075be750a2168cc16e6016339d08))
* **backstop-mcp:** carry the resource id on every projected include ([#811](https://github.com/Unique-AG/connectors/issues/811)) ([b4bec0b](https://github.com/Unique-AG/connectors/commit/b4bec0b428fa86c5aec8ff21b1cc39c9e142515f))

## 0.0.1 (2026-08-17)


### Features

* **backstop-mcp,ci,scripts,main:** scaffold Backstop MCP service shell ([#716](https://github.com/Unique-AG/connectors/issues/716)) ([39e7011](https://github.com/Unique-AG/connectors/commit/39e70111883492378b37f0f377338961e13caf17))
* **backstop-mcp,main:** fetch custom fields on demand instead of glossary prefetch ([#795](https://github.com/Unique-AG/connectors/issues/795)) ([4077ab7](https://github.com/Unique-AG/connectors/commit/4077ab7a2cba4e098f43c53f7296121e7864d8e7))
* **backstop-mcp:** add activity history timeline over merged activity and email streams ([#794](https://github.com/Unique-AG/connectors/issues/794)) ([71ba779](https://github.com/Unique-AG/connectors/commit/71ba7795eb327be78b00aa6ae4e2ad901661d10b))
* **backstop-mcp:** add Backstop HTTP client and OAuth credential bridge ([#748](https://github.com/Unique-AG/connectors/issues/748)) ([17b9c35](https://github.com/Unique-AG/connectors/commit/17b9c355bab4b613d196d50be0609952e13db337))
* **backstop-mcp:** add custom-field schema discovery library ([#750](https://github.com/Unique-AG/connectors/issues/750)) ([a2dbafb](https://github.com/Unique-AG/connectors/commit/a2dbafb89c9e6e6339014fbd30fa8b9320b25bc5))
* **backstop-mcp:** add data hygiene and MCP tool surface ([#793](https://github.com/Unique-AG/connectors/issues/793)) ([21734c3](https://github.com/Unique-AG/connectors/commit/21734c348aabe2919132be14c0ff0b4068ebd53b))
* **backstop-mcp:** add party ID resolver library ([#749](https://github.com/Unique-AG/connectors/issues/749)) ([3bcb9b6](https://github.com/Unique-AG/connectors/commit/3bcb9b648e68aa47240f417ff80c85208da11119))
