import * as z from 'zod';
import type { UpstreamFetch } from '../mcp-oauth.module-definition';

const GRAPH_ME_URL = 'https://graph.microsoft.com/v1.0/me/';
const PROFILE_TIMEOUT_MS = 30_000;

const graphUserSchema = z.looseObject({
  id: z.string(),
  displayName: z.string().nullish(),
  givenName: z.string().nullish(),
  surname: z.string().nullish(),
  userPrincipalName: z.string().nullish(),
  mail: z.string().nullish(),
});

type GraphUser = z.infer<typeof graphUserSchema>;

/**
 * The profile passport-microsoft built from Graph `/me`. Services store it as the user's raw
 * profile, so it keeps the same fields.
 */
interface MicrosoftGraphProfile {
  provider: 'microsoft';
  name: { familyName?: string; givenName?: string };
  id: string;
  displayName?: string;
  userPrincipalName?: string;
  emails: { type: 'work'; value: string }[];
  _raw: string;
  _json: GraphUser;
}

export function microsoftEntraIssuer(tenant: string): string {
  return `https://login.microsoftonline.com/${tenant}/v2.0`;
}

export async function loadMicrosoftGraphProfile(
  accessToken: string,
  fetch?: UpstreamFetch,
): Promise<MicrosoftGraphProfile> {
  const request = {
    method: 'GET',
    headers: { Authorization: `Bearer ${accessToken}` },
    body: undefined,
    redirect: 'manual',
    signal: AbortSignal.timeout(PROFILE_TIMEOUT_MS),
  } as const;
  const response = await (fetch
    ? fetch(GRAPH_ME_URL, request)
    : globalThis.fetch(GRAPH_ME_URL, request));
  const body = await response.text();
  if (!response.ok) {
    throw new Error(`Microsoft Graph /me responded with status ${response.status}`);
  }

  const user = graphUserSchema.parse(JSON.parse(body));
  const mail = user.mail?.trim() ? user.mail : undefined;
  return {
    provider: 'microsoft',
    name: { familyName: user.surname ?? undefined, givenName: user.givenName ?? undefined },
    id: user.id,
    displayName: user.displayName ?? undefined,
    userPrincipalName: user.userPrincipalName ?? undefined,
    emails: mail ? [{ type: 'work', value: mail }] : [],
    _raw: body,
    _json: user,
  };
}
