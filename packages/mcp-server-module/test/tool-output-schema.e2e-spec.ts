import 'reflect-metadata';
import { type INestApplication, Injectable } from '@nestjs/common';
import { Test } from '@nestjs/testing';
import { OpenTelemetryModule } from 'nestjs-otel';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import * as z from 'zod';
import { McpModule, Tool } from '../src';

const outputSchema = z.object({
  name: z.string(),
  count: z.number().default(7),
});

@Injectable()
class OutputSchemaTools {
  @Tool({
    name: 'with-defaults',
    description: 'Returns a result missing a field that has a default',
    parameters: z.object({}),
    outputSchema,
  })
  public withDefaults() {
    return { name: 'alpha' };
  }

  @Tool({
    name: 'with-unknown-keys',
    description: 'Returns a result with a key the outputSchema does not declare',
    parameters: z.object({}),
    outputSchema,
  })
  public withUnknownKeys() {
    return { name: 'alpha', count: 1, secret: 'x' };
  }

  @Tool({
    name: 'with-mismatch',
    description: 'Returns a result that violates the outputSchema',
    parameters: z.object({}),
    outputSchema,
  })
  public withMismatch() {
    return { name: 42 };
  }

  @Tool({
    name: 'with-content',
    description: 'Returns a ready-made content array',
    parameters: z.object({}),
    outputSchema,
  })
  public withContent() {
    return { content: [{ type: 'text', text: 'ready' }], extra: 'kept' };
  }

  @Tool({
    name: 'without-schema',
    description: 'Declares no outputSchema',
    parameters: z.object({}),
  })
  public withoutSchema() {
    return { name: 'alpha', secret: 'x' };
  }
}

interface JsonRpcResponse {
  result?: {
    content: { type: string; text: string }[];
    structuredContent?: unknown;
    extra?: string;
  };
  error?: { code: number; message: string };
}

function parseSse(text: string): JsonRpcResponse {
  const dataLine = text.split('\n').find((line) => line.startsWith('data:'));
  return JSON.parse(dataLine?.slice('data:'.length) ?? '{}') as JsonRpcResponse;
}

async function postMcp(
  url: URL,
  message: object,
  sessionId?: string,
): Promise<{ sessionId: string | null; body: JsonRpcResponse }> {
  const response = await fetch(url, {
    method: 'POST',
    headers: {
      'content-type': 'application/json',
      accept: 'application/json, text/event-stream',
      'mcp-protocol-version': '2025-06-18',
      ...(sessionId && { 'mcp-session-id': sessionId }),
    },
    body: JSON.stringify(message),
  });
  return {
    sessionId: response.headers.get('mcp-session-id'),
    body: parseSse(await response.text()),
  };
}

describe('MCP tool outputSchema (E2E)', () => {
  let app: INestApplication;
  let url: URL;
  let sessionId: string;

  const callTool = async (name: string) =>
    (
      await postMcp(
        url,
        { jsonrpc: '2.0', id: 1, method: 'tools/call', params: { name, arguments: {} } },
        sessionId,
      )
    ).body;

  beforeEach(async () => {
    const moduleFixture = await Test.createTestingModule({
      imports: [
        OpenTelemetryModule.forRoot(),
        McpModule.forRoot({
          name: 'test-mcp',
          version: '1.0.0',
          streamableHttp: { enableJsonResponse: false, statelessMode: false },
        }),
      ],
      providers: [OutputSchemaTools],
    }).compile();

    app = moduleFixture.createNestApplication({ logger: false });
    await app.listen(0, '127.0.0.1');
    url = new URL(`${await app.getUrl()}/mcp`);

    const { sessionId: sid } = await postMcp(url, {
      jsonrpc: '2.0',
      id: 0,
      method: 'initialize',
      params: {
        protocolVersion: '2025-06-18',
        capabilities: {},
        clientInfo: { name: 'test-client', version: '1.0.0' },
      },
    });
    sessionId = sid as string;
  });

  afterEach(async () => {
    await app.close();
  });

  it('applies outputSchema defaults to the result', async () => {
    const { result } = await callTool('with-defaults');
    expect(result?.structuredContent).toEqual({ name: 'alpha', count: 7 });
  });

  it('strips keys the outputSchema does not declare', async () => {
    const { result } = await callTool('with-unknown-keys');
    expect(result?.structuredContent).toEqual({ name: 'alpha', count: 1 });
  });

  it('builds the text block from the parsed data', async () => {
    const { result } = await callTool('with-defaults');
    expect(result?.content).toEqual([
      { type: 'text', text: JSON.stringify({ name: 'alpha', count: 7 }) },
    ]);
  });

  it('keeps the text block equal to structuredContent when keys are stripped', async () => {
    const { result } = await callTool('with-unknown-keys');
    expect(JSON.parse(result?.content[0]?.text ?? '')).toEqual(result?.structuredContent);
  });

  it('returns the raw result as text when there is no outputSchema', async () => {
    const { result } = await callTool('without-schema');
    expect(result?.structuredContent).toBeUndefined();
    expect(result?.content).toEqual([
      { type: 'text', text: JSON.stringify({ name: 'alpha', secret: 'x' }) },
    ]);
  });

  it('passes a result that already has a content array through untouched', async () => {
    const { result } = await callTool('with-content');
    expect(result?.content).toEqual([{ type: 'text', text: 'ready' }]);
    expect(result?.extra).toBe('kept');
    expect(result?.structuredContent).toBeUndefined();
  });

  it('throws the outputSchema mismatch error', async () => {
    const { error } = await callTool('with-mismatch');
    expect(error?.message).toContain('Tool result does not match outputSchema:');
  });
});
