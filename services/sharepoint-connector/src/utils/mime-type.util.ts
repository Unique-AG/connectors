// MIME type and subtype names are case-insensitive (RFC 2045 §5.1, RFC 6838 §4.2). The extension
// lookup returns lowercase types, while operators and SharePoint may use the registered mixed case,
// e.g. `application/vnd.ms-excel.sheet.macroEnabled.12`.
export function isMimeTypeAllowed(allowedMimeTypes: readonly string[], mimeType: string): boolean {
  const normalizedMimeType = mimeType.toLowerCase();
  return allowedMimeTypes.some((allowed) => allowed.toLowerCase() === normalizedMimeType);
}
