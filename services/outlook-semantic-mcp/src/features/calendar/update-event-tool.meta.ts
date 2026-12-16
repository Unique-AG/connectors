import { createMeta } from '@unique-ag/mcp-server-module';
import { CALENDAR_TOOL_FORMAT_INFORMATION } from './utils/calendar-tool-format';

export const META = createMeta({
  icon: 'calendar',
  asksConfirmation: true,
  systemPrompt: `Update an existing Outlook calendar event.

Pass eventRef from search_calendar_events without modification. There is no draft — attendees are notified immediately after the user confirms. For one date of a recurring meeting, pass applyTo only when the user said whether they mean this occurrence or the entire series; otherwise the user chooses in the confirmation. If the result asks which dates, ask the user in chat and call again with applyTo. Write body as HTML, not Markdown: <p>, <br>, <strong>, <em>, lists, and links. Send a fragment with no html/head/body wrappers. Do not include the Teams join section — this tool keeps Microsoft's existing join HTML. The HTML is sent to Outlook unchanged.

Do not display eventRef, calendarRef, eventId, or calendarId. If consentRequired is true, ask the user to reconnect Outlook.`,
  toolFormatInformation: CALENDAR_TOOL_FORMAT_INFORMATION,
});
