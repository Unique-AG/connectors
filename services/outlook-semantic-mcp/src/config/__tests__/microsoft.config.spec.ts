import assert from 'node:assert';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { microsoftConfig } from '../microsoft.config';

const TENANT = 'd050ee55-f842-4802-8263-d802dc017162';
const ANOTHER_TENANT = '79a9ddfe-a4f3-4307-8086-471132901889';

describe('microsoft.allowedTenantIds', () => {
  beforeEach(() => {
    vi.stubEnv('MICROSOFT_CLIENT_ID', 'c4b2a7d1-5e3f-4a6b-9c8d-0e1f2a3b4c5d');
    vi.stubEnv('MICROSOFT_CLIENT_SECRET', 'client-secret');
    vi.stubEnv('MICROSOFT_WEBHOOK_SECRET', 'w'.repeat(128));
    vi.stubEnv('MICROSOFT_PUBLIC_WEBHOOK_URL', 'https://mcp.example.com');
  });

  afterEach(() => {
    vi.unstubAllEnvs();
  });

  it.each([
    ['unset', undefined, []],
    ['empty', '', []],
    ['one tenant', TENANT, [TENANT]],
    ['several tenants', `${TENANT},${ANOTHER_TENANT}`, [TENANT, ANOTHER_TENANT]],
    ['padded entries', `  ${TENANT} , ${ANOTHER_TENANT}  `, [TENANT, ANOTHER_TENANT]],
    ['an upper-case tenant', TENANT.toUpperCase(), [TENANT]],
  ])('reads %s from MICROSOFT_ALLOWED_TENANT_IDS', async (_case, written, allowed) => {
    vi.stubEnv('MICROSOFT_ALLOWED_TENANT_IDS', written);

    const config = await microsoftConfig();

    expect(config.allowedTenantIds).toEqual(allowed);
  });

  it('rejects an entry that is not a tenant GUID', async () => {
    vi.stubEnv('MICROSOFT_ALLOWED_TENANT_IDS', `${TENANT},contoso.onmicrosoft.com`);

    await expect(microsoftConfig()).rejects.toThrow('Invalid GUID');
  });
});

describe('microsoft.adminConsentRedirectUri', () => {
  beforeEach(() => {
    vi.stubEnv('MICROSOFT_CLIENT_ID', 'c4b2a7d1-5e3f-4a6b-9c8d-0e1f2a3b4c5d');
    vi.stubEnv('MICROSOFT_CLIENT_SECRET', 'client-secret');
    vi.stubEnv('MICROSOFT_WEBHOOK_SECRET', 'w'.repeat(128));
    vi.stubEnv('MICROSOFT_PUBLIC_WEBHOOK_URL', 'https://mcp.example.com');
  });

  afterEach(() => {
    vi.unstubAllEnvs();
  });

  it('defaults to the landing page the Terraform module registers', async () => {
    const config = await microsoftConfig();

    expect(config.adminConsentRedirectUri).toBe(
      'https://www.unique.ai/setup/consent-completed/entra-id',
    );
  });

  it('reads MICROSOFT_ADMIN_CONSENT_REDIRECT_URI', async () => {
    vi.stubEnv('MICROSOFT_ADMIN_CONSENT_REDIRECT_URI', 'https://consent.example.com/done');

    const config = await microsoftConfig();

    expect(config.adminConsentRedirectUri).toBe('https://consent.example.com/done');
  });

  it('rejects a redirect URI that is not http or https', async () => {
    vi.stubEnv('MICROSOFT_ADMIN_CONSENT_REDIRECT_URI', 'javascript:alert(1)');

    await expect(microsoftConfig()).rejects.toThrow();
  });
});

