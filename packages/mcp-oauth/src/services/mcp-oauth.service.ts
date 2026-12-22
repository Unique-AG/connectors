import assert from 'node:assert';
import { createHash, createHmac, randomBytes } from 'node:crypto';
import { Inject, Injectable, Logger, UnauthorizedException } from '@nestjs/common';
import {
  type IntrospectionResponse,
  type IntrospectRequestDto,
} from '../dtos/introspect-request.dto';
import { type RevokeRequestDto } from '../dtos/revoke-request.dto';
import { TokenRequestDto } from '../dtos/token-request.dto';
import { OAuthTokenError } from '../errors/oauth-token.error';
import type { IOAuthStore } from '../interfaces/io-auth-store.interface';
import type { OAuthSession } from '../interfaces/oauth-provider.interface';
import {
  MCP_OAUTH_MODULE_OPTIONS_RESOLVED_TOKEN,
  type McpOAuthModuleOptions,
  OAUTH_STORE_TOKEN,
} from '../mcp-oauth.module-definition';
import { encodeProviderState } from '../utils/provider-state';
import { ClientService } from './client.service';
import { OpaqueTokenService } from './opaque-token.service';
import { UpstreamUser } from './upstream-oauth.service';

type TokenType = 'access_token' | 'refresh_token';

/**
 * The hint only decides which type is looked up first. RFC 7009 §2.1 and RFC 7662 §2.1 require a
 * miss to fall through to the other type, so a missing or wrong hint cannot skip a live token.
 */
function tokenLookupOrder(hint: TokenType | undefined): TokenType[] {
  return hint === 'refresh_token'
    ? ['refresh_token', 'access_token']
    : ['access_token', 'refresh_token'];
}

@Injectable()
export class McpOAuthService {
  private readonly logger = new Logger(this.constructor.name);

  public constructor(
    @Inject(MCP_OAUTH_MODULE_OPTIONS_RESOLVED_TOKEN)
    private readonly options: McpOAuthModuleOptions,
    @Inject(OAUTH_STORE_TOKEN) private readonly store: IOAuthStore,
    private readonly tokenService: OpaqueTokenService,
    private readonly clientService: ClientService,
  ) {}

  /**
   * Signs the provider state, derived from the session so a repeated approval yields the same one.
   * Until approval the session holds a random state that no provider state can match.
   */
  public async approveConsent(session: OAuthSession): Promise<string> {
    const sessionNonce = this.sign(`${session.sessionId}:consent-nonce`);
    const sessionHmac = this.sign(`${session.sessionId}:${sessionNonce}`);

    await this.store.updateOAuthSessionState(session.sessionId, sessionHmac);

    return encodeProviderState({ sessionId: session.sessionId, sessionNonce, sessionHmac });
  }

  public async denyConsent(session: OAuthSession): Promise<string> {
    assert.ok(session.redirectUri, 'An OAuth session awaiting consent has a redirect URI');
    await this.store.removeOAuthSession(session.sessionId);

    const redirectUrl = new URL(session.redirectUri);
    redirectUrl.searchParams.set('error', 'access_denied');
    redirectUrl.searchParams.set('error_description', 'The user denied the authorization request');
    if (session.oauthState) {
      redirectUrl.searchParams.set('state', session.oauthState);
    }
    return redirectUrl.toString();
  }

