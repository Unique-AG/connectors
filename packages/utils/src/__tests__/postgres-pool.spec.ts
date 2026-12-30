import assert from 'node:assert';
import { WorkloadIdentityCredential } from '@azure/identity';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { postgresPoolConfig } from '../postgres-pool';

vi.mock('@azure/identity', () => ({ WorkloadIdentityCredential: vi.fn() }));

const databaseUrl = 'postgresql://svc:plain@db.example.internal:5432/mydb';

describe('postgresPoolConfig', () => {
  const getToken = vi.fn();

  beforeEach(() => {
    vi.resetAllMocks();
    vi.mocked(WorkloadIdentityCredential).mockImplementation(function () {
      return { getToken } as unknown as WorkloadIdentityCredential;
    });
  });

  it('passes the URL on in password mode, without a credential', () => {
    expect(postgresPoolConfig(databaseUrl, {})).toEqual({ connectionString: databaseUrl });
    expect(WorkloadIdentityCredential).not.toHaveBeenCalled();
  });

  it('gives each new connection a current token in workload identity mode', async () => {
    getToken.mockResolvedValueOnce({ token: 'first' }).mockResolvedValueOnce({ token: 'second' });

    const config = postgresPoolConfig('unused', {
      DATABASE_AUTH_MODE: 'workload_identity',
      POSTGRESQL_HOST: 'db.example.internal',
      POSTGRESQL_DATABASE: 'teams-mcp-qa',
      POSTGRESQL_USERNAME: 'id-teams-mcp',
    });

    expect(config).toMatchObject({
      host: 'db.example.internal',
      port: 5432,
      database: 'teams-mcp-qa',
      user: 'id-teams-mcp',
      ssl: true,
    });
    assert.ok('password' in config);
    expect(await config.password()).toBe('first');
    expect(await config.password()).toBe('second');
    expect(getToken).toHaveBeenCalledWith('https://ossrdbms-aad.database.windows.net/.default');
  });
});
