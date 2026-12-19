import { KeyObject } from 'node:crypto';
import { ConfigurableModuleBuilder } from '@nestjs/common';
import type { CustomFetch } from 'openid-client';
import * as z from 'zod';
import { oauthUserProfileSchema } from './interfaces/oauth-provider.interface';

/** A fetch the module sends its requests to the provider with, e.g. one that goes through a proxy. */
export type UpstreamFetch = CustomFetch;

const clientSecretPostSchema = z.object({
  method: z.literal('client_secret_post'),
  clientSecret: z.string().min(1),
});

const privateKeyJwtSchema = z.object({
  method: z.literal('private_key_jwt'),
  privateKey: z
    .custom<KeyObject>(
      (value) =>
        value instanceof KeyObject &&
        value.type === 'private' &&
        value.asymmetricKeyType === 'rsa' &&
        (value.asymmetricKeyDetails?.modulusLength ?? 0) >= 2048,
      'must be an RSA private key of at least 2048 bits',
    )
    .describe('The private key of the certificate registered with the provider.'),
  certificateThumbprint: z
    .discriminatedUnion('algorithm', [
      z.object({ algorithm: z.literal('sha256'), hex: z.hex().length(64) }),
      z.object({ algorithm: z.literal('sha1'), hex: z.hex().length(40) }),
    ])
    .describe(
      'Thumbprint of the certificate, sent in the assertion header (x5t#S256 or x5t) so the provider knows which registered certificate signed it.',
    ),
});

/** How the module proves to the provider that it is the registered client at the token endpoint. */
const clientAuthenticationSchema = z.discriminatedUnion('method', [
  clientSecretPostSchema,
  privateKeyJwtSchema,
]);

export type ClientAuthentication = z.infer<typeof clientAuthenticationSchema>;

