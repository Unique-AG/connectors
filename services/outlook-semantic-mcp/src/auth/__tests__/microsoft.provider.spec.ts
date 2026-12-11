import { MockAgent } from 'undici';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  authorizeTenant,
  createMicrosoftOAuthProvider,
  getScopes,
  microsoftOAuthTokenUrl,
} from '../microsoft.provider';

function makeJwt(claims: Record<string, unknown>): string {
  const payload = Buffer.from(JSON.stringify(claims)).toString('base64url');
  return `eyJhbGciOiJSUzI1NiJ9.${payload}.fake-sig`;
}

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

describe(microsoftOAuthTokenUrl.name, () => {
  it('builds the v2 token URL for the given tenant', () => {
    expect(microsoftOAuthTokenUrl('common')).toBe(
      'https://login.microsoftonline.com/common/oauth2/v2.0/token',
    );
    expect(microsoftOAuthTokenUrl('f66cc3e7-9a7f-42ae-a0fa-adb72979b371')).toBe(
      'https://login.microsoftonline.com/f66cc3e7-9a7f-42ae-a0fa-adb72979b371/oauth2/v2.0/token',
    );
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
