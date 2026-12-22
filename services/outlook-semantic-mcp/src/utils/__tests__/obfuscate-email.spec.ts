import { describe, expect, it } from 'vitest';
import { obfuscateEmail, obfuscateEmailsInText } from '../obfuscate-email';

describe(obfuscateEmail.name, () => {
  it('hides the local part and keeps the domain', () => {
    const result = obfuscateEmail('nicolae.bacila@unique.ai');

    expect(result).not.toContain('nicolae');
    expect(result).toMatch(/^[0-9a-f]{12}@unique\.ai$/);
  });

  it('is stable so the same person correlates across log lines', () => {
    expect(obfuscateEmail('a@x.com')).toBe(obfuscateEmail('  A@x.com '));
  });

  it('distinguishes different people on the same domain', () => {
    expect(obfuscateEmail('a@x.com')).not.toBe(obfuscateEmail('b@x.com'));
  });

  it('distinguishes the same local part across tenants', () => {
    expect(obfuscateEmail('admin@dogfood.industries')).not.toBe(obfuscateEmail('admin@unique.ai'));
  });

  it('hashes a value that is not an address at all', () => {
    expect(obfuscateEmail('unknown')).toMatch(/^[0-9a-f]{12}$/);
  });

  it('passes through nullish and empty so optional log fields stay omitted', () => {
    expect(obfuscateEmail(undefined)).toBeUndefined();
    expect(obfuscateEmail(null)).toBeUndefined();
    expect(obfuscateEmail('   ')).toBeUndefined();
  });
});

describe(obfuscateEmailsInText.name, () => {
  it('hashes an address in a slash-separated Graph resource path', () => {
    expect(obfuscateEmailsInText('Users/jane.doe@contoso.example/Messages/AAMk=')).toBe(
      'Users/d48722fc2e5e@contoso.example/Messages/AAMk=',
    );
  });

  it('hashes an address in an OData key segment', () => {
    expect(obfuscateEmailsInText("Users('jane.doe@contoso.example')/Messages('AAMk')")).toBe(
      "Users('d48722fc2e5e@contoso.example')/Messages('AAMk')",
    );
  });

  it('hashes every address in a path', () => {
    expect(obfuscateEmailsInText('Users/jane.doe@contoso.example/x/shared@example.com')).toBe(
      'Users/d48722fc2e5e@contoso.example/x/a4d26868017c@example.com',
    );
  });

  it('handles a long hostile input in linear time', () => {
    const started = performance.now();
    const input = `${"'".repeat(100_000)}@${'!'.repeat(100_000)}`;

    obfuscateEmailsInText(input);
    expect(performance.now() - started).toBeLessThan(1000);
  });

  it('keeps an apostrophe in the local part of a slash-separated path', () => {
    expect(obfuscateEmailsInText("Users/o'connor@example.com/Messages/AAMk=")).toBe(
      'Users/4f2ef4a6a43f@example.com/Messages/AAMk=',
    );
  });

  it('unescapes a doubled apostrophe in an OData key before hashing', () => {
    expect(obfuscateEmailsInText("Users('o''connor@example.com')/Messages('AAMk')")).toBe(
      "Users('4f2ef4a6a43f@example.com')/Messages('AAMk')",
    );
  });

  it('hashes an address with an apostrophe the same as obfuscateEmail does', () => {
    expect(obfuscateEmail("o'connor@example.com")).toBe('4f2ef4a6a43f@example.com');
  });

  it('keeps a leading apostrophe of the local part in both path forms', () => {
    const hashed = obfuscateEmail("'connor@example.com");

    expect(obfuscateEmailsInText("Users/'connor@example.com/Messages/AAMk=")).toBe(
      `Users/${hashed}/Messages/AAMk=`,
    );
    expect(obfuscateEmailsInText("Users('''connor@example.com')/Messages('AAMk')")).toBe(
      `Users('${hashed}')/Messages('AAMk')`,
    );
    expect(hashed).not.toBe(obfuscateEmail('connor@example.com'));
  });

  it('leaves a path without an address unchanged', () => {
    const path = 'Users/0b4f6f8e-1c2d-4e5f-9a0b-1c2d3e4f5a6b/Messages/AAMk=';
    expect(obfuscateEmailsInText(path)).toBe(path);
  });
});
