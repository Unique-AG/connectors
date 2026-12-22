import { type McpAuthenticatedRequest } from '@unique-ag/mcp-oauth';
import { ConfirmSchema } from '@unique-ag/mcp-server-module';
import { ErrorCode, McpError } from '@modelcontextprotocol/sdk/types.js';
import { describe, expect, it, type Mock, vi } from 'vitest';
import { createToolContext } from '~/__mocks__';
import { convertUserProfileIdToTypeId } from '~/utils/convert-user-profile-id-to-type-id';
import { GetCalendarQuery } from '../get-calendar.query';
import { GetCalendarEventQuery } from '../get-calendar-event.query';
import { UpdateEventCommand } from '../update-event.command';
import {
  UpdateEventInputSchema,
  UpdateEventOutputSchema,
  UpdateEventTool,
} from '../update-event.tool';

const USER_PROFILE_ID = convertUserProfileIdToTypeId('user_profile_01kqcg8m7teh6sh8tehd2k0byb');
const EVENT_REF = {
  eventId: 'evt-1',
  calendarId: 'cal-own',
};
const INPUT = { eventRef: EVENT_REF, subject: 'Renamed' };
const OCCURRENCE = {
  success: true,
  message: 'Loaded the event.',
  event: {
    eventId: 'evt-1',
    calendarId: 'cal-own',
    type: 'occurrence' as const,
    seriesMasterId: 'master-1',
    subject: 'Sync',
    start: { dateTime: '2026-08-26T09:00:00', timeZone: 'W. Europe Standard Time' },
    end: { dateTime: '2026-08-26T09:30:00', timeZone: 'W. Europe Standard Time' },
    location: null,
    organizerName: 'Me',
    organizerEmail: 'me@example.com',
    isCancelled: false,
    attendeeCount: 2,
  },
};
const OWN_PRIMARY = {
  success: true,
  message: 'Loaded the calendar.',
  calendar: {
    calendarId: 'cal-own',
    name: 'Calendar',
    isDefaultCalendar: true,
    isOwn: true,
    ownerEmail: 'me@example.com',
    ownerName: 'Me',
    canEdit: true,
  },
};

const REQUEST = {
  user: { userProfileId: USER_PROFILE_ID.toString() },
} as unknown as McpAuthenticatedRequest;

function createTool(opts: { get?: Mock; getCalendar?: Mock; run?: Mock; elicit?: Mock } = {}) {
  const get = opts.get ?? vi.fn().mockResolvedValue(OCCURRENCE);
  const getCalendar = opts.getCalendar ?? vi.fn().mockResolvedValue(OWN_PRIMARY);
  const run =
    opts.run ??
    vi.fn().mockResolvedValue({
      success: true,
      message: 'Updated the event. Attendees were notified immediately.',
    });
  const elicit =
    opts.elicit ??
    vi.fn().mockResolvedValue({
      action: 'accept',
      content: { applyTo: 'entireSeries' },
    });
  const tool = new UpdateEventTool(
    { run: get } as unknown as GetCalendarEventQuery,
    { run: getCalendar } as unknown as GetCalendarQuery,
    { run } as unknown as UpdateEventCommand,
  );
  return { tool, get, getCalendar, run, elicit };
}

