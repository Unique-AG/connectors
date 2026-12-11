import type { OAuthProviderConfig } from '../interfaces/oauth-provider.interface';
import { createFakeIdentityProvider, FAKE_ISSUER } from './fake-identity-provider';

export const mockProviderProfile = {
  id: 'user-123',
  username: 'testuser',
  displayName: 'Test User',
  emails: [{ value: 'test@example.com' }],
};

export const createMockOAuthProvider = (
  overrides: Partial<OAuthProviderConfig> = {},
): OAuthProviderConfig => ({
  name: 'test-provider',
  issuer: FAKE_ISSUER,
  scopes: ['openid', 'offline_access'],
  fetch: createFakeIdentityProvider().fetch,
  loadProfile: async () => mockProviderProfile,
  profileMapper: (profile) => ({
    id: profile.id,
    username: profile.username,
    displayName: profile.displayName,
    email: profile.emails?.[0]?.value,
    avatarUrl: profile.photos?.[0]?.value,
    raw: profile,
  }),
  ...overrides,
});
