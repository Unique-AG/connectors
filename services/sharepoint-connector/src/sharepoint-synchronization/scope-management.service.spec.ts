import assert from 'node:assert';
import { TestBed } from '@suites/unit';
import { afterEach, beforeEach, describe, expect, it, type Mock, vi } from 'vitest';
import type {
  SharepointContentItem,
  SharepointDirectoryItem,
} from '../microsoft-apis/graph/types/sharepoint-content-item.interface';
import { UniqueFilesService } from '../unique-api/unique-files/unique-files.service';
import type { UniqueFile } from '../unique-api/unique-files/unique-files.types';
import { UniqueScopesService } from '../unique-api/unique-scopes/unique-scopes.service';
import type { Scope, ScopeWithPath } from '../unique-api/unique-scopes/unique-scopes.types';
import { Smeared } from '../utils/smeared';
import { createMockSiteConfig } from '../utils/test-utils/mock-site-config';
import { FindScopeSuccessorQuery } from './find-scope-successor.query';
import { ScopeManagementService } from './scope-management.service';
import type { SharepointSyncContext } from './sharepoint-sync-context.interface';

const createDriveContentItem = (path: string): SharepointContentItem => {
  const webUrl = `https://example.sharepoint.com/sites/test1/${path}/Page%201.aspx`;

  return {
    itemType: 'driveItem',
    item: {
      '@odata.etag': 'etag-1',
      id: `drive-item-${path}`,
      name: 'Page 1.aspx',
      webUrl,
      size: 1024,
      createdDateTime: '2025-01-01T00:00:00Z',
      lastModifiedDateTime: '2025-01-01T00:00:00Z',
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
        id: 'parent-id',
        name: 'Documents',
        path: `/drive/root:/${path}`,
        siteId: 'site-123',
      },
      file: {
        mimeType: 'text/html',
        hashes: {
          quickXorHash: 'hash-1',
        },
      },
      listItem: {
        '@odata.etag': 'etag-2',
        id: `list-item-${path}`,
        eTag: 'etag-2',
        createdDateTime: '2025-01-01T00:00:00Z',
        lastModifiedDateTime: '2025-01-01T00:00:00Z',
        webUrl,
        createdBy: {
          user: {
            email: 'test@example.com',
            id: 'user-1',
            displayName: 'Test User',
          },
        },
        fields: {
          '@odata.etag': 'etag-2',
          FinanceGPTKnowledge: true,
          FileLeafRef: 'Page 1.aspx',
          Modified: '2025-01-01T00:00:00Z',
          Created: '2025-01-01T00:00:00Z',
          ContentType: 'Document',
          AuthorLookupId: '1',
          EditorLookupId: '1',
          FileSizeDisplay: '12345',
          ItemChildCount: '0',
          FolderChildCount: '0',
        },
      },
    },
    siteId: new Smeared('site-123', false),
    driveId: 'drive-1',
    driveName: 'Documents',
    folderPath: `/${path}`,
    fileName: 'Page 1.aspx',
  };
};

const createUniqueFile = (id: string, ownerId: string): UniqueFile => ({
  id,
  key: `site-123/${id}`,
  fileAccess: [],
  ownerType: 'scope',
  ownerId,
});

