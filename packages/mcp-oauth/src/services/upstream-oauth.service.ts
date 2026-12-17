import { setTimeout as sleep } from 'node:timers/promises';
import {
  Inject,
  Injectable,
  Logger,
  type OnApplicationBootstrap,
  ServiceUnavailableException,
  UnauthorizedException,
} from '@nestjs/common';
import * as client from 'openid-client';
import { OAUTH_ENDPOINTS } from '../constants/oauth.constants';
import { OAuthUserProfile } from '../interfaces/oauth-provider.interface';
import {
  MCP_OAUTH_MODULE_OPTIONS_RESOLVED_TOKEN,
  type McpOAuthModuleOptions,
} from '../mcp-oauth.module-definition';

/**
 * What logs may keep of an error from the provider. openid-client errors carry the token response
 * and the ID token claims in their cause, and an error_description can name the user's
 * organization, so neither is kept. Their messages are fixed text.
 */
interface ErrorSummary {
  name: string;
  message: string;
  /** openid-client's error code, or a Node.js network error code such as ECONNRESET. */
  code?: string;
  /** The OAuth error, such as invalid_grant. */
  error?: string;
  status?: number;
  entraErrorCodes?: string[];
  cause?: ErrorSummary;
}

export interface UpstreamUser {
  profile: OAuthUserProfile;
  accessToken: string;
  /** Absent when the provider issued none, e.g. Microsoft without the `offline_access` scope. */
  refreshToken?: string;
  provider: string;
}

/** The first discovery at boot and up to three retries. */
const BOOT_DISCOVERY_ATTEMPTS = 4;
const BOOT_DISCOVERY_TIMEOUT_SECONDS = 10;
const BOOT_DISCOVERY_FIRST_RETRY_DELAY_MS = 2_000;
const PROVIDER_REQUEST_TIMEOUT_SECONDS = 30;

/** Signs the user in with the upstream OpenID Connect provider. */
@Injectable()
export class UpstreamOAuthService implements OnApplicationBootstrap {
  private readonly logger = new Logger(this.constructor.name);
  private configuration?: Promise<client.Configuration>;

  public constructor(
    @Inject(MCP_OAUTH_MODULE_OPTIONS_RESOLVED_TOKEN)
    private readonly options: McpOAuthModuleOptions,
  ) {}

  /**
   * Discovers the provider before the server takes requests. A provider that rejects the request
   * means the issuer is wrong, so the server stops. A provider that cannot be reached is retried,
   * and after the last retry the server starts anyway and the next sign-in tries again.
   */
  public async onApplicationBootstrap(): Promise<void> {
    const host = new URL(this.options.provider.issuer).host;

    for (let attempt = 1; attempt <= BOOT_DISCOVERY_ATTEMPTS; attempt++) {
      try {
        await this.discover(BOOT_DISCOVERY_TIMEOUT_SECONDS);
        this.logger.log({ msg: 'Discovered the sign-in provider', host, attempt });
        return;
      } catch (error) {
        if (!isTransientDiscoveryError(error)) {
          this.logger.error({
            msg: 'The sign-in provider rejected OpenID Connect discovery, so the configured issuer is wrong (for Microsoft Entra, check the sign-in tenant). Stopping the server.',
            host,
            attempt,
            error: describeError(error),
          });
          throw new Error(`The sign-in provider at ${host} rejected OpenID Connect discovery`);
        }

        if (attempt === BOOT_DISCOVERY_ATTEMPTS) {
          this.logger.error({
            msg: 'Could not reach the sign-in provider at boot. Starting anyway; sign-ins fail with 503 until the provider can be reached.',
            host,
            attempt,
            error: describeError(error),
          });
          return;
        }

        const retryInMs = BOOT_DISCOVERY_FIRST_RETRY_DELAY_MS * 2 ** (attempt - 1);
        this.logger.warn({
          msg: 'Could not reach the sign-in provider at boot. Retrying.',
          host,
          attempt,
          maxAttempts: BOOT_DISCOVERY_ATTEMPTS,
          retryInMs,
          error: describeError(error),
        });
        await sleep(retryInMs);
      }
    }
  }

  public get callbackUrl(): string {
    return `${this.options.serverUrl}${OAUTH_ENDPOINTS.callback}`;
  }

  public async authorizationUrl(state: string): Promise<URL> {
    let configuration: client.Configuration;
    try {
      configuration = await this.discover();
    } catch (error) {
      this.logger.error({
        msg: 'OpenID Connect discovery failed',
        host: new URL(this.options.provider.issuer).host,
        error: describeError(error),
      });
      throw new ServiceUnavailableException(
        'The sign-in provider cannot be reached. Try again in a moment.',
      );
    }
    return client.buildAuthorizationUrl(configuration, {
      redirect_uri: this.callbackUrl,
      scope: this.options.provider.scopes.join(' '),
      state,
    });
  }

