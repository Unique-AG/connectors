import assert from 'node:assert';
import { AesGcmEncryptionService } from '@unique-ag/aes-gcm-encryption';
import { addLogSecrets } from '@unique-ag/logger';
import {
  isPermanentUpstreamOAuthError,
  UpstreamCredentialRevokedError,
  type UpstreamOAuthService,
  type UpstreamTokenRefresh,
} from '@unique-ag/mcp-oauth';
import {
  AuthenticationProvider,
  AuthenticationProviderOptions,
} from '@microsoft/microsoft-graph-client';
import { Logger } from '@nestjs/common';
import { and, eq, isNull } from 'drizzle-orm';
import { authorizeTenant } from '../auth/microsoft.provider';
import { DrizzleDatabase } from '../db/drizzle.module';
import { CLEARED_TOKEN_REFRESH_BACKOFF, userProfiles } from '../db/schema';
import { parseRetryAfterMs } from '../utils/parse-retry-after-ms';
import { isAppLevelOAuthError } from './is-app-level-oauth-error';

export class TokenProvider implements AuthenticationProvider {
  private readonly logger = new Logger(TokenProvider.name);
  private readonly userProfileId: string;
  private readonly allowedTenantIds: string[];
  private readonly drizzle: DrizzleDatabase;
  private readonly encryptionService: AesGcmEncryptionService;
  private readonly upstreamOAuth: Pick<UpstreamOAuthService, 'refreshTokens'>;
  private readonly onPermanentAuthFailure?: (userProfileId: string) => Promise<void>;

  public constructor(
    { userProfileId, allowedTenantIds }: { userProfileId: string; allowedTenantIds: string[] },
    {
      drizzle,
      encryptionService,
      upstreamOAuth,
      onPermanentAuthFailure,
    }: {
      drizzle: DrizzleDatabase;
      encryptionService: AesGcmEncryptionService;
      upstreamOAuth: Pick<UpstreamOAuthService, 'refreshTokens'>;
      onPermanentAuthFailure?: (userProfileId: string) => Promise<void>;
    },
  ) {
    this.userProfileId = userProfileId;
    this.allowedTenantIds = allowedTenantIds;
    this.drizzle = drizzle;
    this.encryptionService = encryptionService;
    this.upstreamOAuth = upstreamOAuth;
    this.onPermanentAuthFailure = onPermanentAuthFailure;
  }

  public async getAccessToken(
    _authenticationProviderOptions?: AuthenticationProviderOptions,
  ): Promise<string> {
    const userProfile = await this.drizzle.query.userProfiles.findFirst({
      where: eq(userProfiles.id, this.userProfileId),
    });

    assert.ok(userProfile, `User profile not found: ${this.userProfileId}`);
    assert.ok(userProfile.accessToken, `Access token not found for user: ${this.userProfileId}`);

    const accessToken = this.encryptionService
      .decryptFromString(userProfile.accessToken)
      .toString('utf-8');
    addLogSecrets([accessToken]);

    // Return the access token directly
    // If the token is expired, the Microsoft Graph SDK will handle the error
    // when making actual API calls, and you can implement retry logic there
    return accessToken;
  }

  /**
   * One refresh per user across the process. A request whose rejected token was already replaced
   * reuses the stored one.
   */
  public async refreshAccessToken(
    userProfileId: string,
    rejectedAccessToken?: string,
  ): Promise<string> {
    const inFlight = inFlightRefreshes.get(userProfileId);
    if (inFlight) {
      return inFlight;
    }
    if (rejectedAccessToken) {
      const storedAccessToken = await this.readStoredAccessToken(userProfileId);
      if (storedAccessToken && storedAccessToken !== rejectedAccessToken) {
        this.logger.debug({
          msg: 'Microsoft Graph access token was already refreshed, reusing the stored one',
          userProfileId,
        });
        return storedAccessToken;
      }
    }
    // Another request may have started the refresh while the stored token was read.
    const startedMeanwhile = inFlightRefreshes.get(userProfileId);
    if (startedMeanwhile) {
      return startedMeanwhile;
    }
    const refresh = this.refreshOnce(userProfileId, rejectedAccessToken).finally(() =>
      inFlightRefreshes.delete(userProfileId),
    );
    inFlightRefreshes.set(userProfileId, refresh);
    return refresh;
  }

  private async readStoredAccessToken(userProfileId: string): Promise<string | undefined> {
    const userProfile = await this.drizzle.query.userProfiles.findFirst({
      where: eq(userProfiles.id, userProfileId),
    });
    return this.decryptAccessToken(userProfile);
  }

