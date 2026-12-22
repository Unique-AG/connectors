import type { Context, Middleware } from '@microsoft/microsoft-graph-client';
import type { MetricService } from 'nestjs-otel';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { MetricsMiddleware } from '../metrics.middleware';

const mockCounter = { add: vi.fn() };
const mockHistogram = { record: vi.fn() };
const mockMetricService: Pick<MetricService, 'getCounter' | 'getHistogram'> = {
  getCounter: vi.fn().mockReturnValue(mockCounter),
  getHistogram: vi.fn().mockReturnValue(mockHistogram),
};

const mailboxAddress = 'jane.doe@contoso.example';
const messageId = 'AAMkADc4ZTM3OWQ4LWJlOGEtNGVjZi1hMjFlLWI4NDE2ZWIyZGUyNgBGAAAAAAB';
const mailboxMessageUrl = `https://graph.microsoft.com/v1.0/users/${mailboxAddress}/messages/${messageId}`;

const respondWith =
  (response: Response): Middleware['execute'] =>
  async (context) => {
    context.response = response;
  };

describe('MetricsMiddleware', () => {
  let unit: MetricsMiddleware;
  let next: { execute: ReturnType<typeof vi.fn<Middleware['execute']>>; setNext: () => void };
  let logger: { warn: ReturnType<typeof vi.fn>; error: ReturnType<typeof vi.fn> };

  const run = (request: RequestInfo) => unit.execute({ request, options: {} } as Context);

  beforeEach(() => {
    vi.clearAllMocks();
    next = { execute: vi.fn(respondWith(new Response(null, { status: 200 }))), setNext: vi.fn() };
    unit = new MetricsMiddleware(mockMetricService as MetricService);
    unit.setNext(next);
    logger = { warn: vi.fn(), error: vi.fn() };
    // biome-ignore lint/suspicious/noExplicitAny: Replace the private logger to read its calls
    (unit as any).logger = logger;
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('labels the request with the path template, not the mailbox address', async () => {
    await run(mailboxMessageUrl);

    expect(mockCounter.add).toHaveBeenCalledWith(1, {
      endpoint: '/users/:id/messages/:id',
      method: 'GET',
      status_class: '2xx',
    });
    expect(mockHistogram.record).toHaveBeenCalledWith(expect.any(Number), {
      endpoint: '/users/:id/messages/:id',
      method: 'GET',
    });
  });

  it('labels a Request object with its path template', async () => {
    await run(new Request('https://graph.microsoft.com/v1.0/me/mailFolders/inbox/messages'));

    expect(mockCounter.add).toHaveBeenCalledWith(1, {
      endpoint: '/me/mailFolders/inbox/messages',
      method: 'GET',
      status_class: '2xx',
    });
  });

  it('logs the path template when Graph throttles the request', async () => {
    next.execute.mockImplementation(
      respondWith(new Response(null, { status: 429, headers: { 'Retry-After': '10' } })),
    );

    await run(mailboxMessageUrl);

    expect(mockCounter.add).toHaveBeenCalledWith(1, { policy: 'retry-after' });
    expect(logger.warn).toHaveBeenCalledWith(
      expect.objectContaining({ endpoint: '/users/:id/messages/:id', rateLimited: true }),
    );
    expect(JSON.stringify(logger.warn.mock.calls)).not.toContain(mailboxAddress);
  });

  it('logs the path template when the request is slow', async () => {
    vi.useFakeTimers();
    next.execute.mockImplementation(async (context) => {
      vi.advanceTimersByTime(6000);
      context.response = new Response(null, { status: 200 });
    });

    await run(mailboxMessageUrl);

    expect(logger.warn).toHaveBeenCalledWith(
      expect.objectContaining({ endpoint: '/users/:id/messages/:id', performanceIssue: true }),
    );
    expect(JSON.stringify(logger.warn.mock.calls)).not.toContain(mailboxAddress);
  });

  it('labels and logs the path template when the request fails', async () => {
    const failure = new Error('network down');
    next.execute.mockRejectedValue(failure);

    await expect(run(mailboxMessageUrl)).rejects.toBe(failure);

    expect(mockCounter.add).toHaveBeenCalledWith(1, {
      endpoint: '/users/:id/messages/:id',
      method: 'GET',
      status_class: '5xx',
    });
    expect(logger.error).toHaveBeenCalledWith(
      expect.objectContaining({ endpoint: '/users/:id/messages/:id', requestFailed: true }),
    );
  });
});