describe(UpdateEventTool.name, () => {
  it('elicits series scope then PATCHes the series master', async () => {
    const output = {
      success: true,
      message: 'Updated the event. Attendees were notified immediately.',
    };
    const { tool, get, run, elicit } = createTool({ run: vi.fn().mockResolvedValue(output) });

    const result = await tool.updateEvent(INPUT, createToolContext(elicit), {
      user: { userProfileId: USER_PROFILE_ID.toString() },
    } as unknown as McpAuthenticatedRequest);

    expect(get).toHaveBeenCalledWith(USER_PROFILE_ID, { eventRef: EVENT_REF });
    expect(elicit).toHaveBeenCalledWith(
      expect.anything(),
      expect.stringMatching(/your primary calendar[\s\S]*entire series/i),
    );
    expect(run).toHaveBeenCalledWith(
      USER_PROFILE_ID,
      expect.objectContaining({
        eventRef: EVENT_REF,
        targetEventId: 'master-1',
        subject: 'Renamed',
        attendeesWereNotified: true,
      }),
    );
    expect(UpdateEventOutputSchema.parse(result)).toEqual(output);
  });

  it('does not call the command when elicitation is cancelled', async () => {
    const { tool, run, elicit } = createTool({
      elicit: vi.fn().mockResolvedValue({ action: 'cancel' }),
    });

    const result = await tool.updateEvent(INPUT, createToolContext(elicit), {
      user: { userProfileId: USER_PROFILE_ID.toString() },
    } as unknown as McpAuthenticatedRequest);

    expect(run).not.toHaveBeenCalled();
    expect(result.success).toBe(false);
  });

  it('does not update when the confirmation prompt times out', async () => {
    const { tool, run, elicit } = createTool({
      elicit: vi
        .fn()
        .mockRejectedValue(new McpError(ErrorCode.RequestTimeout, 'Request timed out')),
    });

    const result = await tool.updateEvent(INPUT, createToolContext(elicit), {
      user: { userProfileId: USER_PROFILE_ID.toString() },
    } as unknown as McpAuthenticatedRequest);

    expect(run).not.toHaveBeenCalled();
    expect(result.success).toBe(false);
    expect(result.message).toMatch(/timed out/i);
  });

  it('does not update when the client cannot show a confirmation prompt', async () => {
    const { tool, run, elicit } = createTool({
      elicit: vi.fn().mockRejectedValue(new Error('Client does not support form elicitation.')),
    });

    const result = await tool.updateEvent(INPUT, createToolContext(elicit), {
      user: { userProfileId: USER_PROFILE_ID.toString() },
    } as unknown as McpAuthenticatedRequest);

    expect(run).not.toHaveBeenCalled();
    expect(result.success).toBe(false);
    expect(result.message).toMatch(/cannot show a confirmation prompt/i);
  });

  it('returns the query failure without eliciting', async () => {
    const { tool, run, elicit } = createTool({
      get: vi.fn().mockResolvedValue({ success: false, message: 'That event was not found.' }),
    });

    const result = await tool.updateEvent(INPUT, createToolContext(elicit), {
      user: { userProfileId: USER_PROFILE_ID.toString() },
    } as unknown as McpAuthenticatedRequest);

    expect(elicit).not.toHaveBeenCalled();
    expect(run).not.toHaveBeenCalled();
    expect(result.message).toMatch(/not found/i);
  });

  it('does not elicit when the calendar is read-only', async () => {
    const { tool, run, elicit } = createTool({
      getCalendar: vi.fn().mockResolvedValue({
        ...OWN_PRIMARY,
        calendar: { ...OWN_PRIMARY.calendar, canEdit: false },
      }),
    });

    const result = await tool.updateEvent(INPUT, createToolContext(elicit), {
      user: { userProfileId: USER_PROFILE_ID.toString() },
    } as unknown as McpAuthenticatedRequest);

    expect(elicit).not.toHaveBeenCalled();
    expect(run).not.toHaveBeenCalled();
    expect(result.success).toBe(false);
    expect(result.message).toMatch(/read-only/i);
  });

  it('returns the series question without updating when MCP Hub skips the prompt', async () => {
    const { tool, run, elicit } = createTool();

    const result = await tool.updateEvent(
      INPUT,
      createToolContext(elicit, { skipConfirmation: true }),
      REQUEST,
    );

    expect(elicit).not.toHaveBeenCalled();
    expect(run).not.toHaveBeenCalled();
    expect(result.success).toBe(false);
    expect(result.message).toMatch(/applyTo set to thisOccurrence or entireSeries/);
  });

  it('updates the occurrence the model named when MCP Hub skips the prompt', async () => {
    const { tool, run, elicit } = createTool();

    await tool.updateEvent(
      { ...INPUT, applyTo: 'thisOccurrence' },
      createToolContext(elicit, { skipConfirmation: true }),
      REQUEST,
    );

    expect(elicit).not.toHaveBeenCalled();
    expect(run).toHaveBeenCalledWith(
      USER_PROFILE_ID,
      expect.objectContaining({ targetEventId: INPUT.eventRef.eventId }),
    );
  });

  it('confirms the occurrence the model named without asking for the series again', async () => {
    const elicit = vi.fn().mockResolvedValue({ action: 'accept', content: {} });
    const { tool, run } = createTool({ elicit });

    await tool.updateEvent(
      { ...INPUT, applyTo: 'thisOccurrence' },
      createToolContext(elicit),
      REQUEST,
    );

    expect(elicit).toHaveBeenCalledWith(
      ConfirmSchema,
      expect.stringContaining('The update applies to this date only.'),
    );
    expect(run).toHaveBeenCalledWith(
      USER_PROFILE_ID,
      expect.objectContaining({ targetEventId: INPUT.eventRef.eventId }),
    );
  });
});

describe('UpdateEventInputSchema', () => {
  it('rejects an update with no fields to change', () => {
    expect(() => UpdateEventInputSchema.parse({ eventRef: EVENT_REF })).toThrow(
      /at least one field/i,
    );
  });

  it('rejects a whitespace-only subject', () => {
    expect(() => UpdateEventInputSchema.parse({ eventRef: EVENT_REF, subject: '   ' })).toThrow();
  });

  it('rejects isOnlineMeeting false as the only change', () => {
    expect(() =>
      UpdateEventInputSchema.parse({ eventRef: EVENT_REF, isOnlineMeeting: false }),
    ).toThrow();
  });

  it('rejects a start-only timestamp that is not a real instant', () => {
    expect(() =>
      UpdateEventInputSchema.parse({ eventRef: EVENT_REF, startDateTime: 'not-a-date+02:00' }),
    ).toThrow(/offset-bearing timestamp/i);
  });
});
