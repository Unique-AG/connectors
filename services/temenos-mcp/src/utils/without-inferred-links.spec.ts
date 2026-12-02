import { describe, expect, it } from 'vitest';
import { withoutInferredLinks } from './without-inferred-links';

const header = { audit: { T24_time: 120 }, page_size: 99, status: 'success' };

describe('withoutInferredLinks', () => {
  it('adds url: null to the titled records in a Temenos body list', () => {
    const response = {
      header,
      body: [
        { recordId: 'C-1', name: 'Northwind Traders', website: 'https://www.northwind.example' },
        { recordId: 'C-2', customerName: 'Contoso Ltd' },
      ],
    };

    expect(withoutInferredLinks(response)).toEqual({
      header,
      body: [
        {
          recordId: 'C-1',
          name: 'Northwind Traders',
          website: 'https://www.northwind.example',
          url: null,
        },
        { recordId: 'C-2', customerName: 'Contoso Ltd' },
      ],
    });
  });

  it('adds url: null to titled records in arrays nested at any depth', () => {
    const response = {
      body: [{ countryId: 'CH', countryNames: [{ countryName: 'Switzerland' }] }],
      groups: [[{ name: 'Inner' }]],
    };

    expect(withoutInferredLinks(response)).toEqual({
      body: [{ countryId: 'CH', countryNames: [{ countryName: 'Switzerland' }] }],
      groups: [[{ name: 'Inner', url: null }]],
    });
  });

  it('adds url: null to a single titled record', () => {
    const response = {
      header,
      body: { name: 'Northwind Traders', website: 'https://www.northwind.example' },
    };

    expect(withoutInferredLinks({ name: 'Top', homepage: 'https://top.example' })).toEqual({
      name: 'Top',
      homepage: 'https://top.example',
      url: null,
    });
    expect(withoutInferredLinks(response)).toEqual({
      header,
      body: { name: 'Northwind Traders', website: 'https://www.northwind.example', url: null },
    });
  });

  it('leaves untitled wrapper objects without a url key', () => {
    expect(withoutInferredLinks({ header, body: [] })).toEqual({ header, body: [] });
    expect(withoutInferredLinks({ name: '  ', status: 'ok' })).toEqual({
      name: '  ',
      status: 'ok',
    });
  });

  it('keeps an existing link key and its value', () => {
    const response = {
      body: [
        { name: 'With url', url: 'https://temenos.example/records/1' },
        { name: 'With link', link: 'https://temenos.example/records/2' },
        { name: 'With empty href', href: '' },
      ],
    };

    expect(withoutInferredLinks(response)).toEqual(response);
  });

  it('returns primitives, nulls and arrays of primitives unchanged', () => {
    expect(withoutInferredLinks(undefined)).toBeUndefined();
    expect(withoutInferredLinks(null)).toBeNull();
    expect(withoutInferredLinks('https://www.northwind.example')).toBe(
      'https://www.northwind.example',
    );
    expect(withoutInferredLinks(42)).toBe(42);
    expect(withoutInferredLinks(['CH', 1, null])).toEqual(['CH', 1, null]);
  });

  it('does not mutate its input', () => {
    const response = { body: [{ name: 'Northwind Traders' }] };
    const snapshot = structuredClone(response);

    const result = withoutInferredLinks(response);

    expect(response).toEqual(snapshot);
    expect(result).not.toBe(response);
  });
});