describe('ScopeManagementService', () => {
  const mockScopes: ScopeWithPath[] = [
    { id: 'scope_1', name: 'test1', parentId: null, externalId: null, path: '/test1' },
    {
      id: 'scope_2',
      name: 'UniqueAG',
      parentId: 'scope_1',
      externalId: null,
      path: '/test1/UniqueAG',
    },
    {
      id: 'scope_3',
      name: 'SitePages',
      parentId: 'scope_2',
      externalId: null,
      path: '/test1/UniqueAG/SitePages',
    },
  ];

  const mockContext: SharepointSyncContext = {
    serviceUserId: 'user-123',
    rootPath: new Smeared('/test1', false),
    siteName: new Smeared('test-site', false),
    managedPath: 'sites',
    siteConfig: createMockSiteConfig({
      siteId: new Smeared('site-123', false),
      scopeId: { type: 'fixed', scopeId: 'scope_root123' },
    }),
    rootScopeId: 'scope_root123',
    isInitialSync: false,
    discoveredSubsites: [],
  };

  let service: ScopeManagementService;
  let createScopesMock: Mock;

  beforeEach(async () => {
    createScopesMock = vi.fn().mockResolvedValue(
      mockScopes.map(({ id, name, parentId, externalId }) => ({
        id,
        name,
        parentId,
        externalId,
      })),
    );

    const { unit } = await TestBed.solitary(ScopeManagementService)
      .mock<UniqueScopesService>(UniqueScopesService)
      .impl(() => ({
        createScopesBasedOnPaths: createScopesMock,
        listScopesByExternalIdPrefix: vi.fn().mockResolvedValue([]),
      }))
      .compile();

    service = unit;

    // Mock the logger property since it's created in the constructor
    Object.defineProperty(service, 'logger', {
      value: {
        log: vi.fn(),
        error: vi.fn(),
        warn: vi.fn(),
        debug: vi.fn(),
        verbose: vi.fn(),
      },
      writable: true,
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  describe('extractAllParentPaths', () => {
    it('generates hierarchical paths for a single entry', () => {
      const result = service.extractAllParentPaths(['test1/UniqueAG/SitePages']);

      expect(result).toEqual(
        expect.arrayContaining(['/test1', '/test1/UniqueAG', '/test1/UniqueAG/SitePages']),
      );
      expect(new Set(result).size).toBe(result.length);
    });

    it('combines parents for multiple entries', () => {
      const result = service.extractAllParentPaths([
        'test1/UniqueAG/SitePages',
        'test1/UniqueAG/Freigegebene Dokumente/General',
      ]);

      expect(result).toEqual(
        expect.arrayContaining([
          '/test1/UniqueAG/Freigegebene Dokumente',
          '/test1/UniqueAG/Freigegebene Dokumente/General',
        ]),
      );
      expect(result).toContain('/test1/UniqueAG/SitePages');
    });

    it('returns empty array when no paths provided', () => {
      const result = service.extractAllParentPaths([]);
      expect(result).toHaveLength(0);
    });

    it('trims and normalizes paths with trailing slash', () => {
      const result = service.extractAllParentPaths(['test1/UniqueAG/SitePages/']);

      expect(result).toEqual(
        expect.arrayContaining(['/test1', '/test1/UniqueAG', '/test1/UniqueAG/SitePages']),
      );
    });
  });

  describe('batchCreateScopes', () => {
    it('creates scopes and returns list', async () => {
      const items = [createDriveContentItem('UniqueAG/SitePages')];

      const result = await service.batchCreateScopes(items, [], mockContext);

      expect(result).toEqual(
        expect.arrayContaining([
          expect.objectContaining({ id: 'scope_1', name: 'test1', path: '/test1' }),
          expect.objectContaining({
            id: 'scope_2',
            name: 'UniqueAG',
            path: '/test1/UniqueAG',
          }),
          expect.objectContaining({
            id: 'scope_3',
            name: 'SitePages',
            path: '/test1/UniqueAG/SitePages',
          }),
        ]),
      );

      const [paths, options] = createScopesMock.mock.calls[0] as [
        string[],
        { includePermissions: boolean; inheritAccess: boolean },
      ];
      expect(options).toEqual({ includePermissions: true, inheritAccess: true });
      expect(paths).toEqual(
        expect.arrayContaining(['/test1', '/test1/UniqueAG', '/test1/UniqueAG/SitePages']),
      );
    });

    it('disables inheritance when permission sync mode is enabled', async () => {
      const contextWithPermissionsSync: SharepointSyncContext = {
        ...mockContext,
        siteConfig: createMockSiteConfig({
          syncMode: 'content_and_permissions',
        }),
      };

      await service.batchCreateScopes(
        [createDriveContentItem('UniqueAG/SitePages')],
        [],
        contextWithPermissionsSync,
      );

      const [, options] = createScopesMock.mock.calls[0] as [
        string[],
        { includePermissions: boolean; inheritAccess: boolean },
      ];
      expect(options.inheritAccess).toBe(false);
    });

    it('uses explicit inheritAccess configuration when provided', async () => {
      const contextWithInheritScopes: SharepointSyncContext = {
        ...mockContext,
        siteConfig: createMockSiteConfig({
          syncMode: 'content_only',
          permissionsInheritanceMode: 'inherit_scopes',
        }),
      };

      await service.batchCreateScopes(
        [createDriveContentItem('UniqueAG/SitePages')],
        [],
        contextWithInheritScopes,
      );

      const [, options] = createScopesMock.mock.calls[0] as [
        string[],
        { includePermissions: boolean; inheritAccess: boolean },
      ];
      expect(options.inheritAccess).toBe(true);
    });

    it('returns empty list when no items provided', async () => {
      const result = await service.batchCreateScopes([], [], mockContext);

      expect(result).toHaveLength(0);
      expect(createScopesMock).not.toHaveBeenCalled();
    });

    it('logs site identifier in success message', async () => {
      await service.batchCreateScopes(
        [createDriveContentItem('UniqueAG/SitePages')],
        [],
        mockContext,
      );

      // The logger is globally mocked, so we can check the mock calls
      // biome-ignore lint/complexity/useLiteralKeys: Accessing private logger for testing
      expect(service['logger'].log).toHaveBeenCalledWith(expect.stringContaining('[Site:'));
    });

    describe('subsite external ID assignment', () => {
      let updateScopeExternalIdMock: Mock;

      const makeSubsite = (name: string, relativePath: string, siteId: string) => ({
        siteId: new Smeared(siteId, false),
        name: new Smeared(name, false),
        relativePath: new Smeared(relativePath, false),
      });

      const createSubsiteContentItem = (path: string, siteId: string): SharepointContentItem => {
        const item = createDriveContentItem(path);
        return {
          ...item,
          siteId: new Smeared(siteId, false),
          syncSiteId: new Smeared('site-123', false),
        };
      };

      const createSubsiteDirectoryItem = (
        webUrl: string,
        siteId: string,
        driveId: string,
        folderId: string,
      ): SharepointDirectoryItem =>
        ({
          itemType: 'directory',
          siteId: new Smeared(siteId, false),
          syncSiteId: new Smeared('site-123', false),
          driveId,
          driveName: 'Documents',
          folderPath: '/path',
          fileName: '',
          item: {
            id: folderId,
            webUrl,
            listItem: {
              webUrl: '',
              id: 'li-1',
              '@odata.etag': 'e',
              eTag: 'e',
              createdDateTime: '2025-01-01T00:00:00Z',
              lastModifiedDateTime: '2025-01-01T00:00:00Z',
              fields: {},
            },
          },
        }) as SharepointDirectoryItem;

      beforeEach(async () => {
        updateScopeExternalIdMock = vi
          .fn()
          .mockResolvedValue({ externalId: 'updated-external-id' });

        const { unit } = await TestBed.solitary(ScopeManagementService)
          .mock<UniqueScopesService>(UniqueScopesService)
          .impl(() => ({
            createScopesBasedOnPaths: vi.fn().mockImplementation((paths: string[]) =>
              paths.map((path, i) => ({
                id: `scope-${i}`,
                name: path.split('/').pop(),
                parentId: null,
                externalId: null,
              })),
            ),
            updateScopeExternalId: updateScopeExternalIdMock,
            listScopesByExternalIdPrefix: vi.fn().mockResolvedValue([]),
          }))
          .compile();

        service = unit;

        Object.defineProperty(service, 'logger', {
          value: {
            log: vi.fn(),
            error: vi.fn(),
            warn: vi.fn(),
            debug: vi.fn(),
            verbose: vi.fn(),
          },
          writable: true,
        });
      });

      it('assigns subsite: and drive: for subsite directories', async () => {
        const subASiteId = 'host.com,col-a,web-a';
        const context: SharepointSyncContext = {
          ...mockContext,
          discoveredSubsites: [makeSubsite('SubA', 'SubA', subASiteId)],
        };
        const item = createSubsiteContentItem('SubA/Documents/Reports', subASiteId);
        const directory = createSubsiteDirectoryItem(
          'https://example.sharepoint.com/sites/test1/SubA/Documents/Reports',
          subASiteId,
          'sub-drive',
          'sub-folder',
        );

        await service.batchCreateScopes([item], [directory], context);

        expect(updateScopeExternalIdMock).toHaveBeenCalledWith(
          expect.any(String),
          expect.objectContaining({ value: `spc:site-123/subsite:${subASiteId}` }),
        );
        expect(updateScopeExternalIdMock).toHaveBeenCalledWith(
          expect.any(String),
          expect.objectContaining({ value: `spc:site-123/drive:${subASiteId}/sub-drive` }),
        );
        expect(updateScopeExternalIdMock).toHaveBeenCalledWith(
          expect.any(String),
          expect.objectContaining({ value: `spc:site-123/folder:${subASiteId}/sub-folder` }),
        );
      });

      it('strips nested subsite prefix so drive is correctly identified', async () => {
        const subASiteId = 'host.com,a1,a2';
        const subBSiteId = 'host.com,b1,b2';
        const context: SharepointSyncContext = {
          ...mockContext,
          discoveredSubsites: [
            makeSubsite('SubA', 'SubA', subASiteId),
            makeSubsite('SubB', 'SubA/SubB', subBSiteId),
          ],
        };
        const item = createSubsiteContentItem('SubA/SubB/Docs/Archive', subBSiteId);
        const directory = createSubsiteDirectoryItem(
          'https://example.sharepoint.com/sites/test1/SubA/SubB/Docs/Archive',
          subBSiteId,
          'nested-drive',
          'nested-folder',
        );

        await service.batchCreateScopes([item], [directory], context);

        expect(updateScopeExternalIdMock).toHaveBeenCalledWith(
          expect.any(String),
          expect.objectContaining({ value: `spc:site-123/subsite:${subASiteId}` }),
        );
        expect(updateScopeExternalIdMock).toHaveBeenCalledWith(
          expect.any(String),
          expect.objectContaining({ value: `spc:site-123/subsite:${subBSiteId}` }),
        );
        expect(updateScopeExternalIdMock).toHaveBeenCalledWith(
          expect.any(String),
          expect.objectContaining({ value: `spc:site-123/drive:${subBSiteId}/nested-drive` }),
        );
      });

      it('assigns drive externalId from items when subsite drive has no subdirectories', async () => {
        const subASiteId = 'host.com,col-a,web-a';
        const context: SharepointSyncContext = {
          ...mockContext,
          discoveredSubsites: [makeSubsite('SubA', 'SubA', subASiteId)],
        };
        const item = createSubsiteContentItem('SubA/Shared Documents', subASiteId);

        await service.batchCreateScopes([item], [], context);

        expect(updateScopeExternalIdMock).toHaveBeenCalledWith(
          expect.any(String),
          expect.objectContaining({ value: `spc:site-123/subsite:${subASiteId}` }),
        );
        expect(updateScopeExternalIdMock).toHaveBeenCalledWith(
          expect.any(String),
          expect.objectContaining({ value: `spc:site-123/drive:${subASiteId}/drive-1` }),
        );
      });

      it('assigns correct IDs for both root-site and subsite directories together', async () => {
        const subASiteId = 'host.com,col-a,web-a';
        const context: SharepointSyncContext = {
          ...mockContext,
          discoveredSubsites: [makeSubsite('SubA', 'SubA', subASiteId)],
        };
        const rootItem = createDriveContentItem('Documents/Folder1');
        const rootDirectory: SharepointDirectoryItem = {
          itemType: 'directory',
          siteId: new Smeared('site-123', false),
          driveId: 'root-drive',
          driveName: 'Documents',
          folderPath: '/Documents/Folder1',
          fileName: '',
          item: {
            id: 'root-folder',
            webUrl: 'https://example.sharepoint.com/sites/test1/Documents/Folder1',
          },
        } as SharepointDirectoryItem;
        const subsiteItem = createSubsiteContentItem('SubA/Docs/Reports', subASiteId);
        const subsiteDirectory = createSubsiteDirectoryItem(
          'https://example.sharepoint.com/sites/test1/SubA/Docs/Reports',
          subASiteId,
          'sub-drive',
          'sub-folder',
        );

        await service.batchCreateScopes(
          [rootItem, subsiteItem],
          [rootDirectory, subsiteDirectory],
          context,
        );

        expect(updateScopeExternalIdMock).toHaveBeenCalledWith(
          expect.any(String),
          expect.objectContaining({ value: 'spc:site-123/drive:site-123/root-drive' }),
        );
        expect(updateScopeExternalIdMock).toHaveBeenCalledWith(
          expect.any(String),
          expect.objectContaining({ value: 'spc:site-123/folder:site-123/root-folder' }),
        );
        expect(updateScopeExternalIdMock).toHaveBeenCalledWith(
          expect.any(String),
          expect.objectContaining({ value: `spc:site-123/subsite:${subASiteId}` }),
        );
        expect(updateScopeExternalIdMock).toHaveBeenCalledWith(
          expect.any(String),
          expect.objectContaining({ value: `spc:site-123/drive:${subASiteId}/sub-drive` }),
        );
        expect(updateScopeExternalIdMock).toHaveBeenCalledWith(
          expect.any(String),
          expect.objectContaining({ value: `spc:site-123/folder:${subASiteId}/sub-folder` }),
        );
      });

      describe('list item attachments', () => {
        const createAttachment = (
          overrides: Partial<{ siteId: string; subsiteRelativePath: string }> = {},
        ): SharepointContentItem =>
          ({
            itemType: 'listItemAttachment',
            siteId: new Smeared(overrides.siteId ?? 'site-123', false),
            ...(overrides.subsiteRelativePath && {
              syncSiteId: new Smeared('site-123', false),
              subsiteRelativePath: overrides.subsiteRelativePath,
            }),
            driveId: 'list-1',
            driveName: 'Procedures',
            folderPath: '/Policy',
            fileName: 'policy.pdf',
            attachment: {
              absoluteUrl:
                'https://example.sharepoint.com/sites/test-site/Lists/Procedures/Attachments/4/policy.pdf',
              size: 2048,
            },
            item: { id: '4' },
          }) as SharepointContentItem;

        it('keys the list and item folders by ids', async () => {
          await service.batchCreateScopes([createAttachment()], [], mockContext);

          // Paths are created in order: /test1, /test1/Procedures, /test1/Procedures/Policy.
          expect(updateScopeExternalIdMock).toHaveBeenCalledWith(
            'scope-1',
            expect.objectContaining({ value: 'spc:site-123/list:site-123/list-1' }),
          );
          expect(updateScopeExternalIdMock).toHaveBeenCalledWith(
            'scope-2',
            expect.objectContaining({ value: 'spc:site-123/listItem:site-123/list-1/4' }),
          );
        });

        it('places subsite list folders under the subsite and keys them by the subsite id', async () => {
          const subASiteId = 'host.com,col-a,web-a';
          const context: SharepointSyncContext = {
            ...mockContext,
            discoveredSubsites: [makeSubsite('SubA', 'SubA', subASiteId)],
          };

          await service.batchCreateScopes(
            [createAttachment({ siteId: subASiteId, subsiteRelativePath: 'SubA' })],
            [],
            context,
          );

          // Paths are created in order: /test1, /test1/SubA, /test1/SubA/Procedures,
          // /test1/SubA/Procedures/Policy.
          expect(updateScopeExternalIdMock).toHaveBeenCalledWith(
            'scope-1',
            expect.objectContaining({ value: `spc:site-123/subsite:${subASiteId}` }),
          );
          expect(updateScopeExternalIdMock).toHaveBeenCalledWith(
            'scope-2',
            expect.objectContaining({ value: `spc:site-123/list:${subASiteId}/list-1` }),
          );
          expect(updateScopeExternalIdMock).toHaveBeenCalledWith(
            'scope-3',
            expect.objectContaining({ value: `spc:site-123/listItem:${subASiteId}/list-1/4` }),
          );
        });
      });
    });
  });

  describe('assignExternalIdsToScopes', () => {
    let updateScopeExternalIdMock: Mock;

    beforeEach(async () => {
      updateScopeExternalIdMock = vi.fn().mockResolvedValue({ externalId: 'updated-external-id' });

      const { unit } = await TestBed.solitary(ScopeManagementService)
        .mock<UniqueScopesService>(UniqueScopesService)
        .impl(() => ({
          updateScopeExternalId: updateScopeExternalIdMock,
        }))
        .compile();

      service = unit;

      // Mock the logger property since it's created in the constructor
      Object.defineProperty(service, 'logger', {
        value: {
          log: vi.fn(),
          error: vi.fn(),
          warn: vi.fn(),
          debug: vi.fn(),
          verbose: vi.fn(),
        },
        writable: true,
      });
    });

    it('creates fallback externalId when no externalId found for path', async () => {
      const scopes = [
        { id: 'scope-1', name: 'TestScope', externalId: null },
        { id: 'scope-2', name: 'AnotherScope', externalId: null },
      ];
      const paths = ['/test1/TestScope', '/test1/AnotherScope'];
      const items: SharepointContentItem[] = [];
      const directories: SharepointDirectoryItem[] = [];

      // biome-ignore lint/suspicious/noExplicitAny: Testing private method
      await (service as any).assignExternalIdsToScopes(
        scopes,
        paths,
        items,
        directories,
        mockContext,
      );

      expect(updateScopeExternalIdMock).toHaveBeenCalledTimes(2);
      expect(updateScopeExternalIdMock).toHaveBeenCalledWith('scope-1', expect.any(Smeared));
      expect(updateScopeExternalIdMock).toHaveBeenCalledWith('scope-2', expect.any(Smeared));
      // biome-ignore lint/complexity/useLiteralKeys: Accessing private logger for testing
      expect(service['logger'].warn).toHaveBeenCalledWith(
        expect.stringContaining('No external ID found for path'),
      );
    });

    it('skips scopes that already have externalId', async () => {
      const scopes = [
        { id: 'scope-1', name: 'test1', externalId: 'spc:site-123/folder:site-123/folder-abc' },
        { id: 'scope-2', name: 'SitePages', externalId: null },
      ];
      const paths = ['/test1', '/test1/SitePages'];
      const items: SharepointContentItem[] = [];
      const directories: SharepointDirectoryItem[] = [];

      // biome-ignore lint/suspicious/noExplicitAny: Testing private method
      await (service as any).assignExternalIdsToScopes(
        scopes,
        paths,
        items,
        directories,
        mockContext,
      );

      expect(updateScopeExternalIdMock).toHaveBeenCalledTimes(1);
      expect(updateScopeExternalIdMock).toHaveBeenCalledWith('scope-2', expect.any(Smeared));
    });

    it('skips scopes that are ancestors of root path', async () => {
      const scopes = [
        { id: 'scope-1', name: 'Root', externalId: null },
        { id: 'scope-2', name: 'ChildScope', externalId: null },
      ];
      const paths = ['/', '/test1/ChildScope'];
      // mockContext.rootPath is '/test1'
      const items: SharepointContentItem[] = [];
      const directories: SharepointDirectoryItem[] = [];

      // biome-ignore lint/suspicious/noExplicitAny: Testing private method
      await (service as any).assignExternalIdsToScopes(
        scopes,
        paths,
        items,
        directories,
        mockContext,
      );

      // Root (/) is an ancestor of /test1, so it is skipped.
      // ChildScope (/test1/ChildScope) gets fallback externalId.
      expect(updateScopeExternalIdMock).toHaveBeenCalledTimes(1);
      expect(updateScopeExternalIdMock).toHaveBeenCalledWith('scope-2', expect.any(Smeared));
    });

    it('logs debug message when updating externalId', async () => {
      const scopes = [{ id: 'scope-1', name: 'test1', externalId: null }];
      const paths = ['/test1'];
      const items: SharepointContentItem[] = [];
      const directories: SharepointDirectoryItem[] = [];

      // biome-ignore lint/suspicious/noExplicitAny: Testing private method
      await (service as any).assignExternalIdsToScopes(
        scopes,
        paths,
        items,
        directories,
        mockContext,
      );

      // biome-ignore lint/complexity/useLiteralKeys: Accessing private logger for testing
      expect(service['logger'].debug).toHaveBeenCalledWith(
        expect.stringMatching(/^Updated scope scope-1 with externalId: .*/),
      );
    });

    it('logs warning when externalId update fails', async () => {
      updateScopeExternalIdMock.mockRejectedValue(new Error('Update failed'));
      const scopes = [{ id: 'scope-1', name: 'test1', externalId: null }];
      const paths = ['/test1'];
      const items: SharepointContentItem[] = [];
      const directories: SharepointDirectoryItem[] = [];

      // biome-ignore lint/suspicious/noExplicitAny: Testing private method
      await (service as any).assignExternalIdsToScopes(
        scopes,
        paths,
        items,
        directories,
        mockContext,
      );

      // biome-ignore lint/complexity/useLiteralKeys: Accessing private logger for testing
      expect(service['logger'].warn).toHaveBeenCalledWith({
        msg: 'Failed to update externalId for scope scope-1',
        error: expect.any(Object),
      });
    });

    it('registers drive-level externalId from items when drive has no subdirectories', async () => {
      const scopes = [{ id: 'scope-1', name: 'Shared Documents', externalId: null }];
      const paths = ['/test1/Shared Documents'];
      const items = [createDriveContentItem('Shared Documents')];
      const directories: SharepointDirectoryItem[] = [];

      // biome-ignore lint/suspicious/noExplicitAny: Testing private method
      await (service as any).assignExternalIdsToScopes(
        scopes,
        paths,
        items,
        directories,
        mockContext,
      );

      expect(updateScopeExternalIdMock).toHaveBeenCalledTimes(1);
      expect(updateScopeExternalIdMock).toHaveBeenCalledWith(
        'scope-1',
        expect.objectContaining({ value: 'spc:site-123/drive:site-123/drive-1' }),
      );
    });

    it('uses root siteId in unknown fallback for paths under a subsite', async () => {
      const subASiteId = 'host.com,col-a,web-a';
      const context: SharepointSyncContext = {
        ...mockContext,
        discoveredSubsites: [
          {
            siteId: new Smeared(subASiteId, false),
            name: new Smeared('test-site/SubA', false),
            relativePath: new Smeared('SubA', false),
          },
        ],
      };
      const scopes = [{ id: 'scope-1', name: 'UnknownLib', externalId: null }];
      const paths = ['/test1/SubA/UnknownLib'];
      const items: SharepointContentItem[] = [];
      const directories: SharepointDirectoryItem[] = [];

      // biome-ignore lint/suspicious/noExplicitAny: Testing private method
      await (service as any).assignExternalIdsToScopes(scopes, paths, items, directories, context);

      expect(updateScopeExternalIdMock).toHaveBeenCalledTimes(1);
      const [, externalId] = updateScopeExternalIdMock.mock.calls[0] as [string, Smeared];
      expect(externalId.value).toMatch(/^spc:site-123\/unknown:\/test1\/SubA\/UnknownLib-/);
    });
  });

  describe('markStaleScopesForDeletion', () => {
    let listScopesByExternalIdPrefixMock: Mock;
    let updateScopeExternalIdMock: Mock;

    beforeEach(async () => {
      listScopesByExternalIdPrefixMock = vi.fn().mockResolvedValue([]);
      updateScopeExternalIdMock = vi.fn().mockResolvedValue({ externalId: 'updated' });

      const { unit } = await TestBed.solitary(ScopeManagementService)
        .mock<UniqueScopesService>(UniqueScopesService)
        .impl(() => ({
          listScopesByExternalIdPrefix: listScopesByExternalIdPrefixMock,
          updateScopeExternalId: updateScopeExternalIdMock,
        }))
        .compile();

      service = unit;

      Object.defineProperty(service, 'logger', {
        value: {
          log: vi.fn(),
          error: vi.fn(),
          warn: vi.fn(),
          debug: vi.fn(),
          verbose: vi.fn(),
        },
        writable: true,
      });
    });

    it('queries existing scopes using the active root-site prefix', async () => {
      // biome-ignore lint/suspicious/noExplicitAny: Testing private method
      await (service as any).markStaleScopesForDeletion([], mockContext);

      expect(listScopesByExternalIdPrefixMock).toHaveBeenCalledTimes(1);
      expect(listScopesByExternalIdPrefixMock).toHaveBeenCalledWith(
        expect.objectContaining({ value: 'spc:site-123/' }),
      );
    });

    it('marks scopes not present in the current sync with pending-delete prefix', async () => {
      const staleScope: Scope = {
        id: 'stale-scope',
        name: 'Stale',
        parentId: null,
        externalId: 'spc:site-123/folder:site-123/folder-abc',
      };
      const activeScope: Scope = {
        id: 'active-scope',
        name: 'Active',
        parentId: null,
        externalId: 'spc:site-123/folder:site-123/folder-xyz',
      };
      listScopesByExternalIdPrefixMock.mockResolvedValue([staleScope, activeScope]);

      // biome-ignore lint/suspicious/noExplicitAny: Testing private method
      await (service as any).markStaleScopesForDeletion([activeScope], mockContext);

      expect(updateScopeExternalIdMock).toHaveBeenCalledTimes(1);
      expect(updateScopeExternalIdMock).toHaveBeenCalledWith(
        'stale-scope',
        expect.objectContaining({
          value: 'spc:pending-delete:site-123/folder:site-123/folder-abc',
        }),
      );
    });

    it('does not mark anything when every existing scope is still current', async () => {
      const scope: Scope = {
        id: 'scope-a',
        name: 'A',
        parentId: null,
        externalId: 'spc:site-123/folder:site-123/item-a',
      };
      listScopesByExternalIdPrefixMock.mockResolvedValue([scope]);

      // biome-ignore lint/suspicious/noExplicitAny: Testing private method
      await (service as any).markStaleScopesForDeletion([scope], mockContext);

      expect(updateScopeExternalIdMock).not.toHaveBeenCalled();
    });

    it('preserves the original externalId suffix when producing the pending-delete marker', async () => {
      const staleScope: Scope = {
        id: 'stale-unknown',
        name: 'Unknown',
        parentId: null,
        externalId: 'spc:site-123/unknown:/test1/Old-uuid-abc',
      };
      listScopesByExternalIdPrefixMock.mockResolvedValue([staleScope]);

      // biome-ignore lint/suspicious/noExplicitAny: Testing private method
      await (service as any).markStaleScopesForDeletion([], mockContext);

      expect(updateScopeExternalIdMock).toHaveBeenCalledWith(
        'stale-unknown',
        expect.objectContaining({
          value: 'spc:pending-delete:site-123/unknown:/test1/Old-uuid-abc',
        }),
      );
    });

    it('never marks the configured root scope even when it is missing from current scopes', async () => {
      const rootScope: Scope = {
        id: 'scope_root123',
        name: 'test1',
        parentId: null,
        externalId: 'spc:site-123/site',
      };
      listScopesByExternalIdPrefixMock.mockResolvedValue([rootScope]);

      // biome-ignore lint/suspicious/noExplicitAny: Testing private method
      await (service as any).markStaleScopesForDeletion([], mockContext);

      expect(updateScopeExternalIdMock).not.toHaveBeenCalled();
    });

    it('skips scopes that have no externalId', async () => {
      const scopeWithoutExternalId: Scope = {
        id: 'scope-no-ext',
        name: 'NoExt',
        parentId: null,
        externalId: null,
      };
      listScopesByExternalIdPrefixMock.mockResolvedValue([scopeWithoutExternalId]);

      // biome-ignore lint/suspicious/noExplicitAny: Testing private method
      await (service as any).markStaleScopesForDeletion([], mockContext);

      expect(updateScopeExternalIdMock).not.toHaveBeenCalled();
    });

    it('continues marking remaining scopes when one mark call fails', async () => {
      const staleA: Scope = {
        id: 'scope-a',
        name: 'A',
        parentId: null,
        externalId: 'spc:site-123/folder:site-123/a',
      };
      const staleB: Scope = {
        id: 'scope-b',
        name: 'B',
        parentId: null,
        externalId: 'spc:site-123/folder:site-123/b',
      };
      listScopesByExternalIdPrefixMock.mockResolvedValue([staleA, staleB]);
      updateScopeExternalIdMock
        .mockRejectedValueOnce(new Error('Mark failed'))
        .mockResolvedValue({ externalId: 'updated' });

      // biome-ignore lint/suspicious/noExplicitAny: Testing private method
      await (service as any).markStaleScopesForDeletion([], mockContext);

      expect(updateScopeExternalIdMock).toHaveBeenCalledTimes(2);
      // biome-ignore lint/complexity/useLiteralKeys: Accessing private logger for testing
      expect(service['logger'].warn).toHaveBeenCalledWith(
        expect.objectContaining({
          msg: expect.stringContaining('Failed to mark stale scope scope-a for deletion'),
        }),
      );
    });

    it('logs a warning and stops when listing existing scopes fails', async () => {
      listScopesByExternalIdPrefixMock.mockRejectedValue(new Error('API unavailable'));

      // biome-ignore lint/suspicious/noExplicitAny: Testing private method
      await (service as any).markStaleScopesForDeletion([], mockContext);

      expect(updateScopeExternalIdMock).not.toHaveBeenCalled();
      // biome-ignore lint/complexity/useLiteralKeys: Accessing private logger for testing
      expect(service['logger'].warn).toHaveBeenCalledWith(
        expect.objectContaining({
          msg: expect.stringContaining('Failed to list existing scopes'),
        }),
      );
    });
  });

  describe('batchCreateScopes stale marking', () => {
    let listScopesByExternalIdPrefixMock: Mock;
    let updateScopeExternalIdMock: Mock;

    beforeEach(async () => {
      listScopesByExternalIdPrefixMock = vi.fn().mockResolvedValue([]);
      updateScopeExternalIdMock = vi.fn().mockResolvedValue({ externalId: 'updated' });

      const { unit } = await TestBed.solitary(ScopeManagementService)
        .mock<UniqueScopesService>(UniqueScopesService)
        .impl(() => ({
          createScopesBasedOnPaths: vi.fn().mockResolvedValue(
            mockScopes.map(({ id, name, parentId, externalId }) => ({
              id,
              name,
              parentId,
              externalId,
            })),
          ),
          listScopesByExternalIdPrefix: listScopesByExternalIdPrefixMock,
          updateScopeExternalId: updateScopeExternalIdMock,
        }))
        .compile();

      service = unit;

      Object.defineProperty(service, 'logger', {
        value: {
          log: vi.fn(),
          error: vi.fn(),
          warn: vi.fn(),
          debug: vi.fn(),
          verbose: vi.fn(),
        },
        writable: true,
      });
    });

    it('marks stale scopes before assigning externalIds to newly created scopes', async () => {
      const stale: Scope = {
        id: 'stale-scope',
        name: 'OldFolder',
        parentId: 'scope_2',
        externalId: 'spc:site-123/folder:site-123/old-folder-id',
      };
      listScopesByExternalIdPrefixMock.mockResolvedValue([
        stale,
        ...mockScopes.map(({ id, name, parentId, externalId }) => ({
          id,
          name,
          parentId,
          externalId,
        })),
      ]);

      await service.batchCreateScopes(
        [createDriveContentItem('UniqueAG/SitePages')],
        [],
        mockContext,
      );

      const staleCallIndex = updateScopeExternalIdMock.mock.calls.findIndex(
        ([scopeId]) => scopeId === 'stale-scope',
      );
      const firstNewAssignmentIndex = updateScopeExternalIdMock.mock.calls.findIndex(
        ([scopeId]) => scopeId !== 'stale-scope',
      );
      expect(staleCallIndex).toBeGreaterThanOrEqual(0);
      expect(firstNewAssignmentIndex).toBeGreaterThanOrEqual(0);

      const staleCallOrder = updateScopeExternalIdMock.mock.invocationCallOrder[staleCallIndex];
      const firstNewAssignmentOrder =
        updateScopeExternalIdMock.mock.invocationCallOrder[firstNewAssignmentIndex];
      assert.ok(staleCallOrder !== undefined && firstNewAssignmentOrder !== undefined);

      expect(updateScopeExternalIdMock).toHaveBeenCalledWith(
        'stale-scope',
        expect.objectContaining({
          value: 'spc:pending-delete:site-123/folder:site-123/old-folder-id',
        }),
      );
      expect(staleCallOrder).toBeLessThan(firstNewAssignmentOrder);
    });

    it('continues assigning externalIds to new scopes when stale-mark call fails', async () => {
      const stale: Scope = {
        id: 'stale-scope',
        name: 'OldFolder',
        parentId: null,
        externalId: 'spc:site-123/folder:site-123/old',
      };
      listScopesByExternalIdPrefixMock.mockResolvedValue([stale]);
      updateScopeExternalIdMock.mockImplementation((scopeId: string) =>
        scopeId === 'stale-scope'
          ? Promise.reject(new Error('Mark failed'))
          : Promise.resolve({ externalId: 'updated' }),
      );

      await service.batchCreateScopes(
        [createDriveContentItem('UniqueAG/SitePages')],
        [],
        mockContext,
      );

      const newScopeAssignments = updateScopeExternalIdMock.mock.calls.filter(
        ([scopeId]) => scopeId !== 'stale-scope',
      );
      expect(newScopeAssignments.length).toBeGreaterThan(0);
    });
  });

  describe('pending-delete scopes found again', () => {
    const items = [createDriveContentItem('Documents/Folder1')];
    const directories = [
      {
        itemType: 'directory',
        siteId: new Smeared('site-123', false),
        driveId: 'drive-1',
        driveName: 'Documents',
        folderPath: '/Documents/Folder1',
        fileName: '',
        item: {
          id: 'folder-on-path',
          webUrl: 'https://example.sharepoint.com/sites/test1/Documents/Folder1',
        },
      } as SharepointDirectoryItem,
    ];

    const movedDirectory = {
      ...directories[0],
      folderPath: '/Documents/Moved',
      item: {
        id: 'moved-folder',
        webUrl: 'https://example.sharepoint.com/sites/test1/Documents/Moved',
      },
    } as SharepointDirectoryItem;
    const itemsAfterMove = [...items, createDriveContentItem('Documents/Moved')];
    const directoriesAfterMove = [...directories, movedDirectory];

    let externalIds: Map<string, string | null>;
    let failingScopeIds: Set<string>;
    let deleteScopeMock: Mock;
    let moveFileMock: Mock;

    const toScope = (id: string): Scope => ({
      id,
      name: id,
      parentId: null,
      externalId: externalIds.get(id) ?? null,
    });

    beforeEach(async () => {
      externalIds = new Map();
      failingScopeIds = new Set();
      deleteScopeMock = vi.fn().mockResolvedValue({ successFolders: [], failedFolders: [] });
      moveFileMock = vi.fn().mockResolvedValue(undefined);
      const findScopeSuccessorQuery = new FindScopeSuccessorQuery();

      const { unit } = await TestBed.solitary(ScopeManagementService)
        .mock<UniqueScopesService>(UniqueScopesService)
        .impl(() => ({
          createScopesBasedOnPaths: vi.fn(async (paths: string[]) => paths.map(toScope)),
          updateScopeExternalId: vi.fn(async (id: string, externalId: Smeared | null) => {
            if (failingScopeIds.has(id)) {
              throw new Error('Update failed');
            }
            const isTaken = [...externalIds].some(
              ([otherId, value]) => otherId !== id && value !== null && value === externalId?.value,
            );
            if (isTaken) {
              throw new Error('External ID already in use');
            }
            externalIds.set(id, externalId?.value ?? null);
            return { id, externalId: externalId?.value ?? null };
          }),
          listScopesByExternalIdPrefix: vi.fn(async (prefix: Smeared) =>
            [...externalIds.keys()]
              .map(toScope)
              .filter((scope) => scope.externalId?.startsWith(prefix.value)),
          ),
          deleteScope: deleteScopeMock,
        }))
        .mock<UniqueFilesService>(UniqueFilesService)
        .impl(() => ({
          getFilesByOwnerId: vi.fn(async (ownerId: string) => [createUniqueFile('file', ownerId)]),
          moveFile: moveFileMock,
        }))
        .mock<FindScopeSuccessorQuery>(FindScopeSuccessorQuery)
        .impl(() => ({
          execute: vi.fn(findScopeSuccessorQuery.execute),
        }))
        .compile();

      service = unit;
    });

    it('restores the externalId of the path and keeps the scope', async () => {
      externalIds.set(
        '/test1/Documents/Folder1',
        'spc:pending-delete:site-123/folder:site-123/folder-on-path',
      );

      const scopes = await service.batchCreateScopes(items, directories, mockContext);
      await service.deleteStaleScopes(mockContext.siteConfig.siteId, scopes);

      const restored = scopes.find((scope) => scope.path === '/test1/Documents/Folder1');
      expect(restored?.externalId).toBe('spc:site-123/folder:site-123/folder-on-path');
      expect(externalIds.get('/test1/Documents/Folder1')).toBe(
        'spc:site-123/folder:site-123/folder-on-path',
      );
      expect(deleteScopeMock).not.toHaveBeenCalled();
    });

    it('assigns the externalId of the folder now on the path when the original one moved', async () => {
      externalIds.set(
        '/test1/Documents/Folder1',
        'spc:pending-delete:site-123/folder:site-123/moved-folder',
      );
      externalIds.set('/test1/Documents/Moved', 'spc:site-123/folder:site-123/moved-folder');

      // biome-ignore lint/complexity/useLiteralKeys: Accessing private logger for testing
      const warnSpy = vi.spyOn(service['logger'], 'warn');

      await service.batchCreateScopes(itemsAfterMove, directoriesAfterMove, mockContext);

      expect(warnSpy).toHaveBeenCalledWith(
        expect.stringContaining('Scope /test1/Documents/Folder1 got a different externalId'),
      );
      expect(externalIds.get('/test1/Documents/Folder1')).toBe(
        'spc:site-123/folder:site-123/folder-on-path',
      );
      expect(externalIds.get('/test1/Documents/Moved')).toBe(
        'spc:site-123/folder:site-123/moved-folder',
      );
    });

    it('takes the externalId back from the scope of the new path when a folder returns', async () => {
      externalIds.set(
        '/test1/Documents/Folder1',
        'spc:pending-delete:site-123/folder:site-123/folder-on-path',
      );
      externalIds.set('/test1/Documents/Moved', 'spc:site-123/folder:site-123/folder-on-path');

      const scopes = await service.batchCreateScopes(items, directories, mockContext);
      await service.deleteStaleScopes(mockContext.siteConfig.siteId, scopes);

      expect(externalIds.get('/test1/Documents/Folder1')).toBe(
        'spc:site-123/folder:site-123/folder-on-path',
      );
      expect(externalIds.get('/test1/Documents/Moved')).toBe(
        'spc:pending-delete:site-123/folder:site-123/folder-on-path',
      );
      expect(moveFileMock).toHaveBeenCalledTimes(1);
      expect(moveFileMock).toHaveBeenCalledWith('file', '/test1/Documents/Folder1');
      expect(deleteScopeMock).toHaveBeenCalledTimes(1);
      expect(deleteScopeMock).toHaveBeenCalledWith('/test1/Documents/Moved');
    });

    it('leaves the in-use scope and its files alone when clearing its externalId fails', async () => {
      externalIds.set(
        '/test1/Documents/Folder1',
        'spc:pending-delete:site-123/folder:site-123/folder-on-path',
      );
      externalIds.set('/test1/Documents/Moved', 'spc:site-123/folder:site-123/folder-on-path');
      failingScopeIds.add('/test1/Documents/Folder1');

      const scopes = await service.batchCreateScopes(items, directories, mockContext);
      await service.deleteStaleScopes(mockContext.siteConfig.siteId, scopes);

      expect(externalIds.get('/test1/Documents/Folder1')).toBe(
        'spc:pending-delete:site-123/folder:site-123/folder-on-path',
      );
      expect(moveFileMock).not.toHaveBeenCalled();
      expect(deleteScopeMock).not.toHaveBeenCalled();
    });

    it('keeps an in-use scope whose restore fails and still deletes an unused one', async () => {
      externalIds.set(
        '/test1/Documents/Folder1',
        'spc:pending-delete:site-123/folder:site-123/moved-folder',
      );
      externalIds.set('/test1/Documents/Moved', 'spc:site-123/folder:site-123/moved-folder');
      externalIds.set(
        '/test1/Documents/Gone',
        'spc:pending-delete:site-123/folder:site-123/gone-folder',
      );
      failingScopeIds.add('/test1/Documents/Folder1');

      const scopes = await service.batchCreateScopes(
        itemsAfterMove,
        directoriesAfterMove,
        mockContext,
      );
      await service.deleteStaleScopes(mockContext.siteConfig.siteId, scopes);

      expect(moveFileMock).not.toHaveBeenCalled();
      expect(deleteScopeMock).toHaveBeenCalledTimes(1);
      expect(deleteScopeMock).toHaveBeenCalledWith('/test1/Documents/Gone');
    });
  });

  describe('deleteStaleScopes', () => {
    let listScopesByExternalIdPrefixMock: Mock;
    let deleteScopeMock: Mock;
    let getFilesByOwnerIdMock: Mock;
    let moveFileMock: Mock;
    let findSuccessorMock: Mock;

    const emptyDeletion = { successFolders: [], failedFolders: [] };

    beforeEach(async () => {
      listScopesByExternalIdPrefixMock = vi.fn().mockResolvedValue([]);
      deleteScopeMock = vi.fn().mockResolvedValue(undefined);
      getFilesByOwnerIdMock = vi.fn().mockResolvedValue([]);
      moveFileMock = vi.fn().mockResolvedValue(undefined);
      findSuccessorMock = vi.fn().mockReturnValue(null);

      const { unit } = await TestBed.solitary(ScopeManagementService)
        .mock<UniqueScopesService>(UniqueScopesService)
        .impl(() => ({
          listScopesByExternalIdPrefix: listScopesByExternalIdPrefixMock,
          deleteScope: deleteScopeMock,
        }))
        .mock<UniqueFilesService>(UniqueFilesService)
        .impl(() => ({
          getFilesByOwnerId: getFilesByOwnerIdMock,
          moveFile: moveFileMock,
        }))
        .mock<FindScopeSuccessorQuery>(FindScopeSuccessorQuery)
        .impl(() => ({
          execute: findSuccessorMock,
        }))
        .compile();

      service = unit;

      Object.defineProperty(service, 'logger', {
        value: {
          log: vi.fn(),
          error: vi.fn(),
          warn: vi.fn(),
          debug: vi.fn(),
          verbose: vi.fn(),
        },
        writable: true,
      });
    });

    it('deletes stale scopes children-first', async () => {
      const parentScope: Scope = {
        id: 'parent-scope',
        name: 'Parent',
        parentId: null,
        externalId: 'spc:pending-delete:site-123/folder-parent',
      };
      const childScope: Scope = {
        id: 'child-scope',
        name: 'Child',
        parentId: 'parent-scope',
        externalId: 'spc:pending-delete:site-123/folder-child',
      };
      listScopesByExternalIdPrefixMock.mockResolvedValue([parentScope, childScope]);

      await service.deleteStaleScopes(new Smeared('site-123', false), []);

      expect(listScopesByExternalIdPrefixMock).toHaveBeenCalledWith(
        expect.objectContaining({
          value: 'spc:pending-delete:site-123/',
        }),
      );
      expect(deleteScopeMock).toHaveBeenCalledTimes(2);
      expect(deleteScopeMock).toHaveBeenNthCalledWith(1, 'child-scope');
      expect(deleteScopeMock).toHaveBeenNthCalledWith(2, 'parent-scope');
    });

    it('logs warning and continues deleting remaining scopes when a deletion fails', async () => {
      const parentScope: Scope = {
        id: 'parent-scope',
        name: 'Parent',
        parentId: null,
        externalId: 'spc:pending-delete:site-123/folder-parent',
      };
      const childScope: Scope = {
        id: 'child-scope',
        name: 'Child',
        parentId: 'parent-scope',
        externalId: 'spc:pending-delete:site-123/folder-child',
      };
      listScopesByExternalIdPrefixMock.mockResolvedValue([parentScope, childScope]);
      deleteScopeMock
        .mockRejectedValueOnce(new Error('Delete failed'))
        .mockResolvedValue(undefined);

      await service.deleteStaleScopes(new Smeared('site-123', false), []);

      // biome-ignore lint/complexity/useLiteralKeys: Accessing private logger for testing
      expect(service['logger'].warn).toHaveBeenCalledWith(
        expect.objectContaining({
          msg: expect.stringContaining('Failed to delete stale scope child-scope'),
        }),
      );
      expect(deleteScopeMock).toHaveBeenCalledTimes(2);
      expect(deleteScopeMock).toHaveBeenNthCalledWith(2, 'parent-scope');
    });

    it('does nothing when no stale scopes are found', async () => {
      listScopesByExternalIdPrefixMock.mockResolvedValue([]);

      await service.deleteStaleScopes(new Smeared('site-123', false), []);

      expect(deleteScopeMock).not.toHaveBeenCalled();
    });

    it('logs a warning and skips cleanup when listing stale scopes fails', async () => {
      listScopesByExternalIdPrefixMock.mockRejectedValue(new Error('API unavailable'));

      await service.deleteStaleScopes(new Smeared('site-123', false), []);

      expect(deleteScopeMock).not.toHaveBeenCalled();
      // biome-ignore lint/complexity/useLiteralKeys: Accessing private logger for testing
      expect(service['logger'].warn).toHaveBeenCalledWith(
        expect.objectContaining({
          msg: expect.stringContaining('Failed to query stale scopes'),
        }),
      );
    });

    it('deletes a stale scope without moving files when it has no successor', async () => {
      const staleScope: Scope = {
        id: 'stale-scope',
        name: 'Folder',
        parentId: null,
        externalId: 'spc:pending-delete:site-123/unknown:folder-uuid',
      };
      listScopesByExternalIdPrefixMock.mockImplementation(async (prefix: Smeared) =>
        prefix.value.startsWith('spc:pending-delete:') ? [staleScope] : [],
      );
      deleteScopeMock.mockResolvedValue(emptyDeletion);

      await service.deleteStaleScopes(new Smeared('site-123', false), []);

      expect(listScopesByExternalIdPrefixMock).toHaveBeenCalledWith(
        expect.objectContaining({ value: 'spc:site-123/' }),
      );
      expect(findSuccessorMock).toHaveBeenCalledWith(staleScope, {});
      expect(getFilesByOwnerIdMock).not.toHaveBeenCalled();
      expect(moveFileMock).not.toHaveBeenCalled();
      expect(deleteScopeMock).toHaveBeenCalledWith('stale-scope');
    });

    it('moves leftover files to each scope successor before deleting, deepest first', async () => {
      const parentScope: Scope = {
        id: 'parent-scope',
        name: 'Parent',
        parentId: null,
        externalId: 'spc:pending-delete:site-123/folder:site-123/parent',
      };
      const childScope: Scope = {
        id: 'child-scope',
        name: 'Child',
        parentId: 'parent-scope',
        externalId: 'spc:pending-delete:site-123/folder:site-123/child',
      };
      const parentSuccessor: Scope = {
        id: 'parent-successor',
        name: 'Parent',
        parentId: null,
        externalId: 'spc:site-123/folder:site-123/parent',
      };
      const childSuccessor: Scope = {
        id: 'child-successor',
        name: 'Child',
        parentId: 'parent-successor',
        externalId: 'spc:site-123/folder:site-123/child',
      };
      const childFile = createUniqueFile('child-file', 'child-scope');
      const parentFile = createUniqueFile('parent-file', 'parent-scope');

      listScopesByExternalIdPrefixMock.mockImplementation(async (prefix: Smeared) => {
        if (prefix.value.startsWith('spc:pending-delete:')) {
          return [parentScope, childScope];
        }
        return [parentSuccessor, childSuccessor];
      });
      findSuccessorMock.mockImplementation((scope: Scope) =>
        scope.id === 'child-scope' ? childSuccessor : parentSuccessor,
      );
      getFilesByOwnerIdMock.mockImplementation(async (ownerId: string) => {
        if (ownerId === 'child-scope') {
          return [childFile];
        }
        if (ownerId === 'parent-scope') {
          return [parentFile];
        }
        return [];
      });
      deleteScopeMock.mockResolvedValue(emptyDeletion);

      await service.deleteStaleScopes(new Smeared('site-123', false), []);

      const activeScopes = findSuccessorMock.mock.calls[0]?.[1] as Record<string, Scope>;
      expect(activeScopes[parentSuccessor.externalId ?? '']).toBe(parentSuccessor);
      expect(activeScopes[childSuccessor.externalId ?? '']).toBe(childSuccessor);
      expect(moveFileMock).toHaveBeenNthCalledWith(1, 'child-file', 'child-successor');
      expect(moveFileMock).toHaveBeenNthCalledWith(2, 'parent-file', 'parent-successor');
      expect(deleteScopeMock).toHaveBeenNthCalledWith(1, 'child-scope');
      expect(deleteScopeMock).toHaveBeenNthCalledWith(2, 'parent-scope');
      expect(moveFileMock.mock.invocationCallOrder[0]).toBeLessThan(
        deleteScopeMock.mock.invocationCallOrder[0] ?? 0,
      );
    });

    it('keeps the stale scope when listing its files fails', async () => {
      const staleScope: Scope = {
        id: 'stale-scope',
        name: 'Folder',
        parentId: null,
        externalId: 'spc:pending-delete:site-123/folder:site-123/item',
      };
      const successor: Scope = {
        id: 'successor-scope',
        name: 'Folder',
        parentId: null,
        externalId: 'spc:site-123/folder:site-123/item',
      };
      listScopesByExternalIdPrefixMock.mockResolvedValue([staleScope]);
      findSuccessorMock.mockReturnValue(successor);
      getFilesByOwnerIdMock.mockRejectedValue(new Error('list failed'));

      await service.deleteStaleScopes(new Smeared('site-123', false), []);

      expect(moveFileMock).not.toHaveBeenCalled();
      expect(deleteScopeMock).not.toHaveBeenCalled();
      // biome-ignore lint/complexity/useLiteralKeys: Accessing private logger for testing
      expect(service['logger'].warn).toHaveBeenCalledWith(
        expect.objectContaining({
          msg: expect.stringContaining('Failed to list files in stale scope stale-scope'),
        }),
      );
    });

    it('moves the remaining leftover files when one move fails and keeps the stale scope', async () => {
      const staleScope: Scope = {
        id: 'stale-scope',
        name: 'Folder',
        parentId: null,
        externalId: 'spc:pending-delete:site-123/folder:site-123/item',
      };
      const successor: Scope = {
        id: 'successor-scope',
        name: 'Folder',
        parentId: null,
        externalId: 'spc:site-123/folder:site-123/item',
      };
      listScopesByExternalIdPrefixMock.mockResolvedValue([staleScope]);
      findSuccessorMock.mockReturnValue(successor);
      getFilesByOwnerIdMock.mockResolvedValue([
        createUniqueFile('file-1', 'stale-scope'),
        createUniqueFile('file-2', 'stale-scope'),
      ]);
      moveFileMock.mockRejectedValueOnce(new Error('move failed')).mockResolvedValue(undefined);

      await service.deleteStaleScopes(new Smeared('site-123', false), []);

      expect(moveFileMock).toHaveBeenNthCalledWith(1, 'file-1', 'successor-scope');
      expect(moveFileMock).toHaveBeenNthCalledWith(2, 'file-2', 'successor-scope');
      expect(deleteScopeMock).not.toHaveBeenCalled();
      // biome-ignore lint/complexity/useLiteralKeys: Accessing private logger for testing
      expect(service['logger'].warn).toHaveBeenCalledWith(
        expect.objectContaining({
          msg: expect.stringContaining('Failed to move file file-1'),
        }),
      );
    });
  });

  describe('resetRootScope', () => {
    let listChildrenScopesMock: Mock;
    let deleteScopeMock: Mock;
    let updateScopeExternalIdMock: Mock;

    beforeEach(async () => {
      listChildrenScopesMock = vi.fn().mockResolvedValue([]);
      deleteScopeMock = vi.fn().mockResolvedValue({
        successFolders: [{ id: 'child', name: 'child', path: '/child' }],
        failedFolders: [],
      });
      updateScopeExternalIdMock = vi.fn().mockResolvedValue({ id: 'root', externalId: null });

      const { unit } = await TestBed.solitary(ScopeManagementService)
        .mock<UniqueScopesService>(UniqueScopesService)
        .impl(() => ({
          listChildrenScopes: listChildrenScopesMock,
          deleteScope: deleteScopeMock,
          updateScopeExternalId: updateScopeExternalIdMock,
        }))
        .compile();

      service = unit;

      Object.defineProperty(service, 'logger', {
        value: {
          log: vi.fn(),
          error: vi.fn(),
          warn: vi.fn(),
          debug: vi.fn(),
          verbose: vi.fn(),
        },
        writable: true,
      });
    });

    describe('fixed mode', () => {
      it('clears externalId on root scope when there are no children', async () => {
        listChildrenScopesMock.mockResolvedValue([]);

        await service.resetRootScope('root-scope-id', 'fixed');

        expect(listChildrenScopesMock).toHaveBeenCalledWith('root-scope-id');
        expect(deleteScopeMock).not.toHaveBeenCalled();
        expect(updateScopeExternalIdMock).toHaveBeenCalledWith('root-scope-id', null);
      });

      it('deletes child scopes recursively then clears externalId', async () => {
        const children: Scope[] = [
          { id: 'child-1', name: 'Child1', parentId: 'root-scope-id', externalId: 'spc:folder:1' },
          { id: 'child-2', name: 'Child2', parentId: 'root-scope-id', externalId: 'spc:folder:2' },
        ];
        listChildrenScopesMock.mockResolvedValue(children);

        await service.resetRootScope('root-scope-id', 'fixed');

        expect(deleteScopeMock).toHaveBeenCalledTimes(2);
        expect(deleteScopeMock).toHaveBeenCalledWith('child-1', { recursive: true });
        expect(deleteScopeMock).toHaveBeenCalledWith('child-2', { recursive: true });
        expect(updateScopeExternalIdMock).toHaveBeenCalledWith('root-scope-id', null);
      });

      it('aborts and does not clear externalId when a child deletion throws', async () => {
        const children: Scope[] = [
          { id: 'child-1', name: 'Child1', parentId: 'root-scope-id', externalId: null },
          { id: 'child-2', name: 'Child2', parentId: 'root-scope-id', externalId: null },
        ];
        listChildrenScopesMock.mockResolvedValue(children);
        deleteScopeMock.mockRejectedValueOnce(new Error('Delete failed'));

        await expect(service.resetRootScope('root-scope-id', 'fixed')).rejects.toThrow(
          'Delete failed',
        );

        expect(deleteScopeMock).toHaveBeenCalledTimes(1);
        expect(updateScopeExternalIdMock).not.toHaveBeenCalled();
        // biome-ignore lint/complexity/useLiteralKeys: Accessing private logger for testing
        expect(service['logger'].error).toHaveBeenCalledWith(
          expect.objectContaining({
            msg: expect.stringContaining('Failed to reset root scope'),
          }),
        );
      });

      it('aborts and does not clear externalId on partial deletion failure', async () => {
        const children: Scope[] = [
          { id: 'child-1', name: 'Child1', parentId: 'root-scope-id', externalId: null },
        ];
        listChildrenScopesMock.mockResolvedValue(children);
        deleteScopeMock.mockResolvedValue({
          successFolders: [{ id: 'sub-1', name: 'Sub1', path: '/Sub1' }],
          failedFolders: [{ id: 'sub-2', name: 'Sub2', path: '/Sub2', failReason: 'locked' }],
        });

        await expect(service.resetRootScope('root-scope-id', 'fixed')).rejects.toThrow(
          'Failed to fully delete child scope child-1',
        );

        expect(updateScopeExternalIdMock).not.toHaveBeenCalled();
        // biome-ignore lint/complexity/useLiteralKeys: Accessing private logger for testing
        expect(service['logger'].error).toHaveBeenCalledWith(
          expect.objectContaining({
            msg: expect.stringContaining('Failed to reset root scope'),
          }),
        );
      });

      it('throws and does nothing when listChildrenScopes fails', async () => {
        listChildrenScopesMock.mockRejectedValue(new Error('API unavailable'));

        await expect(service.resetRootScope('root-scope-id', 'fixed')).rejects.toThrow(
          'API unavailable',
        );

        expect(deleteScopeMock).not.toHaveBeenCalled();
        expect(updateScopeExternalIdMock).not.toHaveBeenCalled();
        // biome-ignore lint/complexity/useLiteralKeys: Accessing private logger for testing
        expect(service['logger'].error).toHaveBeenCalledWith(
          expect.objectContaining({
            msg: expect.stringContaining('Failed to reset root scope'),
          }),
        );
      });

      it('throws when clearing externalId fails after children were already deleted', async () => {
        const children: Scope[] = [
          { id: 'child-1', name: 'Child1', parentId: 'root-scope-id', externalId: null },
        ];
        listChildrenScopesMock.mockResolvedValue(children);
        updateScopeExternalIdMock.mockRejectedValue(new Error('externalId update failed'));

        await expect(service.resetRootScope('root-scope-id', 'fixed')).rejects.toThrow(
          'externalId update failed',
        );

        expect(deleteScopeMock).toHaveBeenCalledTimes(1);
        expect(deleteScopeMock).toHaveBeenCalledWith('child-1', { recursive: true });
        // biome-ignore lint/complexity/useLiteralKeys: Accessing private logger for testing
        expect(service['logger'].error).toHaveBeenCalledWith(
          expect.objectContaining({
            msg: expect.stringContaining('Failed to reset root scope'),
          }),
        );
      });

      it('logs failed folders before aborting on partial deletion failure', async () => {
        const children: Scope[] = [
          { id: 'child-1', name: 'Child1', parentId: 'root-scope-id', externalId: null },
        ];
        listChildrenScopesMock.mockResolvedValue(children);
        deleteScopeMock.mockResolvedValue({
          successFolders: [],
          failedFolders: [
            { id: 'sub-1', name: 'Sub1', path: '/Sub1', failReason: 'locked' },
            { id: 'sub-2', name: 'Sub2', path: '/Sub2', failReason: 'in use' },
          ],
        });

        await expect(service.resetRootScope('root-scope-id', 'fixed')).rejects.toThrow();

        // biome-ignore lint/complexity/useLiteralKeys: Accessing private logger for testing
        expect(service['logger'].warn).toHaveBeenCalledWith(
          expect.objectContaining({
            msg: expect.stringContaining('Partial deletion failure for child scope child-1'),
            failedFolders: expect.arrayContaining([
              expect.objectContaining({ id: 'sub-1', reason: 'locked' }),
              expect.objectContaining({ id: 'sub-2', reason: 'in use' }),
            ]),
          }),
        );
      });

      it('does not delete the root scope itself', async () => {
        const children: Scope[] = [
          { id: 'child-1', name: 'Child1', parentId: 'root-scope-id', externalId: null },
        ];
        listChildrenScopesMock.mockResolvedValue(children);

        await service.resetRootScope('root-scope-id', 'fixed');

        expect(deleteScopeMock).toHaveBeenCalledTimes(1);
        expect(deleteScopeMock).toHaveBeenCalledWith('child-1', { recursive: true });
        expect(deleteScopeMock).not.toHaveBeenCalledWith('root-scope-id', expect.anything());
      });
    });

    describe('auto mode', () => {
      it('deletes the root scope after children and never clears externalId', async () => {
        const children: Scope[] = [
          { id: 'child-1', name: 'Child1', parentId: 'root-scope-id', externalId: 'spc:folder:1' },
        ];
        listChildrenScopesMock.mockResolvedValue(children);

        await service.resetRootScope('root-scope-id', 'auto');

        expect(deleteScopeMock).toHaveBeenCalledWith('child-1', { recursive: true });
        expect(deleteScopeMock).toHaveBeenCalledWith('root-scope-id', { recursive: true });
        expect(updateScopeExternalIdMock).not.toHaveBeenCalled();
      });

      it('deletes the root scope when there are no children', async () => {
        listChildrenScopesMock.mockResolvedValue([]);

        await service.resetRootScope('root-scope-id', 'auto');

        expect(deleteScopeMock).toHaveBeenCalledTimes(1);
        expect(deleteScopeMock).toHaveBeenCalledWith('root-scope-id', { recursive: true });
        expect(updateScopeExternalIdMock).not.toHaveBeenCalled();
      });

      it('does not clear externalId when root deletion fails — keeps the scope discoverable on retry', async () => {
        const children: Scope[] = [
          { id: 'child-1', name: 'Child1', parentId: 'root-scope-id', externalId: null },
        ];
        listChildrenScopesMock.mockResolvedValue(children);
        deleteScopeMock.mockImplementation(async (id: string) => {
          if (id === 'root-scope-id') {
            throw new Error('root delete failed');
          }
          return {
            successFolders: [{ id: 'child', name: 'child', path: '/child' }],
            failedFolders: [],
          };
        });

        await expect(service.resetRootScope('root-scope-id', 'auto')).rejects.toThrow(
          'root delete failed',
        );

        expect(updateScopeExternalIdMock).not.toHaveBeenCalled();
      });

      it('aborts before root deletion when a child deletion throws', async () => {
        const children: Scope[] = [
          { id: 'child-1', name: 'Child1', parentId: 'root-scope-id', externalId: null },
        ];
        listChildrenScopesMock.mockResolvedValue(children);
        deleteScopeMock.mockRejectedValueOnce(new Error('Delete failed'));

        await expect(service.resetRootScope('root-scope-id', 'auto')).rejects.toThrow(
          'Delete failed',
        );

        expect(deleteScopeMock).toHaveBeenCalledTimes(1);
        expect(deleteScopeMock).not.toHaveBeenCalledWith('root-scope-id', expect.anything());
        expect(updateScopeExternalIdMock).not.toHaveBeenCalled();
      });
    });
  });
});
