import { once } from 'node:events';
import { createServer } from 'node:http';
import {
  type AddressInfo,
  createServer as createTcpServer,
  type Server,
  type Socket,
} from 'node:net';
import type { ConfigService } from '@nestjs/config';
import { errors, request } from 'undici';
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest';
import type { Config } from '../config';
import type { ProxyConfig } from '../config/proxy.config';
import { type ProxyMode, ProxyService } from './proxy.service';

describe('ProxyService', () => {
  const sockets = new Set<Socket>();
  const services: ProxyService[] = [];
  const target = createServer((incoming, response) => {
    if (incoming.url === '/stalls-mid-response') {
      response.writeHead(200);
      response.write('partial');
    }
  });
  const unresponsiveProxy = createTcpServer();

  const listen = async (server: Server) => {
    server.on('connection', (socket) => sockets.add(socket));
    server.listen(0, '127.0.0.1');
    await once(server, 'listening');
  };

  const portOf = (server: Server) => (server.address() as AddressInfo).port;

  const proxyConfig = (): ProxyConfig => ({
    authMode: 'no_auth',
    protocol: 'http',
    host: '127.0.0.1',
    port: portOf(unresponsiveProxy),
  });

  beforeAll(async () => {
    await listen(target);
    await listen(unresponsiveProxy);
  });

  afterEach(async () => {
    // Dropped first, because closing a dispatcher waits for its requests to end.
    for (const socket of sockets) {
      socket.destroy();
    }
    sockets.clear();
    await Promise.all(services.splice(0).map((service) => service.onModuleDestroy()));
  });

  afterAll(() => {
    target.close();
    unresponsiveProxy.close();
  });

  const createService = (proxy: ProxyConfig) => {
    const config: Record<string, unknown> = {
      proxy,
      unique: { serviceAuthMode: 'cluster_local' },
      'processing.requestTimeoutSeconds': 1,
    };

    const service = new ProxyService({
      get: (key: string) => config[key],
    } as unknown as ConfigService<Config, true>);
    services.push(service);
    return service;
  };

  describe.each<{ name: string; getProxy: () => ProxyConfig; mode: ProxyMode }>([
    { name: 'without a proxy', getProxy: () => ({ authMode: 'none' }), mode: 'always' },
    {
      name: 'for in-cluster calls when a proxy is configured',
      getProxy: proxyConfig,
      mode: 'for-external-only',
    },
  ])('$name', ({ getProxy, mode }) => {
    const send = (path: string) =>
      request(`http://127.0.0.1:${portOf(target)}${path}`, {
        dispatcher: createService(getProxy()).getDispatcher({ mode }),
      });

    it('gives up after the configured time when no response starts', async () => {
      await expect(send('/never-responds')).rejects.toBeInstanceOf(errors.HeadersTimeoutError);
    });

    it('gives up after the configured time when a response pauses', async () => {
      const { body } = await send('/stalls-mid-response');

      await expect(body.text()).rejects.toBeInstanceOf(errors.BodyTimeoutError);
    });
  });

  describe('when the proxy never answers', () => {
    it.each(['http', 'https'])(
      'gives up on an %s call after the configured time',
      async (scheme) => {
        const dispatcher = createService(proxyConfig()).getDispatcher({ mode: 'always' });

        await expect(request(`${scheme}://target.invalid/`, { dispatcher })).rejects.toMatchObject({
          code: 'UND_ERR_HEADERS_TIMEOUT',
        });
      },
    );
  });
});
