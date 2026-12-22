import { createHmac } from 'node:crypto';
import { OAuthClient } from '@unique-ag/mcp-oauth';
import { AmqpConnection } from '@golevelup/nestjs-rabbitmq';
import { Cache } from 'cache-manager';
import type { SQL } from 'drizzle-orm';
import { PgDialect } from 'drizzle-orm/pg-core';
import { beforeEach, describe, expect, it, Mock, vi } from 'vitest';
import { DrizzleDatabase, sourceOnLoginConflict } from '~/db';
import { MockCacheManager, MockDrizzleDatabase, MockEncryptionService } from '../__mocks__';
import { McpOAuthStore } from './mcp-oauth.store';

const TEST_HMAC_SECRET = 'test-hmac-secret';
const hashToken = (token: string) =>
  createHmac('sha256', TEST_HMAC_SECRET).update(`mcp-token:${token}`).digest('hex');
const toQueryParams = (condition: unknown) => new PgDialect().sqlToQuery(condition as SQL).params;

describe('McpOAuthStore', () => {
  let mockDrizzle: MockDrizzleDatabase;
  let mockEncryption: MockEncryptionService;
  let mockCache: MockCacheManager;
  let mockAmqpConnection: { publish: Mock };

  beforeEach(() => {
    mockDrizzle = new MockDrizzleDatabase();
    mockEncryption = new MockEncryptionService();
    mockCache = new MockCacheManager();
    mockAmqpConnection = { publish: vi.fn().mockResolvedValue(undefined) };
    vi.clearAllMocks();
  });

  describe('OAuth Client management', () => {
    const mockClient = {
      client_id: 'test-client-id',
      client_name: 'Test Client',
      client_secret: 'test-secret',
      redirect_uris: ['https://example.com/callback'],
      grant_types: ['authorization_code'],
      response_types: ['code'],
      token_endpoint_auth_method: 'client_secret_post',
      created_at: new Date('2023-01-01'),
      updated_at: new Date('2023-01-02'),
    };

    it('stores OAuth client', async () => {
      const savedClient = {
        clientId: 'test-client-id',
        clientName: 'Test Client',
        clientSecret: 'test-secret',
        redirectUris: ['https://example.com/callback'],
        grantTypes: ['authorization_code'],
        responseTypes: ['code'],
        tokenEndpointAuthMethod: 'client_secret_post',
        createdAt: new Date('2023-01-01'),
        updatedAt: new Date('2023-01-02'),
      };

      mockDrizzle.__nextInsertReturningRows = [savedClient];

      const unit = new McpOAuthStore(
        mockDrizzle as unknown as DrizzleDatabase,
        mockEncryption,
        mockCache as unknown as Cache,
        mockAmqpConnection as unknown as AmqpConnection,
        TEST_HMAC_SECRET,
      );

      const result = await unit.storeClient(mockClient);

      expect(mockDrizzle.insert).toHaveBeenCalled();
      expect(result).toEqual(mockClient);
    });

    it('gets OAuth client by ID', async () => {
      const drizzleClient = {
        clientId: 'test-client-id',
        clientName: 'Test Client',
        clientSecret: 'test-secret',
        redirectUris: ['https://example.com/callback'],
        grantTypes: ['authorization_code'],
        responseTypes: ['code'],
        tokenEndpointAuthMethod: 'client_secret_post',
        createdAt: new Date('2023-01-01'),
        updatedAt: new Date('2023-01-02'),
      };

      mockDrizzle.__nextSelectRows = [drizzleClient];

      const unit = new McpOAuthStore(
        mockDrizzle as unknown as DrizzleDatabase,
        mockEncryption,
        mockCache as unknown as Cache,
        mockAmqpConnection as unknown as AmqpConnection,
        TEST_HMAC_SECRET,
      );

      const result = await unit.getClient('test-client-id');

      expect(mockDrizzle.select).toHaveBeenCalled();
      expect(result).toEqual(mockClient);
    });

    it('returns undefined when client not found', async () => {
      mockDrizzle.__nextSelectRows = [];

      const unit = new McpOAuthStore(
        mockDrizzle as unknown as DrizzleDatabase,
        mockEncryption,
        mockCache as unknown as Cache,
        mockAmqpConnection as unknown as AmqpConnection,
        TEST_HMAC_SECRET,
      );

      const result = await unit.getClient('non-existent');

      expect(result).toBeUndefined();
    });

    it('finds client by name', async () => {
      const drizzleClient = {
        clientId: 'test-client-id',
        clientName: 'Test Client',
        clientSecret: null,
        redirectUris: ['https://example.com/callback'],
        grantTypes: ['authorization_code'],
        responseTypes: ['code'],
        tokenEndpointAuthMethod: 'client_secret_post',
        createdAt: new Date('2023-01-01'),
        updatedAt: new Date('2023-01-02'),
      };

      mockDrizzle.__nextSelectRows = [drizzleClient];

      const unit = new McpOAuthStore(
        mockDrizzle as unknown as DrizzleDatabase,
        mockEncryption,
        mockCache as unknown as Cache,
        mockAmqpConnection as unknown as AmqpConnection,
        TEST_HMAC_SECRET,
      );

      const result = await unit.findClient('Test Client');

      expect(mockDrizzle.select).toHaveBeenCalled();
      expect(result?.client_secret).toBeUndefined();
    });

    it('generates client ID with normalized name', async () => {
      const unit = new McpOAuthStore(
        mockDrizzle as unknown as DrizzleDatabase,
        mockEncryption,
        mockCache as unknown as Cache,
        mockAmqpConnection as unknown as AmqpConnection,
        TEST_HMAC_SECRET,
      );

      const result = unit.generateClientId({
        client_name: 'Test Client App!',
      } as unknown as OAuthClient);

      expect(result).toMatch(/^testclientapp_[a-z0-9]+$/);
    });

    it('drops digits from the client ID prefix', async () => {
      const unit = new McpOAuthStore(
        mockDrizzle as unknown as DrizzleDatabase,
        mockEncryption,
        mockCache as unknown as Cache,
        mockAmqpConnection as unknown as AmqpConnection,
        TEST_HMAC_SECRET,
      );

      const result = unit.generateClientId({
        client_name: 'Cursor 1.7',
      } as unknown as OAuthClient);

      expect(result).toMatch(/^cursor_[0-9a-z]{26}$/);
    });

    it('truncates the client ID prefix to 63 letters', async () => {
      const unit = new McpOAuthStore(
        mockDrizzle as unknown as DrizzleDatabase,
        mockEncryption,
        mockCache as unknown as Cache,
        mockAmqpConnection as unknown as AmqpConnection,
        TEST_HMAC_SECRET,
      );

      const result = unit.generateClientId({
        client_name: 'a'.repeat(100),
      } as unknown as OAuthClient);

      expect(result).toMatch(/^a{63}_[0-9a-z]{26}$/);
    });

    it('generates a client ID without prefix when the name has no letters', async () => {
      const unit = new McpOAuthStore(
        mockDrizzle as unknown as DrizzleDatabase,
        mockEncryption,
        mockCache as unknown as Cache,
        mockAmqpConnection as unknown as AmqpConnection,
        TEST_HMAC_SECRET,
      );

      const result = unit.generateClientId({
        client_name: '305951',
      } as unknown as OAuthClient);

      expect(result).toMatch(/^[0-9a-z]{26}$/);
    });
  });

  describe('Authorization Code management', () => {
    const mockAuthCode = {
      code: 'test-auth-code',
      user_id: 'user-123',
      client_id: 'client-123',
      redirect_uri: 'https://example.com/callback',
      code_challenge: 'challenge',
      code_challenge_method: 'S256',
      expires_at: Date.now() + 600000, // 10 minutes from now
      user_profile_id: 'profile-123',
    };

    it('stores authorization code', async () => {
      const unit = new McpOAuthStore(
        mockDrizzle as unknown as DrizzleDatabase,
        mockEncryption,
        mockCache as unknown as Cache,
        mockAmqpConnection as unknown as AmqpConnection,
        TEST_HMAC_SECRET,
      );

      await unit.storeAuthCode(mockAuthCode);

      expect(mockDrizzle.insert).toHaveBeenCalled();
      expect(mockDrizzle.insert.mock.results[0]?.value.values).toHaveBeenCalledWith(
        expect.objectContaining({ code: hashToken('test-auth-code') }),
      );
    });

    it('gets valid authorization code', async () => {
      const drizzleAuthCode = {
        code: 'test-auth-code',
        userId: 'user-123',
        clientId: 'client-123',
        redirectUri: 'https://example.com/callback',
        codeChallenge: 'challenge',
        codeChallengeMethod: 'S256',
        expiresAt: new Date(Date.now() + 600000),
        userProfileId: 'profile-123',
        resource: null,
        scope: null,
      };

      mockDrizzle.__nextSelectRows = [drizzleAuthCode];

      const unit = new McpOAuthStore(
        mockDrizzle as unknown as DrizzleDatabase,
        mockEncryption,
        mockCache as unknown as Cache,
        mockAmqpConnection as unknown as AmqpConnection,
        TEST_HMAC_SECRET,
      );

      const result = await unit.getAuthCode('test-auth-code');

      expect(result).toEqual(
        expect.objectContaining({
          code: 'test-auth-code',
          user_id: 'user-123',
          expires_at: expect.any(Number),
        }),
      );
    });

    it('removes expired authorization code and returns undefined', async () => {
      const expiredAuthCode = {
        code: 'expired-code',
        userId: 'user-123',
        clientId: 'client-123',
        redirectUri: 'https://example.com/callback',
        codeChallenge: 'challenge',
        codeChallengeMethod: 'S256',
        expiresAt: new Date(Date.now() - 1000), // Expired
        userProfileId: 'profile-123',
        resource: null,
        scope: null,
      };

      mockDrizzle.__nextSelectRows = [expiredAuthCode];

      const unit = new McpOAuthStore(
        mockDrizzle as unknown as DrizzleDatabase,
        mockEncryption,
        mockCache as unknown as Cache,
        mockAmqpConnection as unknown as AmqpConnection,
        TEST_HMAC_SECRET,
      );

      const result = await unit.getAuthCode('expired-code');

      expect(result).toBeUndefined();
      expect(mockDrizzle.delete).toHaveBeenCalled();
    });

    it('removes authorization code', async () => {
      const unit = new McpOAuthStore(
        mockDrizzle as unknown as DrizzleDatabase,
        mockEncryption,
        mockCache as unknown as Cache,
        mockAmqpConnection as unknown as AmqpConnection,
        TEST_HMAC_SECRET,
      );

      await unit.removeAuthCode('test-code');

      expect(mockDrizzle.delete).toHaveBeenCalled();
    });
  });

  describe('User Profile management', () => {
    const mockUser = {
      profile: {
        id: 'ms-user-123',
        displayName: 'Test User',
        mail: 'test@example.com',
        userPrincipalName: 'test@example.com',
        username: 'test@example.com',
      },
      accessToken: 'access-token',
      refreshToken: 'refresh-token',
      provider: 'microsoft',
    };

    it('creates new user profile', async () => {
      const userProfileId = 'user_profile_01kcrvsne6fq9att23mp4z5ef2';
      mockDrizzle.__nextInsertReturningRows = [{ id: userProfileId }];

      const unit = new McpOAuthStore(
        mockDrizzle as unknown as DrizzleDatabase,
        mockEncryption,
        mockCache as unknown as Cache,
        mockAmqpConnection as unknown as AmqpConnection,
        TEST_HMAC_SECRET,
      );

      const result = await unit.upsertUserProfile(mockUser);

      expect(result).toBe(userProfileId);
      expect(mockDrizzle.insert).toHaveBeenCalled();
      expect(mockAmqpConnection.publish).toHaveBeenCalledWith(
        'unique.outlook-semantic-mcp.main',
        'unique.outlook-semantic-mcp.auth.user-authorized',
        {
          payload: {
            userProfileId,
          },
          type: 'unique.outlook-semantic-mcp.auth.user-authorized',
        },
      );
    });

    it('stores a null refresh token when Microsoft returned none', async () => {
      mockDrizzle.__nextInsertReturningRows = [{ id: 'user_profile_01kcrvsne6fq9att23mp4z5ef2' }];
      const unit = new McpOAuthStore(
        mockDrizzle as unknown as DrizzleDatabase,
        mockEncryption,
        mockCache as unknown as Cache,
        mockAmqpConnection as unknown as AmqpConnection,
        TEST_HMAC_SECRET,
      );

      await unit.upsertUserProfile({ ...mockUser, refreshToken: undefined });

      const insertBuilder = mockDrizzle.insert.mock.results[0]?.value;
      expect(insertBuilder.values.mock.calls[0][0].refreshToken).toBeNull();
      expect(insertBuilder.onConflictDoUpdate.mock.calls[0][0].set.refreshToken).toBeNull();
    });

    it('on conflict uses sourceOnLoginConflict so a shared-mailbox upgrades and oauth is not flipped', async () => {
      mockDrizzle.__nextInsertReturningRows = [{ id: 'user_profile_upgraded' }];

      const unit = new McpOAuthStore(
        mockDrizzle as unknown as DrizzleDatabase,
        mockEncryption,
        mockCache as unknown as Cache,
        mockAmqpConnection as unknown as AmqpConnection,
        TEST_HMAC_SECRET,
      );

      await unit.upsertUserProfile(mockUser);

      const insertBuilder = mockDrizzle.insert.mock.results[0]?.value;
      expect(insertBuilder.values.mock.calls[0][0]).not.toHaveProperty('source');
      expect(insertBuilder.onConflictDoUpdate.mock.calls[0][0].set.source).toBe(
        sourceOnLoginConflict,
      );
    });

    it('brand-new profile has no source in insert values so the column default applies', async () => {
      mockDrizzle.__nextInsertReturningRows = [{ id: 'user_profile_new' }];

      const unit = new McpOAuthStore(
        mockDrizzle as unknown as DrizzleDatabase,
        mockEncryption,
        mockCache as unknown as Cache,
        mockAmqpConnection as unknown as AmqpConnection,
        TEST_HMAC_SECRET,
      );

      await unit.upsertUserProfile(mockUser);

      const insertBuilder = mockDrizzle.insert.mock.results[0]?.value;
      expect(insertBuilder.values.mock.calls[0][0]).not.toHaveProperty('source');
    });

    it('gets user profile by ID', async () => {
      const mockProfile = {
        id: 'profile-123',
        provider: 'microsoft',
        providerUserId: 'ms-user-123',
        username: 'test@example.com',
        email: 'test@example.com',
        displayName: 'Test User',
        avatarUrl: null,
        raw: { id: 'ms-user-123' },
        accessToken: 'encrypted-access-token',
        refreshToken: 'encrypted-refresh-token',
        createdAt: new Date(),
        updatedAt: new Date(),
      };

      mockDrizzle.__nextSelectRows = [mockProfile];

      const unit = new McpOAuthStore(
        mockDrizzle as unknown as DrizzleDatabase,
        mockEncryption,
        mockCache as unknown as Cache,
        mockAmqpConnection as unknown as AmqpConnection,
        TEST_HMAC_SECRET,
      );

      const result = await unit.getUserProfileById('profile-123');

      expect(result).toEqual({
        profile_id: 'profile-123',
        provider: 'microsoft',
        id: 'ms-user-123',
        username: 'test@example.com',
        email: 'test@example.com',
        displayName: 'Test User',
        avatarUrl: undefined, // null becomes undefined
        raw: { id: 'ms-user-123' },
      });
    });
  });

  describe('Token management with caching', () => {
    const mockAccessTokenMetadata = {
      userId: 'user-123',
      clientId: 'client-123',
      scope: 'read',
      resource: 'test-resource',
      expiresAt: new Date(Date.now() + 3600000),
      userProfileId: 'profile-123',
    };

    it('stores access token with caching', async () => {
      // Mock getUserProfileById to return a profile
      mockDrizzle.__nextSelectRows = [
        {
          id: 'profile-123',
          provider: 'microsoft',
          providerUserId: 'user-123',
        },
      ];

      const unit = new McpOAuthStore(
        mockDrizzle as unknown as DrizzleDatabase,
        mockEncryption,
        mockCache as unknown as Cache,
        mockAmqpConnection as unknown as AmqpConnection,
        TEST_HMAC_SECRET,
      );

      await unit.storeAccessToken('test-token', mockAccessTokenMetadata);

      expect(mockDrizzle.insert).toHaveBeenCalled();
      expect(mockDrizzle.insert.mock.results[0]?.value.values).toHaveBeenCalledWith(
        expect.objectContaining({ token: hashToken('test-token') }),
      );

      expect(mockCache.set).toHaveBeenCalledWith(
        `access_token:${hashToken('test-token')}`,
        mockAccessTokenMetadata,
        expect.any(Number),
      );
      // TTL in ms, capped at 5 minutes
      expect(mockCache.set.mock.calls[0]?.[2]).toBe(5 * 60 * 1000);
    });

    it('caches a token expiring sooner than the cap for its remaining lifetime', async () => {
      mockDrizzle.__nextSelectRows = [
        {
          id: 'profile-123',
          provider: 'microsoft',
          providerUserId: 'user-123',
        },
      ];

      const unit = new McpOAuthStore(
        mockDrizzle as unknown as DrizzleDatabase,
        mockEncryption,
        mockCache as unknown as Cache,
        mockAmqpConnection as unknown as AmqpConnection,
        TEST_HMAC_SECRET,
      );

      await unit.storeAccessToken('test-token', {
        ...mockAccessTokenMetadata,
        expiresAt: new Date(Date.now() + 60_000),
      });

      const ttl = mockCache.set.mock.calls[0]?.[2];
      expect(ttl).toBeGreaterThan(55_000);
      expect(ttl).toBeLessThanOrEqual(60_000);
    });

    it('gets access token from cache first', async () => {
      mockCache.get.mockResolvedValue(mockAccessTokenMetadata);

      const unit = new McpOAuthStore(
        mockDrizzle as unknown as DrizzleDatabase,
        mockEncryption,
        mockCache as unknown as Cache,
        mockAmqpConnection as unknown as AmqpConnection,
        TEST_HMAC_SECRET,
      );

      const result = await unit.getAccessToken('test-token');

      expect(result).toEqual(mockAccessTokenMetadata);
      expect(mockCache.get).toHaveBeenCalledWith(`access_token:${hashToken('test-token')}`);
    });

    it('falls back to database when cache miss', async () => {
      mockCache.get.mockResolvedValue(undefined);
      mockDrizzle.__nextSelectRows = [
        {
          token: 'test-token',
          type: 'ACCESS',
          expiresAt: new Date(Date.now() + 3600000),
          userId: 'user-123',
          clientId: 'client-123',
          scope: 'read',
          resource: 'test-resource',
          userProfileId: 'profile-123',
        },
      ];

      const unit = new McpOAuthStore(
        mockDrizzle as unknown as DrizzleDatabase,
        mockEncryption,
        mockCache as unknown as Cache,
        mockAmqpConnection as unknown as AmqpConnection,
        TEST_HMAC_SECRET,
      );

      const result = await unit.getAccessToken('test-token');

      expect(result).toEqual(
        expect.objectContaining({
          userId: 'user-123',
          clientId: 'client-123',
          scope: 'read',
          resource: 'test-resource',
          userProfileId: 'profile-123',
          expiresAt: expect.any(Date),
        }),
      );
      expect(mockDrizzle.select).toHaveBeenCalled();
      expect(mockCache.set).toHaveBeenCalled(); // Cache the result
    });

    it('removes access token and clears cache', async () => {
      const unit = new McpOAuthStore(
        mockDrizzle as unknown as DrizzleDatabase,
        mockEncryption,
        mockCache as unknown as Cache,
        mockAmqpConnection as unknown as AmqpConnection,
        TEST_HMAC_SECRET,
      );

      await unit.removeAccessToken('test-token');

      expect(mockDrizzle.delete).toHaveBeenCalled();
      expect(mockCache.del).toHaveBeenCalledWith(`access_token:${hashToken('test-token')}`);
    });

    it('looks up only access tokens so a refresh token never passes as one', async () => {
      mockCache.get.mockResolvedValue(undefined);
      mockDrizzle.__nextSelectRows = [];
      const unit = new McpOAuthStore(
        mockDrizzle as unknown as DrizzleDatabase,
        mockEncryption,
        mockCache as unknown as Cache,
        mockAmqpConnection as unknown as AmqpConnection,
        TEST_HMAC_SECRET,
      );

      const result = await unit.getAccessToken('refresh-token');

      const where = mockDrizzle.select.mock.results[0]?.value.where;
      expect(result).toBeUndefined();
      expect(toQueryParams(where.mock.calls[0]?.[0])).toEqual([
        hashToken('refresh-token'),
        'ACCESS',
      ]);
      expect(mockCache.set).not.toHaveBeenCalled();
    });

    it('deletes only an access token row when removing an access token', async () => {
      const unit = new McpOAuthStore(
        mockDrizzle as unknown as DrizzleDatabase,
        mockEncryption,
        mockCache as unknown as Cache,
        mockAmqpConnection as unknown as AmqpConnection,
        TEST_HMAC_SECRET,
      );

      await unit.removeAccessToken('refresh-token');

      const where = mockDrizzle.delete.mock.results[0]?.value.where;
      expect(toQueryParams(where.mock.calls[0]?.[0])).toEqual([
        hashToken('refresh-token'),
        'ACCESS',
      ]);
    });

    it('deletes only a refresh token row when removing a refresh token', async () => {
      const unit = new McpOAuthStore(
        mockDrizzle as unknown as DrizzleDatabase,
        mockEncryption,
        mockCache as unknown as Cache,
        mockAmqpConnection as unknown as AmqpConnection,
        TEST_HMAC_SECRET,
      );

      await unit.removeRefreshToken('access-token');

      const where = mockDrizzle.delete.mock.results[0]?.value.where;
      expect(toQueryParams(where.mock.calls[0]?.[0])).toEqual([
        hashToken('access-token'),
        'REFRESH',
      ]);
    });
  });

  describe('Refresh Token Family management', () => {
    it('revokes all tokens for a user profile and clears cache', async () => {
      mockDrizzle.__nextSelectRows = [
        { token: 'access-1', type: 'ACCESS', clientId: 'client-a' },
        { token: 'refresh-1', type: 'REFRESH', clientId: 'client-a' },
        { token: 'access-2', type: 'ACCESS', clientId: 'client-b' },
      ];

      const unit = new McpOAuthStore(
        mockDrizzle as unknown as DrizzleDatabase,
        mockEncryption,
        mockCache as unknown as Cache,
        mockAmqpConnection as unknown as AmqpConnection,
        TEST_HMAC_SECRET,
      );

      await unit.revokeAllTokensForUserProfile('profile-123');

      expect(mockDrizzle.delete).toHaveBeenCalled();
      expect(mockCache.del).toHaveBeenCalledWith('access_token:access-1');
      expect(mockCache.del).toHaveBeenCalledWith('access_token:access-2');
    });

    it('reports the blast radius so a shared profile logs every client it disconnected', async () => {
      mockDrizzle.__nextSelectRows = [
        { token: 'access-1', type: 'ACCESS', clientId: 'client-a' },
        { token: 'refresh-1', type: 'REFRESH', clientId: 'client-a' },
        { token: 'access-2', type: 'ACCESS', clientId: 'client-b' },
      ];

      const unit = new McpOAuthStore(
        mockDrizzle as unknown as DrizzleDatabase,
        mockEncryption,
        mockCache as unknown as Cache,
        mockAmqpConnection as unknown as AmqpConnection,
        TEST_HMAC_SECRET,
      );

      const revoked = await unit.revokeAllTokensForUserProfile('profile-123');

      expect(revoked).toEqual({ tokenCount: 3, clientIds: ['client-a', 'client-b'] });
    });

    it('stores the hash of a refresh token', async () => {
      mockDrizzle.__nextSelectRows = [
        {
          id: 'profile-123',
          provider: 'microsoft',
          providerUserId: 'user-123',
        },
      ];

      const unit = new McpOAuthStore(
        mockDrizzle as unknown as DrizzleDatabase,
        mockEncryption,
        mockCache as unknown as Cache,
        mockAmqpConnection as unknown as AmqpConnection,
        TEST_HMAC_SECRET,
      );

      await unit.storeRefreshToken('refresh-token', {
        userId: 'user-123',
        clientId: 'client-123',
        scope: 'read',
        resource: 'test-resource',
        expiresAt: new Date(Date.now() + 3600000),
        userProfileId: 'profile-123',
        familyId: 'family-123',
        generation: 0,
      });

      expect(mockDrizzle.insert.mock.results[0]?.value.values).toHaveBeenCalledWith(
        expect.objectContaining({ token: hashToken('refresh-token'), type: 'REFRESH' }),
      );
    });

    it('revokes token family and clears its cached access tokens', async () => {
      mockDrizzle.__nextDeleteReturningRows = [
        { token: 'access-1', type: 'ACCESS' },
        { token: 'refresh-1', type: 'REFRESH' },
      ];
      const unit = new McpOAuthStore(
        mockDrizzle as unknown as DrizzleDatabase,
        mockEncryption,
        mockCache as unknown as Cache,
        mockAmqpConnection as unknown as AmqpConnection,
        TEST_HMAC_SECRET,
      );

      await unit.revokeTokenFamily('family-123');

      expect(mockDrizzle.delete).toHaveBeenCalled();
      expect(mockCache.del).toHaveBeenCalledTimes(1);
      expect(mockCache.del).toHaveBeenCalledWith('access_token:access-1');
    });

    it('redeems an unused refresh token', async () => {
      mockDrizzle.__nextUpdateReturningRows = [{ id: 'token-1' }];
      const unit = new McpOAuthStore(
        mockDrizzle as unknown as DrizzleDatabase,
        mockEncryption,
        mockCache as unknown as Cache,
        mockAmqpConnection as unknown as AmqpConnection,
        TEST_HMAC_SECRET,
      );

      const result = await unit.redeemRefreshToken('refresh-token', 'sealed-successor');

      expect(result).toBe(true);
      expect(mockDrizzle.update).toHaveBeenCalled();
    });

    it('does not redeem a refresh token that is already used', async () => {
      mockDrizzle.__nextUpdateReturningRows = [];
      const unit = new McpOAuthStore(
        mockDrizzle as unknown as DrizzleDatabase,
        mockEncryption,
        mockCache as unknown as Cache,
        mockAmqpConnection as unknown as AmqpConnection,
        TEST_HMAC_SECRET,
      );

      const result = await unit.redeemRefreshToken('refresh-token', 'sealed-successor');

      expect(result).toBe(false);
    });

    it('reads refresh tokens from the database, never from the cache', async () => {
      const usedAt = new Date();
      mockDrizzle.__nextSelectRows = [{ clientId: 'client-a', usedAt }];
      const unit = new McpOAuthStore(
        mockDrizzle as unknown as DrizzleDatabase,
        mockEncryption,
        mockCache as unknown as Cache,
        mockAmqpConnection as unknown as AmqpConnection,
        TEST_HMAC_SECRET,
      );

      const result = await unit.getRefreshToken('refresh-token');

      expect(result).toEqual({ clientId: 'client-a', usedAt });
      expect(mockCache.get).not.toHaveBeenCalled();
      expect(mockCache.set).not.toHaveBeenCalled();
    });
  });

  describe('Token cleanup', () => {
    it('cleans up expired tokens', async () => {
      mockDrizzle.__nextDeleteReturningRows = [{ id: 't1' }, { id: 't2' }];
      const unit = new McpOAuthStore(
        mockDrizzle as unknown as DrizzleDatabase,
        mockEncryption,
        mockCache as unknown as Cache,
        mockAmqpConnection as unknown as AmqpConnection,
        TEST_HMAC_SECRET,
      );

      const result = await unit.cleanupExpiredTokens(30);

      expect(result).toBeGreaterThanOrEqual(0);
      expect(mockDrizzle.delete).toHaveBeenCalled();
    });
  });
});
