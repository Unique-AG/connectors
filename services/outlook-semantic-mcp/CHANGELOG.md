# Changelog

## [7.1.0](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@7.0.0...outlook-semantic-mcp@7.1.0) (2026-12-30)


### Features

* **main:** let every connector with a database log in to Postgres with workload identity [UN-24478] ([#2506](https://github.com/Unique-AG/connectors/issues/2506)) ([01cc17e](https://github.com/Unique-AG/connectors/commit/01cc17ed945644765ca1ca3194c4e5c59db6efcf))


### Bug Fixes

* **main:** handle special characters in DATABASE_URL and improve migration UX ([#2482](https://github.com/Unique-AG/connectors/issues/2482)) ([d51babc](https://github.com/Unique-AG/connectors/commit/d51babc87977b8cdf98b33d4c12263f6045d9499))
* **mcp-auth,services:** stop 500s and false warnings after a token refresh ([#2446](https://github.com/Unique-AG/connectors/issues/2446)) ([04e1091](https://github.com/Unique-AG/connectors/commit/04e1091437726973b4099e2687ac9aaa5c7f6bf1))


### Dependencies

* **deps:** bump @testcontainers/postgresql from 12.2.3 to 12.2.4 ([#2591](https://github.com/Unique-AG/connectors/issues/2591)) ([2d9d499](https://github.com/Unique-AG/connectors/commit/2d9d49923676ee397cf1e4eb136727b6630c661a))
* **deps:** bump lru-cache from 11.6.2 to 11.6.3 ([#2486](https://github.com/Unique-AG/connectors/issues/2486)) ([e217c78](https://github.com/Unique-AG/connectors/commit/e217c785b56437441e705e1c8c7cc14e92b5c545))
* **deps:** bump lru-cache from 11.6.3 to 11.6.4 ([#2508](https://github.com/Unique-AG/connectors/issues/2508)) ([7db5045](https://github.com/Unique-AG/connectors/commit/7db5045c283610c73ca935c252ac500d263a0043))
* **deps:** bump node from 26.15.0-trixie@dbb2466ce931 to 26.15.1-trixie@92161bd46fb9 ([#2483](https://github.com/Unique-AG/connectors/issues/2483)) ([c444a45](https://github.com/Unique-AG/connectors/commit/c444a458e3aa40e3823403fa349ce9f9488356f5))

## [7.0.0](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@6.0.1...outlook-semantic-mcp@7.0.0) (2026-12-22)


### ⚠ BREAKING CHANGES

* **mcp-oauth,outlook-semantic-mcp:** the mcp-oauth option `clientSecret` is replaced by `clientAuthentication`, either `{ method: "client_secret_post", clientSecret }` or `{ method: "private_key_jwt", privateKey, certificateThumbprint }`. outlook-semantic-mcp refreshes Microsoft tokens through mcp-oauth, and some stored refresh-failure codes are renamed. Existing outlook-semantic-mcp deployments keep working unchanged, because `MICROSOFT_AUTH_MODE` defaults to `client_secret`.
* **mcp-oauth:** mcp-oauth signs in with openid-client instead of passport. The module options drop `provider.strategy` and `provider.strategyOptions` and take `provider.issuer`, `provider.scopes`, `provider.loadProfile` and an optional `provider.fetch`; `OAuthStrategyService` and `PassportUser` are no longer exported, and `passport` is no longer a peer dependency. At startup the server now discovers the provider and stops on a 4xx or an invalid discovery document, and sign-in checks the ID token's issuer and audience.

### Features

* **mcp-oauth,outlook-semantic-mcp:** sign in to Microsoft Entra with a certificate ([#2250](https://github.com/Unique-AG/connectors/issues/2250)) ([524e1cd](https://github.com/Unique-AG/connectors/commit/524e1cde5743508d891a636efa30c9116c9e7d6a))
* **outlook-semantic-mcp,mcp-server-module:** ask for confirmation with the UN-27224 protocol (UN-30569) ([#2137](https://github.com/Unique-AG/connectors/issues/2137)) ([0b171d3](https://github.com/Unique-AG/connectors/commit/0b171d3cc6e00ff945bf2e91e82fd9de92bf95f8))


### Bug Fixes

* **main:** bump the base chart to 0.1.0-ae375d in every service chart (UN-31304) ([#2382](https://github.com/Unique-AG/connectors/issues/2382)) ([c349639](https://github.com/Unique-AG/connectors/commit/c349639527b4ab60b685a58b513e002b064f7c98))
* **outlook-semantic-mcp,teams-mcp:** accept any client name in OAuth client registration ([#2383](https://github.com/Unique-AG/connectors/issues/2383)) ([f376ca9](https://github.com/Unique-AG/connectors/commit/f376ca930cdc7f661ff13ba994839ca8549dcdbb))
* **outlook-semantic-mcp:** keep mailbox addresses out of Graph metrics and warning logs (UN-32288, UN-32291) ([#2474](https://github.com/Unique-AG/connectors/issues/2474)) ([1d5e71a](https://github.com/Unique-AG/connectors/commit/1d5e71a0d25393e1f625e80dd86e82a2f8cdcc0d))


### Code Refactoring

* **mcp-oauth:** sign users in with openid-client instead of passport ([#2249](https://github.com/Unique-AG/connectors/issues/2249)) ([d7904d2](https://github.com/Unique-AG/connectors/commit/d7904d25b4036934f0499ebdedb49c2bf7687e7a))


### Dependencies

* **deps:** bump @testcontainers/postgresql from 12.2.2 to 12.2.3 ([#2361](https://github.com/Unique-AG/connectors/issues/2361)) ([27ddc4b](https://github.com/Unique-AG/connectors/commit/27ddc4b002d586e685e1585e2b25dc30df3d62d5))
* **deps:** bump lru-cache from 11.5.4 to 11.6.0 ([#2287](https://github.com/Unique-AG/connectors/issues/2287)) ([a58c724](https://github.com/Unique-AG/connectors/commit/a58c72418e9c67e677571a23b99efe85f9a42444))
* **deps:** bump lru-cache from 11.6.0 to 11.6.2 ([#2454](https://github.com/Unique-AG/connectors/issues/2454)) ([8936a8d](https://github.com/Unique-AG/connectors/commit/8936a8de1b0678ac2e2440837668482ff685ba87))
* **deps:** bump markdown-it from 15.0.3 to 15.1.0 ([#2359](https://github.com/Unique-AG/connectors/issues/2359)) ([20062e9](https://github.com/Unique-AG/connectors/commit/20062e91fe665dab28be443f6dcefaebe18ba844))
* **deps:** bump markdown-it from 15.1.0 to 15.1.1 ([#2455](https://github.com/Unique-AG/connectors/issues/2455)) ([ec15862](https://github.com/Unique-AG/connectors/commit/ec15862cbb6ce494833ea33ba0b2a52889262e6c))
* **deps:** bump node from 26.14.0-trixie@7cac8c49096b to 26.15.0-trixie@dbb2466ce931 ([#2267](https://github.com/Unique-AG/connectors/issues/2267)) ([a6f6b22](https://github.com/Unique-AG/connectors/commit/a6f6b22068508b9d2caf5df61b84c355bdb8772c))
* **main:** bump @biomejs/biome from 2.6.10 to 2.6.11 ([#2329](https://github.com/Unique-AG/connectors/issues/2329)) ([6dfeb92](https://github.com/Unique-AG/connectors/commit/6dfeb92f2c2cb7dc8a6dc80189453036ea7b02ac))

## [6.0.1](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@6.0.0...outlook-semantic-mcp@6.0.1) (2026-12-08)


### Dependencies

* **deps:** bump azurerm from 5.14.0 to 5.15.0 ([#1927](https://github.com/Unique-AG/connectors/issues/1927)) ([aa6838e](https://github.com/Unique-AG/connectors/commit/aa6838ee2abd419d48e77e13647ecd38409e35c8))
* **deps:** bump azurerm from 5.15.0 to 5.16.0 ([#2123](https://github.com/Unique-AG/connectors/issues/2123)) ([d58c576](https://github.com/Unique-AG/connectors/commit/d58c576c497703061cd1015361bd76a498f179f3))
* **deps:** bump lru-cache from 11.5.3 to 11.5.4 ([#2049](https://github.com/Unique-AG/connectors/issues/2049)) ([e3c579f](https://github.com/Unique-AG/connectors/commit/e3c579f4c7d9744fbb4dda2ba6c3cd0165c34fc5))
* **deps:** bump node from 26.13.1-trixie@e18c3ccdf7d7 to 26.13.1-trixie@f8e5d4bb28fa ([#1960](https://github.com/Unique-AG/connectors/issues/1960)) ([e21ada2](https://github.com/Unique-AG/connectors/commit/e21ada2cab541f754755298b08f8025674dfb90e))
* **deps:** bump node from 26.13.1-trixie@f8e5d4bb28fa to 26.14.0-trixie@7cac8c49096b ([#2149](https://github.com/Unique-AG/connectors/issues/2149)) ([70ead78](https://github.com/Unique-AG/connectors/commit/70ead78b7971e1071baf7d8f247bca8f85dc9a80))
* **deps:** bump temporal-polyfill from 1.0.8 to 1.0.9 ([#2050](https://github.com/Unique-AG/connectors/issues/2050)) ([db7e3bf](https://github.com/Unique-AG/connectors/commit/db7e3bf7abe7568d6b46641ccec7b722c44d28a0))

## [6.0.0](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@5.1.0...outlook-semantic-mcp@6.0.0) (2026-11-27)


### ⚠ BREAKING CHANGES

* **outlook-semantic-mcp:** register and grant only the selected Graph permissions in the Entra module (UN-30476) ([#1919](https://github.com/Unique-AG/connectors/issues/1919))
* **outlook-semantic-mcp:** request only the Graph permissions the tools and features need (UN-30470) ([#1890](https://github.com/Unique-AG/connectors/issues/1890))
* **outlook-semantic-mcp:** register only the tools MCP_TOOLS lists and turn calendar on from the tools (UN-30469) ([#1889](https://github.com/Unique-AG/connectors/issues/1889))
* **outlook-semantic-mcp:** cite emails by subject with their Outlook link (UN-30123, UN-30574) ([#1771](https://github.com/Unique-AG/connectors/issues/1771))

### Features

* **mcp-oauth,teams-mcp,outlook-semantic-mcp:** absolute refresh-token expiry and an optional provider refresh token (UN-30471) ([#1917](https://github.com/Unique-AG/connectors/issues/1917)) ([d8f0d03](https://github.com/Unique-AG/connectors/commit/d8f0d03bbb05c4fc94c59fab55ca8be24c7b4de7))
* **outlook-semantic-mcp:** exclude mail with configured sensitivity labels (UN-30474) ([#1920](https://github.com/Unique-AG/connectors/issues/1920)) ([ee87991](https://github.com/Unique-AG/connectors/commit/ee87991c39881e97ed77ce3caad5eef874185327))
* **outlook-semantic-mcp:** refresh the folder cache from tool calls with DIRECTORY_SYNC_MODE=on_demand (UN-30472) ([#1914](https://github.com/Unique-AG/connectors/issues/1914)) ([946598f](https://github.com/Unique-AG/connectors/commit/946598f4089056b847dcec91d33858c568dda3b6))
* **outlook-semantic-mcp:** register and grant only the selected Graph permissions in the Entra module (UN-30476) ([#1919](https://github.com/Unique-AG/connectors/issues/1919)) ([4cb28c3](https://github.com/Unique-AG/connectors/commit/4cb28c39ed4c84650cf7183fc783d2a6466dccb7))
* **outlook-semantic-mcp:** register only the tools MCP_TOOLS lists and turn calendar on from the tools (UN-30469) ([#1889](https://github.com/Unique-AG/connectors/issues/1889)) ([81481ef](https://github.com/Unique-AG/connectors/commit/81481ef67ee968590ca501d41d9ac33871b80646))
* **outlook-semantic-mcp:** request only the Graph permissions the tools and features need (UN-30470) ([#1890](https://github.com/Unique-AG/connectors/issues/1890)) ([99a14ff](https://github.com/Unique-AG/connectors/commit/99a14ffd4da677be37ee2d4bc2b5562f5b39b637))
* **outlook-semantic-mcp:** run without offline_access, profile and email (UN-30471) ([#1918](https://github.com/Unique-AG/connectors/issues/1918)) ([2883b17](https://github.com/Unique-AG/connectors/commit/2883b17c0f379d4625cfb5998476f3caad3de4e8))
* **outlook-semantic-mcp:** start and run without Unique when no enabled feature needs it (UN-30473) ([#1913](https://github.com/Unique-AG/connectors/issues/1913)) ([a926488](https://github.com/Unique-AG/connectors/commit/a926488fb45c629b81f22945df61217856ec965d))


### Bug Fixes

* **outlook-semantic-mcp:** cite emails by subject with their Outlook link (UN-30123, UN-30574) ([#1771](https://github.com/Unique-AG/connectors/issues/1771)) ([7fb0604](https://github.com/Unique-AG/connectors/commit/7fb060444ebe894fdf66aee5cd4909dd2673a142))

## [5.1.0](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@5.0.3...outlook-semantic-mcp@5.1.0) (2026-11-26)


### Features

* **outlook-semantic-mcp:** keep a failed delegate's access records and rerun only unfinished delegates ([#1867](https://github.com/Unique-AG/connectors/issues/1867)) ([3ae8f9e](https://github.com/Unique-AG/connectors/commit/3ae8f9e4b05b43246879797298fa34763bfb423f))


### Bug Fixes

* **mcp-oauth,outlook-semantic-mcp:** share one Microsoft token refresh per user and back off after transient failures ([#1866](https://github.com/Unique-AG/connectors/issues/1866)) ([999636f](https://github.com/Unique-AG/connectors/commit/999636f661350e29111d74fa27660b76d0c9f6e0))

## [5.0.3](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@5.0.2...outlook-semantic-mcp@5.0.3) (2026-11-23)


### Bug Fixes

* **mcp-oauth,teams-mcp,outlook-semantic-mcp:** serve the first-use pair on a refresh replay inside a 10s grace window ([#1802](https://github.com/Unique-AG/connectors/issues/1802)) ([0fe880a](https://github.com/Unique-AG/connectors/commit/0fe880a90ba41b238f715ea9a592c93dd2f56d82))

## [5.0.2](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@5.0.1...outlook-semantic-mcp@5.0.2) (2026-11-20)


### Bug Fixes

* **mcp-oauth,teams-mcp,outlook-semantic-mcp:** stop rate-limiting OAuth discovery, serve the default OAuth paths, add a rate-limit kill switch ([#1778](https://github.com/Unique-AG/connectors/issues/1778)) ([67df6eb](https://github.com/Unique-AG/connectors/commit/67df6eb8e4cdc78331de1f60cca8ad069bb64239))
* **outlook-semantic-mcp:** follow a calendar nextLink without adding query options again ([#1729](https://github.com/Unique-AG/connectors/issues/1729)) ([93f4ce5](https://github.com/Unique-AG/connectors/commit/93f4ce549217cb9933856418ca406d334fa785c7))


### Dependencies

* **deps:** bump azurerm from 5.13.0 to 5.14.0 ([#1719](https://github.com/Unique-AG/connectors/issues/1719)) ([66e2f41](https://github.com/Unique-AG/connectors/commit/66e2f41280a3f3b1c491119fc3436689cc53abca))

## [5.0.1](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@5.0.0...outlook-semantic-mcp@5.0.1) (2026-11-12)


### Dependencies

* **deps:** bump azurerm from 5.12.0 to 5.13.0 ([#1572](https://github.com/Unique-AG/connectors/issues/1572)) ([697230b](https://github.com/Unique-AG/connectors/commit/697230b664bd3098f2a4902e2ae66c5cc028c478))
* **deps:** bump node from 26.13.0-trixie@6d2c7d5d074b to 26.13.0-trixie@438603bbb5cd ([#1580](https://github.com/Unique-AG/connectors/issues/1580)) ([2e26f6b](https://github.com/Unique-AG/connectors/commit/2e26f6b75e6692aa38e4f7e423d758547c87c72b))
* **deps:** bump node to 26.13.1 security release ([#1642](https://github.com/Unique-AG/connectors/issues/1642)) ([407761d](https://github.com/Unique-AG/connectors/commit/407761d268c76b3a57f755f245fd7e08bb674278))
* **deps:** bump temporal-polyfill from 1.0.6 to 1.0.8 ([#1560](https://github.com/Unique-AG/connectors/issues/1560)) ([4afdb8e](https://github.com/Unique-AG/connectors/commit/4afdb8e811bddaf6e870c1dff67907be70280822))
* **main:** bump @proventuslabs/nestjs-zod from 2.0.0 to 2.2.0 ([#1390](https://github.com/Unique-AG/connectors/issues/1390)) ([023787c](https://github.com/Unique-AG/connectors/commit/023787cc8c364d1c192d06192a1541940fa77b9e))

## [5.0.0](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@4.1.2...outlook-semantic-mcp@5.0.0) (2026-11-10)


### ⚠ BREAKING CHANGES

* **outlook-semantic-mcp:** edit existing drafts and their attachments ([#1323](https://github.com/Unique-AG/connectors/issues/1323))
* **mcp-oauth,teams-mcp,outlook-semantic-mcp,office-365-mcp:** reject sign-ins from Entra tenants not on the allowlist ([#1357](https://github.com/Unique-AG/connectors/issues/1357))

### Features

* **backstop-mcp,kb-mcp,office-365-mcp,outlook-semantic-mcp,teams-mcp,with-intelligence-mcp:** advertise the new server icon in serverInfo ([#1377](https://github.com/Unique-AG/connectors/issues/1377)) ([19e8a00](https://github.com/Unique-AG/connectors/commit/19e8a009ff76826a0d606c241197cea432cfcebe))
* **ci,main:** gate releases, scan images nightly, and update dependencies nightly ([#1305](https://github.com/Unique-AG/connectors/issues/1305)) ([b3b274c](https://github.com/Unique-AG/connectors/commit/b3b274cf0ab3cecc3a1dece3eff5c116d24d9418))
* **mcp-oauth,teams-mcp,outlook-semantic-mcp:** ask the user to approve each MCP client before signing in with Entra ([#1337](https://github.com/Unique-AG/connectors/issues/1337)) ([1f64988](https://github.com/Unique-AG/connectors/commit/1f649887cef2388a2d34d1499ac43c60bd1f7ff5))
* **mcp-server-module,mcp-observability:** rate-limit MCP tool calls per user ([#1358](https://github.com/Unique-AG/connectors/issues/1358)) ([bbe4bc0](https://github.com/Unique-AG/connectors/commit/bbe4bc07bde6b67cecee762e25a16cfeac6cc67a))
* **outlook-semantic-mcp,teams-mcp:** advertise the server icon in serverInfo ([#1255](https://github.com/Unique-AG/connectors/issues/1255)) ([a7b78ab](https://github.com/Unique-AG/connectors/commit/a7b78ab5163598a25dd17d7ec443d2de79cc4fbb))
* **outlook-semantic-mcp:** edit existing drafts and their attachments ([#1323](https://github.com/Unique-AG/connectors/issues/1323)) ([359633c](https://github.com/Unique-AG/connectors/commit/359633cea7621620b1e3501944b201d2a40f0526))
* **outlook-semantic-mcp:** redact the deployment's secrets and each caller's tokens from every log line ([#1332](https://github.com/Unique-AG/connectors/issues/1332)) ([79cc681](https://github.com/Unique-AG/connectors/commit/79cc681ff42d8c39f50f77e3b5b6e858fedbda94))
* **teams-mcp,outlook-semantic-mcp,recordings-and-transcripts:** redirect tenant admins to Entra admin consent at /admin/consent ([#1529](https://github.com/Unique-AG/connectors/issues/1529)) ([9a4e045](https://github.com/Unique-AG/connectors/commit/9a4e04557276de01d761569717dec596b3287071))


### Bug Fixes

* **architecture-demo-mcp,backstop-mcp,confluence-connector,hello-mcp,kb-mcp,main,mcp-scaffold,office-365-mcp,outlook-semantic-mcp,sharepoint-connector,teams-mcp,with-intelligence-mcp:** run migrations as argo cd sync hooks after the database ([#1360](https://github.com/Unique-AG/connectors/issues/1360)) ([5264f9f](https://github.com/Unique-AG/connectors/commit/5264f9f14505bbc57d01fe676946daaf63e261f3))
* deny egress to RFC1918 and link-local ranges in every MCP chart ([#1353](https://github.com/Unique-AG/connectors/issues/1353)) ([5949e66](https://github.com/Unique-AG/connectors/commit/5949e6698615dfd7de48116cd09c0550467485f1))
* **mcp-oauth,teams-mcp,outlook-semantic-mcp,deps:** revoke the token family when a refresh token is replayed ([#1336](https://github.com/Unique-AG/connectors/issues/1336)) ([e2fd728](https://github.com/Unique-AG/connectors/commit/e2fd728fa81516a64a6235621221a44413440147))
* **mcp-oauth,teams-mcp,outlook-semantic-mcp,office-365-mcp:** reject sign-ins from Entra tenants not on the allowlist ([#1357](https://github.com/Unique-AG/connectors/issues/1357)) ([4cc5936](https://github.com/Unique-AG/connectors/commit/4cc5936fda54b507ab3183ef0f2c7e6dec109abc))
* **mcp-oauth,teams-mcp,outlook-semantic-mcp:** make the throttler limit per real client IP and register the auth throttler ([#1350](https://github.com/Unique-AG/connectors/issues/1350)) ([aeab994](https://github.com/Unique-AG/connectors/commit/aeab9947cfbf375af18eb4e957e323dedc9bc50b))
* **mcp-oauth,teams-mcp,outlook-semantic-mcp:** store HMAC-SHA256 hashes of MCP tokens instead of plaintext ([#1356](https://github.com/Unique-AG/connectors/issues/1356)) ([a85577d](https://github.com/Unique-AG/connectors/commit/a85577d02e573c03fc38ea71d49d546cce925c9f))
* **teams-mcp,outlook-semantic-mcp,kb-mcp,backstop-mcp,with-intelligence-mcp,kyckr-mcp,temenos-mcp:** mark upstream content as untrusted in tool descriptions ([#1355](https://github.com/Unique-AG/connectors/issues/1355)) ([8aeef96](https://github.com/Unique-AG/connectors/commit/8aeef9675771f2f121e2dafae722d8bfdc4b294b))
* **teams-mcp,outlook-semantic-mcp:** disable world ingress on ephemeral ports ([#1343](https://github.com/Unique-AG/connectors/issues/1343)) ([4963d0c](https://github.com/Unique-AG/connectors/commit/4963d0cdf39336bfb7e3bab78ae78842f5a233f5))


### Dependencies

* **deps:** bump azurerm from 5.11.0 to 5.12.0 ([#1395](https://github.com/Unique-AG/connectors/issues/1395)) ([582a096](https://github.com/Unique-AG/connectors/commit/582a09693c5656b9b016ea8e42a1317f0fd090de))
* **deps:** bump node from 26.12.1-trixie@a98e6fda54fd to 26.13.0-trixie@6d2c7d5d074b ([#1430](https://github.com/Unique-AG/connectors/issues/1430)) ([72e4fc2](https://github.com/Unique-AG/connectors/commit/72e4fc26b28c855225a14e83c57ce575f8d77ff4))

## [4.1.2](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@4.1.1...outlook-semantic-mcp@4.1.2) (2026-10-29)


### Bug Fixes

* **architecture-demo-mcp,backstop-mcp,confluence-connector,hello-mcp,kb-mcp,office-365-mcp,outlook-semantic-mcp,sharepoint-connector,teams-mcp,with-intelligence-mcp:** bump base chart for network policy sync-wave ordering ([#1307](https://github.com/Unique-AG/connectors/issues/1307)) ([8e9eba5](https://github.com/Unique-AG/connectors/commit/8e9eba588c9052ef87a356a0bd9c575170848ca2))


### Dependencies

* bump markdown-it from 15.0.2 to 15.0.3 ([#1254](https://github.com/Unique-AG/connectors/issues/1254)) ([60781e8](https://github.com/Unique-AG/connectors/commit/60781e847d8da7ee3ea9b519f6a066601f25c9a1))
* **main:** refresh dependencies and drop unneeded overrides ([#1322](https://github.com/Unique-AG/connectors/issues/1322)) ([a4f2390](https://github.com/Unique-AG/connectors/commit/a4f239000fc35b5809f6c7b50c920ac3c8419ef9))

## [4.1.1](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@4.1.0...outlook-semantic-mcp@4.1.1) (2026-10-22)


### Bug Fixes

* **confluence-connector,kyckr-mcp,outlook-semantic-mcp,sharepoint-connector,teams-mcp,temenos-mcp:** bump node to 26.12.1 security release ([#1269](https://github.com/Unique-AG/connectors/issues/1269)) ([c57480f](https://github.com/Unique-AG/connectors/commit/c57480fbd576cbae8a53d35975e01db345f65c7b))


### Dependencies

* bump express in / ([#1235](https://github.com/Unique-AG/connectors/issues/1235)) ([604a5c6](https://github.com/Unique-AG/connectors/commit/604a5c6d6a54d9b2dd94bd0bacdd487274a4b3d7))
* bump node in /services/*/deploy ([#1232](https://github.com/Unique-AG/connectors/issues/1232)) ([fd0e934](https://github.com/Unique-AG/connectors/commit/fd0e934ec3ad1e9d9cb38a2e5003d6bfae46a4b2))
* bump safe-regex2 in / ([#1236](https://github.com/Unique-AG/connectors/issues/1236)) ([b2e7c3f](https://github.com/Unique-AG/connectors/commit/b2e7c3f2f7b68900e6f0d419ae1a1b99f45ae5bc))

## [4.1.0](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@4.0.0...outlook-semantic-mcp@4.1.0) (2026-10-14)


### Features

* **outlook-semantic-mcp:** filter search_emails by read state and follow-up flag ([#1220](https://github.com/Unique-AG/connectors/issues/1220)) ([dcb45bf](https://github.com/Unique-AG/connectors/commit/dcb45bfd7770d224cecfeb8653ff567f4ebb1ae3))

## [4.0.0](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@3.6.3...outlook-semantic-mcp@4.0.0) (2026-10-12)


### ⚠ BREAKING CHANGES

* **outlook-semantic-mcp:** paginate email search with per-request cursors and return previews instead of bodies ([#1195](https://github.com/Unique-AG/connectors/issues/1195))

### Features

* **outlook-semantic-mcp:** paginate email search with per-request cursors and return previews instead of bodies ([#1195](https://github.com/Unique-AG/connectors/issues/1195)) ([32fa9e7](https://github.com/Unique-AG/connectors/commit/32fa9e712e960ec6300ff5f371d52798b1cc5856))

## [3.6.3](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@3.6.2...outlook-semantic-mcp@3.6.3) (2026-10-12)


### Bug Fixes

* **mcp-server-module,outlook-semantic-mcp,teams-mcp,deps:** close idle MCP sessions and fix token cache TTL units ([#1169](https://github.com/Unique-AG/connectors/issues/1169)) ([c9a4289](https://github.com/Unique-AG/connectors/commit/c9a4289d9b4b5357bc60b8f54e7e09760074a910))
* **teams-mcp,outlook-semantic-mcp:** accept a null latestSupportedTlsVersion from Graph ([#1170](https://github.com/Unique-AG/connectors/issues/1170)) ([ad519eb](https://github.com/Unique-AG/connectors/commit/ad519eb44ce76f3ddc7dc8d592dcd56b939fa472))


### Dependencies

* bump lru-cache in /  ([#1103](https://github.com/Unique-AG/connectors/issues/1103)) ([ba5d168](https://github.com/Unique-AG/connectors/commit/ba5d16814d5ea26cac5e918da9c9328e13178431))
* bump node in /services/*/deploy ([#1142](https://github.com/Unique-AG/connectors/issues/1142)) ([336dd69](https://github.com/Unique-AG/connectors/commit/336dd694053576d07366c6f0adbf30f45ed95988))

## [3.6.2](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@3.6.1...outlook-semantic-mcp@3.6.2) (2026-09-25)


### Bug Fixes

* **sharepoint-connector,office-365-mcp,outlook-semantic-mcp,teams-mcp:** stop managing shared Microsoft service principals as destroyable resources ([#1097](https://github.com/Unique-AG/connectors/issues/1097)) ([e8cdadd](https://github.com/Unique-AG/connectors/commit/e8cdaddc16dfd1352797c8b450e8cd244abb0445))


### Dependencies

* bump markdown-it in / ([#1064](https://github.com/Unique-AG/connectors/issues/1064)) ([1f4e266](https://github.com/Unique-AG/connectors/commit/1f4e2666448d551ce4fbc6c76d354351eac2569b))
* bump node in /services/*/deploy ([#1061](https://github.com/Unique-AG/connectors/issues/1061)) ([900cf1d](https://github.com/Unique-AG/connectors/commit/900cf1da2c09c5ccf86724b16472405d7c4e8c11))
* bump node in /services/confluence-connector/deploy ([#996](https://github.com/Unique-AG/connectors/issues/996)) ([0b051f4](https://github.com/Unique-AG/connectors/commit/0b051f4a54096b2b91e9e5f2bea8e41d52444855))
* bump temporal-polyfill in / ([#1065](https://github.com/Unique-AG/connectors/issues/1065)) ([15fc44e](https://github.com/Unique-AG/connectors/commit/15fc44e3cfc2c946b39e9326c908acfb086ec3f3))
* **outlook-semantic-mcp,teams-mcp:** run migrations without pnpm ([#1034](https://github.com/Unique-AG/connectors/issues/1034)) ([5c95c51](https://github.com/Unique-AG/connectors/commit/5c95c515336437d4e7da95cdb4a1fe927f6e499e))
* remove pnpm from the Node runtime images ([#1035](https://github.com/Unique-AG/connectors/issues/1035)) ([5ad580a](https://github.com/Unique-AG/connectors/commit/5ad580abb79f72f60d4e68a461c301c816692fcd))

## [3.6.1](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@3.6.0...outlook-semantic-mcp@3.6.1) (2026-09-15)


### Bug Fixes

* **mcp-oauth,outlook-semantic-mcp,teams-mcp,deps:** re-auth MCP clients on revoked Microsoft grants ([#981](https://github.com/Unique-AG/connectors/issues/981)) ([2c2155b](https://github.com/Unique-AG/connectors/commit/2c2155b643af4b3c5b816c2f33ecf4552798164c))
* **outlook-semantic-mcp:** clear Graph tokens when Entra rejects a refresh as invalid_client ([#1013](https://github.com/Unique-AG/connectors/issues/1013)) ([0694d83](https://github.com/Unique-AG/connectors/commit/0694d8332333a5d742e17990e16b2b5a38dd5587))


### Dependencies

* stop shipping dev dependencies in the service images ([#978](https://github.com/Unique-AG/connectors/issues/978)) ([29c1613](https://github.com/Unique-AG/connectors/commit/29c1613b89b5dd0edb0cd2dd92bdf921bf26c18a))

## [3.6.0](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@3.5.1...outlook-semantic-mcp@3.6.0) (2026-09-08)


### Features

* **outlook-semantic-mcp:** allow env-listed shared mailboxes to sign in ([#973](https://github.com/Unique-AG/connectors/issues/973)) ([698adff](https://github.com/Unique-AG/connectors/commit/698adff1a05fef410c1dab2a2098a7eca9081e6f))


### Dependencies

* bump markdown-it in / ([#957](https://github.com/Unique-AG/connectors/issues/957)) ([0293964](https://github.com/Unique-AG/connectors/commit/029396469cbf799d01601a2508c984696bfc1cd8))
* put every dependency in the right group, name what was missing, and hold shared versions in the pnpm catalog ([#958](https://github.com/Unique-AG/connectors/issues/958)) ([794092f](https://github.com/Unique-AG/connectors/commit/794092faa348052eddf2be580ed61fc771684b6f))
* upgrade biome to 2.5.12 and fix what its new rules flag ([#967](https://github.com/Unique-AG/connectors/issues/967)) ([02bb1dc](https://github.com/Unique-AG/connectors/commit/02bb1dc03307689255d8bbf647fd8b1c611dac67))
* upgrade vitest to 5.0.0 and migrate the mocks it breaks ([#970](https://github.com/Unique-AG/connectors/issues/970)) ([9474b72](https://github.com/Unique-AG/connectors/commit/9474b72bc43b99f6e2bf996794145c0aad84f519))

## [3.5.1](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@3.5.0...outlook-semantic-mcp@3.5.1) (2026-09-07)


### Bug Fixes

* **backstop-mcp,confluence-connector,hello-mcp,kb-mcp,office-365-mcp,outlook-semantic-mcp,sharepoint-connector,teams-mcp:** bump base chart dependency to 0.1.0-87990c ([#915](https://github.com/Unique-AG/connectors/issues/915)) ([1bc27a7](https://github.com/Unique-AG/connectors/commit/1bc27a713ab7e2a5bf36671fa1f1f294497c649e))


### Dependencies

* bump @opentelemetry/instrumentation-pg from 0.73.0 to 0.74.0 ([#938](https://github.com/Unique-AG/connectors/issues/938)) ([e68832a](https://github.com/Unique-AG/connectors/commit/e68832adc6426aeb1c40d84464b06f0be84af5ab))
* bump node from 26.7.0-trixie-slim to 26.8.1-trixie-slim in /services/outlook-semantic-mcp/deploy ([#923](https://github.com/Unique-AG/connectors/issues/923)) ([9da1d92](https://github.com/Unique-AG/connectors/commit/9da1d92c88ae01873aba962e5a7af2eaa7c84c7f))

## [3.5.0](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@3.4.1...outlook-semantic-mcp@3.5.0) (2026-09-03)


### Features

* **outlook-semantic-mcp:** allow pinning the Microsoft OAuth tenant ([#905](https://github.com/Unique-AG/connectors/issues/905)) ([149895a](https://github.com/Unique-AG/connectors/commit/149895a7aa2314c165bbc0125a077d7400e9a98d))


### Bug Fixes

* **mcp-server-module,outlook-semantic-mcp:** handle elicitation lifecycle ([#911](https://github.com/Unique-AG/connectors/issues/911)) ([e43e7c6](https://github.com/Unique-AG/connectors/commit/e43e7c68e5a77aeb0d4723ba6e90107dfca2d899))

## [3.4.1](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@3.4.0...outlook-semantic-mcp@3.4.1) (2026-08-27)


### Bug Fixes

* **outlook-semantic-mcp:** correct the documented calendarRef/eventRef contract ([#860](https://github.com/Unique-AG/connectors/issues/860)) ([4ffbefc](https://github.com/Unique-AG/connectors/commit/4ffbefcf7bfc6c899ade04312a80bd4a0b198ce3))

## [3.4.0](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@3.3.0...outlook-semantic-mcp@3.4.0) (2026-08-27)


### Features

* **outlook-semantic-mcp,deps:** add Outlook calendar integration behind CALENDAR_INTEGRATION ([#851](https://github.com/Unique-AG/connectors/issues/851)) ([069ce91](https://github.com/Unique-AG/connectors/commit/069ce912474aed704bc1b60e9af4187a5fdd6d38))

## [3.3.0](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@3.2.0...outlook-semantic-mcp@3.3.0) (2026-08-13)


### Features

* **outlook-semantic-mcp,proxy,unique-api,utils,ci,deps:** add forward proxy support ([#773](https://github.com/Unique-AG/connectors/issues/773)) ([fcc761e](https://github.com/Unique-AG/connectors/commit/fcc761e79b1800c97dd8cb0ba3add459a6ccd668))


### Bug Fixes

* **confluence-connector,outlook-semantic-mcp,sharepoint-connector,teams-mcp:** allow azurerm v4 or v5 (&gt;= 4, &lt; 6) in remaining modules ([#768](https://github.com/Unique-AG/connectors/issues/768)) ([dcdd34f](https://github.com/Unique-AG/connectors/commit/dcdd34f521aac36ffa7d388c0478b7e4e8237368))

## [3.2.0](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@3.1.0...outlook-semantic-mcp@3.2.0) (2026-07-29)


### Features

* **outlook-semantic-mcp,unique-api:** add more logs around attachments upload, resolve users case insensitive in unique by email ([#711](https://github.com/Unique-AG/connectors/issues/711)) ([71885a1](https://github.com/Unique-AG/connectors/commit/71885a14c536453d60304c66af1f39bbdb22f6bf))

## [3.1.0](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@3.0.1...outlook-semantic-mcp@3.1.0) (2026-07-24)


### Features

* **outlook-semantic-mcp,utils:** smear emails in logs and refine delegated-access health metrics, fix directory sync ([#706](https://github.com/Unique-AG/connectors/issues/706)) ([b9f90e6](https://github.com/Unique-AG/connectors/commit/b9f90e6cc98a89c74a273e4b87df7aa356bbd9c3))

## [3.0.1](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@3.0.0...outlook-semantic-mcp@3.0.1) (2026-07-23)


### Bug Fixes

* **outlook-semantic-mcp:** stop filtering shared mailboxes by accountEnabled ([#701](https://github.com/Unique-AG/connectors/issues/701)) ([b164ba7](https://github.com/Unique-AG/connectors/commit/b164ba7fe0d6c7d0c8050ccf159f785fe5f230e8))

## [3.0.0](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@2.0.2...outlook-semantic-mcp@3.0.0) (2026-07-07)


### ⚠ BREAKING CHANGES

* **confluence-connector,sharepoint-connector,teams-mcp,outlook-semantic-mcp:** The `values.yaml` structure for all four charts was reorganised in #658. The `connector:` and `server:` alias namespaces were removed; all values now live at the top level under the five-domain layout. Existing `values.yaml` overrides must be updated accordingly.

### Features

* **confluence-connector,sharepoint-connector,teams-mcp,outlook-semantic-mcp,ci,scripts:** migrate helm charts to base library ([#658](https://github.com/Unique-AG/connectors/issues/658)) ([2ff907f](https://github.com/Unique-AG/connectors/commit/2ff907fb3b6793622fe236f33caf37874651e4ec))
* **confluence-connector,sharepoint-connector,teams-mcp,outlook-semantic-mcp:** mark helm chart base-library migration as breaking change ([#680](https://github.com/Unique-AG/connectors/issues/680)) ([4343627](https://github.com/Unique-AG/connectors/commit/4343627911371db4107376a9c2a0fbd2d57aaf1b))

## [2.0.2](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@2.0.1...outlook-semantic-mcp@2.0.2) (2026-06-26)


### Bug Fixes

* **outlook-semantic-mcp:** un-22182 fix delegated mailboxes web links ([#661](https://github.com/Unique-AG/connectors/issues/661)) ([92d21e1](https://github.com/Unique-AG/connectors/commit/92d21e17677865731f6e1cf776e1862ecc2ce403))

## [2.0.1](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@2.0.0...outlook-semantic-mcp@2.0.1) (2026-06-19)


### Bug Fixes

* **deps:** address pnpm audit vulnerabilities ([#650](https://github.com/Unique-AG/connectors/issues/650)) ([f7cbc71](https://github.com/Unique-AG/connectors/commit/f7cbc71e8ada8778548d8f1d064753ca5355dc25))
* **deps:** resolve dependency vulnerabilities ([#637](https://github.com/Unique-AG/connectors/issues/637)) ([a91efe6](https://github.com/Unique-AG/connectors/commit/a91efe65c7595ab0ab75523edac3481499ed6866))
* **outlook-semantic-mcp:** fix reply draft failures and preserve quoted thread ([#649](https://github.com/Unique-AG/connectors/issues/649)) ([08dccd5](https://github.com/Unique-AG/connectors/commit/08dccd5866358082acbfcd8003e2192da36f8280))

## [2.0.0](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@1.0.1...outlook-semantic-mcp@2.0.0) (2026-06-10)


### ⚠ BREAKING CHANGES

* **outlook-semantic-mcp:** env var `APP_BUFFER_LOGS` is removed; use `LOGS_BUFFERING` instead. Enum values previously using other casing formats must be updated to `snake_lower_case`.

### Bug Fixes

* **outlook-semantic-mcp:** rename env vars and normalize enum values to snake_case ([#629](https://github.com/Unique-AG/connectors/issues/629)) ([23a9496](https://github.com/Unique-AG/connectors/commit/23a9496298dfd6b54deb0ee62e472403b11a3cbf))
* **outlook-semantic-mcp:** set default Job filter on Grafana dashboard ([#632](https://github.com/Unique-AG/connectors/issues/632)) ([0b90d73](https://github.com/Unique-AG/connectors/commit/0b90d7385fe7227003c9d608f513386bed566d3a))

## [1.0.1](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@1.0.0...outlook-semantic-mcp@1.0.1) (2026-06-09)


### Bug Fixes

* **outlook-semantic-mcp:** fortify draft_email tool description for reply use case ([#625](https://github.com/Unique-AG/connectors/issues/625)) ([52d97ff](https://github.com/Unique-AG/connectors/commit/52d97ff8eb40a68492d3eed1170717c3864a12b2))

## [1.0.0](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@0.4.11...outlook-semantic-mcp@1.0.0) (2026-06-08)


### Features

* **charts,outlook-semantic-mcp,sharepoint-connector,teams-mcp:** add admin consent redirect uris ([#577](https://github.com/Unique-AG/connectors/issues/577)) ([3e36a6d](https://github.com/Unique-AG/connectors/commit/3e36a6deea5e620b6e5316a7f3df0dd4fd5c74b3))
* **outlook-semantic-mcp:** add scripts for testing live catchup and email retrieval ([#610](https://github.com/Unique-AG/connectors/issues/610)) ([6702d23](https://github.com/Unique-AG/connectors/commit/6702d23a7ee536ec35171f64f35d3b49cd27b8f8))
* **outlook-semantic-mcp:** un-21004 ingest shared mailboxes ([#605](https://github.com/Unique-AG/connectors/issues/605)) ([c93adf3](https://github.com/Unique-AG/connectors/commit/c93adf301b94006b7543432ad1a4cf49d06aa75f))
* **outlook-semantic-mcp:** un-21028 add draft creation in shared mailboxes, add creating reply to email ([#604](https://github.com/Unique-AG/connectors/issues/604)) ([8eda155](https://github.com/Unique-AG/connectors/commit/8eda155fa6c00a9d3f39e87c04af045f581e8db8))
* **outlook-semantic-mcp:** un-21097 add support for folder search for ms graph mode ([#595](https://github.com/Unique-AG/connectors/issues/595)) ([56e337f](https://github.com/Unique-AG/connectors/commit/56e337f115a99512344d134af9d46f8609bed0ea))


### Bug Fixes

* **outlook-semantic-mcp,deps:** preserve formatting in draft emails (UN-20562) ([#573](https://github.com/Unique-AG/connectors/issues/573)) ([39b3858](https://github.com/Unique-AG/connectors/commit/39b38589cf62bcd91bd0efc647070f4b3ef1d99d))
* **outlook-semantic-mcp:** release 1.0.0 ([#622](https://github.com/Unique-AG/connectors/issues/622)) ([0674204](https://github.com/Unique-AG/connectors/commit/0674204bc9a5de9cc2dc47d98724d94871c7cf15))

## [0.4.11](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@0.4.10...outlook-semantic-mcp@0.4.11) (2026-05-22)


### Bug Fixes

* **outlook-semantic-mcp:** handle MailboxInfoStale as no-access in delegated access flows ([#571](https://github.com/Unique-AG/connectors/issues/571)) ([6ba4f6d](https://github.com/Unique-AG/connectors/commit/6ba4f6d429b3020d2b4ffeeba3083c4d81f449e4))

## [0.4.10](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@0.4.9...outlook-semantic-mcp@0.4.10) (2026-05-21)


### Bug Fixes

* **outlook-semantic-mcp,deps:** bug bash improvements and bug fixes ([#569](https://github.com/Unique-AG/connectors/issues/569)) ([8855ffb](https://github.com/Unique-AG/connectors/commit/8855ffba8fa865fabd789dd198366104bd88072c))

## [0.4.9](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@0.4.8...outlook-semantic-mcp@0.4.9) (2026-05-20)


### Bug Fixes

* **outlook-semantic-mcp:** load users from the same tenant ([#566](https://github.com/Unique-AG/connectors/issues/566)) ([bd848a1](https://github.com/Unique-AG/connectors/commit/bd848a12dcd32b5411da9e88497f295c289b9385))

## [0.4.8](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@0.4.7...outlook-semantic-mcp@0.4.8) (2026-05-20)


### Features

* **outlook-semantic-mcp:** un-20852 add support for shared mailboxes for microsoft graph backend ([#561](https://github.com/Unique-AG/connectors/issues/561)) ([e322231](https://github.com/Unique-AG/connectors/commit/e322231a92c55dca5abd3d56039c7899eca9e322))


### Bug Fixes

* **outlook-semantic-mcp:** update grafana dashboard, preselect data source and job ([#549](https://github.com/Unique-AG/connectors/issues/549)) ([56ebf4f](https://github.com/Unique-AG/connectors/commit/56ebf4fef2078c77e4fa7e5ba45f5c52ab76b577))

## [0.4.7](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@0.4.6...outlook-semantic-mcp@0.4.7) (2026-05-18)


### Bug Fixes

* **outlook-semantic-mcp:** ensure kql queries are sanitized properly, fallback to body if unique body is empty for forwarded emails. ([#557](https://github.com/Unique-AG/connectors/issues/557)) ([9d394af](https://github.com/Unique-AG/connectors/commit/9d394af790342d708a37ddb799d8dddd93db2534))

## [0.4.6](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@0.4.5...outlook-semantic-mcp@0.4.6) (2026-05-15)


### Bug Fixes

* **outlook-semantic-mcp:** list mailboxes for delegated access allowed only on folders  ([#547](https://github.com/Unique-AG/connectors/issues/547)) ([9a0ab75](https://github.com/Unique-AG/connectors/commit/9a0ab752ce3ded00b3abbafd4b20e7ce9323948d))

## [0.4.5](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@0.4.4...outlook-semantic-mcp@0.4.5) (2026-05-14)


### Features

* **outlook-semantic-mcp,instrumentation,unique-api,deps:** un-19378, un-20248 add health endpoint, add more metrics, update logs and fix small mcp config issues ([#541](https://github.com/Unique-AG/connectors/issues/541)) ([052fcbc](https://github.com/Unique-AG/connectors/commit/052fcbcd918be0350fa4b6ccf8fdc5960b5e15ce))


### Bug Fixes

* **outlook-semantic-mcp:** un-20047 add missing icons ([#544](https://github.com/Unique-AG/connectors/issues/544)) ([4d40342](https://github.com/Unique-AG/connectors/commit/4d4034289a65da9d7c3d8b6b56e7bad07f3a09f9))

## [0.4.4](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@0.4.3...outlook-semantic-mcp@0.4.4) (2026-05-13)


### Bug Fixes

* **outlook-semantic-mcp:** update headers for downloading attachments ([#538](https://github.com/Unique-AG/connectors/issues/538)) ([f821c50](https://github.com/Unique-AG/connectors/commit/f821c508e47e4e28733340aa88eb2d9757f7916c))

## [0.4.3](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@0.4.2...outlook-semantic-mcp@0.4.3) (2026-05-11)


### Bug Fixes

* **deps,outlook-semantic-mcp:** argo sync ([#529](https://github.com/Unique-AG/connectors/issues/529)) ([8cb6650](https://github.com/Unique-AG/connectors/commit/8cb66500cb1a06e20ecc9dec8dfae097c7125f1f))

## [0.4.2](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@0.4.1...outlook-semantic-mcp@0.4.2) (2026-05-08)


### Bug Fixes

* **outlook-semantic-mcp:** un-20441 Make long running traces smaller ([#522](https://github.com/Unique-AG/connectors/issues/522)) ([84f39b8](https://github.com/Unique-AG/connectors/commit/84f39b85d6f22428d0be43a1f22346f7f1876901))

## [0.4.1](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@0.4.0...outlook-semantic-mcp@0.4.1) (2026-05-07)


### Bug Fixes

* **outlook-semantic-mcp:** update limits for next round of tests ([#520](https://github.com/Unique-AG/connectors/issues/520)) ([ff37af5](https://github.com/Unique-AG/connectors/commit/ff37af585ebd21942c9a93137f2b2bd108a0d0bc))

## [0.4.0](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@0.3.3...outlook-semantic-mcp@0.4.0) (2026-05-07)


### ⚠ BREAKING CHANGES

* **outlook-semantic-mcp,unique-api:** search_emails input schema replaced — single SearchEmailsInputSchema is now SearchEmailsUnifiedInputSchema requiring both uniqueSemanticSearchQueries and msGraphKeywordSearchQueries arrays. Output fields id and emailId replaced by uniqueContentId, msGraphMessageId, and backend; syncWarning no longer carries search context (moved to new searchNotes field).

### Features

* **outlook-semantic-mcp,unique-api:** un-19085 delegated access discovery ([#495](https://github.com/Unique-AG/connectors/issues/495)) ([209bff3](https://github.com/Unique-AG/connectors/commit/209bff3a129e85414a3df427f65e79830fde80d0))

## [0.3.3](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@0.3.2...outlook-semantic-mcp@0.3.3) (2026-05-06)


### Bug Fixes

* **outlook-semantic-mcp:** fixes un-20441 runaway trace causing tempo OOM in QA ([#513](https://github.com/Unique-AG/connectors/issues/513)) ([5ba4a3f](https://github.com/Unique-AG/connectors/commit/5ba4a3f1fe16494c44a4fc755e0b93a4e0ae8ef2))

## [0.3.2](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@0.3.1...outlook-semantic-mcp@0.3.2) (2026-04-30)


### Features

* **outlook-semantic-mcp:** un-19787 implement search powered by ms graph ([#492](https://github.com/Unique-AG/connectors/issues/492)) ([c7c630f](https://github.com/Unique-AG/connectors/commit/c7c630f5b5aede312ddfe0c227577a099f0f5aee))


### Bug Fixes

* **outlook-mcp,outlook-semantic-mcp:** reduce metrics cardinality by sanitizing endpoint IDs ([#497](https://github.com/Unique-AG/connectors/issues/497)) ([38ee132](https://github.com/Unique-AG/connectors/commit/38ee1327439d030fdccd42713bf63d76a9653e09))

## [0.3.1](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@0.3.0...outlook-semantic-mcp@0.3.1) (2026-04-24)


### Features

* **outlook-semantic-mcp,unique-api:** add tools to test search recall ([#489](https://github.com/Unique-AG/connectors/issues/489)) ([576d54c](https://github.com/Unique-AG/connectors/commit/576d54cec4356c89b3754f00ae168d8bab694d37))


### Bug Fixes

* **deps:** upgrade nestjs-otel to v8 to resolve systeminformation CVEs ([#471](https://github.com/Unique-AG/connectors/issues/471)) ([ec584a9](https://github.com/Unique-AG/connectors/commit/ec584a95427b3a9989387c548d654c8b4fbbd775))
* **outlook-semantic-mcp,unique-api:** remove hacky way to pass permissions ([#332](https://github.com/Unique-AG/connectors/issues/332)) ([65c0da3](https://github.com/Unique-AG/connectors/commit/65c0da33ac27dc50e89724a20bb96e0ca7c55166))
* **outlook-semantic-mcp,unique-api:** un-19456 fix delete inbox and reconnect inbox race condition ([#486](https://github.com/Unique-AG/connectors/issues/486)) ([38fe724](https://github.com/Unique-AG/connectors/commit/38fe72441c1d49c628566000d9292fd8e158c49e))

## [0.3.0](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@0.2.18...outlook-semantic-mcp@0.3.0) (2026-04-14)


### ⚠ BREAKING CHANGES

* **outlook-semantic-mcp,unique-api:** Replace ignoredBefore date with retention window in days

### Features

* **outlook-semantic-mcp,unique-api:** Implement content expiration ([#434](https://github.com/Unique-AG/connectors/issues/434)) ([9df76f6](https://github.com/Unique-AG/connectors/commit/9df76f6f01e69391d12157fb7063edb1e7280bcc))


### Bug Fixes

* **deps:** enable stripLeadingPaths in SWC builder for all services ([#458](https://github.com/Unique-AG/connectors/issues/458)) ([caa3abc](https://github.com/Unique-AG/connectors/commit/caa3abc26b9aea44dede0ce89101df64b3f97b77))
* **deps:** resolve Dependabot security alerts for multiple transitive dependencies ([#449](https://github.com/Unique-AG/connectors/issues/449)) ([c800b51](https://github.com/Unique-AG/connectors/commit/c800b51439145282cababd491a6fba1a84a748a9))
* **outlook-semantic-mcp:** fix search emails tool formatting ([#453](https://github.com/Unique-AG/connectors/issues/453)) ([fca7ac4](https://github.com/Unique-AG/connectors/commit/fca7ac474d1216c8be20b7fd3ae8dde8978383ea))

## [0.2.18](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@0.2.17...outlook-semantic-mcp@0.2.18) (2026-04-07)


### Bug Fixes

* **deps:** resolve Dependabot security alerts for undici, path-to-regexp, orval, minimatch, and brace-expansion ([#432](https://github.com/Unique-AG/connectors/issues/432)) ([5cd9c0f](https://github.com/Unique-AG/connectors/commit/5cd9c0fdc3230de591b28574fccabb7df2cd2cce))
* **deps:** resolve Dependabot security alerts related to jsonwebtoken, js-yaml and @nestjs/ libraries ([#446](https://github.com/Unique-AG/connectors/issues/446)) ([44835ec](https://github.com/Unique-AG/connectors/commit/44835ec851589e2288fd2e1551ca22edb148190e))
* **outlook-semantic-mcp:** fix progress and synchronize missing system directories ([#433](https://github.com/Unique-AG/connectors/issues/433)) ([4416738](https://github.com/Unique-AG/connectors/commit/4416738c2c16d0bafac0390575b37460f2188d07))

## [0.2.17](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@0.2.16...outlook-semantic-mcp@0.2.17) (2026-04-03)


### Features

* **outlook-semantic-mcp:** refactor live catch-up recovery, tune prefetch count ([#406](https://github.com/Unique-AG/connectors/issues/406)) ([358aeef](https://github.com/Unique-AG/connectors/commit/358aeef141cb6f18f8dc87a15e855dff483a15b1))


### Bug Fixes

* **outlook-semantic-mcp:** live-catchup improvements and search improvements UN-18240 ([#417](https://github.com/Unique-AG/connectors/issues/417)) ([88143fe](https://github.com/Unique-AG/connectors/commit/88143fe5d8182629d000b5eaca32cd3a0c3a904d))
* **outlook-semantic-mcp:** UN-17418  check why we need content length up front ([#408](https://github.com/Unique-AG/connectors/issues/408)) ([56d5bd5](https://github.com/Unique-AG/connectors/commit/56d5bd58d6d84e4eab5ca9942892eecaf8d28b3e))

## [0.2.16](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@0.2.15...outlook-semantic-mcp@0.2.16) (2026-03-25)


### Bug Fixes

* **outlook-semantic-mcp,main:** cleanup helm templates, expose all configurable vars ([#387](https://github.com/Unique-AG/connectors/issues/387)) ([d6d5a98](https://github.com/Unique-AG/connectors/commit/d6d5a9873d703856ae510a38d7def755212b9841))
* **outlook-semantic-mcp:** renamed inbox_configuration to inbox_configurations table ([#388](https://github.com/Unique-AG/connectors/issues/388)) ([97868f1](https://github.com/Unique-AG/connectors/commit/97868f1cfe49ae4c0cb2f631f8c0cf901a121abc))

## [0.2.15](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@0.2.14...outlook-semantic-mcp@0.2.15) (2026-03-23)


### Bug Fixes

* **outlook-semantic-mcp,unique-api:** change expected attachment uri ([#392](https://github.com/Unique-AG/connectors/issues/392)) ([83a8db7](https://github.com/Unique-AG/connectors/commit/83a8db78c857bb351c76bd9b1348f304a2c43667))

## [0.2.14](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@0.2.13...outlook-semantic-mcp@0.2.14) (2026-03-20)


### Features

* **outlook-semantic-mcp,unique-api:** replace base64 attachments with content ID-based attachments ([#380](https://github.com/Unique-AG/connectors/issues/380)) ([329cea1](https://github.com/Unique-AG/connectors/commit/329cea13ceb23e6fd428f9be8bbf743d9e6c2a0b))

## [0.2.13](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@0.2.12...outlook-semantic-mcp@0.2.13) (2026-03-20)


### Bug Fixes

* **outlook-semantic-mcp:** email sync total + add user email to sync progress ([#384](https://github.com/Unique-AG/connectors/issues/384)) ([b418066](https://github.com/Unique-AG/connectors/commit/b418066f43584020d25a6df6f6ece259901ec3ed))

## [0.2.12](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@0.2.11...outlook-semantic-mcp@0.2.12) (2026-03-20)


### Features

* **outlook-semantic-mcp,deps:** improve full sync to not overwhelm ingestion, to allow users to sync in parallel ([#382](https://github.com/Unique-AG/connectors/issues/382)) ([2f2466e](https://github.com/Unique-AG/connectors/commit/2f2466ec7b665e21cc91470576daa62e2af32f6d))

## [0.2.11](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@0.2.10...outlook-semantic-mcp@0.2.11) (2026-03-18)


### Features

* **outlook-semantic-mcp:** add lookup_contacts tool ([#377](https://github.com/Unique-AG/connectors/issues/377)) ([5aafbc6](https://github.com/Unique-AG/connectors/commit/5aafbc68b6545aaba32b9ce62343e6123cc1bc93))


### Bug Fixes

* **outlook-semantic-mcp:** implemented UN-16563 tools audit ([#375](https://github.com/Unique-AG/connectors/issues/375)) ([d42c3bb](https://github.com/Unique-AG/connectors/commit/d42c3bbd7bbf60b21b090ad72075a1b0615062ca))

## [0.2.10](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@0.2.9...outlook-semantic-mcp@0.2.10) (2026-03-16)


### Bug Fixes

* **outlook-semantic-mcp,unique-api:** split sync into full sync and live catch-up with resume and buffering ([#360](https://github.com/Unique-AG/connectors/issues/360)) ([c6ee0bb](https://github.com/Unique-AG/connectors/commit/c6ee0bb4f9c1ba986f827ae6b4fa663f7c4b9ab7))

## [0.2.9](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@0.2.8...outlook-semantic-mcp@0.2.9) (2026-03-12)


### Bug Fixes

* **outlook-semantic-mcp:** address bugbot comment regarding parameter labels ([#351](https://github.com/Unique-AG/connectors/issues/351)) ([e7e91ca](https://github.com/Unique-AG/connectors/commit/e7e91ca1523fd008935d2a7dd3ced941d2f22cf1))

## [0.2.8](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@0.2.7...outlook-semantic-mcp@0.2.8) (2026-03-12)


### Features

* **outlook-semantic-mcp,unique-api,deps,mcp-server-module,aes-gcm-encryption:** add support for inbox filtering, add inbox sync progress ([#343](https://github.com/Unique-AG/connectors/issues/343)) ([0591a3a](https://github.com/Unique-AG/connectors/commit/0591a3a7ec7afff5847964482eb132d7c94d57b1))


### Bug Fixes

* **outlook-semantic-mcp:** fix equals operator, describe search fields better for the llm ([#349](https://github.com/Unique-AG/connectors/issues/349)) ([29702ce](https://github.com/Unique-AG/connectors/commit/29702ce5a485ecb8d09c2c2d8ea45cb87f4f24e6))

## [0.2.7](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@0.2.6...outlook-semantic-mcp@0.2.7) (2026-03-06)


### Features

* **confluence-connector,unique-api,utils,deps:** implement ingestion pipeline ([#305](https://github.com/Unique-AG/connectors/issues/305)) ([7d2c64c](https://github.com/Unique-AG/connectors/commit/7d2c64c1f4248e06a822a7d827715c4ae001eeec))

## [0.2.6](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@0.2.5...outlook-semantic-mcp@0.2.6) (2026-03-06)


### Bug Fixes

* **outlook-semantic-mcp:** Cleanup logging, add email to logs using smeared ([#331](https://github.com/Unique-AG/connectors/issues/331)) ([6ce957d](https://github.com/Unique-AG/connectors/commit/6ce957dd83b0611445efdf44d3529d7f7afacdf8))

## [0.2.5](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@0.2.4...outlook-semantic-mcp@0.2.5) (2026-03-05)


### Bug Fixes

* **outlook-semantic-mcp,unique-api:** update headers passing and root scope creation ([#329](https://github.com/Unique-AG/connectors/issues/329)) ([00bdb1a](https://github.com/Unique-AG/connectors/commit/00bdb1a7c855b6f6e219528ce3ef0c5d4ab09e1f))

## [0.2.4](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@0.2.3...outlook-semantic-mcp@0.2.4) (2026-03-04)


### Bug Fixes

* **outlook-semantic-mcp:** remove buffered logs ([#326](https://github.com/Unique-AG/connectors/issues/326)) ([596ca58](https://github.com/Unique-AG/connectors/commit/596ca581e14506e4f8fcf6df18eb089ca2a164c3))

## [0.2.3](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@0.2.2...outlook-semantic-mcp@0.2.3) (2026-03-04)


### Bug Fixes

* **outlook-semantic-mcp:** Fix directory structure naming ([#322](https://github.com/Unique-AG/connectors/issues/322)) ([ca5a92d](https://github.com/Unique-AG/connectors/commit/ca5a92da75b104a7058b4fc305452d0f0b929b78))
* **outlook-semantic-mcp:** remove network policy since monorepo will configure it ([#325](https://github.com/Unique-AG/connectors/issues/325)) ([0b1148b](https://github.com/Unique-AG/connectors/commit/0b1148b0cdd1ea9e69281cb72ce1c4f2610f78ad))

## [0.2.2](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@0.2.1...outlook-semantic-mcp@0.2.2) (2026-03-03)


### Bug Fixes

* **outlook-semantic-mcp:** fix env vars in charts ([#319](https://github.com/Unique-AG/connectors/issues/319)) ([1a60d91](https://github.com/Unique-AG/connectors/commit/1a60d91a50f5d72efad1fe52a4e6bfd5b70c9700))

## [0.2.1](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@0.2.0...outlook-semantic-mcp@0.2.1) (2026-03-03)


### Bug Fixes

* **deps:** Declare all dependencies for docker build ([#317](https://github.com/Unique-AG/connectors/issues/317)) ([daa0f45](https://github.com/Unique-AG/connectors/commit/daa0f45efe26e6fd8335af88ecd8094556a1e100))

## [0.2.0](https://github.com/Unique-AG/connectors/compare/outlook-semantic-mcp@0.1.0...outlook-semantic-mcp@0.2.0) (2026-03-02)


### ⚠ BREAKING CHANGES

* **sharepoint-connector,outlook-mcp,factset-mcp:** all git tags no longer include the version 'v'. In a future version, all releases will also not include the v anymore.

### Features

* **outlook-semantic-mcp,ci,main:** UN-16559 set up outlook mcp deployment infrastructure ([#310](https://github.com/Unique-AG/connectors/issues/310)) ([8ea02e1](https://github.com/Unique-AG/connectors/commit/8ea02e1051a02f8826e84bc818d16aebb5d5490b))
* **outlook-semantic-mcp,unique-api,utils:** Implement MCP tools for email search, folder management, and draft creation ([#299](https://github.com/Unique-AG/connectors/issues/299)) ([c84ce92](https://github.com/Unique-AG/connectors/commit/c84ce92cdeb7a62c222ea05bab4deddd5d970081))
* **outlook-semantic-mcp,unique-api:** Fix mail ingestion, handle unknown parent directory, fix lifecycle notification ([#289](https://github.com/Unique-AG/connectors/issues/289)) ([9475591](https://github.com/Unique-AG/connectors/commit/9475591bff0d988cd2076227d5bac012b3f294ad))
* **outlook-semantic-mcp:** base setup for MCP server and outlook email monitoring ([#261](https://github.com/Unique-AG/connectors/issues/261)) ([18e1305](https://github.com/Unique-AG/connectors/commit/18e1305ec93af40d9dd19036203a508f75c768d9))
* **sharepoint-connector,outlook-mcp,factset-mcp:** remove v in tags ([#168](https://github.com/Unique-AG/connectors/issues/168)) ([2f56700](https://github.com/Unique-AG/connectors/commit/2f5670000c968d8bf0e0051eeb47766f586c84cc))
* **unique-api,utils,outlook-semantic-mcp,main:** implement initial mail ingestion and shared libraries ([#286](https://github.com/Unique-AG/connectors/issues/286)) ([b287021](https://github.com/Unique-AG/connectors/commit/b287021246c7f184a1c974734f949f2b7a08e54d))

## Changelog
