import { once } from 'node:events';
import { createServer, type RequestListener, type Server } from 'node:http';
import type { AddressInfo } from 'node:net';
import { Client, type ClientOptions, HTTPMessageHandler } from '@microsoft/microsoft-graph-client';
import { Agent } from 'undici';
import { afterEach, beforeEach, describe, expect, it, type Mock, vi } from 'vitest';
import { retryTransientGraphErrors } from './graph-retry.util';

const jsonResponse = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  });

const errorResponse = (status: number) =>
  jsonResponse(status, { error: { code: 'generalException', message: 'Request failed' } });

const brokenBodyResponse = (status: number) =>
  new Response(
    new ReadableStream({
      start: (controller) => controller.error(new TypeError('terminated')),
    }),
    { status, headers: { 'content-type': 'application/json' } },
  );

const noResponse = () => Promise.reject(new TypeError('fetch failed'));

// Runs requests through the real SDK, so that errors are wrapped the way they are in production.
describe('retryTransientGraphErrors', () => {
  let respond: Mock<() => Promise<Response>>;
  let logger: { warn: Mock };

  const requestSite = () => {
    const client = Client.initWithMiddleware({
      middleware: {
        execute: async (context) => {
          context.response = await respond();
        },
      },
    });
    return retryTransientGraphErrors(() => client.api('/sites/site-1').get(), logger);
  };

  beforeEach(() => {
    vi.useFakeTimers();
    respond = vi.fn<() => Promise<Response>>();
    logger = { warn: vi.fn() };
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it.each([
    ['no response', noResponse, 'no response'],
    ['HTTP 500', async () => errorResponse(500), 'server error'],
    [
      'HTTP 502 with an HTML body',
      async () =>
        new Response('<html></html>', { status: 502, headers: { 'content-type': 'text/html' } }),
      'server error',
    ],
    ['a body that breaks off', async () => brokenBodyResponse(200), 'interrupted response body'],
  ])('retries after %s', async (_, failure, reason) => {
    respond.mockImplementationOnce(failure).mockResolvedValueOnce(jsonResponse(200, { id: '1' }));

    const result = expect(requestSite()).resolves.toEqual({ id: '1' });
    await vi.advanceTimersByTimeAsync(1_000);

    await result;
    expect(respond).toHaveBeenCalledTimes(2);
    expect(logger.warn).toHaveBeenCalledWith(expect.objectContaining({ reason }));
  });

  it('gives up after three attempts with increasing delays', async () => {
    respond.mockImplementation(noResponse);

    const result = expect(requestSite()).rejects.toMatchObject({
      statusCode: -1,
      message: 'fetch failed',
    });
    await vi.advanceTimersByTimeAsync(1_000);
    expect(respond).toHaveBeenCalledTimes(2);
    await vi.advanceTimersByTimeAsync(2_000);

    await result;
    expect(respond).toHaveBeenCalledTimes(3);
    expect(logger.warn.mock.calls).toEqual([
      [expect.objectContaining({ attempt: 1, statusCode: -1, code: 'TypeError', delayMs: 1_000 })],
      [expect.objectContaining({ attempt: 2, statusCode: -1, code: 'TypeError', delayMs: 2_000 })],
    ]);
  });

  it.each([401, 403, 404, 429, 503, 504])('does not retry HTTP %i', async (status) => {
    respond.mockImplementation(async () => errorResponse(status));

    await expect(requestSite()).rejects.toMatchObject({ statusCode: status });
    expect(respond).toHaveBeenCalledTimes(1);
  });

  it('does not retry a broken body of a client error response', async () => {
    respond.mockImplementation(async () => brokenBodyResponse(403));

    await expect(requestSite()).rejects.toMatchObject({ statusCode: 403 });
    expect(respond).toHaveBeenCalledTimes(1);
  });

  it.each([
    [
      'a failed token acquisition',
      Object.assign(new Error('network_error'), { name: 'AuthError' }),
    ],
    ['a programming error', new TypeError('Cannot read properties of undefined')],
  ])('does not retry %s', async (_, error) => {
    respond.mockRejectedValue(error);

    await expect(requestSite()).rejects.toMatchObject({ message: error.message });
    expect(respond).toHaveBeenCalledTimes(1);
  });
});

// The retry condition depends on the message texts of Node's fetch, so these let it fail for real.
describe('retryTransientGraphErrors with real network failures', () => {
  let server: Server;
  let dispatcher: Agent;

  const neverRespond: RequestListener = () => {};

  const dropMidBody: RequestListener = (request, response) => {
    response.writeHead(200, { 'content-type': 'application/json', 'content-length': '100' });
    response.write('{"id":', () => setTimeout(() => request.socket.destroy(), 50));
  };

  const requestSiteFailingOnce = async (failFirst: RequestListener) => {
    let requestCount = 0;
    server = createServer((request, response) => {
      requestCount++;
      if (requestCount === 1) {
        failFirst(request, response);
        return;
      }
      response.writeHead(200, { 'content-type': 'application/json' });
      response.end('{"id":"1"}');
    });
    server.listen(0, '127.0.0.1');
    await once(server, 'listening');

    const client = Client.initWithMiddleware({
      middleware: new HTTPMessageHandler(),
      baseUrl: `http://127.0.0.1:${(server.address() as AddressInfo).port}/`,
      fetchOptions: { dispatcher } as ClientOptions['fetchOptions'],
    });
    const logger = { warn: vi.fn() };
    const site = await retryTransientGraphErrors(() => client.api('/sites/site-1').get(), logger);
    return { site, requestCount, logger };
  };

  beforeEach(() => {
    dispatcher = new Agent({ headersTimeout: 200 });
  });

  afterEach(async () => {
    await dispatcher.destroy();
    server.closeAllConnections();
    server.close();
  });

  it.each([
    ['no response arrives within the headers timeout', neverRespond, -1],
    ['the connection drops in the middle of the body', dropMidBody, 200],
  ])('retries when %s', async (_, failure, statusCode) => {
    const { site, requestCount, logger } = await requestSiteFailingOnce(failure);

    expect(site).toEqual({ id: '1' });
    expect(requestCount).toBe(2);
    expect(logger.warn).toHaveBeenCalledWith(expect.objectContaining({ statusCode }));
  });
});
