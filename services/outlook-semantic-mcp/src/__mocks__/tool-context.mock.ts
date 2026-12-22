import type { Context } from '@unique-ag/mcp-server-module';
import type { Mock } from 'vitest';

export function createToolContext(
  elicit: Mock,
  options: { skipConfirmation?: boolean } = {},
): Context {
  const _meta = options.skipConfirmation
    ? { 'unique.app/mcp-server/skip-confirmation': true }
    : undefined;
  return {
    elicit,
    mcpRequest: { method: 'tools/call', params: { name: 'tool', _meta } },
  } as unknown as Context;
}
