import assert from 'node:assert';
import {
  loadMicrosoftGraphProfile,
  microsoftEntraIssuer,
  type OAuthProviderConfig,
} from '@unique-ag/mcp-oauth';

export const SCOPES = [
  'openid',
  'profile',
  'email',
  'offline_access',
  'User.Read', // (delegated): e1fe6dd8-ba31-4d61-89e7-88639da4683d
  'ChannelMessage.Send', // (delegated): send messages to channels
  'ChatMessage.Send', // (delegated): send messages to chats
  'Chat.ReadBasic', // (delegated): list user's chats
  'Chat.Read', // (delegated): read chat messages
  'Team.ReadBasic.All', // (delegated): list joined teams
  'Channel.ReadBasic.All', // (delegated): list channels in a team
  'ChannelMessage.Read.All', // (delegated): read channel messages
];

export function microsoftOAuthTokenUrl(signInTenantId: string): string {
  return `https://login.microsoftonline.com/${signInTenantId}/oauth2/v2.0/token`;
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

export function createMicrosoftOAuthProvider({
  signInTenantId,
  allowedTenantIds = [],
}: {
  signInTenantId: string;
  allowedTenantIds?: string[];
}): OAuthProviderConfig {
  return {
    name: 'microsoft',
    issuer: microsoftEntraIssuer(signInTenantId),
    scopes: SCOPES,
    loadProfile: (accessToken) => loadMicrosoftGraphProfile(accessToken),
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
