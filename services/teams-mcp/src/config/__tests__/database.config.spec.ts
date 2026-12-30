import assert from 'node:assert';
import { DATABASE_URL_PARSE_ERROR } from '@unique-ag/utils';
import { parse } from 'pg-connection-string';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { databaseConfig } from '../database.config';

const structuredEnv = {
  POSTGRESQL_HOST: 'db.example.internal',
  POSTGRESQL_PORT: '5432',
  POSTGRESQL_DATABASE: 'mydb',
  POSTGRESQL_USERNAME: 'svc',
  POSTGRESQL_PASSWORD: 'p@ss#w0rd/1',
  POSTGRESQL_SSL_MODE: 'verify-full',
};

// `rejected`: unencoded, it ends the userinfo early. `exact`: `pg` still reads the exact password.
const passwords = [
  { character: '#', password: 'pa#ss', unencoded: 'rejected' },
  { character: '?', password: 'pa?ss', unencoded: 'rejected' },
  { character: '/', password: 'pa/ss', unencoded: 'rejected' },
  { character: '@', password: 'pa@ss', unencoded: 'exact' },
  { character: ':', password: 'pa:ss', unencoded: 'exact' },
  { character: '%', password: 'pa%ss', unencoded: 'exact' },
  { character: '+', password: 'pa+ss', unencoded: 'exact' },
  { character: '[', password: 'pa[ss', unencoded: 'exact' },
  { character: ']', password: 'pa]ss', unencoded: 'exact' },
  { character: 'a space', password: 'pa ss', unencoded: 'exact' },
  { character: 'non-ASCII', password: 'pä密ss', unencoded: 'exact' },
  { character: 'all of them', password: 'p@ss#w0rd/1?%+[]: ä密', unencoded: 'rejected' },
] as const;

const urlWithPassword = (password: string) =>
  `postgresql://svc:${password}@db.example.internal:5432/mydb`;

// The DATABASE_URL the base chart composes from the parts, with the password unencoded.
const chartComposedUrl = (password: string) => `${urlWithPassword(password)}?sslmode=verify-full`;

function stubStructuredEnv(password: string): void {
  for (const [name, value] of Object.entries(structuredEnv)) {
    vi.stubEnv(name, value);
  }
  vi.stubEnv('POSTGRESQL_PASSWORD', password);
  vi.stubEnv('DATABASE_URL', chartComposedUrl(password));
}

async function loadError(): Promise<Error> {
  try {
    await databaseConfig();
  } catch (error) {
    assert.ok(error instanceof Error);
    return error;
  }
  assert.fail('databaseConfig() resolved');
}

describe('database.url', () => {
  beforeEach(() => {
    vi.stubEnv('DATABASE_URL', undefined);
    for (const name of Object.keys(structuredEnv)) {
      vi.stubEnv(name, undefined);
    }
  });

  afterEach(() => {
    vi.unstubAllEnvs();
  });

  it('reads a URL with a percent-encoded password', async () => {
    vi.stubEnv('DATABASE_URL', 'postgresql://svc:p%23ss@db.example.internal:5432/mydb');

    const config = await databaseConfig();

    expect(config.url.value.hostname).toBe('db.example.internal');
    expect(decodeURIComponent(config.url.value.password)).toBe('p#ss');
  });

  it('rejects a protocol other than postgresql:', async () => {
    vi.stubEnv('DATABASE_URL', 'mysql://svc:plain@db.example.internal/mydb');

    await expect(databaseConfig()).rejects.toThrow('`postgresql:` protocol');
  });

  it('builds the URL from the POSTGRESQL_* parts over the composed DATABASE_URL', async () => {
    stubStructuredEnv(structuredEnv.POSTGRESQL_PASSWORD);

    const config = await databaseConfig();

    expect(config.url.value.hostname).toBe('db.example.internal');
    expect(config.url.value.port).toBe('5432');
    expect(config.url.value.pathname).toBe('/mydb');
    expect(config.url.value.searchParams.get('sslmode')).toBe('verify-full');
  });

  it('keeps an explicit DATABASE_URL that differs from the POSTGRESQL_* parts', async () => {
    stubStructuredEnv(structuredEnv.POSTGRESQL_PASSWORD);
    vi.stubEnv(
      'DATABASE_URL',
      'postgresql://other:p%23ss@other.example.internal:5432/other?sslrootcert=/certs/ca.crt',
    );

    const config = await databaseConfig();

    expect(config.url.value.hostname).toBe('other.example.internal');
    expect(config.url.value.searchParams.get('sslrootcert')).toBe('/certs/ca.crt');
  });

  it('rejects a configuration with neither DATABASE_URL nor the POSTGRESQL_* parts', async () => {
    await expect(databaseConfig()).rejects.toThrow('No database configured');
  });

  describe.each(passwords)('with $character in the password', ({ password, unencoded }) => {
    it('round-trips an encoded DATABASE_URL through new URL() and pg-connection-string', async () => {
      vi.stubEnv('DATABASE_URL', urlWithPassword(encodeURIComponent(password)));

      const url = (await databaseConfig()).url.value;

      expect(decodeURIComponent(url.password)).toBe(password);
      expect(url.hostname).toBe('db.example.internal');
      const connection = parse(url.href);
      expect(connection.password).toBe(password);
      expect(connection.host).toBe('db.example.internal');
      expect(connection.database).toBe('mydb');
    });

    it('takes the POSTGRESQL_* parts over the raw composed DATABASE_URL', async () => {
      stubStructuredEnv(password);

      const connection = parse((await databaseConfig()).url.value.href);

      expect(connection.password).toBe(password);
      expect(connection.host).toBe('db.example.internal');
      expect(connection.database).toBe('mydb');
    });

    if (unencoded === 'rejected') {
      it('rejects the unencoded DATABASE_URL with the percent-encoding hint', async () => {
        vi.stubEnv('DATABASE_URL', urlWithPassword(password));

        const { message } = await loadError();

        expect(message).toContain(DATABASE_URL_PARSE_ERROR);
        expect(message).not.toContain(password);
        expect(message).not.toContain(encodeURIComponent(password));
      });
    } else {
      it('reads the exact password from the unencoded DATABASE_URL', async () => {
        vi.stubEnv('DATABASE_URL', urlWithPassword(password));

        const connection = parse((await databaseConfig()).url.value.href);

        expect(connection.password).toBe(password);
        expect(connection.host).toBe('db.example.internal');
      });
    }
  });
});
