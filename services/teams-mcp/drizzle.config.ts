import { resolveDatabaseUrl } from '@unique-ag/utils';
import { defineConfig } from 'drizzle-kit';

const isDatabaseConfigured = Boolean(
  process.env.DATABASE_URL?.trim() || process.env.POSTGRESQL_HOST?.trim(),
);
const databaseUrl = isDatabaseConfigured ? resolveDatabaseUrl() : undefined;

export default defineConfig({
  out: './drizzle',
  schema: './src/drizzle/schema/*',
  dialect: 'postgresql',
  dbCredentials: {
    // biome-ignore lint/style/noNonNullAssertion: It will fail if the database url is not set
    url: databaseUrl!,
  },
  casing: 'snake_case',
});
