/** biome-ignore-all lint/suspicious/noExplicitAny: Test mock */
import assert from 'node:assert';
import { createLoggerOptions, runWithLogSecrets } from '@unique-ag/logger';
import {
  UpstreamCredentialRevokedError,
  type UpstreamOAuthService,
  type UpstreamTokenRefresh,
} from '@unique-ag/mcp-oauth';
import { and, eq } from 'drizzle-orm';
import pino from 'pino';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { MockDrizzleDatabase, MockEncryptionService } from '../../__mocks__';
import { userProfiles } from '../../db/schema';
import { TokenProvider, TokenRefreshCoolingDownError } from '../token.provider';

const mockRefresh = vi.fn<UpstreamOAuthService['refreshTokens']>();

const refreshed = (accessToken: string, refreshToken?: string): UpstreamTokenRefresh => ({
  outcome: 'refreshed',
  accessToken,
  refreshToken,
});

const rejected = (
  status: number,
  error: string,
  details: { errorDescription?: string; errorCodes?: number[]; retryAfter?: string } = {},
): UpstreamTokenRefresh => ({
  outcome: 'rejected',
  status,
  error,
  ...details,
  retryAfter: details.retryAfter ?? null,
});

const failed = ({
  status,
  retryAfter = null,
  error = { name: 'ClientError', message: 'unexpected HTTP response status code' },
}: Partial<Extract<UpstreamTokenRefresh, { outcome: 'failed' }>> = {}): UpstreamTokenRefresh => ({
  outcome: 'failed',
  status,
  retryAfter,
  error,
});

const connectTimeout = () =>
  failed({
    error: {
      name: 'TypeError',
      message: 'fetch failed',
      cause: {
        name: 'ConnectTimeoutError',
        message: 'Connect Timeout Error',
        code: 'UND_ERR_CONNECT_TIMEOUT',
      },
    },
  });

function assertFailed(refresh: UpstreamTokenRefresh) {
  assert.ok(refresh.outcome === 'failed');
  return refresh;
}

const CREDENTIAL_REJECTIONS = [
  [
    'a wrong client secret (AADSTS7000215)',
    rejected(401, 'invalid_client', {
      errorDescription:
        "AADSTS7000215: Invalid client secret provided. Ensure the secret being sent in the request is the client secret value, not the client secret ID, for a secret added to app 'ba326974-edcf-49ef-bf7a-74b3e0ea450a'.",
      errorCodes: [7000215],
    }),
    'http_401_invalid_client',
  ],
  [
    'a certificate the app registration does not have (AADSTS700027)',
    rejected(401, 'invalid_client', {
      errorDescription:
        'AADSTS700027: The certificate with identifier used to sign the client assertion is not registered on application.',
      errorCodes: [700027],
    }),
    'http_401_invalid_client',
  ],
] as const;