  /**
   * Redeems the code the provider sent back to `callbackUrl` and loads the user's profile.
   * Logs why a sign-in failed and throws an error whose message is for the MCP client only: it can
   * quote the provider, and the provider's text may name the user's organization.
   */
  public async signIn(callbackUrl: URL, state: string): Promise<UpstreamUser> {
    const { provider } = this.options;
    const tokens = await this.redeemCode(callbackUrl, state);

    let profile: unknown;
    try {
      profile = await provider.loadProfile(tokens.access_token);
    } catch (error) {
      this.logger.error({
        msg: 'Failed to fetch the user profile from the provider',
        error: describeError(error),
      });
      throw new UnauthorizedException('Failed to fetch user profile');
    }

    try {
      const decision = provider.authorizeSignIn?.({ accessToken: tokens.access_token, profile });
      if (decision && !decision.allowed) {
        this.logger.warn({ msg: 'authorizeSignIn rejected the user' });
        throw new UnauthorizedException(decision.reason);
      }

      return {
        profile: provider.profileMapper(profile),
        accessToken: tokens.access_token,
        refreshToken: tokens.refresh_token,
        provider: provider.name,
      };
    } catch (error) {
      if (!(error instanceof UnauthorizedException)) {
        this.logger.error({
          msg: 'Failed to accept the signed-in user',
          error: describeError(error),
        });
      }
      throw error;
    }
  }

  private async redeemCode(callbackUrl: URL, state: string): Promise<client.TokenEndpointResponse> {
    try {
      return await client.authorizationCodeGrant(await this.discover(), callbackUrl, {
        expectedState: state,
      });
    } catch (error) {
      if (error instanceof client.AuthorizationResponseError) {
        this.logger.warn({ msg: 'The provider sent back an error', error: describeError(error) });
        throw new UnauthorizedException(error.error_description || 'Authentication failed');
      }
      this.logger.error({ msg: 'The provider did not issue tokens', error: describeError(error) });
      if (error instanceof client.ResponseBodyError) {
        throw new UnauthorizedException(error.error_description || 'Failed to obtain access token');
      }
      throw new UnauthorizedException('Failed to obtain access token');
    }
  }

  /** Discovers the provider once and keeps the result. A failure is retried next time. */
  private discover(
    timeoutSeconds = PROVIDER_REQUEST_TIMEOUT_SECONDS,
  ): Promise<client.Configuration> {
    const { provider, clientId, clientSecret } = this.options;
    this.configuration ??= client
      .discovery(
        new URL(provider.issuer),
        clientId,
        undefined,
        client.ClientSecretPost(clientSecret),
        {
          timeout: timeoutSeconds,
          ...(provider.fetch ? { [client.customFetch]: provider.fetch } : {}),
        },
      )
      .then((configuration) => {
        const metadata = configuration.serverMetadata();
        if (!isHttpsUrl(metadata.authorization_endpoint) || !isHttpsUrl(metadata.token_endpoint)) {
          throw new Error('The discovery document has no valid authorization or token endpoint');
        }
        // The discovery timeout would otherwise also apply to the token requests.
        configuration.timeout = PROVIDER_REQUEST_TIMEOUT_SECONDS;
        return configuration;
      })
      .catch((error: unknown) => {
        this.configuration = undefined;
        throw error;
      });
    return this.configuration;
  }
}

function describeError(error: unknown): ErrorSummary {
  if (!(error instanceof Error)) {
    return { name: typeof error, message: 'A value that is not an Error was thrown' };
  }
  const summary: ErrorSummary = {
    name: error.name,
    // JSON.parse quotes the text it failed on, which can be a token response.
    message: error instanceof SyntaxError ? 'The response body is not valid JSON' : error.message,
    code: 'code' in error && typeof error.code === 'string' ? error.code : undefined,
    status: responseStatus(error.cause),
    cause: error.cause instanceof Error ? describeError(error.cause) : undefined,
  };
  if (error instanceof client.ResponseBodyError) {
    return {
      ...summary,
      error: error.error,
      status: error.status,
      entraErrorCodes: entraErrorCodes(error.error_description),
    };
  }
  if (error instanceof client.AuthorizationResponseError) {
    return {
      ...summary,
      error: error.error,
      entraErrorCodes: entraErrorCodes(error.error_description),
    };
  }
  return summary;
}

/**
 * Whether a discovery failure can pass by itself: no connection, a timeout, or a server error at
 * the provider. A 4xx answer or a document that is not valid discovery metadata cannot. A
 * connection that drops while the body downloads surfaces as a parse error, so causes are followed.
 */
function isTransientDiscoveryError(error: unknown): boolean {
  if (!(error instanceof Error)) {
    return false;
  }
  // fetch fails with a TypeError when the connection fails; openid-client's own TypeErrors have a code.
  if (error instanceof TypeError) {
    return !('code' in error);
  }
  if (error.name === 'TimeoutError' || error.name === 'AbortError') {
    return true;
  }
  if (
    error instanceof client.ClientError &&
    (error.code === 'OAUTH_TIMEOUT' || error.code === 'OAUTH_ABORT')
  ) {
    return true;
  }
  const status = responseStatus(error.cause);
  if (status !== undefined) {
    return status >= 500 || status === 429;
  }
  return isTransientDiscoveryError(error.cause);
}

function isHttpsUrl(value: string | undefined): boolean {
  return value !== undefined && URL.canParse(value) && new URL(value).protocol === 'https:';
}

/** The HTTP status of a Response, which openid-client attaches as the cause of a status error. */
function responseStatus(value: unknown): number | undefined {
  return typeof value === 'object' &&
    value !== null &&
    'status' in value &&
    typeof value.status === 'number'
    ? value.status
    : undefined;
}

function entraErrorCodes(description: string | undefined): string[] | undefined {
  return description?.match(/AADSTS\d+/g) ?? undefined;
}
