import { describe, expect, it } from 'vitest';
import {
  authorizeTenant,
  createMicrosoftOAuthProvider,
  microsoftOAuthTokenUrl,
  SCOPES,
} from './microsoft.provider';

function makeJwt(claims: Record<string, unknown>): string {
  const payload = Buffer.from(JSON.stringify(claims)).toString('base64url');
  return `eyJhbGciOiJSUzI1NiJ9.${payload}.fake-sig`;
}

describe(createMicrosoftOAuthProvider.name, () => {
  it('signs users in through the common Entra endpoint', () => {
    const provider = createMicrosoftOAuthProvider({ signInTenantId: 'common' });

    expect(provider.issuer).toBe('https://login.microsoftonline.com/common/v2.0');
  });

  it('signs users in through a pinned sign-in tenant', () => {
    const signInTenantId = 'f66cc3e7-9a7f-42ae-a0fa-adb72979b371';
    const provider = createMicrosoftOAuthProvider({ signInTenantId });

    expect(provider.issuer).toBe(`https://login.microsoftonline.com/${signInTenantId}/v2.0`);
  });

  it('requests the identity and Teams messaging scopes', () => {
    const provider = createMicrosoftOAuthProvider({ signInTenantId: 'common' });

    expect(provider.scopes).toEqual(SCOPES);
  });

  it('requests no online meeting scopes', () => {
    expect(SCOPES.filter((scope) => scope.startsWith('OnlineMeeting'))).toEqual([]);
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

  it('rejects the sign-in of a user from a tenant not on the allowlist', () => {
    const provider = createMicrosoftOAuthProvider({
      signInTenantId: 'common',
      allowedTenantIds: [LISTED_TENANT],
    });

    expect(
      provider.authorizeSignIn?.({ accessToken: makeJwt({ tid: OTHER_TENANT }), profile: {} }),
    ).toEqual({ allowed: false, reason: `Entra tenant ${OTHER_TENANT} is not on the allowlist` });
  });
});
