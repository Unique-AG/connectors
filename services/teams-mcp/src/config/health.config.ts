import {
  type ConfigType,
  type NamespacedConfigType,
  registerConfig,
} from '@proventuslabs/nestjs-zod';
import { z } from 'zod';

const ConfigSchema = z.object({
  connectivityTimeoutMs: z.coerce
    .number<string | undefined>()
    .int()
    .default(3000)
    .describe('Timeout (ms) for the unauthenticated MS Graph connectivity ping.'),
});

export const healthConfig = registerConfig('health', ConfigSchema);

export type HealthConfigNamespaced = NamespacedConfigType<typeof healthConfig>;
export type HealthConfig = ConfigType<typeof healthConfig>;
