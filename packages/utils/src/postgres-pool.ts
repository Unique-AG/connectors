import { WorkloadIdentityCredential } from '@azure/identity';
import { readWorkloadIdentityLogin, type WorkloadIdentityLogin } from './postgres-url';

const AZURE_POSTGRES_SCOPE = 'https://ossrdbms-aad.database.windows.net/.default';

type PostgresPoolConfig =
  | { connectionString: string }
  | (WorkloadIdentityLogin & { ssl: true; password: () => Promise<string> });

/**
 * What `pg.Pool` needs to log in. With `DATABASE_AUTH_MODE=workload_identity` each new connection
 * gets a current Microsoft Entra token as its password.
 */
export function postgresPoolConfig(
  databaseUrl: string,
  env: Readonly<Record<string, string | undefined>> = process.env,
): PostgresPoolConfig {
  const login = readWorkloadIdentityLogin(env);
  if (!login) {
    return { connectionString: databaseUrl };
  }
  const credential = new WorkloadIdentityCredential();
  return {
    ...login,
    ssl: true,
    password: async () => (await credential.getToken(AZURE_POSTGRES_SCOPE)).token,
  };
}
