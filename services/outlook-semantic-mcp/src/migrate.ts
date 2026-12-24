import { resolveDatabaseUrl } from '@unique-ag/utils';
import { postgresPoolConfig } from '@unique-ag/utils/postgres-pool';
import { drizzle } from 'drizzle-orm/node-postgres';
import { migrate } from 'drizzle-orm/node-postgres/migrator';
import { Pool } from 'pg';

/** The chart's migration hook. `drizzle-kit migrate` takes only a fixed password, not a token. */
export async function runMigrations(): Promise<void> {
  const pool = new Pool({ ...postgresPoolConfig(resolveDatabaseUrl()), max: 1 });
  try {
    await migrate(drizzle({ client: pool }), { migrationsFolder: './drizzle' });
  } finally {
    await pool.end();
  }
}

if (require.main === module) {
  void runMigrations();
}
