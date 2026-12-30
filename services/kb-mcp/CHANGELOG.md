# Changelog

## [0.1.11](https://github.com/Unique-AG/connectors/compare/kb-mcp@0.1.10...kb-mcp@0.1.11) (2026-12-30)


### Features

* **main:** add correlation ids and one default observability setup to mcp_observability (UN-30886) ([#2141](https://github.com/Unique-AG/connectors/issues/2141)) ([72551d7](https://github.com/Unique-AG/connectors/commit/72551d75c075f2ffd9b4db9b6ae58255134b2c43))
* **main:** add LOG_FORMAT=pretty for readable, coloured local console logs (UN-30885) ([#2165](https://github.com/Unique-AG/connectors/issues/2165)) ([f8fe5f3](https://github.com/Unique-AG/connectors/commit/f8fe5f3451c53285ec33994b66ebf1e538798672))
* **main:** let every connector with a database log in to Postgres with workload identity [UN-24478] ([#2506](https://github.com/Unique-AG/connectors/issues/2506)) ([01cc17e](https://github.com/Unique-AG/connectors/commit/01cc17ed945644765ca1ca3194c4e5c59db6efcf))


### Bug Fixes

* **ci,deps,packages:** fix the deps nightly and close open scan findings (UN-31353) ([#2185](https://github.com/Unique-AG/connectors/issues/2185)) ([918fa28](https://github.com/Unique-AG/connectors/commit/918fa283e32151b07c9f8aeb7dd9c93d301188c5))
* **main:** bump the base chart to 0.1.0-ae375d in every service chart (UN-31304) ([#2382](https://github.com/Unique-AG/connectors/issues/2382)) ([c349639](https://github.com/Unique-AG/connectors/commit/c349639527b4ab60b685a58b513e002b064f7c98))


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
* **deps:** bump filelock from 4.3.3 to 4.5.0 ([#2284](https://github.com/Unique-AG/connectors/issues/2284)) ([759c515](https://github.com/Unique-AG/connectors/commit/759c5159fbb9c775b019e2367b10865338206ce6))
* **deps:** bump filelock from 4.5.0 to 4.5.2 ([#2328](https://github.com/Unique-AG/connectors/issues/2328)) ([43ca67c](https://github.com/Unique-AG/connectors/commit/43ca67cfe587e955f710a3689ff4e0178f5aec93))
* **deps:** bump filelock from 4.5.2 to 4.5.3 ([#2348](https://github.com/Unique-AG/connectors/issues/2348)) ([817a083](https://github.com/Unique-AG/connectors/commit/817a08313a389bddce051c66241bcc2facb88d3b))
* **deps:** bump filelock from 4.5.3 to 4.6.2 ([#2424](https://github.com/Unique-AG/connectors/issues/2424)) ([b5689d1](https://github.com/Unique-AG/connectors/commit/b5689d130956461fde035a4ff90a1301b593a925))
* **deps:** bump filelock from 4.6.2 to 4.7.0 ([#2469](https://github.com/Unique-AG/connectors/issues/2469)) ([41d361f](https://github.com/Unique-AG/connectors/commit/41d361f2853ff64e89ca8f9bd00445a6f33d1e35))
* **deps:** bump hf-xet from 1.8.0 to 1.8.2 ([#2261](https://github.com/Unique-AG/connectors/issues/2261)) ([6e1d0e0](https://github.com/Unique-AG/connectors/commit/6e1d0e085af34f83b39ef2fc6d7168862c622de1))
* **deps:** bump httpx2 packages ([#2232](https://github.com/Unique-AG/connectors/issues/2232)) ([0236f29](https://github.com/Unique-AG/connectors/commit/0236f29df89c0909117cc6dd0d6f38cbabe1e4e9))
* **deps:** bump idna from 3.21 to 3.22 ([#2298](https://github.com/Unique-AG/connectors/issues/2298)) ([f614439](https://github.com/Unique-AG/connectors/commit/f6144391c87f310b9d08c8e81599d06f9046016f))
* **deps:** bump jiter from 0.19.0 to 0.21.0 ([#2425](https://github.com/Unique-AG/connectors/issues/2425)) ([274e918](https://github.com/Unique-AG/connectors/commit/274e918f05ee1564004ea5dfad42fa26293398d9))
* **deps:** bump markdown-it-py from 4.3.0 to 4.4.0 ([#2412](https://github.com/Unique-AG/connectors/issues/2412)) ([dcfea35](https://github.com/Unique-AG/connectors/commit/dcfea352d29604613074a4086fbce98070c11ca6))
* **deps:** bump multidict from 7.2.1 to 7.3.0 ([#2395](https://github.com/Unique-AG/connectors/issues/2395)) ([92ea4e0](https://github.com/Unique-AG/connectors/commit/92ea4e0ac5fe80e709720b494354d617516ccd5e))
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
* **deps:** bump regex from 2026.12.10 to 2026.12.19 ([#2472](https://github.com/Unique-AG/connectors/issues/2472)) ([9a016a7](https://github.com/Unique-AG/connectors/commit/9a016a70a658003fc56569a3084804afbf91c35b))
* **deps:** bump regex from 2026.12.2 to 2026.12.10 ([#2285](https://github.com/Unique-AG/connectors/issues/2285)) ([99899b4](https://github.com/Unique-AG/connectors/commit/99899b4379d39aa7f2061fc4e388e2139f762c94))
* **deps:** bump ruff from 0.17.6 to 0.17.7 ([#2290](https://github.com/Unique-AG/connectors/issues/2290)) ([a79fe02](https://github.com/Unique-AG/connectors/commit/a79fe022a7d8e6c6c8510a23c90a0a5b82028765))
* **deps:** bump ruff from 0.17.7 to 0.17.8 ([#2433](https://github.com/Unique-AG/connectors/issues/2433)) ([4a569f2](https://github.com/Unique-AG/connectors/commit/4a569f2581ae6d64073452bf9510e8baaa7656b1))
* **deps:** bump sse-starlette from 3.7.1 to 3.7.2 ([#2334](https://github.com/Unique-AG/connectors/issues/2334)) ([61e966c](https://github.com/Unique-AG/connectors/commit/61e966cf3f39d23b98da1865b6b4162ec448ec89))
* **deps:** bump sse-starlette from 3.7.1 to 4.0.1 ([#2387](https://github.com/Unique-AG/connectors/issues/2387)) ([ac675ec](https://github.com/Unique-AG/connectors/commit/ac675ec3ef3917ab5a377e72afebfa09291cd264))
* **deps:** bump sse-starlette from 4.0.1 to 4.0.3 ([#2590](https://github.com/Unique-AG/connectors/issues/2590)) ([15a78e8](https://github.com/Unique-AG/connectors/commit/15a78e8fa067ad9de42538dfe0e9f642d77347df))
* **deps:** bump starlette from 1.10.0 to 1.11.1 ([#2459](https://github.com/Unique-AG/connectors/issues/2459)) ([411f95e](https://github.com/Unique-AG/connectors/commit/411f95e58176d2e7a15558ec0dfa6888735da515))
* **deps:** bump starlette from 1.11.1 to 1.11.2 ([#2489](https://github.com/Unique-AG/connectors/issues/2489)) ([f4d62c9](https://github.com/Unique-AG/connectors/commit/f4d62c9631aeb772eea18753c8b80622ac726640))
* **deps:** bump tqdm from 4.70.1 to 4.70.2 ([#2397](https://github.com/Unique-AG/connectors/issues/2397)) ([d3d928b](https://github.com/Unique-AG/connectors/commit/d3d928b934c388f98c70da9f90b8413ee81a8fc8))
* **deps:** bump uncalled-for from 0.6.4 to 0.7.0 ([#2381](https://github.com/Unique-AG/connectors/issues/2381)) ([ccf6070](https://github.com/Unique-AG/connectors/commit/ccf60709d87d12762ef8a0e3a5ab6d1d73c7d35e))
* **deps:** bump unique packages ([#2400](https://github.com/Unique-AG/connectors/issues/2400)) ([aeaa231](https://github.com/Unique-AG/connectors/commit/aeaa2314e24ba8be6f5e11d9b6447475b555f647))
* **deps:** bump unique packages ([#2460](https://github.com/Unique-AG/connectors/issues/2460)) ([51b165f](https://github.com/Unique-AG/connectors/commit/51b165f7f32d0436a5df1bb97da2726cb9cfaee1))
* **deps:** bump urllib3 from 2.8.0 to 2.8.1 ([#2398](https://github.com/Unique-AG/connectors/issues/2398)) ([2c832ee](https://github.com/Unique-AG/connectors/commit/2c832ee24eb24361cd4460b7ff9e8da2896a18da))
* **deps:** bump uvicorn from 0.55.0 to 0.58.0 ([#2401](https://github.com/Unique-AG/connectors/issues/2401)) ([b1f9a7d](https://github.com/Unique-AG/connectors/commit/b1f9a7ddf7acf7197f86dc2b22cc53ca12bede2a))
* **main:** bump fastmcp packages ([#2306](https://github.com/Unique-AG/connectors/issues/2306)) ([82f4130](https://github.com/Unique-AG/connectors/commit/82f4130bcb0ea4c6af014b32e323cbb29789f0f9))
* **main:** bump python from 3.14-slim-trixie@03d49e06b761 to 3.14-slim-trixie@f184ac0582d6 ([#2484](https://github.com/Unique-AG/connectors/issues/2484)) ([4bfd186](https://github.com/Unique-AG/connectors/commit/4bfd1868c4805e23e35b81bf7471cfa3a638f6d7))
* **main:** bump python from 3.14-slim-trixie@f57c4c23b985 to 3.14-slim-trixie@03d49e06b761 ([#2304](https://github.com/Unique-AG/connectors/issues/2304)) ([925f15a](https://github.com/Unique-AG/connectors/commit/925f15ad40571912683ffb8af1bea4acb182c765))

## [0.1.10](https://github.com/Unique-AG/connectors/compare/kb-mcp@0.1.9...kb-mcp@0.1.10) (2026-12-08)


### Features

* **kb-mcp:** add the otelTraces dependency to the chart (UN-30415) ([#2180](https://github.com/Unique-AG/connectors/issues/2180)) ([d322779](https://github.com/Unique-AG/connectors/commit/d3227793ec2541d6036e454209f6df9c4f702efe))
* **kb-mcp:** cite Unique AI results with unique://content links (UN-30283) ([#1953](https://github.com/Unique-AG/connectors/issues/1953)) ([cb2b482](https://github.com/Unique-AG/connectors/commit/cb2b4821e79f1562bffb2af215f308c2904098b5))
* **kb-mcp:** sign in through mcp-auth ([#1948](https://github.com/Unique-AG/connectors/issues/1948)) ([211f77b](https://github.com/Unique-AG/connectors/commit/211f77b173c216a7b15ac6a907db3252da794059))


### Bug Fixes

* **kb-mcp:** cite each read and found file by title and link (UN-30123) ([#1774](https://github.com/Unique-AG/connectors/issues/1774)) ([64e7d39](https://github.com/Unique-AG/connectors/commit/64e7d39a1af29ff327b020bdd3defc1af23c544e))
* **kb-mcp:** return generic errors for unexpected tool failures ([#1664](https://github.com/Unique-AG/connectors/issues/1664)) ([82895fd](https://github.com/Unique-AG/connectors/commit/82895fdc85d770e90021f297a15e6c624cfdf44a))
* **kb-mcp:** tell the agent not to cite content_tree results (UN-30572) ([#1916](https://github.com/Unique-AG/connectors/issues/1916)) ([ccc3355](https://github.com/Unique-AG/connectors/commit/ccc3355cba3da1c25fdc26a7b8eb4051ddb7f307))
* **main:** hold payload loggers at WARNING in mcp_observability, child loggers included (UN-30889) ([#2138](https://github.com/Unique-AG/connectors/issues/2138)) ([682812f](https://github.com/Unique-AG/connectors/commit/682812f999bd999c9f9efa9cdd10462d70cea7bd))
* **services,mcp-scaffold:** turn off the FastMCP update check in every MCP chart ([#2168](https://github.com/Unique-AG/connectors/issues/2168)) ([aa802bf](https://github.com/Unique-AG/connectors/commit/aa802bf65d39a9b5e8348198d8babf855b6bf7df))


### Dependencies

* **deps:** bump authlib from 1.9.6 to 1.9.8 ([#1794](https://github.com/Unique-AG/connectors/issues/1794)) ([a737049](https://github.com/Unique-AG/connectors/commit/a737049e13c4ee3c25efbb95b9df7dcfd2284bd0))
* **deps:** bump authlib from 1.9.8 to 1.9.9 ([#1813](https://github.com/Unique-AG/connectors/issues/1813)) ([c636a65](https://github.com/Unique-AG/connectors/commit/c636a6566c10edf37b3400988aedb43c13c92e4e))
* **deps:** bump authlib from 1.9.9 to 1.9.10 ([#1862](https://github.com/Unique-AG/connectors/issues/1862)) ([ea4325a](https://github.com/Unique-AG/connectors/commit/ea4325aea22e772767b2f89ed0d72a5cca62a8ba))
* **deps:** bump certifi from 2026.10.23 to 2026.11.20 ([#1856](https://github.com/Unique-AG/connectors/issues/1856)) ([60055c9](https://github.com/Unique-AG/connectors/commit/60055c929bca28cda5f34b0226b6fb27133f41a8))
* **deps:** bump charset-normalizer from 3.5.2 to 3.5.3 ([#2080](https://github.com/Unique-AG/connectors/issues/2080)) ([9fed188](https://github.com/Unique-AG/connectors/commit/9fed1888aae9d41ccaf9c5ff4e6986249a119dcd))
* **deps:** bump cyclopts from 5.5.0 to 5.5.2 ([#1780](https://github.com/Unique-AG/connectors/issues/1780)) ([cac9f6f](https://github.com/Unique-AG/connectors/commit/cac9f6f1c2e94970c861c1fd128e8f0754769cb4))
* **deps:** bump cyclopts from 5.5.2 to 5.7.2 ([#2119](https://github.com/Unique-AG/connectors/issues/2119)) ([9ebf529](https://github.com/Unique-AG/connectors/commit/9ebf529ad6a246c19a2b146ad79f9eb30a330699))
* **deps:** bump cyclopts from 5.7.2 to 5.7.3 ([#2163](https://github.com/Unique-AG/connectors/issues/2163)) ([87f1602](https://github.com/Unique-AG/connectors/commit/87f1602accca7f69b27504df97c4c5faf02a6977))
* **deps:** bump exceptiongroup from 1.3.1 to 1.3.2 ([#1846](https://github.com/Unique-AG/connectors/issues/1846)) ([970d246](https://github.com/Unique-AG/connectors/commit/970d246a26f26d76124591cb6ce89f00cfdd51f2))
* **deps:** bump fastmcp packages ([#2153](https://github.com/Unique-AG/connectors/issues/2153)) ([1a830d8](https://github.com/Unique-AG/connectors/commit/1a830d847426121f3e357fded80e7bdb13f49eae))
* **deps:** bump filelock from 4.2.10 to 4.2.12 ([#1814](https://github.com/Unique-AG/connectors/issues/1814)) ([c4780b7](https://github.com/Unique-AG/connectors/commit/c4780b79c308be60bb5abfff535e99a8dd9c9b4f))
* **deps:** bump filelock from 4.2.10 to 4.3.0 ([#1904](https://github.com/Unique-AG/connectors/issues/1904)) ([4a5e291](https://github.com/Unique-AG/connectors/commit/4a5e291583f7760f9f6f8e9f103a21000ad52888))
* **deps:** bump filelock from 4.2.12 to 4.3.2 ([#2082](https://github.com/Unique-AG/connectors/issues/2082)) ([2ab3693](https://github.com/Unique-AG/connectors/commit/2ab3693fbace55ed839ab208b1a11df72d60b39c))
* **deps:** bump filelock from 4.3.2 to 4.3.3 ([#2164](https://github.com/Unique-AG/connectors/issues/2164)) ([74f5fd1](https://github.com/Unique-AG/connectors/commit/74f5fd19b6bffa21308f2452e41d3b6946f19f3d))
* **deps:** bump httpx2 from 2.16.0 to 2.16.2 ([#1785](https://github.com/Unique-AG/connectors/issues/1785)) ([9613d9a](https://github.com/Unique-AG/connectors/commit/9613d9a5b39d60fcd92c0b6ad1f87a53e489c136))
* **deps:** bump httpx2 from 2.16.2 to 2.17.1 ([#2116](https://github.com/Unique-AG/connectors/issues/2116)) ([a4814ea](https://github.com/Unique-AG/connectors/commit/a4814ea90600159b7570a6a0ff2314333b2c5c94))
* **deps:** bump httpx2 from 2.17.1 to 2.18.0 ([#2154](https://github.com/Unique-AG/connectors/issues/2154)) ([e522ec1](https://github.com/Unique-AG/connectors/commit/e522ec16606d47656db2cbebd51169bb22fbe377))
* **deps:** bump idna from 3.20 to 3.21 ([#2130](https://github.com/Unique-AG/connectors/issues/2130)) ([8ee7172](https://github.com/Unique-AG/connectors/commit/8ee7172789d869dbe99b9d5502102ec77a91f635))
* **deps:** bump lxml from 6.1.3 to 6.2.1 ([#2083](https://github.com/Unique-AG/connectors/issues/2083)) ([1b8bd84](https://github.com/Unique-AG/connectors/commit/1b8bd8402e6f378a608d784ff8ddfd21064eafd5))
* **deps:** bump numpy from 2.5.4 to 2.5.5 ([#1763](https://github.com/Unique-AG/connectors/issues/1763)) ([d5410b6](https://github.com/Unique-AG/connectors/commit/d5410b620f844177b4c6e6abb935da3350c3c4aa))
* **deps:** bump opentelemetry packages ([#2099](https://github.com/Unique-AG/connectors/issues/2099)) ([cbc4cfb](https://github.com/Unique-AG/connectors/commit/cbc4cfb9a9cf863637547e9336750ff4a2d07cf2))
* **deps:** bump packaging from 26.3 to 26.4 ([#2084](https://github.com/Unique-AG/connectors/issues/2084)) ([b787013](https://github.com/Unique-AG/connectors/commit/b787013c6cac61820477c9f45cc77ced5ee45bf2))
* **deps:** bump platformdirs from 4.14.5 to 4.14.7 ([#1816](https://github.com/Unique-AG/connectors/issues/1816)) ([cee2479](https://github.com/Unique-AG/connectors/commit/cee247999c44f0ffc1a43a113a3b29560b02d1f5))
* **deps:** bump platformdirs from 4.14.7 to 4.14.8 ([#1863](https://github.com/Unique-AG/connectors/issues/1863)) ([78ee019](https://github.com/Unique-AG/connectors/commit/78ee0194e356ee61525506a55305f863a3050e85))
* **deps:** bump platformdirs from 4.14.8 to 4.14.9 ([#2085](https://github.com/Unique-AG/connectors/issues/2085)) ([765dd87](https://github.com/Unique-AG/connectors/commit/765dd876f1ecf57b07cf60e15c62906392b29bc5))
* **deps:** bump pydantic packages ([#1842](https://github.com/Unique-AG/connectors/issues/1842)) ([a9659e6](https://github.com/Unique-AG/connectors/commit/a9659e6843c18fb2c353f0fa352949b9abf32ade))
* **deps:** bump pydantic-settings from 2.16.3 to 2.16.4 ([#2125](https://github.com/Unique-AG/connectors/issues/2125)) ([8320a0f](https://github.com/Unique-AG/connectors/commit/8320a0f4b5b296ae25d90f6a30be9440e9731f74))
* **deps:** bump python-multipart from 0.0.33 to 0.0.34 ([#1795](https://github.com/Unique-AG/connectors/issues/1795)) ([e9308f1](https://github.com/Unique-AG/connectors/commit/e9308f15747922a00562d05a9bae9b0c084af7cc))
* **deps:** bump pyyaml from 6.0.3 to 6.0.4 ([#1857](https://github.com/Unique-AG/connectors/issues/1857)) ([75520d0](https://github.com/Unique-AG/connectors/commit/75520d05afea62069dddb286aff9a1a75b89fa34))
* **deps:** bump rapidfuzz from 3.14.6 to 3.14.7 ([#2102](https://github.com/Unique-AG/connectors/issues/2102)) ([78e95b9](https://github.com/Unique-AG/connectors/commit/78e95b94a96c87f07fc0360b003dbd84b4562b3c))
* **deps:** bump regex from 2026.11.15 to 2026.11.19 ([#1834](https://github.com/Unique-AG/connectors/issues/1834)) ([b8f54b6](https://github.com/Unique-AG/connectors/commit/b8f54b635559c9fa8e275082a95f0ba733f40ba1))
* **deps:** bump regex from 2026.11.19 to 2026.12.2 ([#2107](https://github.com/Unique-AG/connectors/issues/2107)) ([75b06f4](https://github.com/Unique-AG/connectors/commit/75b06f452d7f5da56945257b62d3a579a0acf296))
* **deps:** bump regex from 2026.11.9 to 2026.11.15 ([#1764](https://github.com/Unique-AG/connectors/issues/1764)) ([89a3c6a](https://github.com/Unique-AG/connectors/commit/89a3c6a7bdd760577bfb4cd981a7aec075d23d4c))
* **deps:** bump ruff from 0.17.5 to 0.17.6 ([#1843](https://github.com/Unique-AG/connectors/issues/1843)) ([fa24435](https://github.com/Unique-AG/connectors/commit/fa24435438cc76b09838093786de2230efb61925))
* **deps:** bump sse-starlette from 3.7.0 to 3.7.1 ([#1909](https://github.com/Unique-AG/connectors/issues/1909)) ([a938777](https://github.com/Unique-AG/connectors/commit/a9387775399515a9c334552a70eefddd639f97cd))
* **deps:** bump tomlkit from 0.15.2 to 0.15.3 ([#2088](https://github.com/Unique-AG/connectors/issues/2088)) ([7a28516](https://github.com/Unique-AG/connectors/commit/7a28516edf3f938dde6186ecf4241f220112b51f))
* **deps:** bump uncalled-for from 0.6.1 to 0.6.2 ([#1836](https://github.com/Unique-AG/connectors/issues/1836)) ([c4011cd](https://github.com/Unique-AG/connectors/commit/c4011cd1972f26dfb44ac7b21c4991ed48c404f5))
* **deps:** bump uncalled-for from 0.6.2 to 0.6.4 ([#2108](https://github.com/Unique-AG/connectors/issues/2108)) ([9e42a67](https://github.com/Unique-AG/connectors/commit/9e42a673d36bf8573ab37d615bb0313a4fc01ee7))
* **deps:** bump unique packages ([#1858](https://github.com/Unique-AG/connectors/issues/1858)) ([683a223](https://github.com/Unique-AG/connectors/commit/683a223a44216b110e873b2aec88ae47ffb35440))
* **deps:** bump unique packages ([#2070](https://github.com/Unique-AG/connectors/issues/2070)) ([52ecab0](https://github.com/Unique-AG/connectors/commit/52ecab036a179f91a3fea3355d2cd2c54bb58c9d))
* **deps:** bump unique packages ([#2156](https://github.com/Unique-AG/connectors/issues/2156)) ([10249be](https://github.com/Unique-AG/connectors/commit/10249bed6932b85021aaec8ea3c5b2b3f61e7b7e))
* **deps:** bump uvicorn from 0.54.0 to 0.55.0 ([#2071](https://github.com/Unique-AG/connectors/issues/2071)) ([fee817e](https://github.com/Unique-AG/connectors/commit/fee817ed993b189745acdb70fbd8accb6f04a59a))
* **main:** bump fastmcp packages ([#2062](https://github.com/Unique-AG/connectors/issues/2062)) ([e51a3c3](https://github.com/Unique-AG/connectors/commit/e51a3c3fa723b54a01be22d05642e0c42fd92aa8))
* **main:** bump python from 3.14-slim-trixie@9aaa474097d0 to 3.14-slim-trixie@f57c4c23b985 ([#2014](https://github.com/Unique-AG/connectors/issues/2014)) ([33c059a](https://github.com/Unique-AG/connectors/commit/33c059a9203e48279cbe744c27c9c1abfbe5dff5))

## [0.1.9](https://github.com/Unique-AG/connectors/compare/kb-mcp@0.1.8...kb-mcp@0.1.9) (2026-11-19)


### Features

* **kb-mcp:** request offline_access and issue refresh tokens ([#1733](https://github.com/Unique-AG/connectors/issues/1733)) ([e8d9f78](https://github.com/Unique-AG/connectors/commit/e8d9f78e11b1e42900759cafc70f65cb07a7fd9e))


### Dependencies

* **deps:** bump authlib from 1.9.5 to 1.9.6 ([#1748](https://github.com/Unique-AG/connectors/issues/1748)) ([8c32dc1](https://github.com/Unique-AG/connectors/commit/8c32dc11ed0da23f0249d5698d8f3ff3e9da2afa))
* **deps:** bump cyclopts from 5.3.3 to 5.4.2 ([#1698](https://github.com/Unique-AG/connectors/issues/1698)) ([fc38cc2](https://github.com/Unique-AG/connectors/commit/fc38cc21ded9e058430d43ef2bd833dd4259be17))
* **deps:** bump cyclopts from 5.4.2 to 5.5.0 ([#1749](https://github.com/Unique-AG/connectors/issues/1749)) ([537e27b](https://github.com/Unique-AG/connectors/commit/537e27be4b64c3c51a281a9f8bbab455529dd1e0))
* **deps:** bump email-validator from 2.3.0 to 2.4.0 ([#1750](https://github.com/Unique-AG/connectors/issues/1750)) ([79df80f](https://github.com/Unique-AG/connectors/commit/79df80f6ed1ba3d9a7e52c7cae5efc0f7c0e32b6))
* **deps:** bump filelock from 4.2.9 to 4.2.10 ([#1661](https://github.com/Unique-AG/connectors/issues/1661)) ([3a24a96](https://github.com/Unique-AG/connectors/commit/3a24a965bc6d139df14257504d03bcfd24233da4))
* **deps:** bump markdown-it-py from 4.2.0 to 4.3.0 ([#1668](https://github.com/Unique-AG/connectors/issues/1668)) ([de3ce06](https://github.com/Unique-AG/connectors/commit/de3ce068a0c8fb84db5f555da324b8ee2f8cc315))
* **deps:** bump pydantic-settings from 2.16.2 to 2.16.3 ([#1720](https://github.com/Unique-AG/connectors/issues/1720)) ([1d248c1](https://github.com/Unique-AG/connectors/commit/1d248c177601907f67d3bb0af5721cf4fe5e0da5))
* **deps:** bump pytest-asyncio from 1.4.1.post1 to 1.5.0 ([#1701](https://github.com/Unique-AG/connectors/issues/1701)) ([aaf83d7](https://github.com/Unique-AG/connectors/commit/aaf83d711cb601fb1e93f9c6507bc2af2c4a13b0))
* **deps:** bump ruff from 0.17.4 to 0.17.5 ([#1702](https://github.com/Unique-AG/connectors/issues/1702)) ([ead00ca](https://github.com/Unique-AG/connectors/commit/ead00cafd35fde6016e2d0f614575ae2e83ef1df))
* **deps:** bump uncalled-for from 0.6.0 to 0.6.1 ([#1671](https://github.com/Unique-AG/connectors/issues/1671)) ([040c049](https://github.com/Unique-AG/connectors/commit/040c0493a01443a0ee87604114402bac7999719f))
* **deps:** bump unique packages ([#1692](https://github.com/Unique-AG/connectors/issues/1692)) ([44717f1](https://github.com/Unique-AG/connectors/commit/44717f16b84c1fd7c55dca389fb0c7e6069c71be))

## [0.1.8](https://github.com/Unique-AG/connectors/compare/kb-mcp@0.1.7...kb-mcp@0.1.8) (2026-11-12)


### Features

* **architecture-demo-mcp,ci,exp-kyckr-mcp,exp-tiingo-mcp,hello-mcp,kb-mcp,main,mcp-architecture,mcp-configs,mcp-observability,mcp-openapi,mcp-scaffold,scripts:** generate Python MCPs from one skeleton that enforces the architecture ([#1251](https://github.com/Unique-AG/connectors/issues/1251)) ([8ca8bde](https://github.com/Unique-AG/connectors/commit/8ca8bdef6925adcc0dd61d9f7cb6f8e10e3635e1))
* **backstop-mcp,kb-mcp,office-365-mcp,outlook-semantic-mcp,teams-mcp,with-intelligence-mcp:** advertise the new server icon in serverInfo ([#1377](https://github.com/Unique-AG/connectors/issues/1377)) ([19e8a00](https://github.com/Unique-AG/connectors/commit/19e8a009ff76826a0d606c241197cea432cfcebe))
* **kb-mcp:** redact the deployment's secrets from every log line ([#1446](https://github.com/Unique-AG/connectors/issues/1446)) ([ceded6c](https://github.com/Unique-AG/connectors/commit/ceded6c1c1afa21f602ae95f4797bf8ee885f1b6))
* **mcp-server-module,mcp-observability:** rate-limit MCP tool calls per user ([#1358](https://github.com/Unique-AG/connectors/issues/1358)) ([bbe4bc0](https://github.com/Unique-AG/connectors/commit/bbe4bc07bde6b67cecee762e25a16cfeac6cc67a))
* **mcp-server-module,office-365-mcp,with-intelligence-mcp,kb-mcp:** log one audit line per MCP tool call ([#1354](https://github.com/Unique-AG/connectors/issues/1354)) ([eb7de3b](https://github.com/Unique-AG/connectors/commit/eb7de3b7c06feba5f9445e68198ba8d8fa0cf4fb))


### Bug Fixes

* **architecture-demo-mcp,backstop-mcp,confluence-connector,hello-mcp,kb-mcp,main,mcp-scaffold,office-365-mcp,outlook-semantic-mcp,sharepoint-connector,teams-mcp,with-intelligence-mcp:** run migrations as argo cd sync hooks after the database ([#1360](https://github.com/Unique-AG/connectors/issues/1360)) ([5264f9f](https://github.com/Unique-AG/connectors/commit/5264f9f14505bbc57d01fe676946daaf63e261f3))
* **architecture-demo-mcp,backstop-mcp,confluence-connector,hello-mcp,kb-mcp,office-365-mcp,outlook-semantic-mcp,sharepoint-connector,teams-mcp,with-intelligence-mcp:** bump base chart for network policy sync-wave ordering ([#1307](https://github.com/Unique-AG/connectors/issues/1307)) ([8e9eba5](https://github.com/Unique-AG/connectors/commit/8e9eba588c9052ef87a356a0bd9c575170848ca2))
* **backstop-mcp,with-intelligence-mcp,kb-mcp,office-365-mcp:** mask unexpected tool error details ([#1344](https://github.com/Unique-AG/connectors/issues/1344)) ([5144918](https://github.com/Unique-AG/connectors/commit/5144918b0f113a024e7e19237832a315d97febce))
* deny egress to RFC1918 and link-local ranges in every MCP chart ([#1353](https://github.com/Unique-AG/connectors/issues/1353)) ([5949e66](https://github.com/Unique-AG/connectors/commit/5949e6698615dfd7de48116cd09c0550467485f1))
* **kb-mcp,with-intelligence-mcp:** filter tool arguments from debug logs ([#1347](https://github.com/Unique-AG/connectors/issues/1347)) ([7ab749e](https://github.com/Unique-AG/connectors/commit/7ab749e6620957fcf3b2f9ddf1dbaf3dd316a196))
* **kb-mcp:** close zitadel and tiktoken egress gaps in network policy ([#1283](https://github.com/Unique-AG/connectors/issues/1283)) ([19e837a](https://github.com/Unique-AG/connectors/commit/19e837a26c4d575d9b4eb25bf01c4570e17f2f15))
* **main:** vulna squash MAJOR VERSION BUMP pillow 12.3.0 to 13.0.0 ([#1296](https://github.com/Unique-AG/connectors/issues/1296)) ([1704f7c](https://github.com/Unique-AG/connectors/commit/1704f7c9a36082c6deff1615b1dfbf3a55b48ac0))
* **teams-mcp,outlook-semantic-mcp,kb-mcp,backstop-mcp,with-intelligence-mcp,kyckr-mcp,temenos-mcp:** mark upstream content as untrusted in tool descriptions ([#1355](https://github.com/Unique-AG/connectors/issues/1355)) ([8aeef96](https://github.com/Unique-AG/connectors/commit/8aeef9675771f2f121e2dafae722d8bfdc4b294b))


### Dependencies

* **architecture-demo-mcp,backstop-mcp,ci,exp-kyckr-mcp,exp-tiingo-mcp,hello-mcp,kb-mcp,mcp-openapi,mcp-scaffold,office-365-mcp,with-intelligence-mcp:** pin one version of each shared dependency ([#1291](https://github.com/Unique-AG/connectors/issues/1291)) ([a5cfdb8](https://github.com/Unique-AG/connectors/commit/a5cfdb8fc888e64a212fdf6dbe0457a453737ccf))
* **architecture-demo-mcp,backstop-mcp,exp-kyckr-mcp,exp-tiingo-mcp,hello-mcp,kb-mcp,main,mcp-configs,mcp-credential-auth,mcp-observability,mcp-openapi,mcp-scaffold,office-365-mcp,with-intelligence-mcp:** give every Python project the same poe tasks ([#1292](https://github.com/Unique-AG/connectors/issues/1292)) ([71547e7](https://github.com/Unique-AG/connectors/commit/71547e7c1f447d8eefe270b076f91129514cd96c))
* **architecture-demo-mcp,backstop-mcp,exp-kyckr-mcp,exp-tiingo-mcp,hello-mcp,kb-mcp,mcp-architecture,mcp-configs,mcp-credential-auth,mcp-observability,mcp-openapi,mcp-scaffold,office-365-mcp,with-intelligence-mcp:** require Python 3.14 and resolve one version of every package in every lock ([#1293](https://github.com/Unique-AG/connectors/issues/1293)) ([8f0a04b](https://github.com/Unique-AG/connectors/commit/8f0a04b87a2c33a0b0cb191dbee7f74286b2d1f1))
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
* **deps:** bump filelock from 4.2.4 to 4.2.6 ([#1432](https://github.com/Unique-AG/connectors/issues/1432)) ([423b016](https://github.com/Unique-AG/connectors/commit/423b016032642b4fce30e67ca470d297c5eb6d67))
* **deps:** bump filelock from 4.2.4 to 4.2.9 ([#1547](https://github.com/Unique-AG/connectors/issues/1547)) ([e5e9b82](https://github.com/Unique-AG/connectors/commit/e5e9b82d43fa25487ff00cbbb609c8091ef107de))
* **deps:** bump hf-xet from 1.7.0 to 1.8.0 ([#1422](https://github.com/Unique-AG/connectors/issues/1422)) ([09715f3](https://github.com/Unique-AG/connectors/commit/09715f3d7a61b8f70b4eb5de6e52679cefbc1de6))
* **deps:** bump jiter from 0.17.0 to 0.19.0 ([#1589](https://github.com/Unique-AG/connectors/issues/1589)) ([7e02e08](https://github.com/Unique-AG/connectors/commit/7e02e08611f18bc9cb6cfd2d2bc34075041b10d1))
* **deps:** bump joserfc from 1.7.7 to 1.8.0 ([#1538](https://github.com/Unique-AG/connectors/issues/1538)) ([70bf11d](https://github.com/Unique-AG/connectors/commit/70bf11d7a2115d25496f8c56e8344296e1da7d02))
* **deps:** bump opentelemetry packages ([#1397](https://github.com/Unique-AG/connectors/issues/1397)) ([c21a413](https://github.com/Unique-AG/connectors/commit/c21a41371d79e6297883de2a261e031b5ad93159))
* **deps:** bump platformdirs from 4.13.5 to 4.14.5 ([#1548](https://github.com/Unique-AG/connectors/issues/1548)) ([1afb94c](https://github.com/Unique-AG/connectors/commit/1afb94c03fd6fb2c3a5b86a07a4ebdc7351ae096))
* **deps:** bump platformdirs from 4.13.7 to 4.14.3 ([#1464](https://github.com/Unique-AG/connectors/issues/1464)) ([cdbdc5a](https://github.com/Unique-AG/connectors/commit/cdbdc5a7db6193e9f5be8752043a2e01270b36bb))
* **deps:** bump pydantic packages ([#1453](https://github.com/Unique-AG/connectors/issues/1453)) ([34b557d](https://github.com/Unique-AG/connectors/commit/34b557d1e2ab15c11b8352b2e53742be333cf147))
* **deps:** bump pydantic packages ([#1563](https://github.com/Unique-AG/connectors/issues/1563)) ([53901f0](https://github.com/Unique-AG/connectors/commit/53901f05119b7baf41e3936a84dfdeb4f4c04808))
* **deps:** bump pydantic-settings from 2.16.1 to 2.16.2 ([#1399](https://github.com/Unique-AG/connectors/issues/1399)) ([934dbf8](https://github.com/Unique-AG/connectors/commit/934dbf81de0c317803914e8925181f0198ad38f7))
* **deps:** bump pytest-asyncio from 1.4.1 to 1.4.1.post1 ([#1470](https://github.com/Unique-AG/connectors/issues/1470)) ([60b236e](https://github.com/Unique-AG/connectors/commit/60b236e3aa2bf21a0be755b13a37b9869ce415ed))
* **deps:** bump python-dateutil from 3.0.0 to 4.0.0 ([#1459](https://github.com/Unique-AG/connectors/issues/1459)) ([1909edc](https://github.com/Unique-AG/connectors/commit/1909edca26a0c7ad2818339e934ead5aee0ea73c))
* **deps:** bump python-multipart from 0.0.32 to 0.0.33 ([#1425](https://github.com/Unique-AG/connectors/issues/1425)) ([d7f3c58](https://github.com/Unique-AG/connectors/commit/d7f3c582cf0e4dc891ebd0857a7a436af2eca1da))
* **deps:** bump pytz from 2026.5 to 2026.6 ([#1426](https://github.com/Unique-AG/connectors/issues/1426)) ([6e819df](https://github.com/Unique-AG/connectors/commit/6e819df259f21bcee0416a1b847bf4da335694f8))
* **deps:** bump regex from 2026.11.7 to 2026.11.9 ([#1641](https://github.com/Unique-AG/connectors/issues/1641)) ([eb9ed19](https://github.com/Unique-AG/connectors/commit/eb9ed19fb498191a20c530d1beb178244565a85a))
* **deps:** bump regex from 2026.9.29 to 2026.11.7 ([#1596](https://github.com/Unique-AG/connectors/issues/1596)) ([2438875](https://github.com/Unique-AG/connectors/commit/2438875c516222430e8849996f4f17f5099a014c))
* **deps:** bump ruff from 0.17.3 to 0.17.4 ([#1573](https://github.com/Unique-AG/connectors/issues/1573)) ([7aad996](https://github.com/Unique-AG/connectors/commit/7aad99614439067376d84c4b79c0085a5a213b25))
* **deps:** bump sse-starlette from 3.5.0 to 3.7.0 ([#1601](https://github.com/Unique-AG/connectors/issues/1601)) ([0205d12](https://github.com/Unique-AG/connectors/commit/0205d12bd183e60b7655137546e9f7482c747226))
* **deps:** bump typing-inspection from 0.4.4 to 0.4.5 ([#1561](https://github.com/Unique-AG/connectors/issues/1561)) ([b5ba8b6](https://github.com/Unique-AG/connectors/commit/b5ba8b6a22630bdf68c55628c3ab5d3c8e258140))
* **deps:** bump uncalled-for from 0.4.1 to 0.6.0 ([#1565](https://github.com/Unique-AG/connectors/issues/1565)) ([952417d](https://github.com/Unique-AG/connectors/commit/952417dd3595afbc4e4d73f893b7fa675775c936))
* **deps:** bump unique packages ([#1585](https://github.com/Unique-AG/connectors/issues/1585)) ([bfeb189](https://github.com/Unique-AG/connectors/commit/bfeb189616648042eade65dcce8f4d6f5ae12c42))
* **deps:** bump websockets from 17.3 to 17.4 ([#1428](https://github.com/Unique-AG/connectors/issues/1428)) ([2781cd5](https://github.com/Unique-AG/connectors/commit/2781cd5e512f40f900442bdffda2c5c029b4a1ef))
* **deps:** bump wrapt from 2.5.1 to 2.5.2 ([#1429](https://github.com/Unique-AG/connectors/issues/1429)) ([3d2d6de](https://github.com/Unique-AG/connectors/commit/3d2d6dec00baa79a1d87c5a1e38317b7ccf94ad3))
* **main:** align the python base image digest in every Dockerfile ([#1628](https://github.com/Unique-AG/connectors/issues/1628)) ([39e8acc](https://github.com/Unique-AG/connectors/commit/39e8accc2659fc07af97f2c23ea5910d984dcb7b))
* **main:** refresh dependencies and drop unneeded overrides ([#1322](https://github.com/Unique-AG/connectors/issues/1322)) ([a4f2390](https://github.com/Unique-AG/connectors/commit/a4f239000fc35b5809f6c7b50c920ac3c8419ef9))

## [0.1.7](https://github.com/Unique-AG/connectors/compare/kb-mcp@0.1.6...kb-mcp@0.1.7) (2026-10-23)


### Features

* **kb-mcp:** add icons for the MCP server and its tools ([#1172](https://github.com/Unique-AG/connectors/issues/1172)) ([e90f728](https://github.com/Unique-AG/connectors/commit/e90f728a3556dbaaa6dac39551c338e2512f92d3))


### Bug Fixes

* **backstop-mcp,kb-mcp,office-365-mcp,with-intelligence-mcp,exp-kyckr-mcp,exp-tiingo-mcp,mcp-credential-auth:** drop compromised eMudhra CA roots ([#1268](https://github.com/Unique-AG/connectors/issues/1268)) ([1f81406](https://github.com/Unique-AG/connectors/commit/1f814060865c9af03a60957b8a57242d9f08d422))


### Dependencies

* bump basedpyright in /* ([#1192](https://github.com/Unique-AG/connectors/issues/1192)) ([5c0cf09](https://github.com/Unique-AG/connectors/commit/5c0cf0965c6d476057e2f63373b753385b81d218))
* bump cryptography in /* ([#1189](https://github.com/Unique-AG/connectors/issues/1189)) ([b2f3689](https://github.com/Unique-AG/connectors/commit/b2f3689c6f4c342bc2e05b4795bf9f552196e572))
* bump fastmcp in /* ([#1198](https://github.com/Unique-AG/connectors/issues/1198)) ([9108152](https://github.com/Unique-AG/connectors/commit/9108152e00405dcb49e1ccf4d17a703a7e4acb79))
* bump mcp in /* ([#1191](https://github.com/Unique-AG/connectors/issues/1191)) ([576fcad](https://github.com/Unique-AG/connectors/commit/576fcad8912cef078f6241f78d13620377e0d159))
* bump pydantic in /services/* ([#1238](https://github.com/Unique-AG/connectors/issues/1238)) ([01801d2](https://github.com/Unique-AG/connectors/commit/01801d2b560ef29bdced07bbe1101cc8fd655457))
* bump python in /services/*/deploy ([#1140](https://github.com/Unique-AG/connectors/issues/1140)) ([ecc36dc](https://github.com/Unique-AG/connectors/commit/ecc36dc232dfbfbaba7dd093cf2aa587cacb2297))
* bump python in /services/*/deploy ([#1229](https://github.com/Unique-AG/connectors/issues/1229)) ([c5e1f49](https://github.com/Unique-AG/connectors/commit/c5e1f49ff2c9fce8ef01561463d193b6f627c81b))
* bump ruff in /* ([#1193](https://github.com/Unique-AG/connectors/issues/1193)) ([ac0d4c2](https://github.com/Unique-AG/connectors/commit/ac0d4c21318fe86aec8317a8215fd823250f6fe7))
* bump ruff in /packages/* ([#1241](https://github.com/Unique-AG/connectors/issues/1241)) ([fe61f41](https://github.com/Unique-AG/connectors/commit/fe61f410134445384ce6f5de5ed25edbb249c34e))
* **deps:** move pinned vulnerable dependencies to patched versions ([#1200](https://github.com/Unique-AG/connectors/issues/1200)) ([531d6e0](https://github.com/Unique-AG/connectors/commit/531d6e0d8625cd25014ea8b056475f550af27902))
* **deps:** refresh all transitive dependencies ([#1201](https://github.com/Unique-AG/connectors/issues/1201)) ([68a747d](https://github.com/Unique-AG/connectors/commit/68a747dc8df80f05ba8a5dc5a5caacf111af446f))
* **with-intelligence-mcp,backstop-mcp,hello-mcp,kb-mcp,office-365-mcp,ci,scripts,deps:** add deployment and release ([#988](https://github.com/Unique-AG/connectors/issues/988)) ([55f48cd](https://github.com/Unique-AG/connectors/commit/55f48cd2e2676601c5f3d6590a8990c6986c5132))

## [0.1.6](https://github.com/Unique-AG/connectors/compare/kb-mcp@0.1.5...kb-mcp@0.1.6) (2026-09-29)


### Features

* **kb-mcp,main:** ship the unique-kb-mcp agent skill ([#1083](https://github.com/Unique-AG/connectors/issues/1083)) ([875a1c7](https://github.com/Unique-AG/connectors/commit/875a1c756ecf9c606d352e00f6b6b1a1af2774fa))
* **kb-mcp:** add a chart field for the Zitadel client id ([#1081](https://github.com/Unique-AG/connectors/issues/1081)) ([5bd6abc](https://github.com/Unique-AG/connectors/commit/5bd6abcc74a78b1eb19500aff573ad8d10899aa5))
* **kb-mcp:** add params to content metadata for easier filtering ([#1085](https://github.com/Unique-AG/connectors/issues/1085)) ([6d7201a](https://github.com/Unique-AG/connectors/commit/6d7201ae8e87c05610a28667c26b92581ec4a32d))
* **kb-mcp:** cap distinct values returned per metadata field ([#1090](https://github.com/Unique-AG/connectors/issues/1090)) ([83e0e23](https://github.com/Unique-AG/connectors/commit/83e0e23d506d66b3f3a443e53cf0352756315322))


### Bug Fixes

* **kb-mcp:** cap content_tree folders, fix truncation notices ([#1082](https://github.com/Unique-AG/connectors/issues/1082)) ([3686dbe](https://github.com/Unique-AG/connectors/commit/3686dbe142f8dd732d1137bb4343474a7d411f92))
* **kb-mcp:** rename the MCP and set a connect-time icon ([#1086](https://github.com/Unique-AG/connectors/issues/1086)) ([d522c50](https://github.com/Unique-AG/connectors/commit/d522c503076f9c2a4ef833eab47caf47231094ba))


### Dependencies

* bump fastmcp in /* ([#1102](https://github.com/Unique-AG/connectors/issues/1102)) ([1cf61e2](https://github.com/Unique-AG/connectors/commit/1cf61e2c3cd7b0258e82f4be391cafca1f742bab))
* bump hatchling in /* ([#1108](https://github.com/Unique-AG/connectors/issues/1108)) ([776e037](https://github.com/Unique-AG/connectors/commit/776e037be020704fb437c471c548c16db863c2fc))
* bump ruff in /* ([#1107](https://github.com/Unique-AG/connectors/issues/1107)) ([9953c11](https://github.com/Unique-AG/connectors/commit/9953c118eeac82f79cd1eacc6038f8a35bc2569c))

## [0.1.5](https://github.com/Unique-AG/connectors/compare/kb-mcp@0.1.4...kb-mcp@0.1.5) (2026-09-21)


### Features

* **kb-mcp:** add the content_metadata tool and scope the folder walk ([#1079](https://github.com/Unique-AG/connectors/issues/1079)) ([c563a03](https://github.com/Unique-AG/connectors/commit/c563a0334e9f15d0d61c42006cdd1129b8175ff5))
* **kb-mcp:** allow UniqueQL metadata filters and read_file token overrides ([#1014](https://github.com/Unique-AG/connectors/issues/1014)) ([4788898](https://github.com/Unique-AG/connectors/commit/4788898044f443cf7c9bfbc91c6a39b44b7b17e5))


### Bug Fixes

* **backstop-mcp,hello-mcp,kb-mcp,office-365-mcp:** align the Python image build layouts ([#1038](https://github.com/Unique-AG/connectors/issues/1038)) ([ecdffb6](https://github.com/Unique-AG/connectors/commit/ecdffb656c2f9ed98217c2f4215b33bb9751efd9))


### Dependencies

* **backstop-mcp,hello-mcp,kb-mcp,office-365-mcp:** remove pip from the Python images ([#1033](https://github.com/Unique-AG/connectors/issues/1033)) ([3c0c51f](https://github.com/Unique-AG/connectors/commit/3c0c51f0feb886f41fcc7c6728cea9c040e30741))
* bump basedpyright in /packages/mcp-credential-auth ([#1026](https://github.com/Unique-AG/connectors/issues/1026)) ([61f0ddd](https://github.com/Unique-AG/connectors/commit/61f0dddee8a171e7d8f0398c5f23ada73f7a8b2f))
* bump mcp in /services/backstop-mcp ([#1024](https://github.com/Unique-AG/connectors/issues/1024)) ([f0f626f](https://github.com/Unique-AG/connectors/commit/f0f626fda57d873a783d7eac16e67e23f3393c02))
* bump pydantic-settings in /services/kb-mcp ([#999](https://github.com/Unique-AG/connectors/issues/999)) ([265bacf](https://github.com/Unique-AG/connectors/commit/265bacfb93ccfeda2c0ff6da71cf47457a5deafd))
* bump ruff in /packages/mcp-credential-auth ([#1028](https://github.com/Unique-AG/connectors/issues/1028)) ([bb44f5a](https://github.com/Unique-AG/connectors/commit/bb44f5a5fce11f7022bb67d12f647a25336dddb4))
* bump starlette in /services/backstop-mcp ([#1007](https://github.com/Unique-AG/connectors/issues/1007)) ([5f680b5](https://github.com/Unique-AG/connectors/commit/5f680b52b18891b35875a04d37acd0ad2e5ab49b))
* **hello-mcp,kb-mcp,office-365-mcp:** apply Debian security updates in the Python runtime images ([#1022](https://github.com/Unique-AG/connectors/issues/1022)) ([83a61f8](https://github.com/Unique-AG/connectors/commit/83a61f88d73645a607300ac9dc7ae424a5b29294))
* pin lxml to 6.1.3, bump kiota ([#1050](https://github.com/Unique-AG/connectors/issues/1050)) ([122c820](https://github.com/Unique-AG/connectors/commit/122c820f8a4a0e150318d4c58c587bd4cd0b8919))

## [0.1.4](https://github.com/Unique-AG/connectors/compare/kb-mcp@0.1.3...kb-mcp@0.1.4) (2026-09-11)


### Features

* **kb-mcp:** send service id header ([#1011](https://github.com/Unique-AG/connectors/issues/1011)) ([0bc89c3](https://github.com/Unique-AG/connectors/commit/0bc89c35ed2826c27e19171d45d77da5ff8d1d18))


### Bug Fixes

* **backstop-mcp,confluence-connector,hello-mcp,kb-mcp,office-365-mcp,outlook-semantic-mcp,sharepoint-connector,teams-mcp:** bump base chart dependency to 0.1.0-87990c ([#915](https://github.com/Unique-AG/connectors/issues/915)) ([1bc27a7](https://github.com/Unique-AG/connectors/commit/1bc27a713ab7e2a5bf36671fa1f1f294497c649e))


### Dependencies

* bump pydantic in /services/kb-mcp ([#954](https://github.com/Unique-AG/connectors/issues/954)) ([f7ea6fd](https://github.com/Unique-AG/connectors/commit/f7ea6fde3fb8d5c7e33df42494f8c369a238336a))
* bump ruff from 0.16.4 to 0.16.5 in /services/kb-mcp ([#932](https://github.com/Unique-AG/connectors/issues/932)) ([45650b0](https://github.com/Unique-AG/connectors/commit/45650b0b1692c7603b26f5425918a2cd3e7a959b))
* bump ruff in /services/backstop-mcp ([#953](https://github.com/Unique-AG/connectors/issues/953)) ([3222aa2](https://github.com/Unique-AG/connectors/commit/3222aa2cf86c70f960674f48771f610d13eaf425))
* **kb-mcp:** bump python-dotenv to 1.2.3 ([#977](https://github.com/Unique-AG/connectors/issues/977)) ([f316877](https://github.com/Unique-AG/connectors/commit/f316877bb66ffedfa2a2188ba5b8dafe487308fc))
* put every dependency in the right group, name what was missing, and hold shared versions in the pnpm catalog ([#958](https://github.com/Unique-AG/connectors/issues/958)) ([794092f](https://github.com/Unique-AG/connectors/commit/794092faa348052eddf2be580ed61fc771684b6f))
* upgrade backstop-mcp and kb-mcp to fastmcp 4.0.3 ([#971](https://github.com/Unique-AG/connectors/issues/971)) ([569f04c](https://github.com/Unique-AG/connectors/commit/569f04c1a6c3a1b046e36c5c70fb5319949c139b))
* upgrade uv to 0.12.10 in the Python images ([#975](https://github.com/Unique-AG/connectors/issues/975)) ([8fe0852](https://github.com/Unique-AG/connectors/commit/8fe08523405ddcacfd3fd616758bb8a306855079))

## [0.1.3](https://github.com/Unique-AG/connectors/compare/kb-mcp@0.1.2...kb-mcp@0.1.3) (2026-09-03)


### Bug Fixes

* **kb-mcp:** bound content-tree resources and authentication ([#895](https://github.com/Unique-AG/connectors/issues/895)) ([8c4550a](https://github.com/Unique-AG/connectors/commit/8c4550a937a0ff51d518108996358556bd85da02))
* **kb-mcp:** resolve read_file's file-type dispatch from mime_type ([#878](https://github.com/Unique-AG/connectors/issues/878)) ([b38623d](https://github.com/Unique-AG/connectors/commit/b38623dfc2b1b50db6196e45219c2a8cba1f3ee1))

## [0.1.2](https://github.com/Unique-AG/connectors/compare/kb-mcp@0.1.1...kb-mcp@0.1.2) (2026-08-31)


### Features

* **kb-mcp:** add a KB_MCP_ENABLED_TOOLS allowlist to ship search-only ([#872](https://github.com/Unique-AG/connectors/issues/872)) ([6289cdb](https://github.com/Unique-AG/connectors/commit/6289cdbf802337845a01b890ace9f20ec7acfbe7))


### Bug Fixes

* **ci,main,hello-mcp,kb-mcp:** keep uv.lock's version in step with pyproject on release ([#856](https://github.com/Unique-AG/connectors/issues/856)) ([12c8512](https://github.com/Unique-AG/connectors/commit/12c851201e87962dff51072d14f70e7570ae99a2))

## [0.1.1](https://github.com/Unique-AG/connectors/compare/kb-mcp@0.1.0...kb-mcp@0.1.1) (2026-08-14)


### Bug Fixes

* **kb-mcp:** return ToolResult and wire [sourceN] references [UN-24212] ([#781](https://github.com/Unique-AG/connectors/issues/781)) ([573c9bc](https://github.com/Unique-AG/connectors/commit/573c9bcf3ba51114e5077d76c40393be55f7d19b))

## [0.1.0](https://github.com/Unique-AG/connectors/compare/kb-mcp@0.0.1...kb-mcp@0.1.0) (2026-08-11)


### ⚠ BREAKING CHANGES

* **sharepoint-connector,outlook-mcp,factset-mcp:** all git tags no longer include the version 'v'. In a future version, all releases will also not include the v anymore.

### Features

* **kb-mcp,ci,scripts,main:** migrate Knowledge Base Search MCP into connectors as kb-mcp ([#719](https://github.com/Unique-AG/connectors/issues/719)) ([82b79a8](https://github.com/Unique-AG/connectors/commit/82b79a8667c083ea53f03c89d40e9307e6b067ea))
* **sharepoint-connector,outlook-mcp,factset-mcp:** remove v in tags ([#168](https://github.com/Unique-AG/connectors/issues/168)) ([2f56700](https://github.com/Unique-AG/connectors/commit/2f5670000c968d8bf0e0051eeb47766f586c84cc))


### Bug Fixes

* **kb-mcp:** persist OAuth state in Postgres and address PR [#719](https://github.com/Unique-AG/connectors/issues/719) review feedback ([#756](https://github.com/Unique-AG/connectors/issues/756)) ([25e8cdb](https://github.com/Unique-AG/connectors/commit/25e8cdb08aafaeae2e7c3a36de102fc15295a285))
