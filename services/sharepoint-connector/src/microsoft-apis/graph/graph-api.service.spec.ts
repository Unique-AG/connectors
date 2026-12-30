import { ConfigService } from '@nestjs/config';
import { TestBed } from '@suites/unit';
import { beforeEach, describe, expect, it, type Mock, vi } from 'vitest';
import { Smeared } from '../../utils/smeared';
import { FileFilterService } from './file-filter.service';
import { GraphApiService } from './graph-api.service';
import { GraphClientFactory } from './graph-client.factory';
import type { DriveItem, ListColumn, ListItem } from './types/sharepoint.types';

describe('GraphApiService', () => {
  let service: GraphApiService;
  let mockGraphClient: {
    api: Mock;
  };
  let mockFileFilterService: Partial<FileFilterService>;
  let maxFilesToScanConfig: number | undefined;

  const mockDrive = { id: 'drive-1', name: 'Documents' };

  beforeEach(async () => {
    mockGraphClient = {
      api: vi.fn(),
    };
    maxFilesToScanConfig = undefined;

    const mockChain = {
      get: vi.fn(),
      select: vi.fn(),
      expand: vi.fn(),
      top: vi.fn(),
      getStream: vi.fn(),
    };

    mockChain.select.mockReturnValue(mockChain);
    mockChain.expand.mockReturnValue(mockChain);
    mockChain.top.mockReturnValue(mockChain);
    mockGraphClient.api.mockReturnValue(mockChain);

    // Mock get() calls based on the API endpoint
    mockChain.get.mockImplementation((path?: string) => {
      if (path?.includes('/lists')) {
        // Return empty lists for getListsForSite
        return Promise.resolve({ value: [] });
      }
      if (path?.includes('/drives/')) {
        // Return mock drive for getDrivesForSite
        return Promise.resolve({ value: [mockDrive] });
      }
      if (path?.includes('/sites/') && path?.includes('/webUrl')) {
        // Return site web URL
        return Promise.resolve({ webUrl: 'https://contoso.sharepoint.com/sites/test' });
      }
      // Default: return empty result to terminate pagination
      return Promise.resolve({ value: [] });
    });

    mockFileFilterService = {
      isFileValidForIngestion: vi
        .fn()
        .mockReturnValue(true) as unknown as FileFilterService['isFileValidForIngestion'],
      isListItemValidForIngestion: vi
        .fn()
        .mockReturnValue(true) as unknown as FileFilterService['isListItemValidForIngestion'],
    };

    const { unit } = await TestBed.solitary(GraphApiService)
      .mock(GraphClientFactory)
      .impl(() => ({
        createClient: () => mockGraphClient,
      }))
      .mock(ConfigService)
      .impl(() => ({
        get: vi.fn((key: string) => {
          if (key === 'sharepoint.graphApiRateLimitPerMinuteThousands') {
            return 10;
          }
          if (key === 'processing.maxFilesToScan') {
            return maxFilesToScanConfig;
          }
          return undefined;
        }),
      }))
      .mock(FileFilterService)
      .impl(() => mockFileFilterService)
      .compile();

    service = unit;

    // Mock the rate limiter to avoid async issues
    // biome-ignore lint/suspicious/noExplicitAny: Mock private method for testing
    (service as any).makeRateLimitedRequest = vi.fn().mockImplementation(
      // biome-ignore lint/suspicious/noExplicitAny: Generic promise type for mocking
      async (requestFn: () => Promise<any>) => {
        return requestFn();
      },
    );
  });

  // biome-ignore lint/suspicious/noExplicitAny: Access private logger
  const getLogger = () => (service as any).logger;

  describe('getListColumns', () => {
    it('successfully fetches list columns', async () => {
      const mockColumns: ListColumn[] = [
        { id: '1', name: 'Title', displayName: 'Title' },
        { id: '2', name: 'Created', displayName: 'Created' },
      ];

      // biome-ignore lint/suspicious/noExplicitAny: Mock private method for testing
      (service as any).paginateGraphApiRequest = vi.fn().mockResolvedValue(mockColumns);

      const result = await service.getListColumns(new Smeared('site-1', false), 'list-1');

      expect(result).toEqual(mockColumns);
      // biome-ignore lint/suspicious/noExplicitAny: Check private method call
      expect((service as any).paginateGraphApiRequest).toHaveBeenCalledWith(
        '/sites/site-1/lists/list-1/columns',
        expect.any(Function),
      );
    });

    it('throws error when fetching columns fails', async () => {
      // biome-ignore lint/suspicious/noExplicitAny: Mock private method for testing
      (service as any).paginateGraphApiRequest = vi.fn().mockRejectedValue(new Error('API Error'));

      await expect(service.getListColumns(new Smeared('site-1', false), 'list-1')).rejects.toThrow(
        'API Error',
      );
    });
  });

  describe('getDriveColumns', () => {
    it('fetches columns for a drive list', async () => {
      const mockColumns: ListColumn[] = [
        { id: '1', name: 'Title', displayName: 'Title' },
        { id: '2', name: 'FinanceGPTKnowledge', displayName: 'Finance GPT Knowledge' },
      ];

      // biome-ignore lint/suspicious/noExplicitAny: Mock private method for testing
      (service as any).paginateGraphApiRequest = vi.fn().mockResolvedValue(mockColumns);

      const result = await service.getDriveColumns('drive-1');

      expect(result).toEqual(mockColumns);
      // biome-ignore lint/suspicious/noExplicitAny: Check private method call
      expect((service as any).paginateGraphApiRequest).toHaveBeenCalledWith(
        '/drives/drive-1/list/columns',
        expect.any(Function),
      );
    });

    it('throws error when fetching drive columns fails', async () => {
      // biome-ignore lint/suspicious/noExplicitAny: Mock private method for testing
      (service as any).paginateGraphApiRequest = vi.fn().mockRejectedValue(new Error('API Error'));

      await expect(service.getDriveColumns('drive-1')).rejects.toThrow('API Error');
    });
  });

  describe('getAllFilesForSite', () => {
    it('skips drive when sync column is not present', async () => {
      // biome-ignore lint/suspicious/noExplicitAny: Mock private method for testing
      (service as any).getDrivesForSite = vi.fn().mockResolvedValue([mockDrive]);
      vi.spyOn(service, 'getDriveColumns').mockResolvedValue([
        { id: '1', name: 'Title', displayName: 'Title' },
      ]);
      // biome-ignore lint/suspicious/noExplicitAny: Mock private method for testing
      (service as any).recursivelyFetchDriveItems = vi.fn();
      // biome-ignore lint/suspicious/noExplicitAny: Check private method call
      const recursiveSpy = (service as any).recursivelyFetchDriveItems;
      const logSpy = vi.spyOn(getLogger(), 'log');
      const warnSpy = vi.spyOn(getLogger(), 'warn');

      const result = await service.getAllFilesForSite(
        new Smeared('site-1', false),
        'FinanceGPTKnowledge',
      );

      expect(result.items).toHaveLength(0);
      expect(result.directories).toHaveLength(0);
      expect(recursiveSpy).not.toHaveBeenCalled();
      expect(logSpy).toHaveBeenCalledWith(
        expect.stringContaining('does not have sync column "FinanceGPTKnowledge", skipping'),
      );
      expect(warnSpy).not.toHaveBeenCalledWith(
        expect.stringContaining('does not have sync column'),
      );
    });

    it('scans drive when sync column matches by internal name', async () => {
      // biome-ignore lint/suspicious/noExplicitAny: Mock private method for testing
      (service as any).getDrivesForSite = vi.fn().mockResolvedValue([mockDrive]);
      vi.spyOn(service, 'getDriveColumns').mockResolvedValue([
        { id: '1', name: 'Title', displayName: 'Title' },
        { id: '2', name: 'FinanceGPTKnowledge', displayName: 'Finance GPT Knowledge' },
      ]);
      // biome-ignore lint/suspicious/noExplicitAny: Mock private method for testing
      (service as any).recursivelyFetchDriveItems = vi.fn().mockResolvedValue({
        items: [],
        directories: [],
      });

      await service.getAllFilesForSite(new Smeared('site-1', false), 'FinanceGPTKnowledge');

      // biome-ignore lint/suspicious/noExplicitAny: Check private method call
      expect((service as any).recursivelyFetchDriveItems).toHaveBeenCalledWith(
        'drive-1',
        'root',
        new Smeared('site-1', false),
        'Documents',
        'FinanceGPTKnowledge',
        { filesScanned: 0, itemsVisited: 0, maxFiles: undefined },
      );
    });

    it('resolves display name to internal API name when scanning drive', async () => {
      // biome-ignore lint/suspicious/noExplicitAny: Mock private method for testing
      (service as any).getDrivesForSite = vi.fn().mockResolvedValue([mockDrive]);
      vi.spyOn(service, 'getDriveColumns').mockResolvedValue([
        { id: '1', name: 'Title', displayName: 'Title' },
        { id: '2', name: 'InternalSyncName', displayName: 'My Sync Column' },
      ]);
      // biome-ignore lint/suspicious/noExplicitAny: Mock private method for testing
      (service as any).recursivelyFetchDriveItems = vi.fn().mockResolvedValue({
        items: [],
        directories: [],
      });

      await service.getAllFilesForSite(new Smeared('site-1', false), 'My Sync Column');

      // biome-ignore lint/suspicious/noExplicitAny: Check private method call
      expect((service as any).recursivelyFetchDriveItems).toHaveBeenCalledWith(
        'drive-1',
        'root',
        new Smeared('site-1', false),
        'Documents',
        'InternalSyncName',
        { filesScanned: 0, itemsVisited: 0, maxFiles: undefined },
      );
    });

    it('propagates error when getDriveColumns throws', async () => {
      // biome-ignore lint/suspicious/noExplicitAny: Mock private method for testing
      (service as any).getDrivesForSite = vi.fn().mockResolvedValue([mockDrive]);
      vi.spyOn(service, 'getDriveColumns').mockRejectedValue(new Error('API Error'));

      await expect(
        service.getAllFilesForSite(new Smeared('site-1', false), 'FinanceGPTKnowledge'),
      ).rejects.toThrow('API Error');
    });

    it('prioritizes display name match over internal name match', async () => {
      // biome-ignore lint/suspicious/noExplicitAny: Mock private method for testing
      (service as any).getDrivesForSite = vi.fn().mockResolvedValue([mockDrive]);
      vi.spyOn(service, 'getDriveColumns').mockResolvedValue([
        { id: '1', name: 'SyncFlag', displayName: 'SyncFlag' },
        { id: '2', name: 'OtherInternalName', displayName: 'SyncFlag' },
      ]);
      // biome-ignore lint/suspicious/noExplicitAny: Mock private method for testing
      (service as any).recursivelyFetchDriveItems = vi.fn().mockResolvedValue({
        items: [],
        directories: [],
      });

      await service.getAllFilesForSite(new Smeared('site-1', false), 'SyncFlag');

      // Display name match (col id:1) is preferred, its internal name is also 'SyncFlag'
      // biome-ignore lint/suspicious/noExplicitAny: Check private method call
      expect((service as any).recursivelyFetchDriveItems).toHaveBeenCalledWith(
        'drive-1',
        'root',
        new Smeared('site-1', false),
        'Documents',
        'SyncFlag',
        { filesScanned: 0, itemsVisited: 0, maxFiles: undefined },
      );
    });
  });

  describe('folder listing', () => {
    const rootUrl = '/drives/drive-1/items/root/children';
    const childrenUrl = (folderId: string) => `/drives/drive-1/items/${folderId}/children`;
    const folder = (id: string) => ({ id, name: id, folder: {} });
    const file = (id: string) => ({ id, name: `${id}.pdf`, file: {} });

    // A URL without a listed response fails, as Graph API does for a failed request.
    const mockGraphResponses = (listings: Record<string, unknown>) => {
      const responses: Record<string, unknown> = {
        '/sites/site-1/drives': { value: [mockDrive] },
        '/drives/drive-1/list/columns': { value: [{ name: 'SyncFlag', displayName: 'SyncFlag' }] },
        ...listings,
      };
      mockGraphClient.api.mockImplementation((url: string) => {
        const request = {
          select: vi.fn().mockReturnThis(),
          expand: vi.fn().mockReturnThis(),
          top: vi.fn().mockReturnThis(),
          get: async () => {
            if (!(url in responses)) {
              throw new Error(`Listing failed: ${url}`);
            }
            return responses[url];
          },
        };
        return request;
      });
    };

    const scanSite = () => service.getAllFilesForSite(new Smeared('site-1', false), 'SyncFlag');

    it('returns the files of all pages and folders, and the folders that hold files', async () => {
      const inPath = <T extends object>(path: string, driveItem: T) => ({
        ...driveItem,
        parentReference: { path: `/drives/drive-1/root:${path}` },
      });
      const reports = inPath('', folder('reports'));
      const archive = inPath('/reports', folder('archive'));
      const empty = inPath('', folder('empty'));
      const rootFile = inPath('', file('root-file'));
      const reportFile = inPath('/reports', file('report-file'));
      const archiveFile = inPath('/reports/archive', file('archive-file'));
      const secondPageFile = inPath('', file('second-page-file'));
      mockGraphResponses({
        [rootUrl]: { value: [reports, rootFile], '@odata.nextLink': 'next-page' },
        'next-page': { value: [empty, secondPageFile] },
        [childrenUrl('reports')]: { value: [archive, reportFile] },
        [childrenUrl('archive')]: { value: [archiveFile] },
        [childrenUrl('empty')]: { value: [] },
      });

      const result = await scanSite();

      const scanned = {
        siteId: new Smeared('site-1', false),
        driveId: 'drive-1',
        driveName: 'Documents',
      };
      const expectedFile = (item: { name: string }, folderPath: string) => ({
        ...scanned,
        itemType: 'driveItem',
        item,
        folderPath,
        fileName: item.name,
      });
      const expectedDirectory = (item: { name: string }, folderPath: string) => ({
        ...scanned,
        itemType: 'directory',
        item,
        folderPath,
        fileName: item.name,
      });
      expect(result).toEqual({
        items: [
          expectedFile(archiveFile, '/reports/archive'),
          expectedFile(reportFile, '/reports'),
          expectedFile(rootFile, '/'),
          expectedFile(secondPageFile, '/'),
        ],
        directories: [expectedDirectory(reports, '/'), expectedDirectory(archive, '/reports')],
      });
    });

    it('accepts an empty folder', async () => {
      mockGraphResponses({ [rootUrl]: { value: [] } });

      await expect(scanSite()).resolves.toEqual({ items: [], directories: [] });
    });

    it.each([
      { response: 'a page that is not JSON', body: '<html>Sign in</html>' },
      { response: 'no content', body: undefined },
      { response: 'an object without "value"', body: {} },
    ])('rejects when a listing returns $response', async ({ body }) => {
      mockGraphResponses({ [rootUrl]: body });

      await expect(scanSite()).rejects.toThrow('Graph API response has no "value" array');
    });

    it('rejects when the root listing fails', async () => {
      mockGraphResponses({});

      await expect(scanSite()).rejects.toThrow(`Listing failed: ${rootUrl}`);
    });

    it('rejects when a nested folder fails although its siblings succeed', async () => {
      mockGraphResponses({
        [rootUrl]: { value: [folder('before'), folder('parent'), folder('after')] },
        [childrenUrl('before')]: { value: [file('file-1')] },
        [childrenUrl('parent')]: { value: [folder('broken')] },
        [childrenUrl('after')]: { value: [file('file-2')] },
      });

      await expect(scanSite()).rejects.toThrow(`Listing failed: ${childrenUrl('broken')}`);
    });

    it('rejects when a later page of a listing fails', async () => {
      mockGraphResponses({
        [rootUrl]: { value: [file('file-1')], '@odata.nextLink': 'next-page' },
      });

      await expect(scanSite()).rejects.toThrow('Listing failed: next-page');
    });

    it('logs the failure once, for the folder that failed', async () => {
      mockGraphResponses({
        [rootUrl]: { value: [folder('parent')] },
        [childrenUrl('parent')]: { value: [folder('broken')] },
      });
      const errorSpy = vi.spyOn(getLogger(), 'error');

      await expect(scanSite()).rejects.toThrow();

      expect(errorSpy).toHaveBeenCalledExactlyOnceWith(
        expect.objectContaining({ driveId: 'drive-1', itemId: 'broken' }),
      );
    });
  });

  describe('scan progress logging', () => {
    const createDriveFile = (index: number): DriveItem =>
      ({
        id: `file-${index}`,
        name: `file-${index}.pdf`,
        size: 100,
        webUrl: `https://example.com/file-${index}.pdf`,
        lastModifiedDateTime: '2024-01-01T00:00:00Z',
        createdDateTime: '2024-01-01T00:00:00Z',
        file: { mimeType: 'application/pdf' },
        listItem: { fields: {} },
        parentReference: { path: '/drives/drive-1/root:' },
      }) as DriveItem;

    const runScan = async (items: DriveItem[]) => {
      // biome-ignore lint/suspicious/noExplicitAny: Mock private method for testing
      (service as any).fetchAllDriveItemsInDrive = vi.fn().mockResolvedValue(items);
      const logSpy = vi.spyOn(getLogger(), 'log');

      // biome-ignore lint/suspicious/noExplicitAny: Test private scan method
      await (service as any).recursivelyFetchDriveItems(
        'drive-1',
        'root',
        new Smeared('site-1', false),
        'Documents',
        'FinanceGPTKnowledge',
        { filesScanned: 0, itemsVisited: 0, maxFiles: undefined },
      );

      return logSpy.mock.calls
        .map((call) => call[0])
        .filter((message): message is string => typeof message === 'string')
        .filter((message) => message.includes('items visited'));
    };

    it('logs progress every 100 visited items including skipped files', async () => {
      mockFileFilterService.isFileValidForIngestion = vi
        .fn()
        .mockReturnValue(false) as unknown as FileFilterService['isFileValidForIngestion'];

      const progressLogs = await runScan(Array.from({ length: 250 }, (_, i) => createDriveFile(i)));

      expect(progressLogs).toHaveLength(2);
      expect(progressLogs[0]).toContain('100 items visited, 0 files found so far for site');
      expect(progressLogs[1]).toContain('200 items visited, 0 files found so far for site');
    });

    it('does not log progress when visited items are below the interval', async () => {
      mockFileFilterService.isFileValidForIngestion = vi
        .fn()
        .mockReturnValue(false) as unknown as FileFilterService['isFileValidForIngestion'];

      const progressLogs = await runScan(Array.from({ length: 50 }, (_, i) => createDriveFile(i)));

      expect(progressLogs).toHaveLength(0);
    });

    it('includes found files in the progress log', async () => {
      mockFileFilterService.isFileValidForIngestion = vi
        .fn()
        .mockImplementation(
          (item: DriveItem) => item.name === 'file-0.pdf',
        ) as unknown as FileFilterService['isFileValidForIngestion'];

      const progressLogs = await runScan(Array.from({ length: 101 }, (_, i) => createDriveFile(i)));

      expect(progressLogs).toHaveLength(1);
      expect(progressLogs[0]).toContain('100 items visited, 1 files found so far for site');
    });
  });

  describe('getAspxPagesForSite', () => {
    it('skips SitePages when sync column is not present', async () => {
      const lists = [
        {
          id: 'sitepages-list',
          name: 'SitePages',
          displayName: 'Site Pages',
          columns: [{ id: '1', name: 'Title', displayName: 'Title' }],
        },
      ];
      const getAspxListItemsSpy = vi.spyOn(service, 'getAspxListItems');
      const logSpy = vi.spyOn(getLogger(), 'log');
      const warnSpy = vi.spyOn(getLogger(), 'warn');

      const result = await service.getAspxPagesForSite(
        new Smeared('site-1', false),
        'FinanceGPTKnowledge',
        lists,
      );

      expect(result).toHaveLength(0);
      expect(getAspxListItemsSpy).not.toHaveBeenCalled();
      expect(logSpy).toHaveBeenCalledWith(
        expect.stringContaining('does not have sync column "FinanceGPTKnowledge", skipping'),
      );
      expect(warnSpy).not.toHaveBeenCalledWith(
        expect.stringContaining('does not have sync column'),
      );
    });

    it('scans SitePages when sync column is present', async () => {
      const lists = [
        {
          id: 'sitepages-list',
          name: 'SitePages',
          displayName: 'Site Pages',
          columns: [
            { id: '1', name: 'Title', displayName: 'Title' },
            { id: '2', name: 'FinanceGPTKnowledge', displayName: 'Finance GPT Knowledge' },
          ],
        },
      ];
      vi.spyOn(service, 'getAspxListItems').mockResolvedValue([]);

      await service.getAspxPagesForSite(new Smeared('site-1', false), 'FinanceGPTKnowledge', lists);

      expect(service.getAspxListItems).toHaveBeenCalledWith(
        new Smeared('site-1', false),
        'sitepages-list',
        'FinanceGPTKnowledge',
        undefined,
      );
    });

    it('resolves display name to internal API name for SitePages', async () => {
      const lists = [
        {
          id: 'sitepages-list',
          name: 'SitePages',
          displayName: 'Site Pages',
          columns: [
            { id: '1', name: 'Title', displayName: 'Title' },
            { id: '2', name: 'InternalSyncName', displayName: 'My Sync Column' },
          ],
        },
      ];
      vi.spyOn(service, 'getAspxListItems').mockResolvedValue([]);

      await service.getAspxPagesForSite(new Smeared('site-1', false), 'My Sync Column', lists);

      expect(service.getAspxListItems).toHaveBeenCalledWith(
        new Smeared('site-1', false),
        'sitepages-list',
        'InternalSyncName',
        undefined,
      );
    });

    it('propagates error when getAspxListItems throws', async () => {
      const lists = [
        {
          id: 'sitepages-list',
          name: 'SitePages',
          displayName: 'Site Pages',
          columns: [
            { id: '1', name: 'Title', displayName: 'Title' },
            { id: '2', name: 'FinanceGPTKnowledge', displayName: 'Finance GPT Knowledge' },
          ],
        },
      ];
      vi.spyOn(service, 'getAspxListItems').mockRejectedValue(new Error('ASPX fetch failed'));

      await expect(
        service.getAspxPagesForSite(new Smeared('site-1', false), 'FinanceGPTKnowledge', lists),
      ).rejects.toThrow('ASPX fetch failed');
    });
  });

  describe('getAspxListItems', () => {
    it('limits site pages by maxFilesToScan', async () => {
      const firstItem = {
        id: 'item-1',
        fields: {
          FileLeafRef: 'page1.aspx',
          Title: 'Page 1',
        },
        webUrl: '/sites/site-1/sitepages/page1.aspx',
        lastModifiedDateTime: '2024-01-01T00:00:00Z',
        createdDateTime: '2024-01-01T00:00:00Z',
      };
      const secondItem = {
        id: 'item-2',
        fields: {
          FileLeafRef: 'page2.aspx',
          Title: 'Page 2',
        },
        webUrl: '/sites/site-1/sitepages/page2.aspx',
        lastModifiedDateTime: '2024-01-02T00:00:00Z',
        createdDateTime: '2024-01-02T00:00:00Z',
      };

      vi.spyOn(service, 'getListItems').mockResolvedValue([
        firstItem,
        secondItem,
      ] as unknown as ListItem[]);
      maxFilesToScanConfig = 1;

      const result = await service.getAspxListItems(
        new Smeared('site-1', false),
        'list-1',
        'FinanceGPTKnowledge',
        maxFilesToScanConfig,
      );

      expect(result).toHaveLength(1);
      expect(result[0]?.fileName).toBe('Page 1');
      expect(service.getListItems).toHaveBeenCalled();
    });
  });

  describe('getSiteInfo', () => {
    it('extracts site name and managed path from a /sites/ URL', async () => {
      vi.spyOn(service, 'getSiteWebUrl').mockResolvedValue(
        'https://contoso.sharepoint.com/sites/WealthManagement',
      );

      const result = await service.getSiteInfo(new Smeared('site-1', false));

      expect(result.siteName.value).toBe('WealthManagement');
      expect(result.managedPath).toBe('sites');
    });

    it('extracts site name and managed path from a /teams/ URL', async () => {
      vi.spyOn(service, 'getSiteWebUrl').mockResolvedValue(
        'https://contoso.sharepoint.com/teams/Engineering',
      );

      const result = await service.getSiteInfo(new Smeared('site-1', false));

      expect(result.siteName.value).toBe('Engineering');
      expect(result.managedPath).toBe('teams');
    });

    it('extracts full path for a subsite URL', async () => {
      vi.spyOn(service, 'getSiteWebUrl').mockResolvedValue(
        'https://contoso.sharepoint.com/sites/WealthManagement/WMSub1',
      );

      const result = await service.getSiteInfo(new Smeared('site-1', false));

      expect(result.siteName.value).toBe('WealthManagement/WMSub1');
    });

    it('extracts full path for a deeply nested subsite URL', async () => {
      vi.spyOn(service, 'getSiteWebUrl').mockResolvedValue(
        'https://contoso.sharepoint.com/sites/WealthManagement/WMSub1/Nested',
      );

      const result = await service.getSiteInfo(new Smeared('site-1', false));

      expect(result.siteName.value).toBe('WealthManagement/WMSub1/Nested');
    });

    it('decodes URL-encoded site names', async () => {
      vi.spyOn(service, 'getSiteWebUrl').mockResolvedValue(
        'https://contoso.sharepoint.com/sites/Wealth%20Management',
      );

      const result = await service.getSiteInfo(new Smeared('site-1', false));

      expect(result.siteName.value).toBe('Wealth Management');
    });
  });

  describe('getSubsites', () => {
    it('fetches subsites for a given site', async () => {
      const mockSubsites = [
        {
          id: 'subsite-1',
          name: 'SubA',
          displayName: 'Sub Site A',
          webUrl: 'https://contoso.sharepoint.com/sites/Parent/SubA',
        },
        {
          id: 'subsite-2',
          name: 'SubB',
          displayName: 'Sub Site B',
          webUrl: 'https://contoso.sharepoint.com/sites/Parent/SubB',
        },
      ];

      // biome-ignore lint/suspicious/noExplicitAny: Mock private method for testing
      (service as any).paginateGraphApiRequest = vi.fn().mockResolvedValue(mockSubsites);

      const result = await service.getSubsites(new Smeared('site-1', false));

      expect(result).toEqual(mockSubsites);
      // biome-ignore lint/suspicious/noExplicitAny: Check private method call
      expect((service as any).paginateGraphApiRequest).toHaveBeenCalledWith(
        '/sites/site-1/sites',
        expect.any(Function),
      );
    });

    it('throws error when fetching subsites fails', async () => {
      // biome-ignore lint/suspicious/noExplicitAny: Mock private method for testing
      (service as any).paginateGraphApiRequest = vi.fn().mockRejectedValue(new Error('API Error'));

      await expect(service.getSubsites(new Smeared('site-1', false))).rejects.toThrow('API Error');
    });
  });

  describe('getSitePageContent', () => {
    it('retrieves page content with canvas and wiki content', async () => {
      const mockChain = mockGraphClient.api();
      mockChain.get.mockResolvedValue({
        fields: {
          CanvasContent1: '<div>Modern content</div>',
          WikiField: '<div>Legacy content</div>',
          Title: 'Test Page',
        },
      });

      const result = await service.getAspxPageContent(
        new Smeared('site-1', false),
        'list-1',
        'item-1',
      );

      expect(result).toEqual({
        canvasContent: '<div>Modern content</div>',
        wikiField: '<div>Legacy content</div>',
        title: 'Test Page',
      });
      expect(mockGraphClient.api).toHaveBeenCalledWith('/sites/site-1/lists/list-1/items/item-1');
      expect(mockChain.expand).toHaveBeenCalledWith(
        'fields($select=CanvasContent1,WikiField,Title)',
      );
    });

    it('handles missing CanvasContent1 field', async () => {
      const mockChain = mockGraphClient.api();
      mockChain.get.mockResolvedValue({
        fields: {
          WikiField: '<div>Legacy content</div>',
          Title: 'Test Page',
        },
      });

      const result = await service.getAspxPageContent(
        new Smeared('site-1', false),
        'list-1',
        'item-1',
      );

      expect(result).toEqual({
        canvasContent: undefined,
        wikiField: '<div>Legacy content</div>',
        title: 'Test Page',
      });
    });

    it('handles missing WikiField field', async () => {
      const mockChain = mockGraphClient.api();
      mockChain.get.mockResolvedValue({
        fields: {
          CanvasContent1: '<div>Modern content</div>',
          Title: 'Test Page',
        },
      });

      const result = await service.getAspxPageContent(
        new Smeared('site-1', false),
        'list-1',
        'item-1',
      );

      expect(result).toEqual({
        canvasContent: '<div>Modern content</div>',
        wikiField: undefined,
        title: 'Test Page',
      });
    });

    it('handles missing Title field', async () => {
      const mockChain = mockGraphClient.api();
      mockChain.get.mockResolvedValue({
        fields: {
          CanvasContent1: '<div>Modern content</div>',
          WikiField: '<div>Legacy content</div>',
        },
      });

      const result = await service.getAspxPageContent(
        new Smeared('site-1', false),
        'list-1',
        'item-1',
      );

      expect(result).toEqual({
        canvasContent: '<div>Modern content</div>',
        wikiField: '<div>Legacy content</div>',
        title: undefined,
      });
    });

    it('throws error when response lacks fields', async () => {
      const mockChain = mockGraphClient.api();
      mockChain.get.mockResolvedValue({});

      await expect(
        service.getAspxPageContent(new Smeared('site-1', false), 'list-1', 'item-1'),
      ).rejects.toThrow('MS Graph response missing fields for page content');
    });
  });
});
