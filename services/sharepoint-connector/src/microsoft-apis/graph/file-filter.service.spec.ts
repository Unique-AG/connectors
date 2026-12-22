import { ConfigService } from '@nestjs/config';
import { TestBed } from '@suites/unit';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { Config } from '../../config';
import { DEFAULT_MAX_FILE_SIZE_BYTES, DEFAULT_MIME_TYPE } from '../../constants/defaults.constants';
import { ModerationStatus } from '../../constants/moderation-status.constants';
import { MimeTypeResolverService } from '../../shared/services/mime-type-resolver.service';
import { createSmeared } from '../../utils/smeared';
import { FileFilterService } from './file-filter.service';
import type { DriveItem } from './types/sharepoint.types';

describe('FileFilterService', () => {
  let service: FileFilterService;

  const mockDriveItem = (overrides: Partial<DriveItem> = {}): DriveItem => {
    const base: DriveItem = {
      '@odata.etag': 'etag1',
      id: 'test-id',
      name: 'test.pdf',
      size: 1024,
      webUrl: 'https://sharepoint.example.com/test.pdf',
      createdDateTime: '2024-01-01T00:00:00Z',
      lastModifiedDateTime: '2024-01-01T00:00:00Z',
      createdBy: {
        user: {
          email: 'test@example.com',
          id: 'user-1',
          displayName: 'Test User',
        },
      },
      parentReference: {
        driveType: 'documentLibrary',
        driveId: 'drive-1',
        id: 'parent-1',
        name: 'Documents',
        path: '/drive/root:/',
        siteId: 'site-1',
      },
      file: { mimeType: 'application/pdf', hashes: { quickXorHash: 'hash1' } },
      listItem: {
        '@odata.etag': '"47cc40f8-ba1f-4100-9623-fcdf93073928,4"',
        id: 'item-1',
        eTag: 'etag1',
        createdDateTime: '2024-01-01T00:00:00Z',
        lastModifiedDateTime: '2024-01-01T00:00:00Z',
        webUrl: 'https://sharepoint.example.com/test.pdf',
        createdBy: {
          user: {
            email: 'test@example.com',
            id: 'user-1',
            displayName: 'Test User',
          },
        },
        fields: {
          '@odata.etag': '"47cc40f8-ba1f-4100-9623-fcdf93073928,4"',
          FinanceGPTKnowledge: true,
          FileLeafRef: 'test.pdf',
          Modified: '2024-01-01T00:00:00Z',
          Created: '2024-01-01T00:00:00Z',
          ContentType: 'Dokument',
          AuthorLookupId: '1704',
          EditorLookupId: '1704',
          FileSizeDisplay: '12345',
          ItemChildCount: '0',
          FolderChildCount: '0',
        },
      },
    };

    const result: DriveItem = { ...base, ...overrides };

    if (overrides.file) {
      result.file = {
        mimeType: overrides.file.mimeType ?? 'application/pdf',
        hashes: { quickXorHash: 'hash1' },
      };
    }

    if (overrides.listItem) {
      result.listItem = { ...base.listItem, ...overrides.listItem };
      if (overrides.listItem.fields) {
        result.listItem.fields = { ...base.listItem.fields, ...overrides.listItem.fields };
      }
    }

    return result;
  };

  beforeEach(async () => {
    const { unit } = await TestBed.solitary(FileFilterService)
      .mock(ConfigService)
      .impl(() => ({
        get: vi.fn((key: string) => {
          if (key === 'processing.allowedMimeTypes') {
            return ['application/pdf', 'text/plain'];
          }
          if (key === 'processing.maxFileSizeToIngestBytes') {
            return DEFAULT_MAX_FILE_SIZE_BYTES;
          }
          return undefined;
        }),
      }))
      .mock(MimeTypeResolverService)
      .impl(() => ({
        resolve: vi.fn(
          (_fileName: string, rawMimeType: string | undefined) => rawMimeType ?? DEFAULT_MIME_TYPE,
        ),
      }))
      .compile();

    service = unit;
  });

  it('returns true for valid syncable file', () => {
    const item = mockDriveItem();
    expect(service.isFileValidForIngestion(item, 'FinanceGPTKnowledge')).toBe(true);
  });

  it('returns false for file without listItem fields', () => {
    const item = mockDriveItem({ listItem: undefined });
    expect(service.isFileValidForIngestion(item, 'FinanceGPTKnowledge')).toBe(false);
  });

  it('returns false for empty file (0 bytes)', () => {
    const item = mockDriveItem({ size: 0 });
    expect(service.isFileValidForIngestion(item, 'FinanceGPTKnowledge')).toBe(false);
  });

  it('returns false for file with undefined size', () => {
    const item = mockDriveItem({ size: undefined });
    expect(service.isFileValidForIngestion(item, 'FinanceGPTKnowledge')).toBe(false);
  });

  it('returns false for file without sync flag', () => {
    const baseItem = mockDriveItem();
    const item = mockDriveItem({
      listItem: {
        ...baseItem.listItem,
        fields: {
          ...baseItem.listItem.fields,
          FinanceGPTKnowledge: false,
        },
      },
    });
    expect(service.isFileValidForIngestion(item, 'FinanceGPTKnowledge')).toBe(false);
  });

  it('returns false for file with disallowed mime type', () => {
    const item = mockDriveItem({
      file: { mimeType: 'image/png', hashes: { quickXorHash: 'hash1' } },
    });
    expect(service.isFileValidForIngestion(item, 'FinanceGPTKnowledge')).toBe(false);
  });

  it('returns true for file with allowed text/plain mime type', () => {
    const item = mockDriveItem({
      file: { mimeType: 'text/plain', hashes: { quickXorHash: 'hash1' } },
    });
    expect(service.isFileValidForIngestion(item, 'FinanceGPTKnowledge')).toBe(true);
  });

  it('returns true for ASPX file with allowed MIME type', () => {
    const item = mockDriveItem({
      name: 'test.aspx',
      file: { mimeType: 'text/html', hashes: { quickXorHash: 'hash1' } },
    });
    expect(service.isFileValidForIngestion(item, 'FinanceGPTKnowledge')).toBe(true);
  });

  it('returns true for ASPX file with disallowed MIME type', () => {
    const item = mockDriveItem({
      name: 'test.aspx',
      file: { mimeType: 'image/png', hashes: { quickXorHash: 'hash1' } },
    });
    expect(service.isFileValidForIngestion(item, 'FinanceGPTKnowledge')).toBe(true);
  });

  it('returns true for ASPX file without MIME type', () => {
    const item = mockDriveItem({
      name: 'test.aspx',
      file: { mimeType: 'text/html', hashes: { quickXorHash: 'hash1' } },
    });
    expect(service.isFileValidForIngestion(item, 'FinanceGPTKnowledge')).toBe(true);
  });

  it('returns false for file with .aspx in middle of name but not extension', () => {
    const item = mockDriveItem({
      name: 'test.aspx.doc',
      file: { mimeType: 'application/msword', hashes: { quickXorHash: 'hash1' } },
    });
    expect(service.isFileValidForIngestion(item, 'FinanceGPTKnowledge')).toBe(false);
  });

  it('returns false for file ending with .aspx but without file property', () => {
    const item = mockDriveItem({
      name: 'test.aspx',
      file: undefined,
    });
    expect(service.isFileValidForIngestion(item, 'FinanceGPTKnowledge')).toBe(false);
  });

  describe('isAspxFileValidForIngestion', () => {
    const createFieldsObject = (overrides?: Record<string, unknown>) => ({
      '@odata.etag': 'etag1',
      FinanceGPTKnowledge: true,
      _ModerationStatus: ModerationStatus.Approved,
      Title: 'test.aspx',
      FileSizeDisplay: '1024',
      FileLeafRef: 'test.aspx',
      ...overrides,
    });

    it('returns true for valid ASPX file with all required fields', () => {
      const fields = createFieldsObject();
      expect(service.isListItemValidForIngestion(fields, 'FinanceGPTKnowledge')).toBe(true);
    });

    it('returns false for non-ASPX file', () => {
      const fields = createFieldsObject({ FileLeafRef: 'test.pdf' });
      expect(service.isListItemValidForIngestion(fields, 'FinanceGPTKnowledge')).toBe(false);
    });

    it('returns false for ASPX file without sync flag', () => {
      const fields = createFieldsObject({ FinanceGPTKnowledge: false });
      expect(service.isListItemValidForIngestion(fields, 'FinanceGPTKnowledge')).toBe(false);
    });

    it('returns false for ASPX file with undefined sync flag', () => {
      const fields = createFieldsObject({ FinanceGPTKnowledge: undefined });
      expect(service.isListItemValidForIngestion(fields, 'FinanceGPTKnowledge')).toBe(false);
    });

    it('returns false for ASPX file that is not approved', () => {
      const fields = createFieldsObject({ _ModerationStatus: ModerationStatus.Rejected });
      expect(service.isListItemValidForIngestion(fields, 'FinanceGPTKnowledge')).toBe(false);
    });

    it('returns false for ASPX file with pending moderation status', () => {
      const fields = createFieldsObject({ _ModerationStatus: ModerationStatus.Pending });
      expect(service.isListItemValidForIngestion(fields, 'FinanceGPTKnowledge')).toBe(false);
    });

    it('returns false for ASPX file with undefined moderation status', () => {
      const fields = createFieldsObject({ _ModerationStatus: undefined });
      expect(service.isListItemValidForIngestion(fields, 'FinanceGPTKnowledge')).toBe(false);
    });

    it('returns false for file without FileLeafRef', () => {
      const fields = createFieldsObject({ FileLeafRef: undefined });
      expect(service.isListItemValidForIngestion(fields, 'FinanceGPTKnowledge')).toBe(false);
    });

    it('returns false for file exceeding maxFileSizeBytes', () => {
      const item = mockDriveItem({ size: DEFAULT_MAX_FILE_SIZE_BYTES + 1 });
      expect(service.isFileValidForIngestion(item, 'FinanceGPTKnowledge')).toBe(false);
    });

    it('returns true for file at maxFileSizeBytes limit', () => {
      const item = mockDriveItem({ size: DEFAULT_MAX_FILE_SIZE_BYTES });
      expect(service.isFileValidForIngestion(item, 'FinanceGPTKnowledge')).toBe(true);
    });

    it('returns true for file below maxFileSizeBytes limit', () => {
      const item = mockDriveItem({ size: 1048576 });
      expect(service.isFileValidForIngestion(item, 'FinanceGPTKnowledge')).toBe(true);
    });
  });

  describe('mimeType override flow', () => {
    beforeEach(async () => {
      const { unit } = await TestBed.solitary(FileFilterService)
        .mock(ConfigService)
        .impl(() => ({
          get: vi.fn((key: string) => {
            if (key === 'processing.allowedMimeTypes') {
              return ['text/csv'];
            }
            if (key === 'processing.maxFileSizeToIngestBytes') {
              return DEFAULT_MAX_FILE_SIZE_BYTES;
            }
            return undefined;
          }),
        }))
        .mock(MimeTypeResolverService)
        .impl(() => ({
          resolve: vi.fn((fileName: string, rawMimeType: string | undefined) =>
            fileName.toLowerCase().endsWith('.csv')
              ? 'text/csv'
              : (rawMimeType ?? DEFAULT_MIME_TYPE),
          ),
        }))
        .compile();

      service = unit;
    });

    it('accepts .csv file reported as application/vnd.ms-excel under text/csv allow-list', () => {
      const item = mockDriveItem({
        name: 'data.csv',
        file: { mimeType: 'application/vnd.ms-excel', hashes: { quickXorHash: 'hash1' } },
      });
      expect(service.isFileValidForIngestion(item, 'FinanceGPTKnowledge')).toBe(true);
    });

    it('rejects .xls file reported as application/vnd.ms-excel under text/csv allow-list', () => {
      const item = mockDriveItem({
        name: 'legacy.xls',
        file: { mimeType: 'application/vnd.ms-excel', hashes: { quickXorHash: 'hash1' } },
      });
      expect(service.isFileValidForIngestion(item, 'FinanceGPTKnowledge')).toBe(false);
    });
  });

  describe('isGenericListItemInScope', () => {
    const fields = {
      '@odata.etag': 'etag',
      _ModerationStatus: ModerationStatus.Approved,
      Title: 'Policy',
      FileSizeDisplay: '1',
      FileLeafRef: 'unused',
      Sync: true,
      Attachments: true,
    };

    it('includes a flagged item with attachments when moderation is missing', () => {
      const { _ModerationStatus: _ignored, ...withoutModeration } = fields;

      expect(service.isGenericListItemInScope(withoutModeration, 'Sync')).toBe(true);
    });

    it('excludes items that are not flagged, unapproved, or without attachments', () => {
      expect(service.isGenericListItemInScope({ ...fields, Sync: false }, 'Sync')).toBe(false);
      expect(
        service.isGenericListItemInScope(
          { ...fields, _ModerationStatus: ModerationStatus.Pending },
          'Sync',
        ),
      ).toBe(false);
      expect(service.isGenericListItemInScope({ ...fields, Attachments: false }, 'Sync')).toBe(
        false,
      );
    });
  });

  describe('isAttachmentValidForIngestion', () => {
    const attachment = (fileName: string, size: number) => ({
      fileName: createSmeared(fileName),
      size,
    });

    beforeEach(async () => {
      const { unit } = await TestBed.solitary(FileFilterService)
        .mock(ConfigService)
        .impl(() => ({
          get: vi.fn((key: string) => {
            if (key === 'processing.allowedMimeTypes') {
              return ['application/pdf'];
            }
            if (key === 'processing.maxFileSizeToIngestBytes') {
              return DEFAULT_MAX_FILE_SIZE_BYTES;
            }
            return undefined;
          }),
        }))
        .mock(MimeTypeResolverService)
        .impl(() => ({
          resolve: vi.fn((fileName: string) =>
            fileName.endsWith('.pdf') ? 'application/pdf' : DEFAULT_MIME_TYPE,
          ),
        }))
        .compile();

      service = unit;
    });

    it.each([
      [1, true],
      [DEFAULT_MAX_FILE_SIZE_BYTES, true],
      [0, false],
      [DEFAULT_MAX_FILE_SIZE_BYTES + 1, false],
      [Number.NaN, false],
    ])('treats an allowed file of size %s as valid: %s', (size, expected) => {
      expect(service.isAttachmentValidForIngestion(attachment('policy.pdf', size))).toBe(expected);
    });

    it('rejects an attachment whose MIME type is not allowed', () => {
      expect(service.isAttachmentValidForIngestion(attachment('setup.exe', 1024))).toBe(false);
    });
  });

  describe('MIME type casing', () => {
    const macroEnabledWorkbook = 'application/vnd.ms-excel.sheet.macroEnabled.12';

    beforeEach(() => {
      const configService = {
        get: vi.fn((key: string) => {
          const values: Record<string, unknown> = {
            'processing.allowedMimeTypes': [macroEnabledWorkbook],
            'processing.maxFileSizeToIngestBytes': DEFAULT_MAX_FILE_SIZE_BYTES,
            'processing.mimeTypeOverridesByExtension': {},
          };
          return values[key];
        }),
      } as unknown as ConfigService<Config, true>;
      service = new FileFilterService(configService, new MimeTypeResolverService(configService));
    });

    it('accepts a drive item whose reported MIME type differs only in case', () => {
      const item = mockDriveItem({
        name: 'model.xlsm',
        file: {
          mimeType: 'application/vnd.ms-excel.sheet.macroenabled.12',
          hashes: { quickXorHash: 'hash1' },
        },
      });

      expect(service.isFileValidForIngestion(item, 'FinanceGPTKnowledge')).toBe(true);
    });

    it('accepts an attachment whose extension lookup returns the lowercase MIME type', () => {
      expect(
        service.isAttachmentValidForIngestion({
          fileName: createSmeared('model.xlsm'),
          size: 1024,
        }),
      ).toBe(true);
    });
  });
});
