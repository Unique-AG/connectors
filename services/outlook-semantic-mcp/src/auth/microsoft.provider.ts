import assert from 'node:assert';
import { createPrivateKey } from 'node:crypto';
import { readFileSync } from 'node:fs';
import {
  type ClientAuthentication,
  loadMicrosoftGraphProfile,
  microsoftEntraIssuer,
  type OAuthProviderConfig,
  type UpstreamFetch,
} from '@unique-ag/mcp-oauth';
import { type Dispatcher, fetch as undiciFetch } from 'undici';
import { loadFeaturesConfig, type MicrosoftConfig, resolveScopes } from '~/config';

export function getScopes(): string[] {
  return resolveScopes(loadFeaturesConfig());
}

/** How the server proves to Microsoft Entra that it is the App Registration. Reads the key file. */
export function microsoftClientAuthentication(microsoft: MicrosoftConfig): ClientAuthentication {
  if (microsoft.authMode === 'client_secret') {
    return { method: 'client_secret_post', clientSecret: microsoft.clientSecret.value };
  }
  return {
    method: 'private_key_jwt',
    privateKey: createPrivateKey({
      key: readFileSync(microsoft.certificatePrivateKeyPath),
      passphrase: microsoft.certificatePrivateKeyPassword?.value,
    }),
    certificateThumbprint: microsoft.certificateThumbprint,
  };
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