  public async processAuthenticationSuccess({
    user,
    sessionId,
    sessionNonce,
    sessionHmac,
  }: {
    user: UpstreamUser;
    sessionId: string;
    sessionNonce: string;
    sessionHmac: string;
  }) {
    this.logger.debug({
      msg: 'Processing authentication success',
      sessionId,
    });

    if (!user) {
      throw new UnauthorizedException('Authentication failed');
    }
    if (!sessionId) {
      throw new UnauthorizedException('Authentication failed');
    }

    const session = await this.store.getOAuthSession(sessionId);
    if (!session) {
      throw new UnauthorizedException('Invalid or expired OAuth session.');
    }
    if (
      !session.clientId ||
      !session.redirectUri ||
      !session.codeChallenge ||
      !session.codeChallengeMethod
    ) {
      throw new UnauthorizedException('Invalid or expired OAuth session.');
    }

    if (session.state !== sessionHmac) {
      throw new UnauthorizedException('Invalid state.');
    }

    if (sessionHmac !== this.sign(`${session.sessionId}:${sessionNonce}`)) {
      throw new UnauthorizedException('Invalid state validation.');
    }

    const userProfileId = await this.store.upsertUserProfile(user);
    const authCode = randomBytes(32).toString('base64url');

    this.logger.debug({
      msg: 'Session PKCE validated, user profile upserted, auth code generated.',
      userProfileId,
      sessionId: session.sessionId,
    });

    await this.store.storeAuthCode({
      code: authCode,
      user_id: user.profile.username,
      client_id: session.clientId,
      redirect_uri: session.redirectUri,
      code_challenge: session.codeChallenge,
      code_challenge_method: session.codeChallengeMethod,
      expires_at: Date.now() + this.options.authCodeExpiresIn,
      resource: session.resource,
      scope: session.scope,
      user_profile_id: userProfileId,
    });

    // Build redirect URL with authorization code
    const redirectUrl = new URL(session.redirectUri);
    redirectUrl.searchParams.set('code', authCode);
    if (session.oauthState) {
      redirectUrl.searchParams.set('state', session.oauthState);
    }

    await this.store.removeOAuthSession(sessionId);

    return {
      redirectUrl: redirectUrl.toString(),
    };
  }

  public async processAuthenticationError({
    error,
    state,
  }: {
    error: unknown;
    state?: string;
  }): Promise<{ redirectUrl: string | null; errorMessage: string }> {
    this.logger.debug({
      msg: 'Processing authentication error',
      hasState: !!state,
    });

    const errorMessage =
      typeof error === 'object' && error !== null && 'message' in error
        ? (error as { message: string }).message
        : 'Authentication failed';

    if (!state) {
      return { redirectUrl: null, errorMessage };
    }

    let redirectUri: string | null = null;
    let oauthState: string | null = null;

    try {
      const decodedState = JSON.parse(Buffer.from(state, 'base64url').toString('utf-8'));
      const { sessionId } = decodedState;

      if (sessionId) {
        const session = await this.store.getOAuthSession(sessionId);
        if (session?.redirectUri) {
          redirectUri = session.redirectUri;
          oauthState = session.oauthState || null;

          // Clean up the session since we're handling the error
          await this.store.removeOAuthSession(sessionId);

          this.logger.debug({
            msg: 'Session found and cleaned up for error redirect',
            sessionId,
            redirectUri,
          });
        }
      }
    } catch (sessionError) {
      this.logger.debug({
        msg: 'Could not extract session info for error redirect',
        error: sessionError instanceof Error ? sessionError.message : 'Unknown error',
      });
    }

    if (!redirectUri) {
      return { redirectUrl: null, errorMessage };
    }

    const errorRedirectUrl = new URL(redirectUri);
    errorRedirectUrl.searchParams.set('error', 'access_denied');
    errorRedirectUrl.searchParams.set('error_description', errorMessage);

    if (oauthState) {
      errorRedirectUrl.searchParams.set('state', oauthState);
    }

    return {
      redirectUrl: errorRedirectUrl.toString(),
      errorMessage,
    };
  }

