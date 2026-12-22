import { ErrorCode, McpError } from '@modelcontextprotocol/sdk/types.js';
import type { Logger } from '@nestjs/common';
import { describe, expect, it, type Mock, vi } from 'vitest';
import type { Context } from '../../interfaces';
import { ConfirmSchema, confirmationSkipped, confirmWrite } from '../confirm-write';

const SKIP_CONFIRMATION = 'unique.app/mcp-server/skip-confirmation';

function contextWith(elicit: Mock, meta?: Record<string, unknown>): Context {
  return {
    elicit,
    mcpRequest: { method: 'tools/call', params: { name: 'create_event', _meta: meta } },
  } as unknown as Context;
}

function run(elicit: Mock, meta?: Record<string, unknown>) {
  const warn = vi.fn();
  const debug = vi.fn();
  const result = confirmWrite({
    context: contextWith(elicit, meta),
    schema: ConfirmSchema,
    message: 'Confirm?',
    logger: { warn, debug } as unknown as Logger,
    operation: 'create_event',
    userProfileId: 'user_profile_1',
  });
  return { result, warn };
}

describe(confirmWrite.name, () => {
  it('returns explicit content when the user accepts', async () => {
    const { result } = run(vi.fn().mockResolvedValue({ action: 'accept', content: {} }));

    await expect(result).resolves.toEqual({ status: 'accepted', content: {} });
  });

  it.each(['decline', 'cancel'])('reports %s as declined', async (action) => {
    const { result } = run(vi.fn().mockResolvedValue({ action, content: undefined }));

    await expect(result).resolves.toEqual({ status: 'declined' });
  });

  it('skips the prompt when the call carries skip-confirmation: true', async () => {
    const elicit = vi.fn();
    const { result } = run(elicit, { [SKIP_CONFIRMATION]: true });

    await expect(result).resolves.toEqual({ status: 'skipped' });
    expect(elicit).not.toHaveBeenCalled();
  });

  it.each([
    ['false', false],
    ['the string "true"', 'true'],
    ['1', 1],
  ])('asks when skip-confirmation is %s', async (_label, value) => {
    const elicit = vi.fn().mockResolvedValue({ action: 'accept', content: {} });
    const { result } = run(elicit, { [SKIP_CONFIRMATION]: value });

    await expect(result).resolves.toEqual({ status: 'accepted', content: {} });
    expect(elicit).toHaveBeenCalledWith(ConfirmSchema, 'Confirm?');
  });

  it('turns a timeout into an actionable unavailable result rather than throwing', async () => {
    const { result, warn } = run(
      vi.fn().mockRejectedValue(new McpError(ErrorCode.RequestTimeout, 'Request timed out')),
    );

    const outcome = await result;
    expect(outcome.status).toBe('unavailable');
    expect(outcome).toMatchObject({ message: expect.stringMatching(/timed out/i) });
    expect(outcome).toMatchObject({ message: expect.stringMatching(/nothing was changed/i) });
    expect(warn).toHaveBeenCalled();
  });

  it.each([
    'Client does not support elicitation.',
    'Client does not support form elicitation.',
    'Client does not support url elicitation.',
    'elicit is not supported in stateless mode',
  ])('explains when the client cannot show a prompt: %s', async (errorMessage) => {
    const { result } = run(vi.fn().mockRejectedValue(new Error(errorMessage)));

    const outcome = await result;
    expect(outcome).toMatchObject({
      status: 'unavailable',
      message: expect.stringMatching(/cannot show a confirmation prompt/i),
    });
  });

  it('reports malformed confirmation content as invalid rather than timed out', async () => {
    const { result } = run(
      vi.fn().mockRejectedValue(new McpError(ErrorCode.InvalidParams, 'applyTo is required')),
    );

    const outcome = await result;
    expect(outcome).toMatchObject({
      status: 'unavailable',
      message: expect.stringMatching(/invalid/i),
    });
    expect(outcome).toMatchObject({ message: expect.not.stringMatching(/timed out/i) });
  });

  it('fails closed on an unexpected error instead of propagating it', async () => {
    const { result, warn } = run(vi.fn().mockRejectedValue(new Error('socket hang up')));

    const outcome = await result;
    expect(outcome).toMatchObject({
      status: 'unavailable',
      message: expect.stringMatching(/failed/i),
    });
    expect(outcome).toMatchObject({ message: expect.not.stringMatching(/timed out/i) });
    expect(warn).toHaveBeenCalled();
  });
});

describe(confirmationSkipped.name, () => {
  it('is true only for skip-confirmation: true', () => {
    expect(confirmationSkipped(contextWith(vi.fn(), { [SKIP_CONFIRMATION]: true }))).toBe(true);
    expect(confirmationSkipped(contextWith(vi.fn(), { [SKIP_CONFIRMATION]: 'true' }))).toBe(false);
    expect(confirmationSkipped(contextWith(vi.fn(), {}))).toBe(false);
    expect(confirmationSkipped(contextWith(vi.fn()))).toBe(false);
  });
});
