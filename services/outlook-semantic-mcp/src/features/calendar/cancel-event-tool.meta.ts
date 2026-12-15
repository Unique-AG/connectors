import { createMeta } from '@unique-ag/mcp-server-module';
import { CALENDAR_TOOL_FORMAT_INFORMATION } from './utils/calendar-tool-format';

export const META = createMeta({
  icon: 'calendar',
  asksConfirmation: true,
  systemPrompt: `Cancel an Outlook calendar event. This notifies attendees. It is not a silent delete.

Pass eventRef from search_calendar_events without modification. Only the organizer can cancel. For one date of a recurring meeting, pass applyTo only when the user said whether they mean this occurrence or the entire series; otherwise the user chooses in the confirmation. If the result asks which dates, ask the user in chat and call again with applyTo.

Do not display eventRef, calendarRef, eventId, or calendarId. If consentRequired is true, ask the user to reconnect Outlook.`,
  toolFormatInformation: CALENDAR_TOOL_FORMAT_INFORMATION,
});