  private decryptAccessToken(userProfile: UserProfile | undefined): string | undefined {
    if (!userProfile?.accessToken) {
      return undefined;
    }
    const accessToken = this.encryptionService
      .decryptFromString(userProfile.accessToken)
      .toString('utf-8');
    addLogSecrets([accessToken]);
    return accessToken;
  }

  private async refreshOnce(userProfileId: string, rejectedAccessToken?: string): Promise<string> {
    const userProfile = await this.drizzle.query.userProfiles.findFirst({
      where: eq(userProfiles.id, userProfileId),
    });

    assert.ok(userProfile, `User profile not found: ${userProfileId}`);
    if (!userProfile.refreshToken) {
      // Another request already cleared this grant and revoked the session.
      if (!userProfile.accessToken) {
        throw new UpstreamCredentialRevokedError(SIGN_IN_EXPIRED_REASON);
      }
      // A sign-in that landed after the rejected token was read is kept, not revoked.
      const storedAccessToken = this.decryptAccessToken(userProfile);
      assert.ok(storedAccessToken, 'The stored access token was checked above');
      if (rejectedAccessToken && storedAccessToken !== rejectedAccessToken) {
        return storedAccessToken;
      }
      // Signed in without offline_access: the only way to a new Graph token is a new sign-in.
      return await this.revokeUpstreamCredential(userProfile, {
        reason: SIGN_IN_EXPIRED_REASON,
        failureCode: 'no_refresh_token',
        logMessage:
          'Microsoft rejected the access token and no refresh token is stored; cleared the Graph token and revoked the MCP session so the user signs in again',
      });
    }

    if (userProfile.tokenRefreshRetryAt && userProfile.tokenRefreshRetryAt > new Date()) {
      throw new TokenRefreshCoolingDownError(userProfile.tokenRefreshRetryAt);
    }

    const refreshToken = this.encryptionService
      .decryptFromString(userProfile.refreshToken)
      .toString('utf-8');
    addLogSecrets([refreshToken]);

    const refreshed = await this.upstreamOAuth.refreshTokens(refreshToken);

    if (refreshed.outcome === 'failed') {
      return await this.recordTransientFailure(userProfile, {
        failureCode: failedRefreshCode(refreshed),
        retryAfterMs: parseRetryAfterMs(refreshed.retryAfter),
        error: refreshed.error,
      });
    }

    if (refreshed.outcome === 'rejected') {
      const failureCode = `http_${refreshed.status}_${refreshed.error}`;
      // A dead grant does not succeed on retry, nor does an app the user's tenant deleted or disabled.
      if (isPermanentUpstreamOAuthError(refreshed.error) || isAppLevelOAuthError(refreshed.error)) {
        return await this.revokeUpstreamCredential(userProfile, {
          reason: refreshed.errorDescription,
          failureCode,
          aadstsCodes: refreshed.errorCodes,
        });
      }

      return await this.recordTransientFailure(userProfile, {
        failureCode,
        aadstsCodes: refreshed.errorCodes,
        retryAfterMs: parseRetryAfterMs(refreshed.retryAfter),
      });
    }

    addLogSecrets([
      refreshed.accessToken,
      ...(refreshed.refreshToken ? [refreshed.refreshToken] : []),
    ]);

    const tenant = authorizeTenant(refreshed.accessToken, this.allowedTenantIds);
    if (!tenant.allowed) {
      return await this.revokeUpstreamCredential(userProfile, {
        reason: tenant.reason,
        failureCode: 'tenant_not_allowed',
      });
    }

    const encryptedAccessToken = this.encryptionService.encryptToString(refreshed.accessToken);
    // Keep old refresh token if new one not provided
    const encryptedRefreshToken = refreshed.refreshToken
      ? this.encryptionService.encryptToString(refreshed.refreshToken)
      : userProfile.refreshToken;

    await this.drizzle
      .update(userProfiles)
      .set({
        accessToken: encryptedAccessToken,
        refreshToken: encryptedRefreshToken,
        ...CLEARED_TOKEN_REFRESH_BACKOFF,
      })
      // A sign-in that stored a new grant meanwhile keeps it; the token refreshed here still works.
      .where(isSameGrant(userProfile));

    this.logger.debug({
      msg: 'Successfully refreshed Microsoft Graph API access token',
      userProfileId,
      tokenRefreshSuccess: true,
      action: 'token_refresh_completed',
    });
    return refreshed.accessToken;
  }