  public async exchangeAuthorizationCodeForToken(tokenDto: TokenRequestDto) {
    const { code, client_id, client_secret, code_verifier, resource } = tokenDto;

    // 1. Validate the authorization code
    if (!code) {
      throw new OAuthTokenError('invalid_request', 'Missing code parameter');
    }

    // Immediately consume the code (single-use enforcement)
    const authCode = await this.store.getAuthCode(code);
    if (authCode) {
      // Remove it immediately to prevent replay attacks
      await this.store.removeAuthCode(code);
    }

    if (!authCode) {
      this.logger.error({
        msg: 'Invalid or expired authorization code',
      });
      throw new OAuthTokenError('invalid_grant', 'Invalid or expired authorization code');
    }

    if (authCode.expires_at < Date.now()) {
      this.logger.error({
        msg: 'Authorization code expired',
      });
      throw new OAuthTokenError('invalid_grant', 'Invalid or expired authorization code');
    }

    if (authCode.client_id !== client_id) {
      this.logger.error({
        msg: 'Authorization code does not belong to the client',
        client_id,
      });
      throw new OAuthTokenError('invalid_grant', 'Client ID mismatch');
    }

    if (!authCode.resource) {
      this.logger.error({
        msg: 'Authorization code is not associated with a resource',
        client_id,
      });
      throw new OAuthTokenError(
        'invalid_grant',
        'Authorization code is not associated with a resource',
      );
    }

    // Validate resource parameter according to RFC 8707
    // If the client includes a resource parameter, it must match the one from the authorization request
    if (resource && resource !== authCode.resource) {
      this.logger.error({
        msg: 'Resource parameter mismatch',
        requested: resource,
        expected: authCode.resource,
      });
      throw new OAuthTokenError('invalid_target', 'Resource parameter mismatch');
    }

    // 2. Validate the client credentials
    const isValidClient = await this.clientService.validateClientCredentials(
      client_id,
      client_secret,
    );
    if (!isValidClient) {
      this.logger.error({
        msg: 'Invalid client credentials',
        client_id,
      });
      throw new OAuthTokenError('invalid_client', 'Invalid client credentials');
    }

    // 3. Validate the PKCE (mandatory!)
    if (!authCode.code_challenge || !code_verifier) {
      throw new OAuthTokenError('invalid_grant', 'PKCE is required for all clients.');
    }

    const isValid = this.validatePKCE(
      code_verifier,
      authCode.code_challenge,
      authCode.code_challenge_method,
    );

    if (!isValid) {
      this.logger.error({
        msg: 'PKCE validation failed',
        code_challenge_method: authCode.code_challenge_method,
      });
      throw new OAuthTokenError('invalid_grant', 'PKCE verification failed');
    }

    // 4. Generate tokens
    const tokenPair = await this.tokenService.generateTokenPair(
      authCode.user_id,
      client_id,
      authCode.scope,
      authCode.resource,
      authCode.user_profile_id,
    );

    this.logger.debug({
      msg: 'Token pair generated',
      userId: authCode.user_id,
    });

    return tokenPair;
  }

  public async exchangeRefreshTokenForToken(tokenDto: TokenRequestDto) {
    const { refresh_token, client_id, client_secret, scope } = tokenDto;

    if (!refresh_token) {
      throw new OAuthTokenError('invalid_request', 'Missing refresh_token parameter');
    }

    // Validate client credentials
    const isValidClient = await this.clientService.validateClientCredentials(
      client_id,
      client_secret,
    );
    if (!isValidClient) {
      throw new OAuthTokenError('invalid_client', 'Invalid client credentials');
    }

    const tokenPair = await this.tokenService.refreshAccessToken(refresh_token, client_id, scope);
    if (!tokenPair) {
      // Check if this was due to scope validation failure
      const refreshTokenMetadata = await this.tokenService.validateRefreshToken(refresh_token);
      if (refreshTokenMetadata && refreshTokenMetadata.clientId === client_id && scope) {
        // Token is valid but scope validation failed
        throw new OAuthTokenError(
          'invalid_scope',
          'The requested scope exceeds the scope granted by the resource owner',
        );
      }
      throw new OAuthTokenError('invalid_grant', 'Invalid or expired refresh token');
    }

    return tokenPair;
  }

  /**
   * Introspect a token to determine its current state and metadata.
   * Implements RFC 7662: OAuth 2.0 Token Introspection
   */
  public async introspectToken(
    introspectDto: IntrospectRequestDto,
  ): Promise<IntrospectionResponse> {
    const { token, token_type_hint, client_id, client_secret } = introspectDto;

    // Validate client authentication
    const isValidClient = await this.clientService.validateClientCredentials(
      client_id,
      client_secret,
    );
    if (!isValidClient) {
      this.logger.warn({
        msg: 'Client authentication failed for introspection',
        client_id,
      });
      return { active: false };
    }

    for (const tokenType of tokenLookupOrder(token_type_hint)) {
      const response =
        tokenType === 'access_token'
          ? await this.introspectAccessToken(token, client_id)
          : await this.introspectRefreshToken(token, client_id);
      if (response) {
        return response;
      }
    }

    return { active: false };
  }

  /**
   * Revoke a token to invalidate it immediately.
   * Implements RFC 7009: OAuth 2.0 Token Revocation
   *
   * Note: Revocation is idempotent - revoking an already revoked token is a no-op.
   */
  public async revokeToken(revokeDto: RevokeRequestDto): Promise<void> {
    const { token, token_type_hint, client_id, client_secret } = revokeDto;

    const isValidClient = await this.clientService.validateClientCredentials(
      client_id,
      client_secret,
    );
    if (!isValidClient) {
      this.logger.warn({
        msg: 'Client authentication failed for revocation',
        client_id,
      });
      // Per RFC 7009, we don't indicate errors
      return;
    }

    for (const tokenType of tokenLookupOrder(token_type_hint)) {
      const found =
        tokenType === 'access_token'
          ? await this.revokeAccessToken(token, client_id)
          : await this.revokeRefreshToken(token, client_id);
      if (found) {
        return;
      }
    }

    // Token not found or already revoked - this is still a success per RFC 7009
    this.logger.debug({
      msg: 'Token revocation attempted for non-existent or already revoked token',
      clientId: client_id,
    });
  }

