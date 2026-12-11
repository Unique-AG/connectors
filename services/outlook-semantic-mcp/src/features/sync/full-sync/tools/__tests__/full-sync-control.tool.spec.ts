import { McpModule } from '@unique-ag/mcp-server-module';
import { AmqpConnection } from '@golevelup/nestjs-rabbitmq';
import { Client } from '@modelcontextprotocol/sdk/client/index.js';
import { StreamableHTTPClientTransport } from '@modelcontextprotocol/sdk/client/streamableHttp.js';
import type { INestApplication } from '@nestjs/common';
import { Test } from '@nestjs/testing';
import type { NextFunction, Request, Response } from 'express';
import { OpenTelemetryModule } from 'nestjs-otel';
import { afterEach, beforeEach, describe, expect, it, type Mock, vi } from 'vitest';
import { IsInboxDeletingQuery } from '~/features/delete-inbox/is-inbox-deleting.query';
import {
  type CheckSubscriptionQueryOutput,
  GetSubscriptionStatusQuery,
} from '~/features/subscriptions/get-subscription-status.query';
import { FullSyncResetCommand } from '../../full-sync-reset.command';
import { PauseFullSyncCommand } from '../../pause-full-sync.command';
import { ResumeFullSyncCommand } from '../../resume-full-sync.command';
import { PauseFullSyncTool } from '../pause-full-sync.tool';
import { RestartFullSyncTool } from '../restart-full-sync.tool';
import { ResumeFullSyncTool } from '../resume-full-sync.tool';

const DISCONNECTED_MESSAGE =
  'Inbox is disconnected. Use reconnect_inbox to begin ingesting emails.';

const disconnectedInboxes: CheckSubscriptionQueryOutput[] = [
  { success: false, status: 'subscription_missing', message: DISCONNECTED_MESSAGE },
  { success: false, status: 'subscription_expired', message: DISCONNECTED_MESSAGE },
];

describe('full sync control tools over MCP', () => {
  let app: INestApplication;
  let client: Client;
  let getSubscriptionStatus: { run: Mock };

  beforeEach(async () => {
    getSubscriptionStatus = { run: vi.fn() };
    const moduleRef = await Test.createTestingModule({
      imports: [
        OpenTelemetryModule.forRoot(),
        McpModule.forRoot({
          name: 'outlook-semantic-mcp',
          version: '1.0.0',
          streamableHttp: { enableJsonResponse: true, statelessMode: false },
        }),
      ],
      providers: [
        PauseFullSyncTool,
        ResumeFullSyncTool,
        RestartFullSyncTool,
        { provide: GetSubscriptionStatusQuery, useValue: getSubscriptionStatus },
        { provide: PauseFullSyncCommand, useValue: { run: vi.fn() } },
        { provide: ResumeFullSyncCommand, useValue: { run: vi.fn() } },
        { provide: FullSyncResetCommand, useValue: { run: vi.fn() } },
        { provide: IsInboxDeletingQuery, useValue: { run: vi.fn().mockResolvedValue(false) } },
        { provide: AmqpConnection, useValue: { publish: vi.fn() } },
      ],
    }).compile();

    app = moduleRef.createNestApplication({ logger: false });
    app.use((req: Request, _res: Response, next: NextFunction) => {
      Object.assign(req, { user: { userProfileId: 'user_profile_01kqcg8m7teh6sh8tehd2k0byb' } });
      next();
    });
    await app.listen(0, '127.0.0.1');

    client = new Client({ name: 'test-client', version: '1.0.0' });
    await client.connect(new StreamableHTTPClientTransport(new URL(`${await app.getUrl()}/mcp`)));
    // Caches the output schemas, so callTool checks structuredContent against them.
    await client.listTools();
  });

  afterEach(async () => {
    await client.close();
    await app.close();
  });

  describe.each(['pause_full_sync', 'resume_full_sync', 'restart_full_sync'])('%s', (toolName) => {
    it.each(disconnectedInboxes)(
      'sends the $status status of a disconnected inbox with its message',
      async (subscription) => {
        getSubscriptionStatus.run.mockResolvedValue(subscription);

        const result = await client.callTool({ name: toolName, arguments: {} });

        expect(result.structuredContent).toEqual(subscription);
        expect(result.content).toEqual([
          { type: 'text', text: JSON.stringify(result.structuredContent) },
        ]);
      },
    );
  });
});