  /** Backs off by Retry-After, else 1, 2, 4… minutes capped at 30, on the grant it tried only. */
  private async recordTransientFailure(
    userProfile: UserProfile,
    {
      failureCode,
      aadstsCodes,
      retryAfterMs,
      error,
    }: {
      failureCode: string;
      aadstsCodes?: number[];
      retryAfterMs: number | null;
      /** Already stripped of tokens and of the provider's text by mcp-oauth. */
      error?: Extract<UpstreamTokenRefresh, { outcome: 'failed' }>['error'];
    },
  ): Promise<never> {
    const failureCount = userProfile.tokenRefreshFailureCount + 1;
    const backoffMs =
      retryAfterMs ??
      Math.min(MIN_REFRESH_BACKOFF_MS * 2 ** (failureCount - 1), MAX_REFRESH_BACKOFF_MS);
    const failedAt = new Date();
    const retryAt = new Date(failedAt.getTime() + backoffMs);

    await this.drizzle
      .update(userProfiles)
      .set({
        tokenRefreshFailedAt: failedAt,
        tokenRefreshFailureCount: failureCount,
        tokenRefreshFailureCode: failureCode,
        tokenRefreshRetryAt: retryAt,
      })
      .where(isSameGrant(userProfile));

    this.logger.error({
      msg: 'Failed to refresh Microsoft Graph API access token for user',
      userProfileId: userProfile.id,
      tokenRefreshFailed: true,
      errorSource: 'microsoft_graph_api',
      failureCode,
      aadstsCodes,
      failureCount,
      retryAt: retryAt.toISOString(),
      error,
    });
    throw new Error(`Token refresh failed: ${failureCode}`);
  }

  private async revokeUpstreamCredential(
    userProfile: UserProfile,
    {
      reason,
      failureCode,
      aadstsCodes,
      logMessage = 'Microsoft grant is permanently invalid; cleared the Graph tokens and revoked the MCP session',
    }: { reason?: string; failureCode: string; aadstsCodes?: number[]; logMessage?: string },
  ): Promise<never> {
    const cleared = await this.drizzle
      .update(userProfiles)
      .set({ accessToken: null, refreshToken: null })
      .where(isSameGrant(userProfile))
      .returning({ id: userProfiles.id });

    if (!cleared.length) {
      this.logger.warn({
        msg: 'Microsoft rejected a grant that a new sign-in has since replaced; kept the new grant and the MCP session',
        userProfileId: userProfile.id,
        failureCode,
        aadstsCodes,
      });
      throw new Error('Token refresh failed: the grant was replaced by a new sign-in');
    }

    // The Graph tokens are gone either way, so callers still learn the grant is revoked and clean up.
    try {
      await this.onPermanentAuthFailure?.(userProfile.id);
    } catch (err) {
      this.logger.error({
        msg: 'Failed to revoke the MCP session of a user whose Microsoft grant is permanently invalid',
        userProfileId: userProfile.id,
        err,
      });
    }
    this.logger.warn({
      msg: logMessage,
      userProfileId: userProfile.id,
      failureCode,
      aadstsCodes,
    });
    throw new UpstreamCredentialRevokedError(reason);
  }
}

const SIGN_IN_EXPIRED_REASON =
  'the Microsoft sign-in has expired and the server keeps no refresh token';

const MIN_REFRESH_BACKOFF_MS = 60_000;
const MAX_REFRESH_BACKOFF_MS = 30 * 60_000;

const inFlightRefreshes = new Map<string, Promise<string>>();

type UserProfile = typeof userProfiles.$inferSelect;

// Matches the row only while it still holds the refresh token this refresh read.
// A grant without a refresh token is told apart from a later sign-in by its access token.
const isSameGrant = (userProfile: UserProfile) =>
  and(
    eq(userProfiles.id, userProfile.id),
    userProfile.refreshToken
      ? eq(userProfiles.refreshToken, userProfile.refreshToken)
      : and(
          isNull(userProfiles.refreshToken),
          eq(userProfiles.accessToken, userProfile.accessToken ?? ''),
        ),
  );

export class TokenRefreshCoolingDownError extends Error {
  public constructor(public readonly retryAt: Date) {
    super(`Microsoft token refresh is backing off until ${retryAt.toISOString()}`);
    this.name = 'TokenRefreshCoolingDownError';
  }
}

/**
 * A refresh that got no OAuth answer: an error status, no connection (network_ plus Node's error
 * code), or a response openid-client could not use, such as one without an access token.
 */
const failedRefreshCode = ({
  status,
  error,
}: Extract<UpstreamTokenRefresh, { outcome: 'failed' }>): string => {
  if (status !== undefined) {
    return `http_${status}`;
  }
  if (error.name === 'TypeError' && error.code === undefined) {
    return `network_${error.cause?.code ?? 'unknown'}`;
  }
  return (error.code ?? 'unknown').toLowerCase();
};
