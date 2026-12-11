import { readFileSync } from 'node:fs';
import { runWithLogSecrets } from '@unique-ag/logger';
import type { ProxyConfig } from '@unique-ag/proxy';
import type {
  AMQPConfig,
  AuthConfig,
  DatabaseConfig,
  EncryptionConfig,
  MicrosoftConfig,
  UniqueConfig,
} from '~/config';

/** The secrets this deployment is configured with, redacted from every log line. */
export function deploymentSecrets({
  amqp,
  auth,
  database,
  encryption,
  microsoft,
  proxy,
  unique,
}: {
  amqp: AMQPConfig;
  auth: AuthConfig;
  database: DatabaseConfig;
  encryption: EncryptionConfig;
  microsoft: MicrosoftConfig;
  proxy: ProxyConfig;
  unique: UniqueConfig;
}): string[] {
  return [
    auth.hmacSecret.value,
    ...microsoftClientSecrets(microsoft),
    microsoft.webhookSecret.value,
    // The key is configured, and so most likely leaked, in one of these encodings.
    encryption.key.value.toString('hex'),
    encryption.key.value.toString('hex').toUpperCase(),
    encryption.key.value.toString('base64'),
    ...urlPassword(database.url.value),
    ...urlPassword(amqp.url.value),
    ...(unique.enabled && unique.serviceAuthMode === 'external'
      ? [unique.zitadelClientSecret]
      : []),
    ...proxySecrets(proxy),
  ];
}

/** Scope for an AMQP handler or job outside a request. Place it above `@NewTrace` and below `@RabbitSubscribe`. */
export function LogSecretsScope() {
  return (
    _target: object,
    _key: string | symbol,
    descriptor: PropertyDescriptor,
  ): PropertyDescriptor => {
    const original = descriptor.value as (...args: unknown[]) => unknown;
    return {
      ...descriptor,
      value: function (this: unknown, ...args: unknown[]) {
        return runWithLogSecrets([], () => original.apply(this, args));
      },
    };
  };
}

// URL keeps the password encoded. The logger also matches each secret's encoded forms.
function urlPassword(url: URL): string[] {
  try {
    return [decodeURIComponent(url.password)];
  } catch {
    return [url.password];
  }
}

function microsoftClientSecrets(microsoft: MicrosoftConfig): string[] {
  if (microsoft.authMode === 'client_secret') {
    return [microsoft.clientSecret.value];
  }
  const keyFile = readFileSync(microsoft.certificatePrivateKeyPath, 'utf-8').trim();
  return [
    keyFile,
    // The file may bundle the certificate, and a leak may lose or escape the line breaks.
    ...privateKeyBodies(keyFile),
    ...(microsoft.certificatePrivateKeyPassword
      ? [microsoft.certificatePrivateKeyPassword.value]
      : []),
  ];
}

function privateKeyBodies(pem: string): string[] {
  return [...pem.matchAll(/-----BEGIN ([A-Z ]*PRIVATE KEY)-----([\s\S]*?)-----END \1-----/g)].map(
    ([, , body]) => (body ?? '').replace(/\s/g, ''),
  );
}

function proxySecrets(proxy: ProxyConfig): string[] {
  switch (proxy.authMode) {
    case 'username_password':
      return [
        proxy.password.value,
        // What the proxy's Basic `Proxy-Authorization` header carries.
        Buffer.from(`${proxy.username.value}:${proxy.password.value}`, 'utf8').toString('base64'),
      ];
    case 'ssl_tls':
      return [readFileSync(proxy.sslKeyPath, 'utf-8').trim()];
    default:
      return [];
  }
}