  /** Returns null when the token is not an access token, so the caller can try the other type. */
  private async introspectAccessToken(
    token: string,
    clientId: string,
  ): Promise<IntrospectionResponse | null> {
    const accessTokenResult = await this.tokenService.validateAccessToken(token);
    if (!accessTokenResult) {
      return null;
    }

    if (accessTokenResult.clientId !== clientId) {
      this.logger.warn({
        msg: 'Client attempted to introspect token belonging to another client',
        requesting_client: clientId,
        token_client: accessTokenResult.clientId,
      });
      return { active: false };
    }

    return {
      active: true,
      scope: accessTokenResult.scope,
      client_id: accessTokenResult.clientId,
      username: accessTokenResult.userId,
      token_type: 'Bearer',
      resource: accessTokenResult.resource,
      user_profile_id: accessTokenResult.userProfileId,
    };
  }

  /** Returns null when the token is not a refresh token, so the caller can try the other type. */
  private async introspectRefreshToken(
    token: string,
    clientId: string,
  ): Promise<IntrospectionResponse | null> {
    const refreshTokenResult = await this.tokenService.validateRefreshToken(token);
    if (!refreshTokenResult) {
      return null;
    }

    if (refreshTokenResult.clientId !== clientId) {
      this.logger.warn({
        msg: 'Client attempted to introspect refresh token belonging to another client',
        requesting_client: clientId,
        token_client: refreshTokenResult.clientId,
      });
      return { active: false };
    }

    return {
      active: true,
      scope: refreshTokenResult.scope,
      client_id: refreshTokenResult.clientId,
      username: refreshTokenResult.userId,
      token_type: 'refresh_token',
      resource: refreshTokenResult.resource,
      user_profile_id: refreshTokenResult.userProfileId,
    };
  }

  /** Returns whether the token is an access token, whether or not this client may revoke it. */
  private async revokeAccessToken(token: string, clientId: string): Promise<boolean> {
    const accessTokenResult = await this.tokenService.validateAccessToken(token);
    if (!accessTokenResult) {
      return false;
    }

    if (accessTokenResult.clientId !== clientId) {
      this.logger.warn({
        msg: 'Client attempted to revoke token belonging to another client',
        requesting_client: clientId,
        token_client: accessTokenResult.clientId,
      });
      return true;
    }

    await this.store.removeAccessToken(token);
    this.logger.log({
      msg: 'Access token revoked',
      clientId,
      tokenPrefix: token.substring(0, 8),
    });
    return true;
  }

  /** Returns whether the token is a refresh token, whether or not this client may revoke it. */
  private async revokeRefreshToken(token: string, clientId: string): Promise<boolean> {
    const refreshTokenResult = await this.tokenService.findRefreshTokenForRevocation(token);
    if (!refreshTokenResult) {
      return false;
    }

    if (refreshTokenResult.clientId !== clientId) {
      this.logger.warn({
        msg: 'Client attempted to revoke refresh token belonging to another client',
        requesting_client: clientId,
        token_client: refreshTokenResult.clientId,
      });
      return true;
    }

    assert.ok(refreshTokenResult.familyId, 'Refresh token has no family');
    await this.store.revokeTokenFamily(refreshTokenResult.familyId);
    this.logger.log({
      msg: 'Refresh token family revoked',
      clientId,
      familyId: refreshTokenResult.familyId,
      tokenPrefix: token.substring(0, 8),
    });
    return true;
  }

  private sign(payload: string): string {
    return createHmac('sha256', this.options.hmacSecret).update(payload).digest('base64url');
  }

  private validatePKCE(codeVerifier: string, codeChallenge: string, codeChallengeMethod: string) {
    if (codeChallengeMethod === 'plain') {
      return codeVerifier === codeChallenge;
    }
    if (codeChallengeMethod === 'S256') {
      const hash = createHash('sha256').update(codeVerifier).digest('base64url');
      return hash === codeChallenge;
    }
    return false;
  }
}
