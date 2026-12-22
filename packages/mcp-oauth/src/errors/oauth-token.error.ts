import { HttpException, HttpStatus } from '@nestjs/common';

type OAuthTokenErrorCode =
  | 'invalid_request'
  | 'invalid_client'
  | 'invalid_grant'
  | 'invalid_scope'
  | 'unsupported_grant_type'
  | 'invalid_target';

/**
 * RFC 6749 §5.2 error response of the token endpoint. A plain `HttpException`, not
 * `UnauthorizedException`, so `OAuthExceptionFilter` leaves the body as it is.
 */
export class OAuthTokenError extends HttpException {
  public constructor(error: OAuthTokenErrorCode, errorDescription: string) {
    super(
      { error, error_description: errorDescription },
      error === 'invalid_client' ? HttpStatus.UNAUTHORIZED : HttpStatus.BAD_REQUEST,
    );
    this.message = errorDescription;
  }
}
