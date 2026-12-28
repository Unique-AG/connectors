import { GraphError } from '@microsoft/microsoft-graph-client';
import type { Logger } from '@nestjs/common';

const RETRY_DELAYS_MS = [1_000, 2_000];

// Only for reads: a request that failed this way may still have been carried out by Graph.
export async function retryTransientGraphErrors<T>(
  attemptRequest: () => Promise<T>,
  logger: Pick<Logger, 'warn'>,
): Promise<T> {
  for (const [index, delayMs] of RETRY_DELAYS_MS.entries()) {
    try {
      return await attemptRequest();
    } catch (error) {
      const failure = describeTransientFailure(error);
      if (!failure) {
        throw error;
      }
      logger.warn({
        msg: 'Retrying failed Graph API request',
        attempt: index + 1,
        ...failure,
        delayMs,
      });
      await new Promise((resolve) => setTimeout(resolve, delayMs));
    }
  }
  return await attemptRequest();
}

// Returns undefined for a failure that is not worth retrying.
// The SDK wraps whatever is thrown in a GraphError and drops the cause, so the messages of Node's
// fetch are all that tells a network failure from a token or programming error.
// 429, 503 and 504 are left out because the SDK's RetryHandler already retries them.
function describeTransientFailure(error: unknown) {
  if (!(error instanceof GraphError)) {
    return undefined;
  }
  const { statusCode, code, message } = error;
  if (statusCode === 500 || statusCode === 502) {
    return { reason: 'server error', statusCode, code };
  }
  if (statusCode === -1) {
    return message === 'fetch failed' ? { reason: 'no response', statusCode, code } : undefined;
  }
  // The connection broke or timed out while the body of a successful response was being read.
  if (statusCode < 300 && message === 'terminated') {
    return { reason: 'interrupted response body', statusCode, code };
  }
  return undefined;
}
