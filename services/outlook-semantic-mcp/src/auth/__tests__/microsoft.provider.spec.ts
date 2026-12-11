import { generateKeyPairSync } from 'node:crypto';
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { type McpOAuthModuleOptions, UpstreamOAuthService } from '@unique-ag/mcp-oauth';
import { MockAgent } from 'undici';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { MicrosoftConfig } from '~/config';
import { Redacted } from '~/utils/redacted';
import {
  authorizeTenant,
  createMicrosoftOAuthProvider,
  getScopes,
  microsoftClientAuthentication,
} from '../microsoft.provider';

function makeJwt(claims: Record<string, unknown>): string {
  const payload = Buffer.from(JSON.stringify(claims)).toString('base64url');
  return `eyJhbGciOiJSUzI1NiJ9.${payload}.fake-sig`;
}

vi.mock('node:timers/promises', () => ({ setTimeout: async () => undefined }));

const MAIL_ONLY_SCOPE_STRING =
  'openid profile email offline_access User.Read User.Read.All MailboxSettings.Read Mail.ReadWrite Mail.ReadWrite.Shared People.Read';

describe('createMicrosoftOAuthProvider', () => {
  let dispatcher: MockAgent;

  beforeEach(() => {
    dispatcher = new MockAgent();
    dispatcher.disableNetConnect();
  });

  afterEach(async () => {
    await dispatcher.close();
  });

  it('signs users in through the common Entra endpoint by default', () => {
    const provider = createMicrosoftOAuthProvider(dispatcher);

    expect(provider.issuer).toBe('https://login.microsoftonline.com/common/v2.0');
  });

  it('signs users in through a pinned sign-in tenant', () => {
    const signInTenantId = 'f66cc3e7-9a7f-42ae-a0fa-adb72979b371';
    const provider = createMicrosoftOAuthProvider(dispatcher, signInTenantId);

    expect(provider.issuer).toBe(`https://login.microsoftonline.com/${signInTenantId}/v2.0`);
  });

  it('requests the scopes of the enabled features', () => {
    expect(createMicrosoftOAuthProvider(dispatcher).scopes).toEqual(getScopes());
  });

  it('loads the Graph profile through the dispatcher and maps it to the user profile', async () => {
    dispatcher
      .get('https://graph.microsoft.com')
      .intercept({
        path: '/v1.0/me/',
        method: 'GET',
        headers: { authorization: 'Bearer graph-access-token' },
      })
      .reply(200, {
        id: 'graph-user-id',
        displayName: 'Ada Example',
        userPrincipalName: 'ada@contoso.example',
        mail: 'ada.example@contoso.example',
      });
    const provider = createMicrosoftOAuthProvider(dispatcher);

    const profile = await provider.loadProfile('graph-access-token');

    expect(provider.profileMapper(profile)).toEqual({
      id: 'graph-user-id',
      username: 'ada@contoso.example',
      email: 'ada.example@contoso.example',
      displayName: 'Ada Example',
      raw: profile,
    });
  });

  it('sends the requests to the provider through the dispatcher', async () => {
    dispatcher
      .get('https://login.microsoftonline.com')
      .intercept({ path: '/common/v2.0/.well-known/openid-configuration', method: 'GET' })
      .reply(200, { issuer: 'https://login.microsoftonline.com/{tenantid}/v2.0' });
    const provider = createMicrosoftOAuthProvider(dispatcher);

    const response = await provider.fetch?.(
      'https://login.microsoftonline.com/common/v2.0/.well-known/openid-configuration',
      { method: 'GET', headers: {}, body: undefined, redirect: 'manual' },
    );

    expect(await response?.json()).toEqual({
      issuer: 'https://login.microsoftonline.com/{tenantid}/v2.0',
    });
  });
});

