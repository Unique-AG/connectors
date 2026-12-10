import { type McpAuthenticatedRequest } from '@unique-ag/mcp-oauth';
import {
  ConfirmSchema,
  type Context,
  confirmationSkipped,
  confirmWrite,
  Tool,
} from '@unique-ag/mcp-server-module';
import { Injectable, Logger } from '@nestjs/common';
import { Span } from 'nestjs-otel';
import * as z from 'zod';
import { extractUserProfileId } from '~/utils/extract-user-profile-id';
import { oneLine } from '~/utils/one-line';
import { CancelEventCommand } from './cancel-event.command';
import { META } from './cancel-event-tool.meta';
import { type CalendarSummary, GetCalendarQuery } from './get-calendar.query';
import type { CalendarEventSnapshot } from './get-calendar-event.query';
import { GetCalendarEventQuery } from './get-calendar-event.query';
import { describeCalendar, describeSeriesScope, formatDisplayWhen } from './utils/calendar-display';
import { ConsentRequiredSchema } from './utils/calendar-output.schema';
import { EventRefSchema } from './utils/event-ref.schema';
import {
  isSeriesOccurrence,
  parseSeriesScope,
  resolveWriteEventId,
  SERIES_SCOPES,
  type SeriesScope,
} from './utils/resolve-write-event-id';

const SeriesConfirmSchema = ConfirmSchema.extend({
  applyTo: z.enum(SERIES_SCOPES).meta({
    title: 'How much of the series',
    description:
      'thisOccurrence cancels only this date. entireSeries cancels every date, including this one.',
  }),
});

export const CancelEventInputSchema = z.object({
  eventRef: EventRefSchema.describe(
    'Internal handle from search_calendar_events. Pass it through unchanged. Never display it.',
  ),
  comment: z
    .string()
    .optional()
    .describe('Optional note included on the cancellation sent to attendees.'),
  applyTo: z
    .enum(SERIES_SCOPES)
    .optional()
    .describe(
      'For one date of a recurring meeting, and only when the user said which: thisOccurrence cancels this date, entireSeries cancels every date. Omit it otherwise, and the user chooses in the confirmation.',
    ),
});

export const CancelEventOutputSchema = z.object({
  success: z
    .boolean()
    .describe(
      'True when Graph cancelled the event. False when the user declined, the event was already cancelled or not found, consent is missing, or only the organizer can cancel.',
    ),
  message: z.string().describe('Human-readable summary of the outcome.'),
  consentRequired: ConsentRequiredSchema.optional(),
});

@Injectable()
export class CancelEventTool {
  private readonly logger = new Logger(CancelEventTool.name);

  public constructor(
    private readonly getCalendarEventQuery: GetCalendarEventQuery,
    private readonly getCalendarQuery: GetCalendarQuery,
    private readonly cancelEventCommand: CancelEventCommand,
  ) {}

