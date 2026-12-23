type Env = Readonly<Record<string, string | undefined>>;

export const DATABASE_URL_PARSE_ERROR =
  'DATABASE_URL could not be parsed. If the password contains # ? / @ : % + [ ], it must be percent-encoded.';

/**
 * A raw `#`, `?` or `/` in the password ends the userinfo early, and the WHATWG parser that `pg`
 * uses often still succeeds, with a wrong host. A successful parse alone is therefore no proof,
 * so this also rejects the two shapes such a misparse leaves: a fragment, which a Postgres URL
 * never has, and an `@` that did not end up delimiting a username.
 */
export function isParsableDatabaseUrl(value: string): boolean {
  if (!URL.canParse(value)) {
    return false;
  }
  const url = new URL(value);
  const lostUserInfo = value.includes('@') && url.username === '';
  return url.hash === '' && !lostUserInfo;
}

function readTrimmed(env: Env, name: string): string | undefined {
  const value = env[name]?.trim();
  return value ? value : undefined;
}

function formatHost(host: string): string {
  const isBareIpv6 = host.includes(':') && !host.startsWith('[');
  return isBareIpv6 ? `[${host}]` : host;
}

function buildStructuredUrl(env: Env): string | undefined {
  const host = readTrimmed(env, 'POSTGRESQL_HOST');
  const database = readTrimmed(env, 'POSTGRESQL_DATABASE');
  const username = readTrimmed(env, 'POSTGRESQL_USERNAME');
  const password = readTrimmed(env, 'POSTGRESQL_PASSWORD');
  if (!host || !database || !username || !password) {
    return undefined;
  }

  const port = readTrimmed(env, 'POSTGRESQL_PORT');
  const sslMode = readTrimmed(env, 'POSTGRESQL_SSL_MODE');
  const userInfo = `${encodeURIComponent(username)}:${encodeURIComponent(password)}`;
  const authority = `${formatHost(host)}${port ? `:${port}` : ''}`;
  const query = sslMode ? `?sslmode=${encodeURIComponent(sslMode)}` : '';

  return `postgresql://${userInfo}@${authority}/${encodeURIComponent(database)}${query}`;
}

/**
 * Prefers the chart's structured `POSTGRESQL_*` parts, because the `DATABASE_URL` the chart
 * composes from them carries the raw password, which breaks on URL-reserved characters
 * (UN-32334). Falls back to `DATABASE_URL`, which in URL mode the secret's writer must have
 * percent-encoded already, and rejects it when it is not. The result holds credentials: never
 * log it. No error carries the value or the parser's error, since both hold the password.
 */
export function resolveDatabaseUrl(env: Env = process.env): string {
  const structuredUrl = buildStructuredUrl(env);
  if (structuredUrl) {
    return structuredUrl;
  }

  const databaseUrl = readTrimmed(env, 'DATABASE_URL');
  if (!databaseUrl) {
    throw new Error(
      'No database configured: set DATABASE_URL, or all of POSTGRESQL_HOST, POSTGRESQL_DATABASE, POSTGRESQL_USERNAME and POSTGRESQL_PASSWORD',
    );
  }
  if (!isParsableDatabaseUrl(databaseUrl)) {
    throw new Error(DATABASE_URL_PARSE_ERROR);
  }
  return databaseUrl;
}