export const mcpOAuthModuleOptionsSchema = z.object({
  provider: z.object({
    name: z.string(),
    displayName: z.string().optional(),
    issuer: z
      .url({ protocol: /^https$/ })
      .describe(
        'OpenID Connect issuer the module discovers the authorization and token endpoints from, e.g. https://login.microsoftonline.com/common/v2.0.',
      ),
    scopes: z.array(z.string()).describe('The scopes the module requests at sign-in.'),
    fetch: z
      .custom<UpstreamFetch>((value) => typeof value === 'function')
      .optional()
      .describe(
        'Sends the discovery and token requests to the provider. Pass one to route them through a proxy. Defaults to the global fetch.',
      ),
    loadProfile: z
      .custom<(accessToken: string) => Promise<unknown>>((value) => typeof value === 'function')
      .describe("Loads the signed-in user's profile from the provider with their access token."),
    profileMapper: z
      .function({
        input: [z.any()],
        output: oauthUserProfileSchema,
      })
      .describe('Maps the profile loadProfile returned to the user profile.'),
    authorizeSignIn: z
      .function({
        input: [z.object({ accessToken: z.string(), profile: z.unknown() })],
        output: z.discriminatedUnion('allowed', [
          z.object({ allowed: z.literal(true) }),
          z.object({ allowed: z.literal(false), reason: z.string() }),
        ]),
      })
      .optional()
      .describe(
        'Decides whether a user the provider authenticated may sign in. A rejection fails the sign-in with its reason.',
      ),
  }),

  // Required OAuth Provider Credentials
  clientId: z.string().describe('The client ID of the OAuth provider.'),
  clientAuthentication: clientAuthenticationSchema,

  // Required JWT Configuration
  hmacSecret: z.string().describe('The secret key for the MCP Server to sign HMAC tokens.'),

  // Server Configuration
  serverUrl: z.url(),
  resource: z
    .url()
    .describe("should be the endpoint clients connect to, e.g.: 'http://localhost:3000/mcp'"),

  // Token Configuration
  accessTokenExpiresIn: z
    .number()
    .prefault(60)
    .describe('The expiration time of the JWT access token. Default is 60 seconds.'),
  refreshTokenExpiresIn: z
    .number()
    .prefault(30 * 24 * 60 * 60)
    .describe('The expiration time of the JWT refresh token. Default is 30 days.'),
  refreshTokenExpiry: z
    .enum(['sliding', 'absolute'])
    .prefault('sliding')
    .describe(
      'sliding: each rotation gives the new refresh token the full refreshTokenExpiresIn. absolute: the new refresh token keeps the expiry of the one it replaces, so a session ends refreshTokenExpiresIn after sign-in however active it is, and no access token outlives it.',
    ),

  disableRateLimiting: z
    .boolean()
    .prefault(false)
    .describe(
      'Emergency switch that skips the rate limit on every OAuth route. Leave off unless rate limiting itself is suspected in an incident.',
    ),

  oauthSessionExpiresIn: z
    .number()
    .prefault(10 * 60 * 1000)
    .describe('The expiration time of the OAuth session in milliseconds. Default is 10 minutes.'),
  authCodeExpiresIn: z
    .number()
    .prefault(10 * 60 * 1000)
    .describe(
      'The expiration time of the authorization code in milliseconds. Default is 10 minutes.',
    ),

  // Protected Resource Metadata Configuration (RFC9728)
  protectedResourceMetadata: z
    .object({
      // Required fields
      scopesSupported: z.array(z.string()).prefault(['offline_access']),
      bearerMethodsSupported: z.array(z.string()).prefault(['header']),
      mcpVersionsSupported: z.array(z.string()).prefault(['2025-06-18']),

      // Optional metadata fields
      resourceName: z.string().optional(),
      resourceDocumentation: z.url().optional(),
      resourcePolicyUri: z.url().optional(),
      resourceTosUri: z.url().optional(),

      // Token binding capabilities
      resourceSigningAlgValuesSupported: z.array(z.string()).optional(),
      tlsClientCertificateBoundAccessTokens: z.boolean().optional(),
      dpopBoundAccessTokensRequired: z.boolean().optional(),
    })
    .prefault({}),

  // Authorization Server Metadata Configuration (RFC8414)
  authorizationServerMetadata: z
    .object({
      // Required/core fields (OAuth 2.1 compliant)
      responseTypesSupported: z.array(z.string()).prefault(['code']),
      responseModesSupported: z.array(z.string()).prefault(['query']),
      grantTypesSupported: z.array(z.string()).prefault(['authorization_code', 'refresh_token']),
      tokenEndpointAuthMethodsSupported: z
        .array(z.string())
        .prefault(['client_secret_basic', 'client_secret_post', 'none']),
      scopesSupported: z.array(z.string()).prefault(['offline_access']),
      codeChallengeMethodsSupported: z.array(z.string()).prefault(['plain', 'S256']),

      // Token endpoint authentication
      tokenEndpointAuthSigningAlgValuesSupported: z.array(z.string()).optional(),

      // UI and localization
      uiLocalesSupported: z.array(z.string()).optional(),
      claimsSupported: z.array(z.string()).optional(),

      // Service documentation
      serviceDocumentation: z.url().optional(),
      opPolicyUri: z.url().optional(),
      opTosUri: z.url().optional(),

      // DPoP support
      dpopSigningAlgValuesSupported: z.array(z.string()).optional(),
    })
    .prefault({}),

  encryptionService: z
    .any()
    .describe('Encryption service instance implementing IEncryptionService'),
  oauthStore: z.any().describe('OAuth store instance implementing IOAuthStore'),
  metricService: z.any().describe('Metric service instance implementing IMetricService'),
});

export type McpOAuthModuleOptionsInput = z.input<typeof mcpOAuthModuleOptionsSchema>;
export type McpOAuthModuleOptions = z.output<typeof mcpOAuthModuleOptionsSchema>;

// Export tokens for dependency injection
export const ENCRYPTION_SERVICE_TOKEN = Symbol('ENCRYPTION_SERVICE');
export const OAUTH_STORE_TOKEN = Symbol('OAUTH_STORE');
export const METRIC_SERVICE_TOKEN = Symbol('METRIC_SERVICE');

export const {
  ConfigurableModuleClass,
  MODULE_OPTIONS_TOKEN: MCP_OAUTH_MODULE_OPTIONS_TOKEN,
  ASYNC_OPTIONS_TYPE: MCP_OAUTH_MODULE_ASYNC_OPTIONS_TYPE,
} = new ConfigurableModuleBuilder<McpOAuthModuleOptionsInput>()
  .setClassMethodName('forRoot')
  .setExtras({ isGlobal: true }, (definition, extras) => ({
    ...definition,
    global: extras.isGlobal,
  }))
  .build();

export const MCP_OAUTH_MODULE_OPTIONS_RESOLVED_TOKEN = Symbol('MCP_OAUTH_MODULE_OPTIONS_RESOLVED');