describe('TokenProvider', () => {
  const mockConfig = {
    userProfileId: 'user-profile-123',
    allowedTenantIds: [],
  };

  const mockDependencies = {
    drizzle: new MockDrizzleDatabase(),
    encryptionService: new MockEncryptionService(),
    upstreamOAuth: { refreshTokens: mockRefresh },
  };

  beforeEach(() => {
    vi.clearAllMocks();
    mockRefresh.mockReset();
    // The revoke only clears a row that still holds the grant it refreshed
    mockDependencies.drizzle.__nextUpdateReturningRows = [{ id: 'user-profile-123' }];
  });

  describe('getAccessToken', () => {
    it('returns decrypted access token for valid user', async () => {
      const mockUserProfile = {
        id: 'user-profile-123',
        accessToken: 'ZW5jcnlwdGVkLWFjY2Vzcy10b2tlbg==', // base64 encoded "encrypted-access-token"
      };

      mockDependencies.drizzle.__nextQueryUserProfile = mockUserProfile;

      const unit = new TokenProvider(mockConfig, mockDependencies as any);

      const result = await unit.getAccessToken();

      expect(result).toBe('encrypted-access-token');
      expect(mockDependencies.drizzle.query.userProfiles.findFirst).toHaveBeenCalled();
    });

    it('throws error when user profile not found', async () => {
      mockDependencies.drizzle.__nextQueryUserProfile = undefined;

      const unit = new TokenProvider(mockConfig, mockDependencies as any);

      await expect(unit.getAccessToken()).rejects.toThrow(
        'User profile not found: user-profile-123',
      );
    });

    it('throws error when access token not found', async () => {
      const mockUserProfile = {
        id: 'user-profile-123',
        accessToken: null,
      };

      mockDependencies.drizzle.__nextQueryUserProfile = mockUserProfile;

      const unit = new TokenProvider(mockConfig, mockDependencies as any);

      await expect(unit.getAccessToken()).rejects.toThrow(
        'Access token not found for user: user-profile-123',
      );
    });
  });

  describe('refreshAccessToken', () => {
    it('successfully refreshes access token', async () => {
      const mockUserProfile = {
        id: 'user-profile-123',
        refreshToken: 'ZW5jcnlwdGVkLXJlZnJlc2gtdG9rZW4=', // base64 encoded "encrypted-refresh-token"
      };

      const mockTokenResponse = {
        access_token: 'new-access-token',
        refresh_token: 'new-refresh-token',
      };

      mockDependencies.drizzle.__nextQueryUserProfile = mockUserProfile;

      mockRefresh.mockResolvedValue(
        refreshed(mockTokenResponse.access_token, mockTokenResponse.refresh_token),
      );

      const unit = new TokenProvider(mockConfig, mockDependencies as any);

      const result = await unit.refreshAccessToken('user-profile-123');

      expect(result).toBe('new-access-token');
      expect(mockRefresh).toHaveBeenCalledWith('encrypted-refresh-token');
      expect(mockDependencies.drizzle.update).toHaveBeenCalled();
    });

    it('uses existing refresh token when new one not provided', async () => {
      const mockUserProfile = {
        id: 'user-profile-123',
        refreshToken: 'ZW5jcnlwdGVkLXJlZnJlc2gtdG9rZW4=',
      };

      const mockTokenResponse = {
        access_token: 'new-access-token',
        // No refresh_token in response
      };

      mockDependencies.drizzle.__nextQueryUserProfile = mockUserProfile;

      mockRefresh.mockResolvedValue(refreshed(mockTokenResponse.access_token));

      const unit = new TokenProvider(mockConfig, mockDependencies as any);

      await unit.refreshAccessToken('user-profile-123');

      expect(mockDependencies.drizzle.update).toHaveBeenCalled();
    });

    it('throws error when user profile not found', async () => {
      mockDependencies.drizzle.__nextQueryUserProfile = undefined;

      const unit = new TokenProvider(mockConfig, mockDependencies as any);

      await expect(unit.refreshAccessToken('user-profile-123')).rejects.toThrow(
        'User profile not found: user-profile-123',
      );
    });

    it('asks the user to sign in again, without calling Microsoft, when no refresh token is stored', async () => {
      mockDependencies.drizzle.__nextQueryUserProfile = {
        id: 'user-profile-123',
        accessToken: 'encrypted-access-token',
        refreshToken: null,
      };

      const unit = new TokenProvider(mockConfig, mockDependencies as any);

      await expect(unit.refreshAccessToken('user-profile-123')).rejects.toBeInstanceOf(
        UpstreamCredentialRevokedError,
      );
      expect(mockRefresh).not.toHaveBeenCalled();
    });

    it('clears Graph tokens, revokes the MCP session, and throws on invalid_grant', async () => {
      const mockUserProfile = {
        id: 'user-profile-123',
        refreshToken: 'ZW5jcnlwdGVkLXJlZnJlc2gtdG9rZW4=',
      };
      const onPermanentAuthFailure = vi.fn().mockResolvedValue(undefined);

      mockDependencies.drizzle.__nextQueryUserProfile = mockUserProfile;
      mockRefresh.mockResolvedValue(
        rejected(400, 'invalid_grant', {
          errorDescription: 'AADSTS50173: The provided grant has expired',
        }),
      );

      const unit = new TokenProvider(mockConfig, {
        ...mockDependencies,
        onPermanentAuthFailure,
      } as any);

      await expect(unit.refreshAccessToken('user-profile-123')).rejects.toThrow(
        'AADSTS50173: The provided grant has expired',
      );
      expect(mockDependencies.drizzle.update).toHaveBeenCalled();
      expect(onPermanentAuthFailure).toHaveBeenCalledWith('user-profile-123');
    });

    it('still reports the revoked grant when revoking the MCP session fails', async () => {
      const onPermanentAuthFailure = vi
        .fn()
        .mockRejectedValue(new Error('token store unavailable'));
      mockDependencies.drizzle.__nextQueryUserProfile = {
        id: 'user-profile-123',
        refreshToken: 'ZW5jcnlwdGVkLXJlZnJlc2gtdG9rZW4=',
      };
      mockRefresh.mockResolvedValue(rejected(400, 'invalid_grant'));

      const unit = new TokenProvider(mockConfig, {
        ...mockDependencies,
        onPermanentAuthFailure,
      } as any);

      await expect(unit.refreshAccessToken('user-profile-123')).rejects.toBeInstanceOf(
        UpstreamCredentialRevokedError,
      );
      expect(onPermanentAuthFailure).toHaveBeenCalledWith('user-profile-123');
    });

    it('keeps a grant that a new sign-in stored while Microsoft rejected the old one', async () => {
      const onPermanentAuthFailure = vi.fn().mockResolvedValue(undefined);
      mockDependencies.drizzle.__nextQueryUserProfile = {
        id: 'user-profile-123',
        refreshToken: 'ZW5jcnlwdGVkLXJlZnJlc2gtdG9rZW4=',
      };
      mockDependencies.drizzle.__nextUpdateReturningRows = [];
      mockRefresh.mockResolvedValue(rejected(400, 'invalid_grant'));

      const unit = new TokenProvider(mockConfig, {
        ...mockDependencies,
        onPermanentAuthFailure,
      } as any);

      const refresh = unit.refreshAccessToken('user-profile-123');
      await expect(refresh).rejects.toThrow('the grant was replaced by a new sign-in');
      await expect(refresh).rejects.not.toBeInstanceOf(UpstreamCredentialRevokedError);
      expect(onPermanentAuthFailure).not.toHaveBeenCalled();
    });

    it('clears Graph tokens and revokes the MCP session when the tenant removed the app (AADSTS700016)', async () => {
      const onPermanentAuthFailure = vi.fn().mockResolvedValue(undefined);
      mockDependencies.drizzle.__nextQueryUserProfile = {
        id: 'user-profile-123',
        refreshToken: 'ZW5jcnlwdGVkLXJlZnJlc2gtdG9rZW4=',
      };
      mockRefresh.mockResolvedValue(
        rejected(400, 'unauthorized_client', {
          errorDescription:
            "AADSTS700016: Application with identifier 'ba326974-edcf-49ef-bf7a-74b3e0ea450a' was not found in the directory.",
          errorCodes: [700016],
        }),
      );
      const unit = new TokenProvider(mockConfig, {
        ...mockDependencies,
        onPermanentAuthFailure,
      } as any);

      await expect(unit.refreshAccessToken('user-profile-123')).rejects.toBeInstanceOf(
        UpstreamCredentialRevokedError,
      );
      expect(
        mockDependencies.drizzle.update.mock.results.map(
          (result) => result.value.set.mock.calls[0]?.[0],
        ),
      ).toContainEqual(expect.objectContaining({ accessToken: null, refreshToken: null }));
      expect(onPermanentAuthFailure).toHaveBeenCalledWith('user-profile-123');
    });

    it('throws error when token refresh fails', async () => {
      const mockUserProfile = {
        id: 'user-profile-123',
        refreshToken: 'ZW5jcnlwdGVkLXJlZnJlc2gtdG9rZW4=',
        tokenRefreshFailureCount: 0,
      };

      mockDependencies.drizzle.__nextQueryUserProfile = mockUserProfile;

      mockRefresh.mockResolvedValue(failed({ status: 400 }));

      const unit = new TokenProvider(mockConfig, mockDependencies as any);

      await expect(unit.refreshAccessToken('user-profile-123')).rejects.toThrow(
        'Token refresh failed: http_400',
      );
    });

    it('handles fetch errors gracefully', async () => {
      const mockUserProfile = {
        id: 'user-profile-123',
        refreshToken: 'ZW5jcnlwdGVkLXJlZnJlc2gtdG9rZW4=',
        tokenRefreshFailureCount: 0,
      };

      mockDependencies.drizzle.__nextQueryUserProfile = mockUserProfile;
      mockRefresh.mockResolvedValue(
        failed({ error: { name: 'TypeError', message: 'fetch failed' } }),
      );

      const unit = new TokenProvider(mockConfig, mockDependencies as any);

      await expect(unit.refreshAccessToken('user-profile-123')).rejects.toThrow(
        'Token refresh failed: network_unknown',
      );
    });
  });

  describe('refreshAccessToken sharing', () => {
    const storedProfile = {
      id: 'user-profile-123',
      accessToken: Buffer.from('stored-access-token').toString('base64'),
      refreshToken: 'ZW5jcnlwdGVkLXJlZnJlc2gtdG9rZW4=',
      tokenRefreshFailureCount: 0,
      tokenRefreshRetryAt: null,
    };

    beforeEach(() => {
      mockDependencies.drizzle.__nextQueryUserProfile = storedProfile;
      mockRefresh.mockResolvedValue(refreshed('new-access-token'));
    });

    it('calls Microsoft once for concurrent refreshes of the same user', async () => {
      const results = await Promise.all([
        new TokenProvider(mockConfig, mockDependencies as any).refreshAccessToken(
          'user-profile-123',
        ),
        new TokenProvider(mockConfig, mockDependencies as any).refreshAccessToken(
          'user-profile-123',
        ),
      ]);

      expect(results).toEqual(['new-access-token', 'new-access-token']);
      expect(mockRefresh).toHaveBeenCalledTimes(1);
    });

    it('calls Microsoft again once the shared refresh has settled', async () => {
      const unit = new TokenProvider(mockConfig, mockDependencies as any);

      await unit.refreshAccessToken('user-profile-123');
      await unit.refreshAccessToken('user-profile-123');

      expect(mockRefresh).toHaveBeenCalledTimes(2);
    });

    it('reuses the stored access token when Graph rejected an older one', async () => {
      const unit = new TokenProvider(mockConfig, mockDependencies as any);

      await expect(unit.refreshAccessToken('user-profile-123', 'older-access-token')).resolves.toBe(
        'stored-access-token',
      );
      expect(mockRefresh).not.toHaveBeenCalled();
    });

    it('refreshes for a request whose token is the stored one while another reuses it', async () => {
      const results = await Promise.all([
        new TokenProvider(mockConfig, mockDependencies as any).refreshAccessToken(
          'user-profile-123',
          'older-access-token',
        ),
        new TokenProvider(mockConfig, mockDependencies as any).refreshAccessToken(
          'user-profile-123',
          'stored-access-token',
        ),
      ]);

      expect(results).toEqual(['stored-access-token', 'new-access-token']);
      expect(mockRefresh).toHaveBeenCalledTimes(1);
    });

    it('shares one refresh between requests that both rejected the stored token', async () => {
      const results = await Promise.all([
        new TokenProvider(mockConfig, mockDependencies as any).refreshAccessToken(
          'user-profile-123',
          'stored-access-token',
        ),
        new TokenProvider(mockConfig, mockDependencies as any).refreshAccessToken(
          'user-profile-123',
          'stored-access-token',
        ),
      ]);

      expect(results).toEqual(['new-access-token', 'new-access-token']);
      expect(mockRefresh).toHaveBeenCalledTimes(1);
    });

    it('refreshes when Graph rejected the stored access token', async () => {
      const unit = new TokenProvider(mockConfig, mockDependencies as any);

      await expect(
        unit.refreshAccessToken('user-profile-123', 'stored-access-token'),
      ).resolves.toBe('new-access-token');
      expect(mockRefresh).toHaveBeenCalledTimes(1);
    });
  });

  describe('refreshAccessToken backoff', () => {
    const now = new Date('2026-11-24T00:00:00.000Z');
    const minutesFromNow = (minutes: number) => new Date(now.getTime() + minutes * 60_000);

    const savedUpdates = () =>
      mockDependencies.drizzle.update.mock.results.map(
        (result) => result.value.set.mock.calls[0]?.[0],
      );

    const profileWithFailures = (
      tokenRefreshFailureCount: number,
      tokenRefreshRetryAt: Date | null = null,
    ) => ({
      id: 'user-profile-123',
      refreshToken: 'ZW5jcnlwdGVkLXJlZnJlc2gtdG9rZW4=',
      tokenRefreshFailureCount,
      tokenRefreshRetryAt,
    });

    beforeEach(() => {
      vi.useFakeTimers({ now, toFake: ['Date'] });
    });

    afterEach(() => {
      vi.useRealTimers();
    });

    it('skips Microsoft while a previous failure is backing off', async () => {
      mockDependencies.drizzle.__nextQueryUserProfile = profileWithFailures(1, minutesFromNow(1));
      const unit = new TokenProvider(mockConfig, mockDependencies as any);

      await expect(unit.refreshAccessToken('user-profile-123')).rejects.toBeInstanceOf(
        TokenRefreshCoolingDownError,
      );
      expect(mockRefresh).not.toHaveBeenCalled();
    });

    it('calls Microsoft once the backoff has passed', async () => {
      mockDependencies.drizzle.__nextQueryUserProfile = profileWithFailures(1, minutesFromNow(-1));
      mockRefresh.mockResolvedValue(refreshed('new-access-token'));
      const unit = new TokenProvider(mockConfig, mockDependencies as any);

      await expect(unit.refreshAccessToken('user-profile-123')).resolves.toBe('new-access-token');
      expect(savedUpdates()).toEqual([
        expect.objectContaining({
          tokenRefreshFailedAt: null,
          tokenRefreshFailureCount: 0,
          tokenRefreshFailureCode: null,
          tokenRefreshRetryAt: null,
        }),
      ]);
    });

    it('backs off one minute after a first network failure', async () => {
      mockDependencies.drizzle.__nextQueryUserProfile = profileWithFailures(0);
      mockRefresh.mockResolvedValue(connectTimeout());
      const unit = new TokenProvider(mockConfig, mockDependencies as any);

      await expect(unit.refreshAccessToken('user-profile-123')).rejects.toThrow(
        'Token refresh failed: network_UND_ERR_CONNECT_TIMEOUT',
      );
      expect(savedUpdates()).toEqual([
        {
          tokenRefreshFailedAt: now,
          tokenRefreshFailureCount: 1,
          tokenRefreshFailureCode: 'network_UND_ERR_CONNECT_TIMEOUT',
          tokenRefreshRetryAt: minutesFromNow(1),
        },
      ]);
    });

    it.each([
      ['a server error', failed({ status: 503 }), 'http_503'],
      ['a rejected credential', CREDENTIAL_REJECTIONS[0][1], CREDENTIAL_REJECTIONS[0][2]],
    ])(
      'doubles the backoff with each consecutive failure on %s',
      async (_name, outcome, failureCode) => {
        mockDependencies.drizzle.__nextQueryUserProfile = profileWithFailures(3);
        mockRefresh.mockResolvedValue(outcome);
        const unit = new TokenProvider(mockConfig, mockDependencies as any);

        await expect(unit.refreshAccessToken('user-profile-123')).rejects.toThrow(
          `Token refresh failed: ${failureCode}`,
        );
        expect(savedUpdates()).toEqual([
          expect.objectContaining({
            tokenRefreshFailureCount: 4,
            tokenRefreshFailureCode: failureCode,
            tokenRefreshRetryAt: minutesFromNow(8),
          }),
        ]);
      },
    );

    it('caps the backoff at 30 minutes', async () => {
      mockDependencies.drizzle.__nextQueryUserProfile = profileWithFailures(9);
      mockRefresh.mockResolvedValue(failed({ status: 500 }));
      const unit = new TokenProvider(mockConfig, mockDependencies as any);

      await expect(unit.refreshAccessToken('user-profile-123')).rejects.toThrow();
      expect(savedUpdates()).toEqual([
        expect.objectContaining({
          tokenRefreshFailureCode: 'http_500',
          tokenRefreshRetryAt: minutesFromNow(30),
        }),
      ]);
    });

    it('waits as long as the Retry-After header asks', async () => {
      mockDependencies.drizzle.__nextQueryUserProfile = profileWithFailures(0);
      mockRefresh.mockResolvedValue(failed({ status: 429, retryAfter: '300' }));
      const unit = new TokenProvider(mockConfig, mockDependencies as any);

      await expect(unit.refreshAccessToken('user-profile-123')).rejects.toThrow();
      expect(savedUpdates()).toEqual([
        expect.objectContaining({
          tokenRefreshFailureCode: 'http_429',
          tokenRefreshRetryAt: minutesFromNow(5),
        }),
      ]);
    });

    it('waits until a Retry-After given as an HTTP date', async () => {
      mockDependencies.drizzle.__nextQueryUserProfile = profileWithFailures(0);
      mockRefresh.mockResolvedValue(
        failed({ status: 503, retryAfter: minutesFromNow(5).toUTCString() }),
      );
      const unit = new TokenProvider(mockConfig, mockDependencies as any);

      await expect(unit.refreshAccessToken('user-profile-123')).rejects.toThrow();
      expect(savedUpdates()).toEqual([
        expect.objectContaining({ tokenRefreshRetryAt: minutesFromNow(5) }),
      ]);
    });

    it('waits a Retry-After longer than 30 minutes in full', async () => {
      mockDependencies.drizzle.__nextQueryUserProfile = profileWithFailures(0);
      mockRefresh.mockResolvedValue(failed({ status: 503, retryAfter: '3600' }));
      const unit = new TokenProvider(mockConfig, mockDependencies as any);

      await expect(unit.refreshAccessToken('user-profile-123')).rejects.toThrow();
      expect(savedUpdates()).toEqual([
        expect.objectContaining({ tokenRefreshRetryAt: minutesFromNow(60) }),
      ]);
    });

    it('backs off when the token response cannot be used', async () => {
      mockDependencies.drizzle.__nextQueryUserProfile = profileWithFailures(0);
      mockRefresh.mockResolvedValue(
        failed({
          error: {
            name: 'ClientError',
            message: 'parsing error occured',
            code: 'OAUTH_PARSE_ERROR',
          },
        }),
      );
      const unit = new TokenProvider(mockConfig, mockDependencies as any);

      await expect(unit.refreshAccessToken('user-profile-123')).rejects.toThrow(
        'Token refresh failed: oauth_parse_error',
      );
      expect(savedUpdates()).toEqual([
        expect.objectContaining({
          tokenRefreshFailureCode: 'oauth_parse_error',
          tokenRefreshRetryAt: minutesFromNow(1),
        }),
      ]);
    });

    it('logs what mcp-oauth reported about a failed refresh', async () => {
      mockDependencies.drizzle.__nextQueryUserProfile = profileWithFailures(0);
      const refresh = connectTimeout();
      mockRefresh.mockResolvedValue(refresh);
      const unit = new TokenProvider(mockConfig, mockDependencies as any);

      await expect(unit.refreshAccessToken('user-profile-123')).rejects.toThrow();

      // Private logger: the global test setup mocks Nest's Logger per instance.
      expect((unit as any).logger.error).toHaveBeenCalledWith(
        expect.objectContaining({
          failureCode: 'network_UND_ERR_CONNECT_TIMEOUT',
          error: assertFailed(refresh).error,
        }),
      );
    });

    it('records the failure only on the grant it tried to refresh', async () => {
      mockDependencies.drizzle.__nextQueryUserProfile = profileWithFailures(0);
      mockRefresh.mockResolvedValue(connectTimeout());
      const unit = new TokenProvider(mockConfig, mockDependencies as any);

      await expect(unit.refreshAccessToken('user-profile-123')).rejects.toThrow();
      const [update] = mockDependencies.drizzle.update.mock.results;
      expect(update?.value.where).toHaveBeenCalledWith(
        and(
          eq(userProfiles.id, 'user-profile-123'),
          eq(userProfiles.refreshToken, 'ZW5jcnlwdGVkLXJlZnJlc2gtdG9rZW4='),
        ),
      );
    });

    it('stores refreshed tokens only on the grant it refreshed', async () => {
      mockDependencies.drizzle.__nextQueryUserProfile = profileWithFailures(0);
      mockRefresh.mockResolvedValue(refreshed('new-access-token'));
      const unit = new TokenProvider(mockConfig, mockDependencies as any);

      await expect(unit.refreshAccessToken('user-profile-123')).resolves.toBe('new-access-token');
      const [update] = mockDependencies.drizzle.update.mock.results;
      expect(update?.value.where).toHaveBeenCalledWith(
        and(
          eq(userProfiles.id, 'user-profile-123'),
          eq(userProfiles.refreshToken, 'ZW5jcnlwdGVkLXJlZnJlc2gtdG9rZW4='),
        ),
      );
    });

    it("logs Microsoft's error code but not its description", async () => {
      mockDependencies.drizzle.__nextQueryUserProfile = profileWithFailures(0);
      mockRefresh.mockResolvedValue(
        rejected(400, 'invalid_scope', {
          errorDescription: 'AADSTS70011: scope is invalid for app 11111111-2222',
          errorCodes: [70011],
        }),
      );
      const unit = new TokenProvider(mockConfig, mockDependencies as any);

      await expect(unit.refreshAccessToken('user-profile-123')).rejects.toThrow();

      // Private logger: the global test setup mocks Nest's Logger per instance.
      const errorLog = (unit as any).logger.error;
      const logged = JSON.stringify(errorLog.mock.calls);
      expect(errorLog).toHaveBeenCalledWith(
        expect.objectContaining({ failureCode: 'http_400_invalid_scope', aadstsCodes: [70011] }),
      );
      expect(logged).not.toContain('AADSTS70011:');
    });

    it.each(CREDENTIAL_REJECTIONS)(
      'keeps the tokens and the MCP session and backs off on %s',
      async (_name, rejection, failureCode) => {
        const onPermanentAuthFailure = vi.fn();
        mockDependencies.drizzle.__nextQueryUserProfile = profileWithFailures(0);
        mockRefresh.mockResolvedValue(rejection);
        const unit = new TokenProvider(mockConfig, {
          ...mockDependencies,
          onPermanentAuthFailure,
        } as any);

        const refresh = unit.refreshAccessToken('user-profile-123');
        await expect(refresh).rejects.toThrow(`Token refresh failed: ${failureCode}`);
        await expect(refresh).rejects.not.toBeInstanceOf(UpstreamCredentialRevokedError);
        expect(savedUpdates()).toEqual([
          {
            tokenRefreshFailedAt: now,
            tokenRefreshFailureCount: 1,
            tokenRefreshFailureCode: failureCode,
            tokenRefreshRetryAt: minutesFromNow(1),
          },
        ]);
        expect(onPermanentAuthFailure).not.toHaveBeenCalled();
      },
    );

    it('keeps the tokens and the MCP session on a transient failure', async () => {
      const onPermanentAuthFailure = vi.fn();
      mockDependencies.drizzle.__nextQueryUserProfile = profileWithFailures(0);
      mockRefresh.mockResolvedValue(connectTimeout());
      const unit = new TokenProvider(mockConfig, {
        ...mockDependencies,
        onPermanentAuthFailure,
      } as any);

      await expect(unit.refreshAccessToken('user-profile-123')).rejects.toThrow();
      expect(savedUpdates()).not.toContainEqual(expect.objectContaining({ accessToken: null }));
      expect(onPermanentAuthFailure).not.toHaveBeenCalled();
    });
  });

  describe('refreshAccessToken with a tenant allowlist', () => {
    const LISTED_TENANT = 'd050ee55-f842-4802-8263-d802dc017162';
    const OTHER_TENANT = '79a9ddfe-a4f3-4307-8086-471132901889';

    const entraAccessToken = (tid: string) =>
      `eyJ0eXAiOiJKV1QiLCJhbGciOiJSUzI1NiJ9.${Buffer.from(JSON.stringify({ tid })).toString('base64url')}.signature`;

    const savedTokens = () =>
      mockDependencies.drizzle.update.mock.results.map(
        (result) => result.value.set.mock.calls[0]?.[0],
      );

    beforeEach(() => {
      mockDependencies.drizzle.__nextQueryUserProfile = {
        id: 'user-profile-123',
        refreshToken: 'ZW5jcnlwdGVkLXJlZnJlc2gtdG9rZW4=',
      };
    });

    it('stores the refreshed token of a listed tenant', async () => {
      const accessToken = entraAccessToken(LISTED_TENANT);
      mockRefresh.mockResolvedValue(refreshed(accessToken));

      const unit = new TokenProvider(
        { ...mockConfig, allowedTenantIds: [LISTED_TENANT] },
        mockDependencies as any,
      );

      await expect(unit.refreshAccessToken('user-profile-123')).resolves.toBe(accessToken);
      expect(savedTokens()).toEqual([expect.objectContaining({ accessToken: expect.any(String) })]);
    });

    it('clears the Graph tokens and revokes the MCP session of a tenant no longer listed', async () => {
      const onPermanentAuthFailure = vi.fn().mockResolvedValue(undefined);
      mockRefresh.mockResolvedValue(refreshed(entraAccessToken(OTHER_TENANT)));

      const unit = new TokenProvider({ ...mockConfig, allowedTenantIds: [LISTED_TENANT] }, {
        ...mockDependencies,
        onPermanentAuthFailure,
      } as any);

      await expect(unit.refreshAccessToken('user-profile-123')).rejects.toThrow(
        `Entra tenant ${OTHER_TENANT} is not on the allowlist`,
      );
      expect(savedTokens()).toEqual([{ accessToken: null, refreshToken: null }]);
      expect(onPermanentAuthFailure).toHaveBeenCalledWith('user-profile-123');
    });
  });

  describe('log redaction', () => {
    function createCapturingLogger() {
      const pinoHttpOptions = createLoggerOptions().pinoHttp;
      assert.ok(
        typeof pinoHttpOptions === 'object' &&
          pinoHttpOptions !== null &&
          'hooks' in pinoHttpOptions,
        'Expected pinoHttp options with hooks',
      );
      const lines: string[] = [];
      const logger = pino({ hooks: pinoHttpOptions.hooks }, { write: (line) => lines.push(line) });
      return { logger, lines };
    }

    it('redacts the access token from what the request logs after reading it', async () => {
      mockDependencies.drizzle.__nextQueryUserProfile = {
        id: 'user-profile-123',
        accessToken: 'ZW5jcnlwdGVkLWFjY2Vzcy10b2tlbg==',
      };
      const unit = new TokenProvider(mockConfig, mockDependencies as any);
      const { logger, lines } = createCapturingLogger();

      await runWithLogSecrets([], async () => {
        const accessToken = await unit.getAccessToken();
        logger.error(`Graph rejected ${accessToken}`);
      });

      expect(JSON.parse(lines[0] ?? '{}').msg).toBe('Graph rejected [Redacted]');
    });

    it('redacts the old and new tokens from what the request logs after a refresh', async () => {
      mockDependencies.drizzle.__nextQueryUserProfile = {
        id: 'user-profile-123',
        refreshToken: 'ZW5jcnlwdGVkLXJlZnJlc2gtdG9rZW4=',
      };
      mockRefresh.mockResolvedValueOnce(refreshed('new-access-token', 'new-refresh-token'));
      const unit = new TokenProvider(mockConfig, mockDependencies as any);
      const { logger, lines } = createCapturingLogger();

      await runWithLogSecrets([], async () => {
        await unit.refreshAccessToken('user-profile-123');
        logger.error('tokens encrypted-refresh-token new-access-token new-refresh-token');
      });

      expect(JSON.parse(lines[0] ?? '{}').msg).toBe('tokens [Redacted] [Redacted] [Redacted]');
    });
  });
});
