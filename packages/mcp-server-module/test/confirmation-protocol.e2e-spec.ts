import { type INestApplication, Injectable, Logger } from '@nestjs/common';
import { Test } from '@nestjs/testing';
import { OpenTelemetryModule } from 'nestjs-otel';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import * as z from 'zod';
import { ConfirmSchema, type Context, confirmWrite, createMeta, McpModule, Tool } from '../src';

const ASKS_CONFIRMATION = 'unique.app/mcp-server/asks-confirmation';
const SKIP_CONFIRMATION = 'unique.app/mcp-server/skip-confirmation';

@Injectable()
class ConfirmingTools {
  private readonly logger = new Logger(ConfirmingTools.name);

  @Tool({
    name: 'delete-item',
    description: 'Deletes an item after the user confirms',
    parameters: z.object({}),
    _meta: createMeta({ asksConfirmation: true }),
  })
  public async deleteItem(_input: unknown, context: Context): Promise<{ status: string }> {
    const confirmation = await confirmWrite({
      context,
      schema: ConfirmSchema,
      message: 'Delete the item?',
      logger: this.logger,
      operation: 'delete-item',
      userProfileId: 'user-1',
    });
    return { status: confirmation.status };
  }

  @Tool({ name: 'read-item', description: 'Reads an item', parameters: z.object({}) })
  public readItem(): { status: string } {
    return { status: 'read' };
  }
}

async function postMcp(
  url: URL,
  message: object,
  sessionId?: string,
): Promise<{ sessionId: string | null; body: string }> {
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
  return { sessionId: response.headers.get('mcp-session-id'), body: await response.text() };
}

function resultOf(body: string): Record<string, unknown> {
  const data = body
    .split('\n')
    .find((line) => line.startsWith('data: '))
    ?.slice('data: '.length);
  return JSON.parse(data ?? body).result;
}

describe('confirmation protocol (E2E)', () => {
  let app: INestApplication;
  let url: URL;
  let sessionId: string;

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
      providers: [ConfirmingTools],
    }).compile();

    app = moduleFixture.createNestApplication({ logger: false });
    await app.listen(0, '127.0.0.1');
    url = new URL(`${await app.getUrl()}/mcp`);

    // No elicitation capability, so a prompt fails fast instead of waiting on a client.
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

  async function callDeleteItem(meta?: Record<string, unknown>): Promise<unknown> {
    const { body } = await postMcp(
      url,
      {
        jsonrpc: '2.0',
        id: 1,
        method: 'tools/call',
        params: { name: 'delete-item', arguments: {}, _meta: meta },
      },
      sessionId,
    );
    const [content] = resultOf(body).content as { text: string }[];
    return JSON.parse(content?.text ?? 'null');
  }

  it('lists asks-confirmation only on the tool that asks', async () => {
    const { body } = await postMcp(
      url,
      { jsonrpc: '2.0', id: 1, method: 'tools/list', params: {} },
      sessionId,
    );
    const tools = resultOf(body).tools as { name: string; _meta?: Record<string, unknown> }[];

    expect(tools.find((tool) => tool.name === 'delete-item')?._meta).toEqual({
      [ASKS_CONFIRMATION]: true,
    });
    expect(tools.find((tool) => tool.name === 'read-item')?._meta).toBeUndefined();
  });

  it('skips the prompt when the call carries skip-confirmation: true', async () => {
    await expect(callDeleteItem({ [SKIP_CONFIRMATION]: true })).resolves.toEqual({
      status: 'skipped',
    });
  });

  it('asks when the call carries no skip-confirmation', async () => {
    await expect(callDeleteItem()).resolves.toEqual({ status: 'unavailable' });
  });
});
