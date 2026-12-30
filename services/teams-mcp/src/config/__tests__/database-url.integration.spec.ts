import assert from 'node:assert';
import { execFile } from 'node:child_process';
import { existsSync } from 'node:fs';
import path from 'node:path';
import { promisify } from 'node:util';
import { PostgreSqlContainer, type StartedPostgreSqlContainer } from '@testcontainers/postgresql';
import { Client } from 'pg';
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { runMigrations } from '../../migrate';
import { databaseConfig } from '../database.config';

const CONTAINER_STARTUP_TIMEOUT_MS = 120_000;
const MIGRATE_TIMEOUT_MS = 60_000;
const SERVICE_ROOT = path.resolve(__dirname, '../../..');
const UTILS_BUILD = path.join(SERVICE_ROOT, 'node_modules/@unique-ag/utils/dist/index.js');

const PASSWORD = 'p@ss#w0rd/1?%+[]:';
const USERNAME = 'svc';
const URL_MODE_DATABASE = 'url_mode';
const STRUCTURED_MODE_DATABASE = 'structured_mode';
const HOOK_DATABASE = 'hook';

type Env = Record<string, string>;

async function migrate(env: Env): Promise<void> {
  await promisify(execFile)(path.join(SERVICE_ROOT, 'node_modules/.bin/drizzle-kit'), ['migrate'], {
    cwd: SERVICE_ROOT,
    env: { PATH: process.env.PATH ?? '', ...env },
    timeout: MIGRATE_TIMEOUT_MS,
  });
}

async function query<Row>(connectionString: string, sql: string): Promise<Row[]> {
  const client = new Client({ connectionString });
  await client.connect();
  try {
    return (await client.query(sql)).rows;
  } finally {
    await client.end();
  }
}

// The connection string `DrizzleModule` gives its pool.
async function runtimeConnectionString(env: Env): Promise<string> {
  for (const [name, value] of Object.entries(env)) {
    vi.stubEnv(name, value);
  }
  return (await databaseConfig()).url.value.toString();
}

describe('the database URL against Postgres, with every reserved character in the password', () => {
  let container: StartedPostgreSqlContainer;
  let encodedUrl: (database: string) => string;
  let structuredEnv: (database: string) => Env;

  beforeAll(async () => {
    assert.ok(
      existsSync(UTILS_BUILD),
      'drizzle-kit loads @unique-ag/utils from its build: run `pnpm --filter @unique-ag/utils build`',
    );
    container = await new PostgreSqlContainer('postgres:17-alpine')
      .withUsername(USERNAME)
      .withPassword(PASSWORD)
      .withDatabase(URL_MODE_DATABASE)
      .start();
    const host = container.getHost();
    const port = String(container.getPort());
    encodedUrl = (database) =>
      `postgresql://${USERNAME}:${encodeURIComponent(PASSWORD)}@${host}:${port}/${database}`;
    structuredEnv = (database) => ({
      POSTGRESQL_HOST: host,
      POSTGRESQL_PORT: port,
      POSTGRESQL_DATABASE: database,
      POSTGRESQL_USERNAME: USERNAME,
      POSTGRESQL_PASSWORD: PASSWORD,
      POSTGRESQL_SSL_MODE: 'disable',
      // What the chart composes beside the parts, with the password unencoded.
      DATABASE_URL: `postgresql://${USERNAME}:${PASSWORD}@${host}:${port}/${database}?sslmode=disable`,
    });
    await query(encodedUrl(URL_MODE_DATABASE), `CREATE DATABASE ${STRUCTURED_MODE_DATABASE}`);
  }, CONTAINER_STARTUP_TIMEOUT_MS);

  afterEach(() => {
    vi.unstubAllEnvs();
  });

  afterAll(async () => {
    await container?.stop();
  });

  it(
    'migrates with drizzle-kit and serves SELECT 1 from an encoded DATABASE_URL',
    async () => {
      const env = { DATABASE_URL: encodedUrl(URL_MODE_DATABASE) };

      await migrate(env);

      const connectionString = await runtimeConnectionString(env);
      expect(await query(connectionString, 'SELECT 1 AS one')).toEqual([{ one: 1 }]);
      const [applied] = await query<{ count: number }>(
        connectionString,
        'SELECT count(*)::int AS count FROM drizzle.__drizzle_migrations',
      );
      expect(applied?.count).toBeGreaterThan(0);
    },
    MIGRATE_TIMEOUT_MS,
  );

  it(
    'applies the same migrations with the chart hook as with drizzle-kit',
    async () => {
      const countApplied = 'SELECT count(*)::int AS count FROM drizzle.__drizzle_migrations';
      await query(encodedUrl(URL_MODE_DATABASE), `CREATE DATABASE ${HOOK_DATABASE}`);
      vi.stubEnv('DATABASE_URL', encodedUrl(HOOK_DATABASE));

      await runMigrations();

      const applied = await query<{ count: number }>(encodedUrl(HOOK_DATABASE), countApplied);
      expect(applied[0]?.count).toBeGreaterThan(0);
      await migrate({ DATABASE_URL: encodedUrl(HOOK_DATABASE) });
      expect(await query(encodedUrl(HOOK_DATABASE), countApplied)).toEqual(applied);
    },
    MIGRATE_TIMEOUT_MS,
  );

  it(
    'migrates with drizzle-kit and serves SELECT 1 from the POSTGRESQL_* parts in structured mode',
    async () => {
      const env = structuredEnv(STRUCTURED_MODE_DATABASE);

      await migrate(env);

      const connectionString = await runtimeConnectionString(env);
      expect(await query(connectionString, 'SELECT 1 AS one')).toEqual([{ one: 1 }]);
      const [applied] = await query<{ count: number }>(
        connectionString,
        'SELECT count(*)::int AS count FROM drizzle.__drizzle_migrations',
      );
      expect(applied?.count).toBeGreaterThan(0);
    },
    MIGRATE_TIMEOUT_MS,
  );
});
