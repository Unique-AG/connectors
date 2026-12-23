import type { AuthConfig, DatabaseConfig, EncryptionConfig, MicrosoftConfig } from '~/config';

/** The secrets this deployment is configured with, redacted from every log line. */
export function deploymentSecrets({
  auth,
  database,
  encryption,
  microsoft,
}: {
  auth: AuthConfig;
  database: DatabaseConfig;
  encryption: EncryptionConfig;
  microsoft: MicrosoftConfig;
}): string[] {
  return [
    auth.hmacSecret.value,
    microsoft.clientSecret.value,
    // The key is configured, and so most likely leaked, in one of these encodings.
    encryption.key.value.toString('hex'),
    encryption.key.value.toString('hex').toUpperCase(),
    encryption.key.value.toString('base64'),
    ...urlPassword(database.url.value),
  ];
}

// URL keeps the password encoded. The logger also matches each secret's encoded forms.
function urlPassword(url: URL): string[] {
  try {
    return [decodeURIComponent(url.password)];
  } catch {
    return [url.password];
  }
}
