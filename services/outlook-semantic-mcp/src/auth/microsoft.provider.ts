import assert from 'node:assert';
import { createPrivateKey, type KeyObject, X509Certificate } from 'node:crypto';
import { readFileSync } from 'node:fs';
import {
  type ClientAuthentication,
  loadMicrosoftGraphProfile,
  microsoftEntraIssuer,
  type OAuthProviderConfig,
  type UpstreamFetch,
} from '@unique-ag/mcp-oauth';
import { type Dispatcher, fetch as undiciFetch } from 'undici';
import {
  loadFeaturesConfig,
  type MicrosoftCertificateConfig,
  type MicrosoftConfig,
  resolveScopes,
} from '~/config';

export function getScopes(): string[] {
  return resolveScopes(loadFeaturesConfig());
}

/** How the server proves to Microsoft Entra that it is the App Registration. Reads the key file. */
export function microsoftClientAuthentication(microsoft: MicrosoftConfig): ClientAuthentication {
  if (microsoft.authMode === 'client_secret') {
    return { method: 'client_secret_post', clientSecret: microsoft.clientSecret.value };
  }
  const keyFile = readKeyFile(microsoft.certificatePrivateKeyPath);
  const privateKey = loadPrivateKey(keyFile, microsoft.certificatePrivateKeyPassword?.value);
  const certificates = readCertificates(keyFile);
  if (certificates.length > 0) {
    assertCertificateMatches(certificates, privateKey, microsoft.certificateThumbprint);
  }
  return {
    method: 'private_key_jwt',
    privateKey,
    certificateThumbprint: microsoft.certificateThumbprint,
  };
}

const PEM_CERTIFICATE_BLOCK = /-----BEGIN CERTIFICATE-----[\s\S]+?-----END CERTIFICATE-----/g;

function readKeyFile(path: string): string {
  try {
    return readFileSync(path, 'utf-8');
  } catch (error) {
    throw new Error(
      `Cannot read MICROSOFT_CERTIFICATE_PRIVATE_KEY_PATH (${path}): ${errorMessage(error)}`,
      { cause: error },
    );
  }
}

function loadPrivateKey(keyFile: string, password: string | undefined): KeyObject {
  try {
    return createPrivateKey({ key: keyFile, passphrase: password });
  } catch (error) {
    const hint = password
      ? 'MICROSOFT_CERTIFICATE_PRIVATE_KEY_PASSWORD is not its password, or the file holds no PEM private key'
      : 'the key is encrypted and MICROSOFT_CERTIFICATE_PRIVATE_KEY_PASSWORD is not set, or the file holds no PEM private key';
    throw new Error(
      `Cannot load the private key from MICROSOFT_CERTIFICATE_PRIVATE_KEY_PATH: ${hint} (${errorMessage(error)})`,
      { cause: error },
    );
  }
}

function readCertificates(keyFile: string): X509Certificate[] {
  try {
    return (keyFile.match(PEM_CERTIFICATE_BLOCK) ?? []).map((block) => new X509Certificate(block));
  } catch (error) {
    throw new Error(
      `Cannot read the certificate in MICROSOFT_CERTIFICATE_PRIVATE_KEY_PATH: ${errorMessage(error)}`,
      { cause: error },
    );
  }
}

/** Only possible when the key file also holds the certificate, as Azure Key Vault's PEM export does. */
function assertCertificateMatches(
  certificates: X509Certificate[],
  privateKey: KeyObject,
  thumbprint: MicrosoftCertificateConfig['certificateThumbprint'],
): void {
  // A chain may list its CA first, and a renewal may keep the key, so any certificate of the key counts.
  const ofKey = certificates.filter((candidate) => candidate.checkPrivateKey(privateKey));
  assert.ok(
    ofKey.length > 0,
    'No certificate in MICROSOFT_CERTIFICATE_PRIVATE_KEY_PATH belongs to its private key',
  );
  const certificate = ofKey.find(
    (candidate) =>
      (thumbprint.algorithm === 'sha256' ? candidate.fingerprint256 : candidate.fingerprint)
        .replaceAll(':', '')
        .toLowerCase() === thumbprint.hex,
  );
  assert.ok(
    certificate,
    'MICROSOFT_CERTIFICATE_THUMBPRINT is not the thumbprint of the certificate in MICROSOFT_CERTIFICATE_PRIVATE_KEY_PATH',
  );
  const now = new Date();
  assert.ok(
    certificate.validFromDate <= now && now <= certificate.validToDate,
    `The certificate in MICROSOFT_CERTIFICATE_PRIVATE_KEY_PATH is valid only from ${certificate.validFrom} to ${certificate.validTo}`,
  );
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

function extractTid(accessToken: string): string {
  const parts = accessToken.split('.');
  const rawPayload = parts[1];
  assert.ok(rawPayload !== undefined && parts.length === 3, 'Access token is not a JWT');
  const payload = JSON.parse(Buffer.from(rawPayload, 'base64url').toString('utf-8')) as Record<
    string,
    unknown
  >;
  const tid = payload.tid;
  assert.ok(typeof tid === 'string' && tid.length > 0, 'Access token has no tid claim');
  return tid;
}

export function authorizeTenant(
  accessToken: string,
  allowedTenantIds: string[],
): { allowed: true } | { allowed: false; reason: string } {
  if (allowedTenantIds.length === 0) {
    return { allowed: true };
  }
  const tid = extractTid(accessToken);
  return allowedTenantIds.includes(tid)
    ? { allowed: true }
    : { allowed: false, reason: `Entra tenant ${tid} is not on the allowlist` };
}

function fetchThrough(dispatcher: Dispatcher): UpstreamFetch {
  return (url, options) =>
    // The undici fetch plus dispatcher openid-client's customFetch docs show for proxies.
    undiciFetch(url, { ...options, dispatcher }) as unknown as Promise<Response>;
}

export function createMicrosoftOAuthProvider(
  dispatcher: Dispatcher,
  signInTenantId = 'common',
  allowedTenantIds: string[] = [],
): OAuthProviderConfig {
  const fetch = fetchThrough(dispatcher);

  return {
    name: 'microsoft',
    issuer: microsoftEntraIssuer(signInTenantId),
    scopes: getScopes(),
    fetch,
    loadProfile: (accessToken) => loadMicrosoftGraphProfile(accessToken, fetch),
    profileMapper: (profile) => ({
      id: profile.id,
      username: profile.userPrincipalName,
      email: profile.emails?.[0]?.value,
      displayName: profile.displayName,
      raw: profile,
    }),
    authorizeSignIn: ({ accessToken }) => authorizeTenant(accessToken, allowedTenantIds),
  };
}
