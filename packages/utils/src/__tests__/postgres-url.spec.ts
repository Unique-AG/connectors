import { parse } from 'pg-connection-string';
import { describe, expect, it } from 'vitest';
import {
  DATABASE_URL_PARSE_ERROR,
  isParsableDatabaseUrl,
  resolveDatabaseUrl,
} from '../postgres-url';

describe('isParsableDatabaseUrl', () => {
  it.each([
    ['a plain password', 'postgresql://svc:plain@db.example.internal:5432/mydb'],
    [
      'a percent-encoded password',
      'postgresql://svc:p%40ss%23w0rd%2F1%3F%25@db.example.internal/mydb?sslmode=verify-full',
    ],
    ['a raw @', 'postgresql://svc:p@ss@db.example.internal/mydb'],
    ['a raw :', 'postgresql://svc:p:ss@db.example.internal/mydb'],
    ['a raw +', 'postgresql://svc:p+ss@db.example.internal/mydb'],
    ['raw brackets', 'postgresql://svc:p[s]s@db.example.internal/mydb'],
    ['no credentials', 'postgresql://db.example.internal/mydb'],
    ['an IPv6 host', 'postgresql://svc:plain@[2001:db8::1]:5432/mydb'],
    [
      'the credentials in the query and an @ in a query value',
      'postgresql://db.example.internal/mydb?user=svc&password=plain&application_name=sync@prod',
    ],
  ])('accepts a URL with %s', (_case, url) => {
    expect(isParsableDatabaseUrl(url)).toBe(true);
  });

  it.each([
    [
      'a raw #, which parses to the wrong host',
      'postgresql://svc:p@ss#w0rd/1@db.example.internal/mydb',
    ],
    ['a raw / after digits, read as a port', 'postgresql://svc:12/ss@db.example.internal/mydb'],
    ['a raw ? after digits, read as a port', 'postgresql://svc:12?ss@db.example.internal/mydb'],
    ['a raw / that leaves an invalid port', 'postgresql://svc:pa/ss@db.example.internal/mydb'],
    ['no username and an @ in a query key', 'postgresql://db.example.internal/mydb?a@b=1'],
    ['no scheme', 'svc:plain@db.example.internal/mydb'],
    ['an empty value', ''],
  ])('rejects a URL with %s', (_case, url) => {
    expect(isParsableDatabaseUrl(url)).toBe(false);
  });
});

const structuredEnv = {
  POSTGRESQL_HOST: 'db.example.internal',
  POSTGRESQL_PORT: '5432',
  POSTGRESQL_DATABASE: 'outlook_semantic_mcp',
  POSTGRESQL_USERNAME: 'svc',
  POSTGRESQL_PASSWORD: 'plain',
  POSTGRESQL_SSL_MODE: 'verify-full',
};

