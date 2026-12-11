import type { UpstreamFetch } from '../mcp-oauth.module-definition';

export const FAKE_ISSUER = 'https://idp.example';
export const FAKE_AUTHORIZATION_ENDPOINT = `${FAKE_ISSUER}/authorize`;
export const FAKE_TOKEN_ENDPOINT = `${FAKE_ISSUER}/token`;

interface FakeTokenRequest {
  url: string;
  body: URLSearchParams;
}

interface FakeIdentityProvider {
  fetch: UpstreamFetch;
  tokenRequests: FakeTokenRequest[];
}

/**
 * Answers the discovery and token requests openid-client sends, so tests run the real client
 * without a network.
 */
export function createFakeIdentityProvider({
  tokenResponse = {
    access_token: 'mock-access-token',
    refresh_token: 'mock-refresh-token',
    token_type: 'Bearer',
    expires_in: 3600,
  },
  tokenStatus = 200,
}: {
  tokenResponse?: Record<string, unknown>;
  tokenStatus?: number;
} = {}): FakeIdentityProvider {
  const tokenRequests: FakeTokenRequest[] = [];

  const fetch: UpstreamFetch = async (url, options) => {
    if (url === `${FAKE_ISSUER}/.well-known/openid-configuration`) {
      return Response.json({
        issuer: FAKE_ISSUER,
        authorization_endpoint: FAKE_AUTHORIZATION_ENDPOINT,
        token_endpoint: FAKE_TOKEN_ENDPOINT,
      });
    }
    if (url === FAKE_TOKEN_ENDPOINT) {
      tokenRequests.push({ url, body: new URLSearchParams(String(options.body)) });
      return Response.json(tokenResponse, { status: tokenStatus });
    }
    return new Response(null, { status: 404 });
  };

  return { fetch, tokenRequests };
}
