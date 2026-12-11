import { describe, expect, it, vi } from 'vitest';
import { ZodError } from 'zod';
import { loadMicrosoftGraphProfile, microsoftEntraIssuer } from './microsoft-entra';

const graphUser = {
  id: '6e8f3c51-0000-4000-8000-000000000001',
  displayName: 'Ada Example',
  givenName: 'Ada',
  surname: 'Example',
  userPrincipalName: 'ada@contoso.example',
  mail: 'ada.example@contoso.example',
};

describe('microsoftEntraIssuer', () => {
  it('builds the v2.0 issuer of a tenant', () => {
    expect(microsoftEntraIssuer('common')).toBe('https://login.microsoftonline.com/common/v2.0');
  });
});

describe('loadMicrosoftGraphProfile', () => {
  it('reads /me with the access token and builds the passport-microsoft profile', async () => {
    const body = JSON.stringify(graphUser);
    const fetch = vi.fn().mockResolvedValue(new Response(body));

    const profile = await loadMicrosoftGraphProfile('graph-access-token', fetch);

    expect(fetch).toHaveBeenCalledWith(
      'https://graph.microsoft.com/v1.0/me/',
      expect.objectContaining({
        method: 'GET',
        headers: { Authorization: 'Bearer graph-access-token' },
      }),
    );
    expect(profile).toEqual({
      provider: 'microsoft',
      name: { familyName: 'Example', givenName: 'Ada' },
      id: graphUser.id,
      displayName: 'Ada Example',
      userPrincipalName: 'ada@contoso.example',
      emails: [{ type: 'work', value: 'ada.example@contoso.example' }],
      _raw: body,
      _json: graphUser,
    });
  });

  it('leaves out the fields Graph returns as null', async () => {
    const fetch = vi
      .fn()
      .mockResolvedValue(Response.json({ id: graphUser.id, displayName: null, surname: null }));

    const profile = await loadMicrosoftGraphProfile('graph-access-token', fetch);

    expect(profile).toMatchObject({
      name: { familyName: undefined, givenName: undefined },
      displayName: undefined,
      userPrincipalName: undefined,
    });
  });

  it('lists no email when the user has no mailbox address', async () => {
    const fetch = vi.fn().mockResolvedValue(Response.json({ ...graphUser, mail: null }));

    const profile = await loadMicrosoftGraphProfile('graph-access-token', fetch);

    expect(profile.emails).toEqual([]);
  });

  it('fails when Graph rejects the request', async () => {
    const fetch = vi.fn().mockResolvedValue(new Response('{}', { status: 401 }));

    await expect(loadMicrosoftGraphProfile('expired-token', fetch)).rejects.toThrow(
      'Microsoft Graph /me responded with status 401',
    );
  });

  it('fails when Graph returns no user id', async () => {
    const fetch = vi.fn().mockResolvedValue(Response.json({ displayName: 'Nobody' }));

    await expect(loadMicrosoftGraphProfile('graph-access-token', fetch)).rejects.toThrow(ZodError);
  });
});