describe('UpstreamOAuthService through the proxy dispatcher', () => {
  const ENTRA = 'https://login.microsoftonline.com';
  let dispatcher: MockAgent;

  beforeEach(() => {
    dispatcher = new MockAgent();
    dispatcher.disableNetConnect();
  });

  afterEach(async () => {
    await dispatcher.close();
  });

  const createService = () =>
    new UpstreamOAuthService({
      provider: createMicrosoftOAuthProvider(dispatcher),
      clientId: 'client-id',
      clientAuthentication: { method: 'client_secret_post', clientSecret: 'client-secret' },
      serverUrl: 'https://mcp.example.com',
    } as McpOAuthModuleOptions);

  const discovery = () =>
    dispatcher.get(ENTRA).intercept({
      path: '/common/v2.0/.well-known/openid-configuration',
      method: 'GET',
    });

  const entraMetadata = {
    issuer: `${ENTRA}/{tenantid}/v2.0`,
    authorization_endpoint: `${ENTRA}/common/oauth2/v2.0/authorize`,
    token_endpoint: `${ENTRA}/common/oauth2/v2.0/token`,
  };

  it('keeps the status and Retry-After of an error page Entra answers a refresh with', async () => {
    discovery().reply(200, entraMetadata);
    dispatcher
      .get(ENTRA)
      .intercept({ path: '/common/oauth2/v2.0/token', method: 'POST' })
      .reply(503, '<html>Service Unavailable</html>', {
        headers: { 'content-type': 'text/html', 'retry-after': '30' },
      });

    await expect(createService().refreshTokens('refresh-token')).resolves.toMatchObject({
      outcome: 'failed',
      status: 503,
      retryAfter: '30',
    });
  });

  it('retries discovery at boot when Entra answers with an error page', async () => {
    discovery().reply(503, '<html>Service Unavailable</html>', {
      headers: { 'content-type': 'text/html' },
    });
    discovery().reply(200, entraMetadata);

    await expect(createService().onApplicationBootstrap()).resolves.toBeUndefined();
  });

  it('stops the server at boot when Entra does not know the tenant', async () => {
    discovery().reply(400, { error: 'invalid_tenant' });

    await expect(createService().onApplicationBootstrap()).rejects.toThrow(
      'rejected OpenID Connect discovery',
    );
  });
});

describe(microsoftClientAuthentication.name, () => {
  const thumbprint = { algorithm: 'sha256' as const, hex: 'b'.repeat(64) };
  let directory: string;

  beforeEach(() => {
    directory = mkdtempSync(join(tmpdir(), 'microsoft-certificate-'));
  });

  afterEach(() => {
    rmSync(directory, { recursive: true, force: true });
  });

  const certificateConfig = (keyFile: string, password?: string) => {
    const certificatePrivateKeyPath = join(directory, 'key.pem');
    writeFileSync(certificatePrivateKeyPath, keyFile);
    return {
      authMode: 'certificate',
      certificatePrivateKeyPath,
      certificatePrivateKeyPassword: password ? new Redacted(password) : undefined,
      certificateThumbprint: thumbprint,
    } as MicrosoftConfig;
  };

  const { privateKey } = generateKeyPairSync('rsa', { modulusLength: 2048 });

  it('sends the client secret in client_secret mode', () => {
    expect(
      microsoftClientAuthentication({
        authMode: 'client_secret',
        clientSecret: new Redacted('client-secret'),
      } as MicrosoftConfig),
    ).toEqual({ method: 'client_secret_post', clientSecret: 'client-secret' });
  });

  it('loads the certificate key and thumbprint in certificate mode', () => {
    const keyFile = privateKey.export({ type: 'pkcs8', format: 'pem' }).toString();

    const authentication = microsoftClientAuthentication(certificateConfig(keyFile));

    expect(authentication).toMatchObject({
      method: 'private_key_jwt',
      certificateThumbprint: thumbprint,
    });
    expect(
      authentication.method === 'private_key_jwt' && authentication.privateKey.equals(privateKey),
    ).toBe(true);
  });

  it('decrypts an encrypted key with its password', () => {
    const keyFile = privateKey
      .export({ type: 'pkcs8', format: 'pem', cipher: 'aes-256-cbc', passphrase: 'key-password' })
      .toString();

    const authentication = microsoftClientAuthentication(
      certificateConfig(keyFile, 'key-password'),
    );

    expect(
      authentication.method === 'private_key_jwt' && authentication.privateKey.equals(privateKey),
    ).toBe(true);
  });

  it('fails when the password does not decrypt the key', () => {
    const keyFile = privateKey
      .export({ type: 'pkcs8', format: 'pem', cipher: 'aes-256-cbc', passphrase: 'key-password' })
      .toString();

    expect(() =>
      microsoftClientAuthentication(certificateConfig(keyFile, 'wrong-password')),
    ).toThrow();
  });
});

