import { describe, expect, it } from 'vitest';
import type { AuthConfig, DatabaseConfig, EncryptionConfig, MicrosoftConfig } from '~/config';
import { deploymentSecrets } from './log-secrets';
import { Redacted } from './redacted';

const mockEncryptionKey = Buffer.alloc(32, 7);

const mockConfigs = {
  auth: { hmacSecret: new Redacted('hmac-secret-value') } as AuthConfig,
  database: {
    url: new Redacted(new URL('postgresql://app:db%2Fpassword-1@db:5432/teams')),
  } as DatabaseConfig,
  encryption: { key: new Redacted(mockEncryptionKey) } as EncryptionConfig,
  microsoft: { clientSecret: new Redacted('microsoft-client-secret') } as MicrosoftConfig,
};

describe('deploymentSecrets', () => {
  it('lists the configured secrets, the encryption key in each of its encodings', () => {
    expect(deploymentSecrets(mockConfigs)).toEqual([
      'hmac-secret-value',
      'microsoft-client-secret',
      mockEncryptionKey.toString('hex'),
      mockEncryptionKey.toString('hex').toUpperCase(),
      mockEncryptionKey.toString('base64'),
      'db/password-1',
    ]);
  });
});
