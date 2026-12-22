import { constants, createHash, createPublicKey, generateKeyPairSync, verify } from 'node:crypto';
import { setTimeout as sleep } from 'node:timers/promises';
import { ServiceUnavailableException, UnauthorizedException } from '@nestjs/common';
import { serializeError } from 'serialize-error-cjs';
import { beforeEach, describe, expect, it, type Mock, vi } from 'vitest';
import {
  createFakeIdentityProvider,
  createMockModuleConfig,
  createMockOAuthProvider,
  FAKE_AUTHORIZATION_ENDPOINT,
  FAKE_ISSUER,
  FAKE_TOKEN_ENDPOINT,
  mockProviderProfile,
} from '../__mocks__';
import type { OAuthProviderConfig } from '../interfaces/oauth-provider.interface';
import {
  type McpOAuthModuleOptions,
  mcpOAuthModuleOptionsSchema,
  type UpstreamFetch,
} from '../mcp-oauth.module-definition';
import { UpstreamOAuthService } from './upstream-oauth.service';

vi.mock('node:timers/promises', () => ({ setTimeout: vi.fn(async () => undefined) }));

const CALLBACK_URL = 'http://localhost:3000/auth/callback';

function createService(
  provider: Partial<OAuthProviderConfig> = {},
  overrides: Partial<McpOAuthModuleOptions> = {},
) {
  const idp = createFakeIdentityProvider();
  const fetch = vi.fn(idp.fetch);
  const options = mcpOAuthModuleOptionsSchema.parse({
    ...createMockModuleConfig(),
    provider: createMockOAuthProvider({ fetch, ...provider }),
    ...overrides,
  });
  return { service: new UpstreamOAuthService(options), fetch, idp };
}

/** Everything the service logged and threw, as the log pipeline would serialize it. */
function loggedAndThrown(service: UpstreamOAuthService, thrown: unknown): string {
  // biome-ignore lint/suspicious/noExplicitAny: Read the mocked logger the service logs to
  const logger = (service as any).logger as Record<'error' | 'warn', Mock>;
  return JSON.stringify([
    logger.error.mock.calls,
    logger.warn.mock.calls,
    serializeError(thrown as Error),
  ]);
}

function logged(service: UpstreamOAuthService, level: 'log' | 'warn' | 'error'): unknown[] {
  // biome-ignore lint/suspicious/noExplicitAny: Read the mocked logger the service logs to
  return ((service as any).logger[level] as Mock).mock.calls.map(([entry]) => entry);
}

function discoveryResponse(status: number): Response {
  return new Response(null, { status });
}

const { privateKey: certificateKey, publicKey: certificatePublicKey } = generateKeyPairSync('rsa', {
  modulusLength: 2048,
});
const SHA256_THUMBPRINT = createHash('sha256').update('certificate').digest('hex');
const SHA1_THUMBPRINT = createHash('sha1').update('certificate').digest('hex');

function decodeJwt(jwt: string) {
  const [header = '', payload = '', signature = ''] = jwt.split('.');
  const decode = (part: string) => JSON.parse(Buffer.from(part, 'base64url').toString('utf-8'));
  return {
    header: decode(header),
    payload: decode(payload),
    signedBy: (key: typeof certificatePublicKey, padding = constants.RSA_PKCS1_PSS_PADDING) =>
      verify(
        'sha256',
        Buffer.from(`${header}.${payload}`),
        { key, padding, saltLength: constants.RSA_PSS_SALTLEN_DIGEST },
        Buffer.from(signature, 'base64url'),
      ),
  };
}

/** Answers the token request with `response` and passes everything else to the fake provider. */
function answerTokenRequest(
  fetch: Mock<UpstreamFetch>,
  idpFetch: UpstreamFetch,
  response: () => Response | Promise<Response>,
) {
  fetch.mockImplementation(async (url, options) =>
    url === FAKE_TOKEN_ENDPOINT ? response() : idpFetch(url, options),
  );
}

function unauthorized(message: string) {
  return { constructor: UnauthorizedException, message };
}

