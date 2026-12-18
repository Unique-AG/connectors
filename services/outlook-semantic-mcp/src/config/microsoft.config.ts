import {
  type ConfigType,
  type NamespacedConfigType,
  registerConfig,
} from '@proventuslabs/nestjs-zod';
import { z } from 'zod/v4';
import { redacted, stringToURL } from '~/utils/zod';

const baseFields = {
  clientId: z
    .string()
    .min(1)
    .describe('The client ID of the Microsoft App Registration that the MCP Server will use.'),
  signInTenantId: z
    .string()
    .min(1)
    .prefault('common')
    .describe(
      'Sign-in tenant ID the OAuth login should open. Set a GUID when sign-in must use the Enterprise Application (service principal) in a foreign tenant. Leave as "common" when users choose their directory at login. Independent of how the server authenticates; not the tenant that owns the app registration.',
    ),
  adminConsentRedirectUri: z
    .url({ protocol: /^https?$/ })
    .prefault('https://www.unique.ai/setup/consent-completed/entra-id')
    .describe(
      'Where Microsoft Entra sends a tenant admin after they grant admin consent through /admin/consent. Must be registered as a redirect URI on the app registration. The default matches the admin_consent_redirect_uri default of the Terraform module.',
    ),
  webhookSecret: redacted(z.string().length(128)).describe(
    'The webhook secret for validating subscriptions hooks (spoof protection). Must be a 128 random characters.',
  ),
  publicWebhookUrl: stringToURL()
    .prefault(process.env.SELF_URL ?? '')
    .describe(
      'The public webhook URL reachable from external network used by Microsoft Graph subscription for pushes. Optional - defaults to SELF_URL environment variable if not provided.',
    ),
  subscriptionExpirationTimeHoursUTC: z.coerce
    .number<string | undefined>()
    .min(0)
    .max(23)
    .default(3)
    .describe(
      'The hour of the day in UTC when scheduled subscription expirations should occur. This should be done during off-peak hours to avoid disruptions of incoming notifications.',
    ),
  allowedTenantIds: z
    .string()
    .optional()
    .transform((val) =>
      (val ?? '')
        .split(',')
        .map((s) => s.trim().toLowerCase())
        .filter(Boolean),
    )
    .pipe(z.array(z.guid()))
    .describe(
      'Comma-separated list of Entra tenant GUIDs allowed to use the MCP server (MICROSOFT_ALLOWED_TENANT_IDS). When set, sign-ins from unlisted tenants are rejected, and a user whose tenant is removed loses access at their next Microsoft token refresh. Leave unset to allow any tenant.',
    ),
};

const clientSecretConfigSchema = z.object({
  authMode: z
    .literal('client_secret')
    .describe('The server authenticates to Microsoft Entra with MICROSOFT_CLIENT_SECRET.'),
  clientSecret: redacted(z.string().min(1)).describe(
    'The client secret of the Microsoft App Registration that the MCP Server will use.',
  ),
  ...baseFields,
});

// openssl prints a fingerprint as colon-separated pairs; Entra lists it without the colons.
const certificateThumbprintSchema = z
  .string()
  .transform((value) => value.replaceAll(':', '').toLowerCase())
  .pipe(
    z.union([
      z
        .hex()
        .length(64)
        .transform((hex) => ({ algorithm: 'sha256' as const, hex })),
      z
        .hex()
        .length(40)
        .transform((hex) => ({ algorithm: 'sha1' as const, hex })),
    ]),
  );

const certificateConfigSchema = z.object({
  authMode: z
    .literal('certificate')
    .describe(
      'The server authenticates to Microsoft Entra with an assertion signed by the private key of a certificate uploaded to the App Registration. Users still sign in themselves, so the permissions stay delegated.',
    ),
  certificatePrivateKeyPath: z
    .string()
    .min(1)
    .describe(
      'Path to the PEM private key of the certificate. Must be an RSA key of at least 2048 bits.',
    ),
  certificatePrivateKeyPassword: z
    .union([z.literal('').transform(() => undefined), redacted(z.string().min(1))])
    .optional()
    .describe('Password of the private key, when the key is encrypted.'),
  certificateThumbprint: certificateThumbprintSchema.describe(
    'Thumbprint of the certificate: the SHA-1 thumbprint the App Registration lists (40 hex characters), or its SHA-256 thumbprint (64).',
  ),
  ...baseFields,
});

// The server authenticated with the client secret before authMode existed, so that stays the default.
const ConfigSchema = z.preprocess(
  (input: Record<string, string | undefined>) =>
    input.authMode ? input : { ...input, authMode: 'client_secret' },
  z.discriminatedUnion('authMode', [clientSecretConfigSchema, certificateConfigSchema]),
);

export const microsoftConfig = registerConfig('microsoft', ConfigSchema);

export type MicrosoftConfigNamespaced = NamespacedConfigType<typeof microsoftConfig>;
export type MicrosoftConfig = ConfigType<typeof microsoftConfig>;
export type MicrosoftCertificateConfig = Extract<MicrosoftConfig, { authMode: 'certificate' }>;
