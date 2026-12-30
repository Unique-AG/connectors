import { resolveDatabaseUrl } from '@unique-ag/utils';
import {
  type ConfigType,
  type NamespacedConfigType,
  registerConfig,
} from '@proventuslabs/nestjs-zod';
import { z } from 'zod/v4';
import { redacted } from '~/utils/zod';

// The namespace only reads `DATABASE_*` variables, so the chart's `POSTGRESQL_*` parts are read
// from the environment here, when the config loads.
function resolveUrl(databaseUrl: string | undefined, ctx: z.RefinementCtx<string | undefined>) {
  try {
    return resolveDatabaseUrl({ ...process.env, DATABASE_URL: databaseUrl });
  } catch (error) {
    ctx.addIssue({
      code: 'custom',
      message: error instanceof Error ? error.message : String(error),
    });
    return z.NEVER;
  }
}

const ConfigSchema = z.object({
  url: redacted(
    z
      .string()
      .optional()
      .transform(resolveUrl)
      .transform((v) => new URL(v))
      .refine(
        (u) => u.protocol === 'postgresql:',
        'The supplied URL must be using `postgresql:` protocol',
      )
      .describe('The postgres connection URL.'),
  ),
});

export const databaseConfig = registerConfig('database', ConfigSchema);

export type DatabaseConfigNamespaced = NamespacedConfigType<typeof databaseConfig>;
export type DatabaseConfig = ConfigType<typeof databaseConfig>;
