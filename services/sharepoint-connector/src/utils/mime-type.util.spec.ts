import { describe, expect, it } from 'vitest';
import { isMimeTypeAllowed } from './mime-type.util';

describe('isMimeTypeAllowed', () => {
  const macroEnabledWorkbook = 'application/vnd.ms-excel.sheet.macroEnabled.12';

  it('allows a MIME type listed with the same casing', () => {
    expect(isMimeTypeAllowed([macroEnabledWorkbook], macroEnabledWorkbook)).toBe(true);
  });

  it('allows a lowercase MIME type when the list spells it in mixed case', () => {
    expect(
      isMimeTypeAllowed([macroEnabledWorkbook], 'application/vnd.ms-excel.sheet.macroenabled.12'),
    ).toBe(true);
  });

  it('allows a mixed-case MIME type when the list spells it in lowercase', () => {
    expect(
      isMimeTypeAllowed(['application/vnd.ms-excel.sheet.macroenabled.12'], macroEnabledWorkbook),
    ).toBe(true);
  });

  it('rejects a MIME type that is not listed', () => {
    expect(isMimeTypeAllowed(['application/pdf'], macroEnabledWorkbook)).toBe(false);
  });

  it('rejects every MIME type when the list is empty', () => {
    expect(isMimeTypeAllowed([], 'application/pdf')).toBe(false);
  });
});
