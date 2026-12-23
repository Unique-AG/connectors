import type { AppConfigNamespaced } from './app.config';
import type { AuthConfigNamespaced } from './auth.config';
import type { DatabaseConfigNamespaced } from './database.config';
import type { EncryptionConfigNamespaced } from './encryption.config';
import type { HealthConfigNamespaced } from './health.config';
import type { MicrosoftConfigNamespaced } from './microsoft.config';
import type { RateLimitConfigNamespaced } from './rate-limit.config';

export * from './app.config';
export * from './auth.config';
export * from './database.config';
export * from './encryption.config';
export * from './health.config';
export * from './microsoft.config';
export * from './rate-limit.config';

export type ConfigNamespaced = AppConfigNamespaced &
  AuthConfigNamespaced &
  DatabaseConfigNamespaced &
  EncryptionConfigNamespaced &
  HealthConfigNamespaced &
  MicrosoftConfigNamespaced &
  RateLimitConfigNamespaced;