function callback(query: Record<string, string>): URL {
  const url = new URL(CALLBACK_URL);
  url.search = new URLSearchParams(query).toString();
  return url;
}

describe('UpstreamOAuthService', () => {
  describe('onApplicationBootstrap', () => {
    beforeEach(() => {
      vi.mocked(sleep).mockClear();
    });

    it('discovers the provider once and keeps the result for sign-in', async () => {
      const { service, fetch } = createService();

      await service.onApplicationBootstrap();
      await service.authorizationUrl('first');

      expect(fetch).toHaveBeenCalledTimes(1);
      expect(fetch).toHaveBeenCalledWith(
        `${FAKE_ISSUER}/.well-known/openid-configuration`,
        expect.anything(),
      );
      expect(logged(service, 'log')).toEqual([
        { msg: 'Discovered the sign-in provider', host: 'idp.example', attempt: 1 },
      ]);
    });

    it.each([400, 404])('stops the server when discovery answers %i', async (status) => {
      const { service, fetch } = createService();
      fetch.mockResolvedValue(discoveryResponse(status));

      await expect(service.onApplicationBootstrap()).rejects.toThrow(
        'The sign-in provider at idp.example rejected OpenID Connect discovery',
      );
      expect(fetch).toHaveBeenCalledTimes(1);
      expect(sleep).not.toHaveBeenCalled();
      expect(logged(service, 'error')).toEqual([
        expect.objectContaining({
          msg: expect.stringContaining('Stopping the server'),
          host: 'idp.example',
          attempt: 1,
          error: expect.objectContaining({ code: 'OAUTH_RESPONSE_IS_NOT_CONFORM', status }),
        }),
      ]);
    });

    it('stops the server when the discovery document names another issuer', async () => {
      const { service, fetch } = createService();
      fetch.mockResolvedValue(
        Response.json({
          issuer: 'https://other.example',
          token_endpoint: 'https://other.example/t',
        }),
      );

      await expect(service.onApplicationBootstrap()).rejects.toThrow(
        'rejected OpenID Connect discovery',
      );
      expect(fetch).toHaveBeenCalledTimes(1);
    });

    it.each([
      ['no authorization endpoint', { token_endpoint: FAKE_TOKEN_ENDPOINT }],
      ['no token endpoint', { authorization_endpoint: FAKE_AUTHORIZATION_ENDPOINT }],
      [
        'an authorization endpoint that is not a URL',
        { authorization_endpoint: 'not a url', token_endpoint: FAKE_TOKEN_ENDPOINT },
      ],
      [
        'a token endpoint that is not HTTPS',
        {
          authorization_endpoint: FAKE_AUTHORIZATION_ENDPOINT,
          token_endpoint: 'http://idp.example/token',
        },
      ],
    ])('stops the server when the discovery document has %s', async (_, endpoints) => {
      const { service, fetch } = createService();
      fetch.mockResolvedValue(Response.json({ issuer: FAKE_ISSUER, ...endpoints }));

      await expect(service.onApplicationBootstrap()).rejects.toThrow(
        'rejected OpenID Connect discovery',
      );
      expect(fetch).toHaveBeenCalledTimes(1);
      expect(logged(service, 'error')).toEqual([
        expect.objectContaining({
          error: expect.objectContaining({
            message: 'The discovery document has no valid authorization or token endpoint',
          }),
        }),
      ]);
    });

    it('stops the server when the discovery document is not JSON', async () => {
      const { service, fetch } = createService();
      fetch.mockResolvedValue(new Response('<html>sign in</html>', { status: 200 }));

      await expect(service.onApplicationBootstrap()).rejects.toThrow(
        'rejected OpenID Connect discovery',
      );
      expect(fetch).toHaveBeenCalledTimes(1);
    });

    it('retries three times with backoff and starts anyway when the provider stays unreachable', async () => {
      const { service, fetch } = createService();
      fetch.mockRejectedValue(new TypeError('fetch failed'));

      await expect(service.onApplicationBootstrap()).resolves.toBeUndefined();

      expect(fetch).toHaveBeenCalledTimes(4);
      expect(vi.mocked(sleep).mock.calls.map(([delay]) => delay)).toEqual([2_000, 4_000, 8_000]);
      expect(logged(service, 'warn')).toEqual(
        [1, 2, 3].map((attempt) =>
          expect.objectContaining({
            msg: 'Could not reach the sign-in provider at boot. Retrying.',
            attempt,
            maxAttempts: 4,
          }),
        ),
      );
      expect(logged(service, 'error')).toEqual([
        expect.objectContaining({
          msg: expect.stringContaining('Starting anyway'),
          attempt: 4,
          error: expect.objectContaining({ name: 'TypeError', message: 'fetch failed' }),
        }),
      ]);
    });

    it('stops the server without logging the body when the discovery document is broken JSON', async () => {
      const { service, fetch } = createService();
      fetch.mockResolvedValue(
        new Response('{"issuer": secret-body-text}', {
          headers: { 'content-type': 'application/json' },
        }),
      );

      await expect(service.onApplicationBootstrap()).rejects.toThrow(
        'rejected OpenID Connect discovery',
      );
      expect(JSON.stringify(logged(service, 'error'))).not.toContain('secret');
    });

    it('retries when the connection drops while the discovery document downloads', async () => {
      const { service, fetch, idp } = createService();
      fetch.mockResolvedValueOnce(
        new Response(
          new ReadableStream({
            start(controller) {
              controller.enqueue(new TextEncoder().encode('{"issuer":'));
              controller.error(new TypeError('terminated'));
            },
          }),
          { headers: { 'content-type': 'application/json' } },
        ),
      );
      fetch.mockImplementation(idp.fetch);

      await service.onApplicationBootstrap();

      expect(fetch).toHaveBeenCalledTimes(2);
      expect(logged(service, 'warn')).toEqual([
        expect.objectContaining({ error: expect.objectContaining({ code: 'OAUTH_PARSE_ERROR' }) }),
      ]);
    });

    it.each([500, 503, 429])('retries when discovery answers %i', async (status) => {
      const { service, fetch, idp } = createService();
      fetch.mockResolvedValueOnce(discoveryResponse(status));
      fetch.mockImplementation(idp.fetch);

      await service.onApplicationBootstrap();

      expect(fetch).toHaveBeenCalledTimes(2);
      expect(logged(service, 'log')).toEqual([
        expect.objectContaining({ msg: 'Discovered the sign-in provider', attempt: 2 }),
      ]);
    });

    it('retries when discovery times out', async () => {
      const { service, fetch, idp } = createService();
      fetch.mockRejectedValueOnce(new DOMException('The operation timed out', 'TimeoutError'));
      fetch.mockImplementation(idp.fetch);

      await service.onApplicationBootstrap();

      expect(fetch).toHaveBeenCalledTimes(2);
      expect(logged(service, 'warn')).toEqual([
        expect.objectContaining({ error: expect.objectContaining({ code: 'OAUTH_TIMEOUT' }) }),
      ]);
    });

    it('discovers again at sign-in when the provider was unreachable at boot', async () => {
      const { service, fetch, idp } = createService();
      fetch.mockRejectedValue(new TypeError('fetch failed'));
      await service.onApplicationBootstrap();
      fetch.mockImplementation(idp.fetch);

      await expect(service.authorizationUrl('first')).resolves.toBeInstanceOf(URL);
      expect(fetch).toHaveBeenCalledTimes(5);
    });

    it('gives the token requests the regular timeout rather than the boot discovery timeout', async () => {
      const { service } = createService();

      await service.onApplicationBootstrap();

      // biome-ignore lint/suspicious/noExplicitAny: Read the cached configuration
      const configuration = await (service as any).configuration;
      expect(configuration.timeout).toBe(30);
    });
  });

  describe('authorizationUrl', () => {
    it('points at the discovered authorization endpoint with the sign-in parameters', async () => {
      const { service } = createService();

      const url = await service.authorizationUrl('provider-state');

      expect(`${url.origin}${url.pathname}`).toBe(FAKE_AUTHORIZATION_ENDPOINT);
      expect(Object.fromEntries(url.searchParams)).toEqual({
        client_id: 'test-server-client',
        response_type: 'code',
        redirect_uri: CALLBACK_URL,
        scope: 'openid offline_access',
        state: 'provider-state',
      });
    });

    it('discovers the provider once', async () => {
      const { service, fetch } = createService();

      await service.authorizationUrl('first');
      await service.authorizationUrl('second');

      const discoveryCalls = fetch.mock.calls.filter(([url]) => url.includes('/.well-known/'));
      expect(discoveryCalls).toHaveLength(1);
      expect(discoveryCalls[0]?.[0]).toBe(`${FAKE_ISSUER}/.well-known/openid-configuration`);
    });

    it('discovers again after a failed discovery', async () => {
      const { service, fetch, idp } = createService();
      fetch.mockRejectedValueOnce(new Error('network down'));

      await expect(service.authorizationUrl('first')).rejects.toThrow(ServiceUnavailableException);
      fetch.mockImplementation(idp.fetch);
      await expect(service.authorizationUrl('second')).resolves.toBeInstanceOf(URL);
    });
  });

  describe('signIn', () => {
    it('redeems the code with the client secret and returns the user', async () => {
      const { service, idp } = createService();

      const user = await service.signIn(
        callback({ code: 'provider-code', state: 'provider-state' }),
        'provider-state',
      );

      expect(user).toEqual({
        profile: {
          id: 'user-123',
          username: 'testuser',
          displayName: 'Test User',
          email: 'test@example.com',
          raw: mockProviderProfile,
        },
        accessToken: 'mock-access-token',
        refreshToken: 'mock-refresh-token',
        provider: 'test-provider',
      });
      expect(idp.tokenRequests).toHaveLength(1);
      expect(idp.tokenRequests[0]?.url).toBe(FAKE_TOKEN_ENDPOINT);
      expect(Object.fromEntries(idp.tokenRequests[0]?.body ?? [])).toEqual({
        grant_type: 'authorization_code',
        code: 'provider-code',
        redirect_uri: CALLBACK_URL,
        client_id: 'test-server-client',
        client_secret: 'test-server-secret',
      });
    });

    it('returns no refresh token when the provider issued none', async () => {
      const idp = createFakeIdentityProvider({
        tokenResponse: { access_token: 'mock-access-token', token_type: 'Bearer' },
      });
      const { service } = createService({ fetch: idp.fetch });

      const user = await service.signIn(
        callback({ code: 'provider-code', state: 'provider-state' }),
        'provider-state',
      );

      expect(user.refreshToken).toBeUndefined();
    });

    it('loads the profile with the access token', async () => {
      const loadProfile = vi.fn().mockResolvedValue(mockProviderProfile);
      const { service } = createService({ loadProfile });

      await service.signIn(
        callback({ code: 'provider-code', state: 'provider-state' }),
        'provider-state',
      );

      expect(loadProfile).toHaveBeenCalledWith('mock-access-token');
    });

    it('fails with the description of an error the provider redirected back with', async () => {
      const { service, idp } = createService();

      await expect(
        service.signIn(
          callback({
            error: 'access_denied',
            error_description: 'The user declined',
            state: 'provider-state',
          }),
          'provider-state',
        ),
      ).rejects.toMatchObject(unauthorized('The user declined'));
      expect(idp.tokenRequests).toHaveLength(0);
    });

    it('fails with a generic message when the provider error has no description', async () => {
      const { service } = createService();

      await expect(
        service.signIn(
          callback({ error: 'server_error', state: 'provider-state' }),
          'provider-state',
        ),
      ).rejects.toMatchObject(unauthorized('Authentication failed'));
    });

    it('fails with the description of a token endpoint error', async () => {
      const idp = createFakeIdentityProvider({
        tokenStatus: 400,
        tokenResponse: { error: 'invalid_grant', error_description: 'The code has expired' },
      });
      const { service } = createService({ fetch: idp.fetch });

      await expect(
        service.signIn(
          callback({ code: 'provider-code', state: 'provider-state' }),
          'provider-state',
        ),
      ).rejects.toMatchObject(unauthorized('The code has expired'));
    });

    it('fails when the token response has no access token', async () => {
      const idp = createFakeIdentityProvider({ tokenResponse: { token_type: 'Bearer' } });
      const { service } = createService({ fetch: idp.fetch });

      await expect(
        service.signIn(
          callback({ code: 'provider-code', state: 'provider-state' }),
          'provider-state',
        ),
      ).rejects.toMatchObject(unauthorized('Failed to obtain access token'));
    });

    it('fails when the profile cannot be loaded', async () => {
      const { service } = createService({
        loadProfile: vi.fn().mockRejectedValue(new Error('Graph is down')),
      });

      await expect(
        service.signIn(
          callback({ code: 'provider-code', state: 'provider-state' }),
          'provider-state',
        ),
      ).rejects.toMatchObject(unauthorized('Failed to fetch user profile'));
    });

    it('fails with the reason authorizeSignIn rejected the user for', async () => {
      const authorizeSignIn = vi
        .fn()
        .mockReturnValue({ allowed: false, reason: 'Tenant is not on the allowlist' });
      const { service } = createService({ authorizeSignIn });

      await expect(
        service.signIn(
          callback({ code: 'provider-code', state: 'provider-state' }),
          'provider-state',
        ),
      ).rejects.toMatchObject(unauthorized('Tenant is not on the allowlist'));
      expect(authorizeSignIn).toHaveBeenCalledWith({
        accessToken: 'mock-access-token',
        profile: mockProviderProfile,
      });
    });

    it('fails when the callback has neither a code nor an error', async () => {
      const { service, idp } = createService();

      await expect(
        service.signIn(callback({ state: 'provider-state' }), 'provider-state'),
      ).rejects.toMatchObject(unauthorized('Failed to obtain access token'));
      expect(idp.tokenRequests).toHaveLength(0);
    });

    it('fails when the provider cannot be discovered', async () => {
      const { service } = createService({
        fetch: vi.fn().mockRejectedValue(new Error('network down')),
      });

      await expect(
        service.signIn(
          callback({ code: 'provider-code', state: 'provider-state' }),
          'provider-state',
        ),
      ).rejects.toMatchObject(unauthorized('Failed to obtain access token'));
    });

    it('keeps the tokens of a malformed token response out of logs and errors', async () => {
      const idp = createFakeIdentityProvider({
        tokenResponse: {
          access_token: 'secret-access-token',
          refresh_token: 'secret-refresh-token',
        },
      });
      const { service } = createService({ fetch: idp.fetch });

      const thrown = await service
        .signIn(callback({ code: 'provider-code', state: 'provider-state' }), 'provider-state')
        .catch((error: unknown) => error);

      expect(thrown).toMatchObject(unauthorized('Failed to obtain access token'));
      expect(loggedAndThrown(service, thrown)).not.toContain('secret-');
    });

    it('passes on an error profileMapper throws', async () => {
      const { service } = createService({
        profileMapper: () => {
          throw new Error('Profile has no username');
        },
      });

      await expect(
        service.signIn(
          callback({ code: 'provider-code', state: 'provider-state' }),
          'provider-state',
        ),
      ).rejects.toThrow('Profile has no username');
    });

    it('passes on an error authorizeSignIn throws', async () => {
      const { service } = createService({
        authorizeSignIn: () => {
          throw new Error('Access token has no tid claim');
        },
      });

      await expect(
        service.signIn(
          callback({ code: 'provider-code', state: 'provider-state' }),
          'provider-state',
        ),
      ).rejects.toThrow('Access token has no tid claim');
    });
  });

  describe('client authentication', () => {
    const signInCallback = callback({ code: 'provider-code', state: 'provider-state' });

    it('sends the client secret in the token request body', async () => {
      const { service, idp } = createService();

      await service.signIn(signInCallback, 'provider-state');

      const body = Object.fromEntries(idp.tokenRequests[0]?.body ?? []);
      expect(body).toMatchObject({
        client_id: 'test-server-client',
        client_secret: 'test-server-secret',
      });
      expect(body).not.toHaveProperty('client_assertion');
    });

    it('signs an assertion for the token endpoint with the certificate key', async () => {
      const { service, idp } = createService(
        {},
        {
          clientAuthentication: {
            method: 'private_key_jwt',
            privateKey: certificateKey,
            certificateThumbprint: { algorithm: 'sha256', hex: SHA256_THUMBPRINT },
          },
        },
      );

      await service.signIn(signInCallback, 'provider-state');

      const body = Object.fromEntries(idp.tokenRequests[0]?.body ?? []);
      expect(body).not.toHaveProperty('client_secret');
      expect(body).toMatchObject({
        client_id: 'test-server-client',
        client_assertion_type: 'urn:ietf:params:oauth:client-assertion-type:jwt-bearer',
      });
      const assertion = decodeJwt(body.client_assertion ?? '');
      expect(assertion.header).toEqual({
        alg: 'PS256',
        'x5t#S256': Buffer.from(SHA256_THUMBPRINT, 'hex').toString('base64url'),
      });
      expect(assertion.payload).toMatchObject({
        aud: FAKE_TOKEN_ENDPOINT,
        iss: 'test-server-client',
        sub: 'test-server-client',
        jti: expect.any(String),
      });
      expect(assertion.payload.exp - assertion.payload.iat).toBe(60);
      expect(assertion.signedBy(certificatePublicKey)).toBe(true);
    });

    it('names the certificate by its SHA-1 thumbprint when given one', async () => {
      const { service, idp } = createService(
        {},
        {
          clientAuthentication: {
            method: 'private_key_jwt',
            privateKey: certificateKey,
            certificateThumbprint: { algorithm: 'sha1', hex: SHA1_THUMBPRINT },
          },
        },
      );

      await service.signIn(signInCallback, 'provider-state');

      const assertion = decodeJwt(idp.tokenRequests[0]?.body.get('client_assertion') ?? '');
      expect(assertion.header).toEqual({
        alg: 'RS256',
        x5t: Buffer.from(SHA1_THUMBPRINT, 'hex').toString('base64url'),
      });
      expect(assertion.signedBy(certificatePublicKey, constants.RSA_PKCS1_PADDING)).toBe(true);
    });

    it.each([
      ['a public key', createPublicKey(certificateKey)],
      ['an EC key', generateKeyPairSync('ec', { namedCurve: 'P-256' }).privateKey],
      [
        'an RSA key under 2048 bits',
        generateKeyPairSync('rsa', { modulusLength: 1024 }).privateKey,
      ],
    ])('refuses %s as the certificate key', (_name, privateKey) => {
      expect(() =>
        createService(
          {},
          {
            clientAuthentication: {
              method: 'private_key_jwt',
              privateKey,
              certificateThumbprint: { algorithm: 'sha256', hex: SHA256_THUMBPRINT },
            },
          },
        ),
      ).toThrow('must be an RSA private key of at least 2048 bits');
    });

    it('refuses a thumbprint whose length does not match its algorithm', () => {
      expect(() =>
        createService(
          {},
          {
            clientAuthentication: {
              method: 'private_key_jwt',
              privateKey: certificateKey,
              certificateThumbprint: { algorithm: 'sha256', hex: SHA1_THUMBPRINT },
            },
          },
        ),
      ).toThrow();
    });
  });

  describe('refreshTokens', () => {
    it('redeems the refresh token for the configured scopes and returns the new tokens', async () => {
      const { service, idp } = createService();

      const result = await service.refreshTokens('stored-refresh-token');

      expect(result).toEqual({
        outcome: 'refreshed',
        accessToken: 'mock-access-token',
        refreshToken: 'mock-refresh-token',
      });
      expect(Object.fromEntries(idp.tokenRequests[0]?.body ?? [])).toEqual({
        grant_type: 'refresh_token',
        refresh_token: 'stored-refresh-token',
        scope: 'openid offline_access',
        client_id: 'test-server-client',
        client_secret: 'test-server-secret',
      });
    });

    it('returns no refresh token when the provider issued none', async () => {
      const { service, fetch, idp } = createService();
      answerTokenRequest(fetch, idp.fetch, () =>
        Response.json({ access_token: 'new-access-token', token_type: 'Bearer' }),
      );

      await expect(service.refreshTokens('stored-refresh-token')).resolves.toEqual({
        outcome: 'refreshed',
        accessToken: 'new-access-token',
        refreshToken: undefined,
      });
    });

    it('returns the OAuth error the provider rejected the refresh token with', async () => {
      const { service, fetch, idp } = createService();
      answerTokenRequest(fetch, idp.fetch, () =>
        Response.json(
          {
            error: 'invalid_grant',
            error_description: 'AADSTS70043: The refresh token has expired.',
            error_codes: [70043],
            trace_id: 'trace-id',
          },
          { status: 400, headers: { 'retry-after': '120' } },
        ),
      );

      await expect(service.refreshTokens('stored-refresh-token')).resolves.toEqual({
        outcome: 'rejected',
        status: 400,
        error: 'invalid_grant',
        errorDescription: 'AADSTS70043: The refresh token has expired.',
        errorCodes: [70043],
        retryAfter: '120',
      });
    });

    it('reports a provider that cannot be reached as failed without a status', async () => {
      const { service, fetch, idp } = createService();
      await service.authorizationUrl('discover-first');
      answerTokenRequest(fetch, idp.fetch, () => {
        throw new TypeError('fetch failed', { cause: { code: 'ECONNRESET' } });
      });

      await expect(service.refreshTokens('stored-refresh-token')).resolves.toEqual({
        outcome: 'failed',
        retryAfter: null,
        error: { name: 'TypeError', message: 'fetch failed' },
        status: undefined,
      });
    });

    it('reports an error status without an OAuth error as failed with its status and Retry-After', async () => {
      const { service, fetch, idp } = createService();
      answerTokenRequest(
        fetch,
        idp.fetch,
        () =>
          new Response('<html>Service Unavailable</html>', {
            status: 503,
            headers: { 'retry-after': '30' },
          }),
      );

      await expect(service.refreshTokens('stored-refresh-token')).resolves.toMatchObject({
        outcome: 'failed',
        status: 503,
        retryAfter: '30',
      });
    });

    it('reports an authentication challenge as failed with its status and Retry-After', async () => {
      const { service, fetch, idp } = createService();
      answerTokenRequest(
        fetch,
        idp.fetch,
        () =>
          new Response(null, {
            status: 401,
            headers: { 'www-authenticate': 'Bearer error="invalid_token"', 'retry-after': '600' },
          }),
      );

      await expect(service.refreshTokens('stored-refresh-token')).resolves.toMatchObject({
        outcome: 'failed',
        status: 401,
        retryAfter: '600',
      });
    });

    it.each([
      ['an error status without an OAuth error', 503, {}],
      ['an authentication challenge', 401, { 'www-authenticate': 'Bearer error="invalid_token"' }],
    ])('cancels the unread body of %s', async (_, status, headers) => {
      const { service, fetch, idp } = createService();
      const response = new Response('<html>error</html>', { status, headers });
      answerTokenRequest(fetch, idp.fetch, () => response);

      await service.refreshTokens('stored-refresh-token');

      expect(response.bodyUsed).toBe(true);
    });

    it('keeps the tokens of a malformed token response out of the result', async () => {
      const { service, fetch, idp } = createService();
      answerTokenRequest(fetch, idp.fetch, () =>
        Response.json({ refresh_token: 'leaked-refresh-token', token_type: 'Bearer' }),
      );

      const result = await service.refreshTokens('stored-refresh-token');

      expect(result).toMatchObject({ outcome: 'failed' });
      expect(JSON.stringify(result)).not.toContain('leaked-refresh-token');
    });

    it('authenticates the refresh with the certificate', async () => {
      const { service, idp } = createService(
        {},
        {
          clientAuthentication: {
            method: 'private_key_jwt',
            privateKey: certificateKey,
            certificateThumbprint: { algorithm: 'sha256', hex: SHA256_THUMBPRINT },
          },
        },
      );

      await service.refreshTokens('stored-refresh-token');

      const assertion = decodeJwt(idp.tokenRequests[0]?.body.get('client_assertion') ?? '');
      expect(assertion.payload.aud).toBe(FAKE_TOKEN_ENDPOINT);
      expect(assertion.signedBy(certificatePublicKey)).toBe(true);
    });
  });

  describe('Microsoft Entra', () => {
    const ENTRA = 'https://login.microsoftonline.com';
    const USER_TENANT = '3f1c6a2e-0000-4000-8000-00000000c0de';

    function unsignedJwt(claims: Record<string, unknown>): string {
      const encode = (value: object) => Buffer.from(JSON.stringify(value)).toString('base64url');
      return `${encode({ alg: 'RS256', typ: 'JWT' })}.${encode(claims)}.signature`;
    }

    /** Answers like Entra: discovery for `signInTenant` names `issuer`, tokens come from the user's tenant. */
    function entraFetch({
      signInTenant,
      issuer,
      idTokenIssuer = `${ENTRA}/${USER_TENANT}/v2.0`,
    }: {
      signInTenant: string;
      issuer: string;
      idTokenIssuer?: string;
    }): UpstreamFetch {
      return async (url) => {
        if (url === `${ENTRA}/${signInTenant}/v2.0/.well-known/openid-configuration`) {
          const endpointTenant = issuer.includes('{tenantid}') ? signInTenant : USER_TENANT;
          return Response.json({
            issuer,
            authorization_endpoint: `${ENTRA}/${endpointTenant}/oauth2/v2.0/authorize`,
            token_endpoint: `${ENTRA}/${endpointTenant}/oauth2/v2.0/token`,
          });
        }
        const now = Math.floor(Date.now() / 1000);
        return Response.json({
          access_token: 'graph-access-token',
          refresh_token: 'graph-refresh-token',
          token_type: 'Bearer',
          id_token: unsignedJwt({
            iss: idTokenIssuer,
            aud: 'test-server-client',
            sub: 'subject',
            tid: USER_TENANT,
            preferred_username: 'ada@contoso.example',
            iat: now,
            exp: now + 3600,
          }),
        });
      };
    }

    function signIn(service: UpstreamOAuthService) {
      return service.signIn(
        callback({ code: 'provider-code', state: 'provider-state' }),
        'provider-state',
      );
    }

    it.each([
      ['common', `${ENTRA}/{tenantid}/v2.0`],
      ['organizations', `${ENTRA}/{tenantid}/v2.0`],
      ['contoso.example', `${ENTRA}/${USER_TENANT}/v2.0`],
      [USER_TENANT.toUpperCase(), `${ENTRA}/${USER_TENANT}/v2.0`],
    ])(
      'accepts an ID token from the user tenant when signing in through %s',
      async (signInTenant, issuer) => {
        const { service } = createService({
          issuer: `${ENTRA}/${signInTenant}/v2.0`,
          fetch: entraFetch({ signInTenant, issuer }),
        });

        await expect(signIn(service)).resolves.toMatchObject({ accessToken: 'graph-access-token' });
      },
    );

    it('rejects an ID token whose issuer is not the tenant it names', async () => {
      const { service } = createService({
        issuer: `${ENTRA}/common/v2.0`,
        fetch: entraFetch({
          signInTenant: 'common',
          issuer: `${ENTRA}/{tenantid}/v2.0`,
          idTokenIssuer: `${ENTRA}/another-tenant/v2.0`,
        }),
      });

      const thrown = await signIn(service).catch((error: unknown) => error);

      expect(thrown).toMatchObject(unauthorized('Failed to obtain access token'));
      expect(loggedAndThrown(service, thrown)).not.toContain('ada@contoso.example');
      expect(loggedAndThrown(service, thrown)).not.toContain('graph-access-token');
    });
  });
});
