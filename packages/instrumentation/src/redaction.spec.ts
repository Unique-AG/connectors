import {
  InMemorySpanExporter,
  SimpleSpanProcessor,
  TracerProvider,
} from '@opentelemetry/sdk-trace';
import { beforeEach, describe, expect, it } from 'vitest';
import { createRedaction } from './redaction.js';

describe('span URL query stripping', () => {
  const exporter = new InMemorySpanExporter();

  function endSpan(attributes: Record<string, string>, sensitiveValues: string[] = []) {
    const provider = new TracerProvider({
      spanProcessors: [
        createRedaction(sensitiveValues).spanProcessor,
        new SimpleSpanProcessor({ exporter }),
      ],
    });
    provider.getTracer('test').startSpan('POST', { attributes }).end();
    return exporter.getFinishedSpans()[0]?.attributes;
  }

  beforeEach(() => {
    exporter.reset();
  });

  it.each([[[]], [['unrelated-secret']]])(
    'removes the query from url.full and url.query with sensitiveValues %j',
    (sensitiveValues) => {
      const attributes = endSpan(
        {
          'url.full': 'http://x/scoped/upload?key=abc#frag',
          'url.query': 'key=abc',
          'url.path': '/scoped/upload',
        },
        sensitiveValues,
      );

      expect(attributes).toEqual({
        'url.full': 'http://x/scoped/upload',
        'url.path': '/scoped/upload',
      });
      expect(JSON.stringify(attributes)).not.toContain('key=abc');
    },
  );

  it('strips the query from a relative url.full', () => {
    const attributes = endSpan({ 'url.full': '/auth/callback?code=abc' });

    expect(attributes?.['url.full']).toBe('/auth/callback');
  });

  it('keeps a URL without a query unchanged', () => {
    const attributes = endSpan({ 'url.full': 'http://x:8080/a/b' });

    expect(attributes?.['url.full']).toBe('http://x:8080/a/b');
  });
});
