import { type ArgumentsHost, Catch, type ExceptionFilter } from '@nestjs/common';
import type { Request, Response } from 'express';
import { ZodValidationException } from 'nestjs-zod';
import * as z from 'zod';
import { SUPPORTED_GRANT_TYPES } from '../dtos/token-request.dto';
import { OAuthTokenError } from '../errors/oauth-token.error';

@Catch(ZodValidationException)
export class OAuthTokenValidationFilter implements ExceptionFilter {
  public catch(exception: ZodValidationException, host: ArgumentsHost): void {
    const ctx = host.switchToHttp();
    const grantType: unknown = ctx.getRequest<Request>().body?.grant_type;

    const isUnsupportedGrantType =
      typeof grantType === 'string' &&
      grantType !== '' &&
      !SUPPORTED_GRANT_TYPES.includes(grantType);
    const tokenError = isUnsupportedGrantType
      ? new OAuthTokenError('unsupported_grant_type', 'Unsupported grant type')
      : new OAuthTokenError('invalid_request', describeIssues(exception.getZodError()));

    ctx.getResponse<Response>().status(tokenError.getStatus()).json(tokenError.getResponse());
  }
}

function describeIssues(error: unknown): string {
  if (!(error instanceof z.ZodError)) {
    return 'Invalid token request';
  }
  return error.issues.map((issue) => `${issue.path.join('.')}: ${issue.message}`).join('; ');
}
