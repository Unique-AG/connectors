type Env = Readonly<Record<string, string | undefined>>;

export const DATABASE_URL_PARSE_ERROR =
  'DATABASE_URL could not be parsed. If the password contains # ? / @ : % + [ ], it must be percent-encoded.';

/** Rejects what a raw `#`, `?` or `/` in the password leaves: a fragment, or without a username an `@` in the path or a query key. */
export function isParsableDatabaseUrl(value: string): boolean {
  if (!URL.canParse(value)) {
    return false;
  }
  const url = new URL(value);
  if (url.hash !== '') {
    return false;
  }
  if (url.username !== '') {
    return true;
  }
  const queryKeys = url.search
    .slice(1)
    .split('&')
    .map((parameter) => parameter.split('=')[0] ?? '');
  return !url.pathname.includes('@') && !queryKeys.some((key) => key.includes('@'));
}

// Line breaks only: a Secret written with `echo` or `--from-file` ends in one, and spaces can be part of a password.
function read(env: Env, name: string): string | undefined {
  const value = env[name]?.replace(/^[\r\n]+|(?<![\r\n])[\r\n]+$/g, '');
  return value ? value : undefined;
}

function formatHost(host: string): string {
  const isBareIpv6 = host.includes(':') && !host.startsWith('[');
  return isBareIpv6 ? `[${host}]` : host;
}

// pg reads the path with decodeURI, which leaves an encoded reserved character such as + or @ as is.
function encodeDatabase(database: string): string {
  return encodeURI(database).replace(/[?#]/g, encodeURIComponent);
}

function buildStructuredUrl(env: Env): string | undefined {
  const host = read(env, 'POSTGRESQL_HOST');
  const database = read(env, 'POSTGRESQL_DATABASE');
  const username = read(env, 'POSTGRESQL_USERNAME');
  const password = read(env, 'POSTGRESQL_PASSWORD');
  if (!host || !database || !username || !password) {
    return undefined;
  }

  const port = read(env, 'POSTGRESQL_PORT');
  const sslMode = read(env, 'POSTGRESQL_SSL_MODE');
  const userInfo = `${encodeURIComponent(username)}:${encodeURIComponent(password)}`;
  const authority = `${formatHost(host)}${port ? `:${port}` : ''}`;
  const query = sslMode ? `?sslmode=${encodeURIComponent(sslMode)}` : '';

  return `postgresql://${userInfo}@${authority}/${encodeDatabase(database)}${query}`;
}

export interface WorkloadIdentityLogin {
  host: string;
  port: number;
  database: string;
  user: string;
}

/** The login the base chart describes with `authMode: workload_identity`, or undefined in password mode. */
export function readWorkloadIdentityLogin(
  env: Env = process.env,
): WorkloadIdentityLogin | undefined {
  const authMode = read(env, 'DATABASE_AUTH_MODE') ?? 'password';
  if (authMode === 'password') {
    return undefined;
  }
  if (authMode !== 'workload_identity') {
    throw new Error('DATABASE_AUTH_MODE must be password or workload_identity');
  }
  if (read(env, 'DATABASE_URL') || read(env, 'POSTGRESQL_PASSWORD')) {
    throw new Error(
      'DATABASE_AUTH_MODE=workload_identity takes no DATABASE_URL and no POSTGRESQL_PASSWORD',
    );
  }
  if (!['verify', 'verify-full'].includes(read(env, 'POSTGRESQL_SSL_MODE') ?? 'verify')) {
    throw new Error(
      'DATABASE_AUTH_MODE=workload_identity needs POSTGRESQL_SSL_MODE verify or verify-full',
    );
  }
  const host = read(env, 'POSTGRESQL_HOST');
  const database = read(env, 'POSTGRESQL_DATABASE');
  const user = read(env, 'POSTGRESQL_USERNAME');
  if (!host || !database || !user) {
    throw new Error(
      'DATABASE_AUTH_MODE=workload_identity needs POSTGRESQL_HOST, POSTGRESQL_DATABASE and POSTGRESQL_USERNAME',
    );
  }
  return { host, port: Number(read(env, 'POSTGRESQL_PORT') ?? 5432), database, user };
}

function buildWorkloadIdentityUrl({ host, port, database, user }: WorkloadIdentityLogin): string {
  return `postgresql://${encodeURIComponent(user)}@${formatHost(host)}:${port}/${encodeDatabase(database)}?sslmode=verify-full`;
}

// Any DATABASE_URL other than the one the base chart composes from the parts is an explicit DSN.
function isChartComposedUrl(env: Env): boolean {
  const {
    DATABASE_URL,
    POSTGRESQL_USERNAME,
    POSTGRESQL_PASSWORD,
    POSTGRESQL_HOST,
    POSTGRESQL_PORT,
    POSTGRESQL_DATABASE,
    POSTGRESQL_SSL_MODE,
  } = env;
  return (
    DATABASE_URL ===
    `postgresql://${POSTGRESQL_USERNAME}:${POSTGRESQL_PASSWORD}@${POSTGRESQL_HOST}:${POSTGRESQL_PORT}/${POSTGRESQL_DATABASE}?sslmode=${POSTGRESQL_SSL_MODE}`
  );
}

/**
 * Never log the result: it holds credentials. With `DATABASE_AUTH_MODE=workload_identity` it has no
 * password, and `postgresPoolConfig` supplies the token.
 */
export function resolveDatabaseUrl(env: Env = process.env): string {
  const workloadIdentityLogin = readWorkloadIdentityLogin(env);
  if (workloadIdentityLogin) {
    return buildWorkloadIdentityUrl(workloadIdentityLogin);
  }

  const structuredUrl = buildStructuredUrl(env);
  const databaseUrl = read(env, 'DATABASE_URL');
  if (structuredUrl && (!databaseUrl || isChartComposedUrl(env))) {
    return structuredUrl;
  }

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
