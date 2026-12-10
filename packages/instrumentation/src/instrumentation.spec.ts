import { trace } from '@opentelemetry/api';
import type { InMemorySpanExporter } from '@opentelemetry/sdk-trace';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { initOpenTelemetry } from './instrumentation.js';

const exporter = vi.hoisted(() => ({ current: undefined as InMemorySpanExporter | undefined }));

vi.mock('./exporters/traces.js', async () => {
  const sdkTrace = await import('@opentelemetry/sdk-trace');
  const inMemory = new sdkTrace.InMemorySpanExporter();
  exporter.current = inMemory;
  return {
    createSpanProcessor: () => new sdkTrace.SimpleSpanProcessor({ exporter: inMemory }),
  };
});

describe('initOpenTelemetry', () => {
  afterEach(() => {
    vi.unstubAllEnvs();
  });

  it('strips URL queries from exported spans without sensitiveValues', async () => {
    vi.stubEnv('OTEL_METRICS_EXPORTER', 'none');
    const sdk = initOpenTelemetry({ configOverrides: { OTEL_METRICS_EXPORTER: 'none' } });

    trace
      .getTracer('test')
      .startSpan('POST', {
        attributes: { 'url.full': 'http://x/scoped/upload?key=abc', 'url.query': 'key=abc' },
      })
      .end();
    const spans = await vi.waitFor(() => {
      const finished = exporter.current?.getFinishedSpans() ?? [];
      expect(finished).toHaveLength(1);
      return finished;
    });
    await sdk.shutdown();

    expect(spans[0]?.attributes).toEqual({ 'url.full': 'http://x/scoped/upload' });
  });
});
