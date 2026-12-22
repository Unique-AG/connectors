import { describe, expect, it } from 'vitest';
import { META as CANCEL_EVENT_META } from '../calendar/cancel-event-tool.meta';
import { META as CREATE_EVENT_META } from '../calendar/create-event-tool.meta';
import { META as UPDATE_EVENT_META } from '../calendar/update-event-tool.meta';
import { META as REMOVE_ATTACHMENTS_META } from '../email-management/tools/remove-attachments-from-draft-email-tool.meta';

describe('tools that ask for confirmation', () => {
  it.each([
    ['create_event', CREATE_EVENT_META],
    ['update_event', UPDATE_EVENT_META],
    ['cancel_event', CANCEL_EVENT_META],
    ['remove_attachments_from_draft_email', REMOVE_ATTACHMENTS_META],
  ])('%s declares asks-confirmation in its _meta', (_name, meta) => {
    expect(meta['unique.app/mcp-server/asks-confirmation']).toBe(true);
  });
});