describe('resolveDatabaseUrl', () => {
  describe('with complete POSTGRESQL_* parts', () => {
    it('builds the URL from the parts', () => {
      expect(resolveDatabaseUrl(structuredEnv)).toBe(
        'postgresql://svc:plain@db.example.internal:5432/outlook_semantic_mcp?sslmode=verify-full',
      );
    });

    it('prefers the parts over the DATABASE_URL the chart composes from them', () => {
      const env = {
        ...structuredEnv,
        POSTGRESQL_PASSWORD: 'p#ss',
        DATABASE_URL:
          'postgresql://svc:p#ss@db.example.internal:5432/outlook_semantic_mcp?sslmode=verify-full',
      };

      expect(resolveDatabaseUrl(env)).toBe(
        'postgresql://svc:p%23ss@db.example.internal:5432/outlook_semantic_mcp?sslmode=verify-full',
      );
    });

    it('keeps an explicit DATABASE_URL that differs from the parts', () => {
      const explicitUrl =
        'postgresql://other:p%23ss@other.example.internal:5432/other?sslmode=verify-full&sslrootcert=/certs/ca.crt';

      expect(resolveDatabaseUrl({ ...structuredEnv, DATABASE_URL: explicitUrl })).toBe(explicitUrl);
    });

    it('round-trips a password with every URL-reserved character', () => {
      const password = 'p@ss#w0rd/1?:%+[] x';
      const url = new URL(resolveDatabaseUrl({ ...structuredEnv, POSTGRESQL_PASSWORD: password }));

      expect(decodeURIComponent(url.password)).toBe(password);
      expect(url.hostname).toBe('db.example.internal');
      expect(url.port).toBe('5432');
      expect(url.pathname).toBe('/outlook_semantic_mcp');
    });

    it('encodes the username', () => {
      const url = new URL(
        resolveDatabaseUrl({ ...structuredEnv, POSTGRESQL_USERNAME: 'svc@tenant' }),
      );

      expect(decodeURIComponent(url.username)).toBe('svc@tenant');
    });

    it.each(['my+db', 'a@b', 'a:b', 'a/b', 'my db%20'])(
      'keeps the database name %s for pg',
      (name) => {
        const url = resolveDatabaseUrl({ ...structuredEnv, POSTGRESQL_DATABASE: name });

        expect(parse(url).database).toBe(name);
      },
    );

    it('strips the line breaks around each part', () => {
      const env = Object.fromEntries(
        Object.entries(structuredEnv).map(([key, value]) => [key, `\n${value}\r\n`]),
      );

      expect(resolveDatabaseUrl(env)).toBe(resolveDatabaseUrl(structuredEnv));
    });

    it('strips line breaks in linear time when many sit inside a part', () => {
      const password = `a${'\n'.repeat(200_000)}a`;

      const url = resolveDatabaseUrl({ ...structuredEnv, POSTGRESQL_PASSWORD: password });

      expect(decodeURIComponent(new URL(url).password)).toBe(password);
    });

    it('keeps spaces around the password', () => {
      const url = resolveDatabaseUrl({ ...structuredEnv, POSTGRESQL_PASSWORD: ' padded \n' });

      expect(decodeURIComponent(new URL(url).password)).toBe(' padded ');
    });

    it('brackets an IPv6 host', () => {
      const url = new URL(resolveDatabaseUrl({ ...structuredEnv, POSTGRESQL_HOST: '2001:db8::1' }));

      expect(url.hostname).toBe('[2001:db8::1]');
      expect(url.port).toBe('5432');
    });

    it('leaves an already bracketed IPv6 host as it is', () => {
      expect(resolveDatabaseUrl({ ...structuredEnv, POSTGRESQL_HOST: '[2001:db8::1]' })).toContain(
        '@[2001:db8::1]:5432/',
      );
    });

    it('omits the port and sslmode when unset', () => {
      const { POSTGRESQL_PORT: _port, POSTGRESQL_SSL_MODE: _sslMode, ...env } = structuredEnv;

      expect(resolveDatabaseUrl(env)).toBe(
        'postgresql://svc:plain@db.example.internal/outlook_semantic_mcp',
      );
    });
  });

  describe('with DATABASE_AUTH_MODE=workload_identity', () => {
    const workloadIdentityEnv = {
      DATABASE_AUTH_MODE: 'workload_identity',
      POSTGRESQL_HOST: 'db.example.internal',
      POSTGRESQL_PORT: '5432',
      POSTGRESQL_DATABASE: 'teams-mcp-qa',
      POSTGRESQL_USERNAME: 'id-teams-mcp',
      POSTGRESQL_SSL_MODE: 'verify',
    };

    it('builds a URL without a password that verifies the server', () => {
      expect(resolveDatabaseUrl(workloadIdentityEnv)).toBe(
        'postgresql://id-teams-mcp@db.example.internal:5432/teams-mcp-qa?sslmode=verify-full',
      );
    });

    it.each([
      ['a DATABASE_URL', { DATABASE_URL: 'postgresql://a:b@c/d' }, /takes no DATABASE_URL/],
      ['a password', { POSTGRESQL_PASSWORD: 'secret-value' }, /takes no DATABASE_URL/],
      ['TLS without verification', { POSTGRESQL_SSL_MODE: 'require' }, /needs POSTGRESQL_SSL_MODE/],
      ['no username', { POSTGRESQL_USERNAME: undefined }, /needs POSTGRESQL_HOST/],
      ['an unknown mode', { DATABASE_AUTH_MODE: 'entra' }, /must be password or workload_identity/],
    ])('rejects %s', (_case, override, message) => {
      expect(() => resolveDatabaseUrl({ ...workloadIdentityEnv, ...override })).toThrow(message);
    });
  });

  describe('without complete POSTGRESQL_* parts', () => {
    const databaseUrl = 'postgresql://svc:p%23ss@db.example.internal:5432/db';

    it('returns DATABASE_URL as it is', () => {
      expect(resolveDatabaseUrl({ DATABASE_URL: databaseUrl })).toBe(databaseUrl);
    });

    it('falls back to DATABASE_URL when the password is missing', () => {
      const { POSTGRESQL_PASSWORD: _password, ...env } = structuredEnv;

      expect(resolveDatabaseUrl({ ...env, DATABASE_URL: databaseUrl })).toBe(databaseUrl);
    });

    it('treats a part of only line breaks as missing', () => {
      expect(
        resolveDatabaseUrl({
          ...structuredEnv,
          POSTGRESQL_PASSWORD: '\r\n',
          DATABASE_URL: databaseUrl,
        }),
      ).toBe(databaseUrl);
    });

    it('treats an empty part as missing', () => {
      expect(
        resolveDatabaseUrl({
          ...structuredEnv,
          POSTGRESQL_PASSWORD: '',
          DATABASE_URL: databaseUrl,
        }),
      ).toBe(databaseUrl);
    });

    it('throws without revealing any value when nothing is configured', () => {
      const env = { POSTGRESQL_HOST: 'db.example.internal', POSTGRESQL_PASSWORD: 'secret-value' };

      expect(() => resolveDatabaseUrl(env)).toThrow(/No database configured/);
      expect(() => resolveDatabaseUrl(env)).not.toThrow(/secret-value/);
    });

    it('rejects a DATABASE_URL with a raw # in the password, without revealing it', () => {
      const env = { DATABASE_URL: 'postgresql://svc:secret#value@db.example.internal/mydb' };

      expect(() => resolveDatabaseUrl(env)).toThrow(DATABASE_URL_PARSE_ERROR);
      expect(() => resolveDatabaseUrl(env)).not.toThrow(/secret/);
    });

    it('throws when DATABASE_URL is empty', () => {
      expect(() => resolveDatabaseUrl({ DATABASE_URL: '' })).toThrow(/No database configured/);
    });
  });
});
