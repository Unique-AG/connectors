# Morningstar MCP

Serves Morningstar's MCP tools to MCP clients that cannot set a custom header. Morningstar's MCP
server (`https://mcp.morningstar.com/mcp`) takes only an `Authorization: Bearer` token, which a
user gets by sending their Morningstar username and password to `POST /token/oauth`, and which
lasts 60 minutes. This MCP is the OAuth server the client signs in to instead: the user enters
their Morningstar username and password once on its sign-in page, and every call it proxies
carries that user's own Morningstar token. It passes on Morningstar's tools, resources,
resource templates and prompts. The lists of them are cached for five minutes and shared by
every user; each call, read and prompt carries only its caller's token. Resource subscriptions
and change notifications are not passed on, since each request opens a session of its own.

[`ARCHITECTURE.md`](ARCHITECTURE.md) shows the sign-in and request flows in diagrams, and what
to be careful about when you change or deploy it.

## Sign-in

The sign-in page names the client and the host its access goes to, swaps the username and
password for a token, then opens a session on Morningstar's MCP server with it, since MCP access
is turned on per account. An account without it is told to ask its Morningstar account rep. A
username with a colon is refused, since Morningstar's sign-in would read part of the password
as the username.

Failed sign-ins are counted per username: after `MCP_AUTH_MAX_FAILED_SIGN_INS` in
`MCP_AUTH_FAILED_SIGN_IN_WINDOW_MINUTES`, the username is refused for the rest of the window. An
attempt Morningstar never answered, timed out on or answered with a 5xx or 429 does not count;
any other answer does.

`MCP_AUTH_STORE_PASSWORD` decides what is kept:

| | `false` (default) | `true` |
|---|---|---|
| Kept, encrypted | Username and the Morningstar token | Username, password and the Morningstar token |
| Our access token | Ends a minute before Morningstar's token, no refresh token | 15 minutes, with a refresh token |
| After an hour | The client's next call gets a 401 and the user signs in again | A new Morningstar token is fetched with the kept password |

Usernames are found by a keyed hash, so the database holds no readable username, password or
token. A password Morningstar stops taking, such as after a change, signs the user out, whether
a tool call or a refresh finds it: the tool call says to sign in again, a refresh fails with
`invalid_grant`, and the client's next request gets the 401 that makes it sign in again. A
token Morningstar's MCP server refuses before it ends is replaced with one fetched with the kept
password, and the call is retried once; without a kept password, or when Morningstar refuses
the new token too, as for an account whose MCP access was turned off, the user is signed out.

Refresh tokens rotate, and one used twice revokes its whole family, as does an authorization
code used twice. A client revokes its tokens at `/revoke`, with or without a `client_secret`.

A purge runs at startup and every five minutes, and the server does not serve until the first
one succeeds. It deletes what is kept for a user once no token
or authorization code of theirs is still live, and signs out, deleting what is kept for them,
every user whose sign-in another encryption key sealed. With `MCP_AUTH_STORE_PASSWORD=false` it
also signs out every user whose password was kept while it was `true`, and refresh tokens issued
then are refused, so no kept password is used again. It deletes a client registration that never
got a token within an hour, or got none for `MCP_AUTH_REFRESH_TOKEN_DAYS`.

Client registration is open, so a client may only register callbacks on loopback, on the
callback hosts of the hosted MCP clients (`mcp/auth/redirects.py`), or on a host the deployment
adds. Without that, anyone could send a user to this sign-in page and receive their
code. Add the callback host of the deployment's own chat, such as MCP Hub's, with
`MCP_AUTH_EXTRA_REDIRECT_HOSTS`, or its registration fails with `invalid_redirect_uri`. List an
international host name in its punycode form, `xn--...`. The allowlist is checked again whenever
a code would be sent: a host taken off it receives no more codes, even for a client that
registered before. A registration holds 1 to 10 redirect URIs and at most 16 KiB of metadata,
and an authorization's `state` at most 2048 characters.

## Sessions

By default the server keeps no session, so any replica serves any request. Without one it cannot
ask the client anything during a call: when Morningstar's MCP server asks the user for input
(elicitation), the tool call fails with an error. `MCP_STATEFUL_HTTP=true` keeps a session per
client, and passes the question to the user and their answer back. A session belongs to the
user who opened it; another user's token with its id gets a 404. It lives in the pod's memory,
so run one replica, which the chart enforces, and a restart ends it: the client starts a new
one. MCP Hub ends a tool call after 30 seconds, which includes the time the user takes to answer.

