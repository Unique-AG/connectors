import { describe, expect, it } from 'vitest';
import { createMeta } from '../create-meta';

describe(createMeta.name, () => {
  it('marks a tool that asks for confirmation', () => {
    expect(createMeta({ icon: 'calendar', asksConfirmation: true })).toEqual({
      'unique.app/icon': 'calendar',
      'unique.app/mcp-server/asks-confirmation': true,
    });
  });

  it('leaves the key out when the tool does not ask', () => {
    expect(createMeta({ icon: 'calendar' })).toEqual({ 'unique.app/icon': 'calendar' });
  });
});
