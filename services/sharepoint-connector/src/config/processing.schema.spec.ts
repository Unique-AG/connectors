import { describe, expect, it } from 'vitest';
import { ProcessingConfigSchema } from './processing.schema';

describe('ProcessingConfigSchema', () => {
  const baseConfig = { allowedMimeTypes: ['application/pdf'] };

  describe('requestTimeoutSeconds', () => {
    it('defaults to 60', () => {
      expect(ProcessingConfigSchema.parse(baseConfig).requestTimeoutSeconds).toBe(60);
    });

    it('accepts an override', () => {
      const config = ProcessingConfigSchema.parse({ ...baseConfig, requestTimeoutSeconds: 90 });

      expect(config.requestTimeoutSeconds).toBe(90);
    });

    it.each([0, -1, 1.5, 'abc'])('rejects %s', (requestTimeoutSeconds) => {
      const result = ProcessingConfigSchema.safeParse({ ...baseConfig, requestTimeoutSeconds });

      expect(result.error?.issues.map((issue) => issue.path)).toEqual([['requestTimeoutSeconds']]);
    });
  });
});
