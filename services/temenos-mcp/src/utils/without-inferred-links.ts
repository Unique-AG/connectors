import { isPlainObject } from 'remeda';

const TITLE_KEYS = ['title', 'name', 'displayName', 'display_name', 'subject', 'summary', 'key'];
const LINK_KEYS = [
  'url',
  'uri',
  'href',
  'webUrl',
  'web_url',
  'webLink',
  'web_link',
  'outlookWebLink',
  'link',
];

/**
 * Temenos sends no link to a record's own page. Without a link key, Unique's
 * citation extractor links a titled record to its first http(s) field, such as
 * a customer's website. An explicit `url: null` on every titled object tells it
 * the record has no link.
 */
export function withoutInferredLinks(value: unknown): unknown {
  if (Array.isArray(value)) {
    return value.map(withoutInferredLinks);
  }
  if (!isPlainObject(value)) {
    return value;
  }
  const marked = Object.fromEntries(
    Object.entries(value).map(([key, field]) => [key, withoutInferredLinks(field)]),
  );
  const hasLinkKey = LINK_KEYS.some((key) => key in value);
  return hasTitle(value) && !hasLinkKey ? { ...marked, url: null } : marked;
}

function hasTitle(record: Record<PropertyKey, unknown>): boolean {
  return TITLE_KEYS.some((key) => {
    const title = record[key];
    return typeof title === 'string' && title.trim() !== '';
  });
}
