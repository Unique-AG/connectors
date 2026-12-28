import { readFileSync } from 'node:fs';
import { Injectable, Logger, OnModuleDestroy } from '@nestjs/common';
import { ConfigService } from '@nestjs/config';
import { Agent, Dispatcher, Pool, ProxyAgent } from 'undici';
import { Config } from '../config';
import {
  BasicProxyConfig,
  NoAuthProxyConfig,
  ProxyConfig,
  TlsProxyConfig,
} from '../config/proxy.config';

export type ProxyMode = 'always' | 'for-external-only';

export interface GetDispatcherOptions {
  mode: ProxyMode;
}

@Injectable()
export class ProxyService implements OnModuleDestroy {
  private readonly logger = new Logger(this.constructor.name);
  private readonly dispatcher: Dispatcher;
  private readonly noProxyDispatcher: Dispatcher;
  private readonly isExternalMode: boolean;

  public constructor(private readonly configService: ConfigService<Config, true>) {
    const proxyConfig = this.configService.get('proxy', { infer: true });
    const uniqueConfig = this.configService.get('unique', { infer: true });
    const requestTimeoutMs =
      this.configService.get('processing.requestTimeoutSeconds', { infer: true }) * 1000;
    const timeoutOptions = {
      bodyTimeout: requestTimeoutMs,
      headersTimeout: requestTimeoutMs,
      connectTimeout: 15_000,
    };

    this.isExternalMode = uniqueConfig.serviceAuthMode === 'external';
    this.noProxyDispatcher = new Agent(timeoutOptions);
    this.dispatcher = this.createDispatcher(proxyConfig, timeoutOptions);

    this.logger.log({
      msg: 'ProxyService initialized',
      authMode: proxyConfig.authMode,
      isExternalMode: this.isExternalMode,
    });
  }

  public getDispatcher({ mode }: GetDispatcherOptions): Dispatcher {
    if (mode === 'for-external-only' && !this.isExternalMode) {
      return this.noProxyDispatcher;
    }
    return this.dispatcher;
  }

  public async onModuleDestroy(): Promise<void> {
    await this.dispatcher.close();
    await this.noProxyDispatcher.close();
  }

  private createDispatcher(
    proxyConfig: ProxyConfig,
    timeoutOptions: Pick<Agent.Options, 'bodyTimeout' | 'headersTimeout' | 'connectTimeout'>,
  ): Dispatcher {
    if (proxyConfig.authMode === 'none') {
      return new Agent(timeoutOptions);
    }

    const proxyUrl = this.buildProxyUrl(proxyConfig);
    // ProxyAgent gives only `connect` to the pools it opens to the proxy itself (for CONNECT and
    // for plain http requests), so they would keep undici's default timeouts.
    const createPool = (origin: string | URL, options: object) =>
      new Pool(origin, { ...options, ...timeoutOptions });
    const proxyOptions: ProxyAgent.Options = {
      uri: proxyUrl,
      ...timeoutOptions,
      clientFactory: createPool,
      factory: createPool,
    };

    if (proxyConfig.authMode === 'username_password') {
      const credentials = Buffer.from(
        `${proxyConfig.username}:${proxyConfig.password.value}`,
      ).toString('base64');
      proxyOptions.token = `Basic ${credentials}`;
    }

    if (proxyConfig.sslCaBundlePath) {
      proxyOptions.proxyTls = { ca: readFileSync(proxyConfig.sslCaBundlePath) };
    }

    if (proxyConfig.authMode === 'ssl_tls') {
      proxyOptions.proxyTls = {
        ...(proxyOptions.proxyTls ?? {}),
        cert: readFileSync(proxyConfig.sslCertPath),
        key: readFileSync(proxyConfig.sslKeyPath),
      };
    }

    if (proxyConfig.headers) {
      proxyOptions.headers = proxyConfig.headers;
    }

    this.logger.log({
      msg: 'Created ProxyAgent',
      proxyUrl,
      authMode: proxyConfig.authMode,
    });

    return new ProxyAgent(proxyOptions);
  }

  private buildProxyUrl(
    proxyConfig: NoAuthProxyConfig | BasicProxyConfig | TlsProxyConfig,
  ): string {
    return `${proxyConfig.protocol}://${proxyConfig.host}:${proxyConfig.port}`;
  }
}
