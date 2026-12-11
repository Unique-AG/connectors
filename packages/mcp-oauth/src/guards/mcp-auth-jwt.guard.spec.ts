import { ExecutionContext, UnauthorizedException } from '@nestjs/common';
import { TestBed } from '@suites/unit';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { MockOAuthStore } from '../__mocks__/oauth-store.mock';
import {
  MCP_OAUTH_MODULE_OPTIONS_RESOLVED_TOKEN,
  type McpOAuthModuleOptions,
} from '../mcp-oauth.module-definition';
import { OpaqueTokenService, type TokenValidationResult } from '../services/opaque-token.service';
import { type McpAuthenticatedRequest, McpAuthJwtGuard } from './mcp-auth-jwt.guard';

describe('McpAuthJwtGuard', () => {
  let guard: McpAuthJwtGuard;
  let tokenService: OpaqueTokenService;
  let options: McpOAuthModuleOptions;
  let mockExecutionContext: ExecutionContext;
  let mockRequest: McpAuthenticatedRequest;

  const mockTokenValidationResult: TokenValidationResult = {
    userId: 'user-123',
    clientId: 'test-client',
    scope: 'offline_access',
    resource: 'http://localhost:3000/mcp',
    userProfileId: 'profile-123',
    userData: { username: 'testuser' },
  };

  beforeEach(async () => {
    options = {
      hmacSecret: 'test-secret',
      disableRateLimiting: false,
      authCodeExpiresIn: 600,
      accessTokenExpiresIn: 3600,
      refreshTokenExpiresIn: 86400,
      refreshTokenExpiry: 'sliding',
      oauthSessionExpiresIn: 600000,
      serverUrl: 'http://localhost:3000',
      resource: 'http://localhost:3000/mcp',
      clientId: 'test-client',
      clientAuthentication: { method: 'client_secret_post', clientSecret: 'test-secret' },
      protectedResourceMetadata: {
        scopesSupported: ['offline_access'],
        bearerMethodsSupported: ['header'],
        mcpVersionsSupported: ['2025-06-18'],
      },
      authorizationServerMetadata: {
        responseTypesSupported: ['code'],
        responseModesSupported: ['query'],
        grantTypesSupported: ['authorization_code', 'refresh_token'],
        tokenEndpointAuthMethodsSupported: ['client_secret_basic', 'client_secret_post', 'none'],
        scopesSupported: ['offline_access'],
        codeChallengeMethodsSupported: ['plain', 'S256'],
      },
      encryptionService: vi.fn(),
      oauthStore: vi.fn(),
      metricService: vi.fn(),
      provider: {
        name: 'TestProvider',
        issuer: 'https://idp.example',
        scopes: [],
        loadProfile: vi.fn(),
        profileMapper: vi.fn(),
      },
    };

    mockRequest = {
      url: '/mcp/tools',
      headers: {},
    } as McpAuthenticatedRequest;

    mockExecutionContext = {
      switchToHttp: vi.fn().mockReturnValue({
        getRequest: vi.fn().mockReturnValue(mockRequest),
      }),
      getType: vi.fn().mockReturnValue('http'),
    } as unknown as ExecutionContext;

    const { unit, unitRef } = await TestBed.solitary(McpAuthJwtGuard)
      .mock<McpOAuthModuleOptions>(MCP_OAUTH_MODULE_OPTIONS_RESOLVED_TOKEN)
      .impl(() => ({ ...options }))
      .compile();

    guard = unit;
    tokenService = unitRef.get(OpaqueTokenService);
  });

  describe('canActivate', () => {
    it('allows non-HTTP contexts to pass through without authentication', async () => {
      mockRequest.url = '/health';

      const mockExecutionContext = {
        switchToHttp: vi.fn().mockReturnValue({
          getRequest: vi.fn().mockReturnValue(mockRequest),
        }),
        getType: vi.fn().mockReturnValue('rmq'),
      } as unknown as ExecutionContext;
      const result = await guard.canActivate(mockExecutionContext);

      expect(result).toBe(true);
      expect(tokenService.validateAccessToken).not.toHaveBeenCalled();
    });

    it('allows non-MCP requests to pass through without authentication', async () => {
      mockRequest.url = '/health';

      const result = await guard.canActivate(mockExecutionContext);

      expect(result).toBe(true);
      expect(tokenService.validateAccessToken).not.toHaveBeenCalled();
    });

    it('allows requests to non-MCP endpoints starting with /mcp but not exactly /mcp', async () => {
      mockRequest.url = '/mcpother/tools';

      const result = await guard.canActivate(mockExecutionContext);

      expect(result).toBe(true);
      expect(tokenService.validateAccessToken).not.toHaveBeenCalled();
    });

    it.each([
      '/mcp?x=1',
      '/MCP',
      '/Mcp/',
      '/mcp/abc?y=2',
      '/mcp#frag',
      'http://attacker.example/mcp',
      'https://localhost/MCP?x=1',
      'http://[',
    ])('requires a token for MCP or unparseable url %s', async (url) => {
      mockRequest.url = url;
      mockRequest.headers = {};

      await expect(guard.canActivate(mockExecutionContext)).rejects.toThrow(
        new UnauthorizedException('Access token required'),
      );
    });

    it.each([
      '/auth/authorize',
      '/mcpx',
      '/mcpx?a=/mcp',
      '/health?next=/mcp',
      'http://localhost/health',
    ])('allows non-MCP url %s without authentication', async (url) => {
      mockRequest.url = url;

      const result = await guard.canActivate(mockExecutionContext);

      expect(result).toBe(true);
      expect(tokenService.validateAccessToken).not.toHaveBeenCalled();
    });

    it('throws UnauthorizedException when no authorization header is present for MCP requests', async () => {
      mockRequest.url = '/mcp/tools';
      mockRequest.headers = {};

      await expect(guard.canActivate(mockExecutionContext)).rejects.toThrow(
        new UnauthorizedException('Access token required'),
      );
    });

    it('throws UnauthorizedException when authorization header is not Bearer type', async () => {
      mockRequest.url = '/mcp/tools';
      mockRequest.headers = { authorization: 'Basic token123' };

      await expect(guard.canActivate(mockExecutionContext)).rejects.toThrow(
        new UnauthorizedException('Access token required'),
      );
    });

    it('throws UnauthorizedException when authorization header is malformed', async () => {
      mockRequest.url = '/mcp/tools';
      mockRequest.headers = { authorization: 'Bearer' };

      await expect(guard.canActivate(mockExecutionContext)).rejects.toThrow(
        new UnauthorizedException('Access token required'),
      );
    });

    it('throws UnauthorizedException when token validation fails', async () => {
      mockRequest.url = '/mcp/tools';
      mockRequest.headers = { authorization: 'Bearer invalid-token' };
      vi.mocked(tokenService.validateAccessToken).mockResolvedValue(null);

      await expect(guard.canActivate(mockExecutionContext)).rejects.toThrow(
        new UnauthorizedException('Invalid or expired access token'),
      );

      expect(tokenService.validateAccessToken).toHaveBeenCalledWith('invalid-token');
    });

    it('throws UnauthorizedException when token resource does not match configured resource', async () => {
      mockRequest.url = '/mcp/tools';
      mockRequest.headers = { authorization: 'Bearer valid-token' };
      const invalidResourceResult = {
        ...mockTokenValidationResult,
        resource: 'http://different-server.com/mcp',
      };
      vi.mocked(tokenService.validateAccessToken).mockResolvedValue(invalidResourceResult);

      await expect(guard.canActivate(mockExecutionContext)).rejects.toThrow(
        new UnauthorizedException(
          'Token not valid for this resource. Token was issued for a different resource.',
        ),
      );

      expect(tokenService.validateAccessToken).toHaveBeenCalledWith('valid-token');
    });

    it('allows access and sets user data when token is valid and resource matches', async () => {
      mockRequest.url = '/mcp/tools';
      mockRequest.headers = { authorization: 'Bearer valid-token' };
      vi.mocked(tokenService.validateAccessToken).mockResolvedValue(mockTokenValidationResult);

      const result = await guard.canActivate(mockExecutionContext);

      expect(result).toBe(true);
      expect(tokenService.validateAccessToken).toHaveBeenCalledWith('valid-token');
      expect(mockRequest.user).toEqual(mockTokenValidationResult);
    });

    it('handles MCP root endpoint correctly', async () => {
      mockRequest.url = '/mcp';
      mockRequest.headers = { authorization: 'Bearer valid-token' };
      vi.mocked(tokenService.validateAccessToken).mockResolvedValue(mockTokenValidationResult);

      const result = await guard.canActivate(mockExecutionContext);

      expect(result).toBe(true);
      expect(tokenService.validateAccessToken).toHaveBeenCalledWith('valid-token');
      expect(mockRequest.user).toEqual(mockTokenValidationResult);
    });

    it('handles MCP nested endpoints correctly', async () => {
      mockRequest.url = '/mcp/prompts/list';
      mockRequest.headers = { authorization: 'Bearer valid-token' };
      vi.mocked(tokenService.validateAccessToken).mockResolvedValue(mockTokenValidationResult);

      const result = await guard.canActivate(mockExecutionContext);

      expect(result).toBe(true);
      expect(tokenService.validateAccessToken).toHaveBeenCalledWith('valid-token');
      expect(mockRequest.user).toEqual(mockTokenValidationResult);
    });

    it('rejects authorization header with extra leading/trailing spaces', async () => {
      mockRequest.url = '/mcp/tools';
      mockRequest.headers = { authorization: '  Bearer   valid-token  ' };

      await expect(guard.canActivate(mockExecutionContext)).rejects.toThrow(
        new UnauthorizedException('Access token required'),
      );

      expect(tokenService.validateAccessToken).not.toHaveBeenCalled();
    });

    it('handles case-sensitive Bearer token type', async () => {
      mockRequest.url = '/mcp/tools';
      mockRequest.headers = { authorization: 'bearer valid-token' };

      await expect(guard.canActivate(mockExecutionContext)).rejects.toThrow(
        new UnauthorizedException('Access token required'),
      );

      expect(tokenService.validateAccessToken).not.toHaveBeenCalled();
    });
  });

  describe('extractTokenFromHeader', () => {
    it('extracts Bearer token correctly', () => {
      const request = {
        headers: { authorization: 'Bearer test-token-123' },
      };

      // biome-ignore lint/suspicious/noExplicitAny: Testing private method
      const token = (guard as any).extractTokenFromHeader(request);

      expect(token).toBe('test-token-123');
    });

    it('returns undefined when no authorization header is present', () => {
      const request = { headers: {} };

      // biome-ignore lint/suspicious/noExplicitAny: Testing private method
      const token = (guard as any).extractTokenFromHeader(request);

      expect(token).toBeUndefined();
    });

    it('returns undefined when authorization header is not Bearer type', () => {
      const request = {
        headers: { authorization: 'Basic wrongCredentials123' },
      };

      // biome-ignore lint/suspicious/noExplicitAny: Testing private method
      const token = (guard as any).extractTokenFromHeader(request);

      expect(token).toBeUndefined();
    });

    it('returns undefined when authorization header is malformed', () => {
      const request = {
        headers: { authorization: 'Bearer' },
      };

      // biome-ignore lint/suspicious/noExplicitAny: Testing private method
      const token = (guard as any).extractTokenFromHeader(request);

      expect(token).toBeUndefined();
    });
  });

  describe('with a real token service', () => {
    function createRequestWithBearer(token: string) {
      const request = {
        url: '/mcp',
        headers: { authorization: `Bearer ${token}` },
      } as McpAuthenticatedRequest;
      const context = {
        switchToHttp: vi.fn().mockReturnValue({ getRequest: vi.fn().mockReturnValue(request) }),
        getType: vi.fn().mockReturnValue('http'),
      } as unknown as ExecutionContext;
      return { request, context };
    }

    async function issueTokens() {
      const tokenService = new OpaqueTokenService(options, new MockOAuthStore());
      const tokenPair = await tokenService.generateTokenPair(
        'user-123',
        'test-client',
        'offline_access',
        options.resource,
        'profile-123',
      );
      return { tokenPair, guard: new McpAuthJwtGuard(tokenService, options) };
    }

    it('accepts an access token as a bearer token', async () => {
      const { tokenPair, guard } = await issueTokens();
      const { request, context } = createRequestWithBearer(tokenPair.access_token);

      await expect(guard.canActivate(context)).resolves.toBe(true);
      expect(request.user?.userProfileId).toBe('profile-123');
    });

    it('rejects a refresh token presented as a bearer token', async () => {
      const { tokenPair, guard } = await issueTokens();
      const { context } = createRequestWithBearer(tokenPair.refresh_token);

      await expect(guard.canActivate(context)).rejects.toThrow(
        new UnauthorizedException('Invalid or expired access token'),
      );
    });
  });
});