describe(authorizeTenant.name, () => {
  const LISTED_TENANT = 'd050ee55-f842-4802-8263-d802dc017162';
  const OTHER_TENANT = '79a9ddfe-a4f3-4307-8086-471132901889';

  it('allows any tenant when the allowlist is empty', () => {
    expect(authorizeTenant(makeJwt({ tid: OTHER_TENANT }), [])).toEqual({ allowed: true });
  });

  it('allows a tenant on the allowlist', () => {
    expect(authorizeTenant(makeJwt({ tid: LISTED_TENANT }), [LISTED_TENANT])).toEqual({
      allowed: true,
    });
  });

  it('rejects a tenant not on the allowlist and names it in the reason', () => {
    expect(authorizeTenant(makeJwt({ tid: OTHER_TENANT }), [LISTED_TENANT])).toEqual({
      allowed: false,
      reason: `Entra tenant ${OTHER_TENANT} is not on the allowlist`,
    });
  });

  it('throws for a token without a tid claim', () => {
    expect(() => authorizeTenant(makeJwt({ sub: 'user' }), [LISTED_TENANT])).toThrow(
      'Access token has no tid claim',
    );
  });

  it('rejects the sign-in of a user from a tenant not on the allowlist', async () => {
    const dispatcher = new MockAgent();
    const provider = createMicrosoftOAuthProvider(dispatcher, 'common', [LISTED_TENANT]);
    await dispatcher.close();

    expect(
      provider.authorizeSignIn?.({ accessToken: makeJwt({ tid: OTHER_TENANT }), profile: {} }),
    ).toEqual({ allowed: false, reason: `Entra tenant ${OTHER_TENANT} is not on the allowlist` });
  });
});

const MAIL_TOOLS = [
  'list_mailboxes_and_directories',
  'list_categories',
  'draft_email',
  'update_draft_email',
  'add_attachments_to_draft_email',
  'remove_attachments_from_draft_email',
  'lookup_contacts',
  'search_emails',
  'fetch_next_search_pages',
  'open_email',
];

describe(getScopes.name, () => {
  afterEach(() => {
    vi.unstubAllEnvs();
  });

  it('requests the scopes earlier versions requested for the mail tools with shared mailboxes on', () => {
    vi.stubEnv('DELEGATED_ACCESS_SCAN', 'full_access_only');
    vi.stubEnv('MCP_TOOLS', JSON.stringify(MAIL_TOOLS));
    expect(getScopes()).toEqual(MAIL_ONLY_SCOPE_STRING.split(' ').sort());
  });

  it('adds Calendars.ReadWrite.Shared when a calendar tool is listed', () => {
    vi.stubEnv('DELEGATED_ACCESS_SCAN', 'full_access_only');
    vi.stubEnv('MCP_TOOLS', JSON.stringify([...MAIL_TOOLS, 'list_calendars']));
    expect(getScopes()).toEqual(
      [...MAIL_ONLY_SCOPE_STRING.split(' '), 'Calendars.ReadWrite.Shared'].sort(),
    );
  });
});