  @Tool({
    name: 'cancel_event',
    title: 'Cancel Event',
    description:
      'Cancel an Outlook calendar event. This notifies attendees and is not a silent delete. Pass eventRef from search_calendar_events unchanged. Only the organizer can cancel. For one date of a recurring meeting, pass applyTo when the user said which dates to cancel; otherwise the user chooses in the confirmation. If consentRequired is true, ask the user to reconnect Outlook.',
    parameters: CancelEventInputSchema,
    outputSchema: CancelEventOutputSchema,
    annotations: {
      title: 'Cancel Event',
      readOnlyHint: false,
      destructiveHint: true,
      idempotentHint: false,
      openWorldHint: true,
    },
    _meta: META,
  })
  @Span()
  public async cancelEvent(
    input: z.infer<typeof CancelEventInputSchema>,
    context: Context,
    request: McpAuthenticatedRequest,
  ): Promise<z.infer<typeof CancelEventOutputSchema>> {
    const userProfileId = extractUserProfileId(request);
    const loaded = await this.getCalendarEventQuery.run(userProfileId, {
      eventRef: input.eventRef,
    });
    if (loaded.success !== true || loaded.event === undefined) {
      return { success: false, message: loaded.message, consentRequired: loaded.consentRequired };
    }
    const snapshot = loaded.event;
    if (snapshot.isCancelled) {
      return { success: false, message: 'That event is already cancelled.' };
    }
    const loadedCalendar = await this.getCalendarQuery.run(userProfileId, {
      calendarRef: { calendarId: snapshot.calendarId },
    });
    if (loadedCalendar.success !== true || loadedCalendar.calendar === undefined) {
      return {
        success: false,
        message: loadedCalendar.message,
        consentRequired: loadedCalendar.consentRequired,
      };
    }
    const isOccurrence = isSeriesOccurrence(snapshot.type);
    const chosenScope = isOccurrence ? input.applyTo : undefined;
    const asksScope = isOccurrence && chosenScope === undefined;
    if (asksScope && confirmationSkipped(context)) {
      return {
        success: false,
        message:
          'This is one date in a recurring series. Nothing was cancelled. Ask the user whether to cancel only this occurrence or the entire series, then call cancel_event again with applyTo set to thisOccurrence or entireSeries.',
      };
    }
    const confirmation = await confirmWrite({
      context,
      schema: asksScope ? SeriesConfirmSchema : ConfirmSchema,
      message: elicitMessage(input, snapshot, loadedCalendar.calendar, chosenScope),
      logger: this.logger,
      operation: 'cancel_event',
      userProfileId: userProfileId.toString(),
    });
    if (confirmation.status === 'unavailable') {
      return { success: false, message: confirmation.message };
    }
    if (confirmation.status === 'declined') {
      this.logger.debug({
        userProfileId: userProfileId.toString(),
        calendarId: input.eventRef.calendarId,
        msg: 'cancel_event elicit cancelled',
      });
      return { success: false, message: 'Cancellation was declined. The event was left in place.' };
    }
    const applyTo =
      chosenScope ??
      parseSeriesScope(confirmation.status === 'accepted' ? confirmation.content : undefined);
    this.logger.debug({
      userProfileId: userProfileId.toString(),
      calendarId: input.eventRef.calendarId,
      applyTo,
      msg: 'cancel_event series scope',
    });
    if (applyTo === 'entireSeries' && snapshot.seriesMasterId === null) {
      return {
        success: false,
        message: 'This event has no series master. Search again and cancel this occurrence only.',
      };
    }
    return this.cancelEventCommand.run(userProfileId, {
      eventRef: input.eventRef,
      targetEventId: resolveWriteEventId({
        eventId: input.eventRef.eventId,
        seriesMasterId: snapshot.seriesMasterId,
        applyTo,
      }),
      comment: input.comment,
      attendeesWereNotified: snapshot.attendeeCount > 0,
    });
  }
}

function elicitMessage(
  input: z.infer<typeof CancelEventInputSchema>,
  snapshot: CalendarEventSnapshot,
  calendar: CalendarSummary,
  chosenScope: SeriesScope | undefined,
): string {
  const series = describeSeriesScope(snapshot.type, chosenScope, 'cancellation');
  const comment =
    input.comment !== undefined && oneLine(input.comment) !== ''
      ? `Comment: ${oneLine(input.comment)}.`
      : undefined;
  const notify =
    snapshot.attendeeCount > 0
      ? 'Attendees will be notified. This is not a silent delete.'
      : 'No attendees will be notified.';
  const when = formatDisplayWhen(snapshot.start, snapshot.end);
  return [
    'Cancel this event?',
    `Calendar: ${describeCalendar(calendar)}`,
    series,
    `Title: ${oneLine(snapshot.subject ?? '(no title)')}.`,
    when !== undefined ? `When: ${when}.` : undefined,
    comment,
    notify,
  ]
    .filter((line) => line !== undefined)
    .join('\n');
}