## Settings

| Variable | Default | |
|---|---|---|
| `MCP_AUTH_ENCRYPTION_KEY` | required | Fernet key that encrypts what is kept. A new key signs everyone out |
| `MCP_AUTH_STORE_PASSWORD` | `false` | See above |
| `MCP_AUTH_EXTRA_REDIRECT_HOSTS` | none | Comma-separated callback hosts added to the allowlist, such as the deployment's chat host |
| `MCP_AUTH_ALLOWED_REDIRECT_HOSTS` | the hosted clients' callback hosts | Comma-separated. Replaces the whole default list. An empty value keeps it |
| `MCP_AUTH_ALLOWED_REDIRECT_SCHEMES` | `cursor` | Comma-separated private-use callback schemes. An empty value keeps the default |
| `UPSTREAM_API_URL` | `https://www.emea-api.morningstar.com` | Morningstar's API host for the region: `https://www.us-api.morningstar.com` (Americas), `https://www.apac-api.morningstar.com` (APAC) |
| `UPSTREAM_MCP_URL` | `https://mcp.morningstar.com/mcp` | Morningstar's MCP server |
| `MCP_BASE_URL` | `http://HOST:PORT` | The public origin users sign in at |
| `MCP_STATEFUL_HTTP` | `false` | See "Sessions" below. The chart's `mcpConfig.server.stateful` |
| `DATABASE_URL` | required | Postgres |

`.env.example` lists the rest, all shared with every MCP in this repo.

A deployment sets these through the chart's `mcpConfig`, not as raw env vars:
`mcpConfig.server.baseUrl` is required, `mcpConfig.auth.extraRedirectHosts` takes the chat host,
and `mcpConfig.auth.encryptionKey` names the Secret the key is read from,
`morningstar-mcp-encryption-key` with key `MCP_AUTH_ENCRYPTION_KEY` by default.
`values.yaml` documents every field.

## Delivering the encryption key

A new key makes every stored sign-in unreadable, so every user signs in again, and nothing else
breaks. The key can come from either of these:

- **An External Secrets generator**, created once in the cluster. ESO's `Password` generator
  makes 43 random letters and digits, which are URL-safe base64 already, and the ExternalSecret's
  template pads them into the 32-byte key Fernet reads, about 127 random bits for each of its
  signing and encryption halves:

  ```yaml
  apiVersion: generators.external-secrets.io/v1alpha1
  kind: Password
  metadata:
    name: morningstar-mcp-encryption-key
  spec:
    length: 43
    symbols: 0
    allowRepeat: true
    secretKeys: [MCP_AUTH_ENCRYPTION_KEY_RAW]
  ---
  apiVersion: external-secrets.io/v1
  kind: ExternalSecret
  metadata:
    name: morningstar-mcp-encryption-key
  spec:
    refreshPolicy: CreatedOnce
    target:
      name: morningstar-mcp-encryption-key
      template:
        engineVersion: v2
        data:
          MCP_AUTH_ENCRYPTION_KEY: '{{ .MCP_AUTH_ENCRYPTION_KEY_RAW }}='
    dataFrom:
      - sourceRef:
          generatorRef:
            apiVersion: generators.external-secrets.io/v1alpha1
            kind: Password
            name: morningstar-mcp-encryption-key
  ```

- **The Terraform module** `deploy/terraform/azure/morningstar-mcp-secrets`, which generates the
  key once and writes it to the sensitive Key Vault as `morningstar-mcp-encryption-key`, for a
  deployment that keeps its generated secrets there. Map it in the overlay's ExternalSecret to
  the Secret `mcpConfig.auth.encryptionKey` names.

## Run locally

```bash
cp .env.example .env   # set MCP_AUTH_ENCRYPTION_KEY and DATABASE_URL
uv sync
uv run alembic upgrade head
uv run morningstar-mcp
```

Then add `http://127.0.0.1:9545/mcp` to an MCP client and sign in with a Morningstar account
that has MCP access.

## Not yet checked against Morningstar

Morningstar does not document the body of its token response. The client reads an OAuth
`{"access_token": ...}` JSON body or the token as plain text, and refuses anything else. Confirm
it, and the 401 or 403 its MCP server sends an account without MCP access, with a real account.