describe('microsoft.authMode', () => {
  beforeEach(() => {
    vi.stubEnv('MICROSOFT_CLIENT_ID', 'c4b2a7d1-5e3f-4a6b-9c8d-0e1f2a3b4c5d');
    vi.stubEnv('MICROSOFT_WEBHOOK_SECRET', 'w'.repeat(128));
    vi.stubEnv('MICROSOFT_PUBLIC_WEBHOOK_URL', 'https://mcp.example.com');
  });

  afterEach(() => {
    vi.unstubAllEnvs();
  });

  const SHA1_THUMBPRINT = 'a1b2c3d4e5f60718293a4b5c6d7e8f9012345678';
  const SHA256_THUMBPRINT = 'b'.repeat(64);

  const stubCertificate = (thumbprint = SHA256_THUMBPRINT) => {
    vi.stubEnv('MICROSOFT_AUTH_MODE', 'certificate');
    vi.stubEnv('MICROSOFT_CERTIFICATE_PRIVATE_KEY_PATH', '/app/key.pem');
    vi.stubEnv('MICROSOFT_CERTIFICATE_THUMBPRINT', thumbprint);
  };

  it('authenticates with the client secret by default', async () => {
    vi.stubEnv('MICROSOFT_CLIENT_SECRET', 'client-secret');

    const config = await microsoftConfig();

    assert.ok(config.authMode === 'client_secret');
    expect(config.clientSecret.value).toBe('client-secret');
  });

  it.each([
    ['unset', undefined],
    ['empty', ''],
  ])(
    'requires MICROSOFT_CLIENT_SECRET in client_secret mode when it is %s',
    async (_case, secret) => {
      vi.stubEnv('MICROSOFT_AUTH_MODE', 'client_secret');
      vi.stubEnv('MICROSOFT_CLIENT_SECRET', secret);

      await expect(microsoftConfig()).rejects.toThrow();
    },
  );

  it('reads the certificate key path, password and thumbprint in certificate mode', async () => {
    stubCertificate();
    vi.stubEnv('MICROSOFT_CERTIFICATE_PRIVATE_KEY_PASSWORD', 'key-password');

    const config = await microsoftConfig();

    assert.ok(config.authMode === 'certificate');
    expect(config.certificatePrivateKeyPath).toBe('/app/key.pem');
    expect(config.certificatePrivateKeyPassword?.value).toBe('key-password');
    expect(config.certificateThumbprint).toEqual({ algorithm: 'sha256', hex: SHA256_THUMBPRINT });
    expect(config).not.toHaveProperty('clientSecret');
  });

  it('reads a 40-character thumbprint as SHA-1, colons and case as openssl prints it', async () => {
    stubCertificate('A1:B2:C3:D4:E5:F6:07:18:29:3A:4B:5C:6D:7E:8F:90:12:34:56:78');

    const config = await microsoftConfig();

    assert.ok(config.authMode === 'certificate');
    expect(config.certificateThumbprint).toEqual({ algorithm: 'sha1', hex: SHA1_THUMBPRINT });
  });

  it('ignores a client secret and an empty key password in certificate mode', async () => {
    stubCertificate();
    vi.stubEnv('MICROSOFT_CLIENT_SECRET', '');
    vi.stubEnv('MICROSOFT_CERTIFICATE_PRIVATE_KEY_PASSWORD', '');

    const config = await microsoftConfig();

    assert.ok(config.authMode === 'certificate');
    expect(config.certificatePrivateKeyPassword).toBeUndefined();
  });

  it.each([
    ['the key path', 'MICROSOFT_CERTIFICATE_PRIVATE_KEY_PATH'],
    ['the thumbprint', 'MICROSOFT_CERTIFICATE_THUMBPRINT'],
  ])('requires %s in certificate mode', async (_case, variable) => {
    stubCertificate();
    vi.stubEnv(variable, undefined);

    await expect(microsoftConfig()).rejects.toThrow();
  });

  it.each([
    ['not hex', 'not-a-thumbprint'],
    ['neither SHA-1 nor SHA-256 long', 'a'.repeat(50)],
  ])('rejects a thumbprint that is %s', async (_case, thumbprint) => {
    stubCertificate(thumbprint);

    await expect(microsoftConfig()).rejects.toThrow();
  });

  it('rejects an unknown auth mode', async () => {
    vi.stubEnv('MICROSOFT_AUTH_MODE', 'managed_identity');
    vi.stubEnv('MICROSOFT_CLIENT_SECRET', 'client-secret');

    await expect(microsoftConfig()).rejects.toThrow();
  });
});
