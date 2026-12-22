import assert from 'node:assert';
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { addLogSecrets, createLoggerOptions } from '@unique-ag/logger';
import { ProxyConfigSchema } from '@unique-ag/proxy';
import { RABBIT_HANDLER, RabbitSubscribe } from '@golevelup/nestjs-rabbitmq';
import pino from 'pino';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import type {
  AMQPConfig,
  AuthConfig,
  DatabaseConfig,
  EncryptionConfig,
  MicrosoftConfig,
  UniqueConfig,
} from '~/config';
import { Redacted } from '~/utils/redacted';
import { deploymentSecrets, LogSecretsScope } from '../log-secrets';

const mockEncryptionKey = Buffer.alloc(32, 7);

const mockConfigs = {
  amqp: { url: new Redacted(new URL('amqp://app:amqp-password-1@rabbit:5672')) } as AMQPConfig,
  auth: { hmacSecret: new Redacted('hmac-secret-value') } as AuthConfig,
  database: {
    url: new Redacted(new URL('postgresql://app:db%2Fpassword-1@db:5432/outlook')),
  } as DatabaseConfig,
  encryption: { key: new Redacted(mockEncryptionKey) } as EncryptionConfig,
  microsoft: {
    authMode: 'client_secret',
    clientSecret: new Redacted('microsoft-client-secret'),
    webhookSecret: new Redacted('w'.repeat(128)),
  } as MicrosoftConfig,
  proxy: ProxyConfigSchema.parse({}),
  unique: { enabled: true, serviceAuthMode: 'cluster_local' } as UniqueConfig,
};

describe('deploymentSecrets', () => {
  it('lists the configured secrets, the encryption key in each of its encodings', () => {
    expect(deploymentSecrets(mockConfigs)).toEqual([
      'hmac-secret-value',
      'microsoft-client-secret',
      'w'.repeat(128),
      mockEncryptionKey.toString('hex'),
      mockEncryptionKey.toString('hex').toUpperCase(),
      mockEncryptionKey.toString('base64'),
      'db/password-1',
      'amqp-password-1',
    ]);
  });

  describe('in certificate mode', () => {
    let directory: string;

    beforeEach(() => {
      directory = mkdtempSync(join(tmpdir(), 'log-secrets-'));
    });

    afterEach(() => {
      rmSync(directory, { recursive: true, force: true });
    });

    const certificateConfig = (keyFile: string, password?: string): MicrosoftConfig => {
      const certificatePrivateKeyPath = join(directory, 'key.pem');
      writeFileSync(certificatePrivateKeyPath, keyFile);
      return {
        ...mockConfigs.microsoft,
        authMode: 'certificate',
        certificatePrivateKeyPath,
        certificatePrivateKeyPassword: password ? new Redacted(password) : undefined,
        certificateThumbprint: { algorithm: 'sha1', hex: 'a'.repeat(40) },
      } as MicrosoftConfig;
    };

    it('lists the private key and its password instead of a client secret', () => {
      const microsoft = certificateConfig(
        '-----BEGIN PRIVATE KEY-----\nkey-body\n-----END PRIVATE KEY-----\n',
        'key-password',
      );

      const secrets = deploymentSecrets({ ...mockConfigs, microsoft });

      expect(secrets).toEqual(
        expect.arrayContaining([
          '-----BEGIN PRIVATE KEY-----\nkey-body\n-----END PRIVATE KEY-----',
          'key-password',
        ]),
      );
      expect(secrets).not.toContain('microsoft-client-secret');
    });

    it('lists the private key body of a certificate bundle without its line breaks', () => {
      const microsoft = certificateConfig(
        [
          '-----BEGIN ENCRYPTED PRIVATE KEY-----',
          'key-line-1',
          'key-line-2',
          '-----END ENCRYPTED PRIVATE KEY-----',
          '-----BEGIN CERTIFICATE-----',
          'certificate-body',
          '-----END CERTIFICATE-----',
          '',
        ].join('\n'),
      );

      const secrets = deploymentSecrets({ ...mockConfigs, microsoft });

      expect(secrets).toContain('key-line-1key-line-2');
      expect(secrets).not.toContain('certificate-body');
    });
  });

  it('adds the Zitadel client secret in external mode', () => {
    const unique = {
      enabled: true,
      serviceAuthMode: 'external',
      zitadelClientSecret: 'zitadel-client-secret',
    } as UniqueConfig;

    expect(deploymentSecrets({ ...mockConfigs, unique })).toContain('zitadel-client-secret');
  });

  it('lists no Unique secret when Unique is off', () => {
    expect(deploymentSecrets({ ...mockConfigs, unique: { enabled: false } })).toEqual(
      deploymentSecrets(mockConfigs),
    );
  });

  it('adds the proxy password and the Basic credentials it is sent as', () => {
    const proxy = ProxyConfigSchema.parse({
      authMode: 'username_password',
      host: 'proxy.example.com',
      port: 8080,
      protocol: 'http',
      username: 'proxy-user',
      password: 'proxy-password-1',
    });

    expect(deploymentSecrets({ ...mockConfigs, proxy })).toEqual(
      expect.arrayContaining([
        'proxy-password-1',
        Buffer.from('proxy-user:proxy-password-1').toString('base64'),
      ]),
    );
  });
});

describe('LogSecretsScope', () => {
  const mockToken = 'graph-refresh-token-1234';

  function createCapturingLogger() {
    const pinoHttpOptions = createLoggerOptions().pinoHttp;
    assert.ok(
      typeof pinoHttpOptions === 'object' && pinoHttpOptions !== null && 'hooks' in pinoHttpOptions,
      'Expected pinoHttp options with hooks',
    );
    const lines: string[] = [];
    const logger = pino({ hooks: pinoHttpOptions.hooks }, { write: (line) => lines.push(line) });
    return { logger, lines };
  }

  it('redacts a token the handler adds from what it logs, and only while it runs', async () => {
    const { logger, lines } = createCapturingLogger();
    class SyncListener {
      @LogSecretsScope()
      public async onSync(): Promise<string> {
        addLogSecrets([mockToken]);
        logger.error(`Graph rejected ${mockToken}`);
        return 'done';
      }
    }

    await expect(new SyncListener().onSync()).resolves.toBe('done');
    logger.error(`after ${mockToken}`);

    expect(lines.map((line) => JSON.parse(line).msg)).toEqual([
      'Graph rejected [Redacted]',
      `after ${mockToken}`,
    ]);
  });

  it('keeps the RabbitSubscribe metadata of the handler it wraps', () => {
    class SyncListener {
      @RabbitSubscribe({ exchange: 'main', routingKey: 'sync', queue: 'sync' })
      @LogSecretsScope()
      public async onSync(): Promise<void> {}
    }

    expect(Reflect.getMetadata(RABBIT_HANDLER, SyncListener.prototype.onSync)).toMatchObject({
      queue: 'sync',
    });
  });
});
