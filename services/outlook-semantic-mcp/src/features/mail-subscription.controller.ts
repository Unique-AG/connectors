import assert from 'node:assert';
import {
  AmqpConnection,
  defaultNackErrorHandler,
  RabbitPayload,
  RabbitSubscribe,
} from '@golevelup/nestjs-rabbitmq';
import {
  Body,
  Controller,
  HttpCode,
  HttpStatus,
  Inject,
  InternalServerErrorException,
  Logger,
  Post,
  UseInterceptors,
} from '@nestjs/common';
import { eq } from 'drizzle-orm';
import { partition, unique } from 'remeda';
import { DEAD_EXCHANGE, MAIN_EXCHANGE } from '~/amqp/amqp.constants';
import { wrapErrorHandlerOTEL } from '~/amqp/amqp.utils';
import { DRIZZLE, DrizzleDatabase, subscriptions } from '~/db';
import { NewTrace, traceAttrs, traceError, traceEvent } from '~/features/tracing.utils';
import { LogSecretsScope } from '~/utils/log-secrets';
import { obfuscateEmailsInText } from '~/utils/obfuscate-email';
import { ValidationCallInterceptor } from '~/utils/validation-call.interceptor';
import {
  ChangeNotificationCollectionDto,
  type ChangeNotificationResourceData,
  LifecycleChangeNotificationCollectionDto,
  LifecycleEventDto,
} from './subscriptions/subscription.dtos';
import { SubscriptionReauthorizeService } from './subscriptions/subscription-reauthorize.service';
import { SubscriptionRemoveService } from './subscriptions/subscription-remove.service';
import { MailSubscriptionUtilsService } from './subscriptions/subscription-utils.service';
import { FullSyncCommand } from './sync/full-sync/full-sync.command';
import { LiveCatchUpEventDto } from './sync/live-catch-up/live-catch-up-event.dto';

@Controller('mail-subscription')
export class MailSubscriptionController {
  private readonly logger = new Logger(MailSubscriptionController.name);

  public constructor(
    private readonly subscriptionReauthorize: SubscriptionReauthorizeService,
    private readonly subscriptionRemove: SubscriptionRemoveService,
    private readonly utils: MailSubscriptionUtilsService,
    private readonly amqpConnection: AmqpConnection,
    private readonly fullSyncCommand: FullSyncCommand,
    @Inject(DRIZZLE) private readonly db: DrizzleDatabase,
  ) {}

  @Post('lifecycle')
  @HttpCode(HttpStatus.ACCEPTED)
  @UseInterceptors(ValidationCallInterceptor)
  public async lifecycle(@Body() event: LifecycleChangeNotificationCollectionDto) {
    this.logger.log({
      msg: 'Received lifecycle notification webhook from Microsoft Graph',
      notificationCount: event.value.length,
      eventSource: 'microsoft_graph',
      webhookType: 'lifecycle',
    });

    const reauthorizationRequests = event.value
      .filter((notification) => {
        const isTrusted = this.utils.isWebhookTrustedViaState(notification.clientState);
        if (!isTrusted) {
          traceEvent('lifecycle notification invalid');
          this.logger.warn({
            msg: 'Discarding lifecycle notification due to invalid authentication state',
            lifecycleNotification: this.withObfuscatedEmails(notification),
          });
        }
        return isTrusted;
      })
      .map((notification) => {
        switch (notification.lifecycleEvent) {
          case 'subscriptionRemoved': {
            return this.subscriptionRemove.enqueueSubscriptionRemoved(notification.subscriptionId);
          }
          case 'reauthorizationRequired': {
            return this.subscriptionReauthorize.enqueueReauthorizationRequired(
              notification.subscriptionId,
            );
          }
          case 'missed': {
            const payload = LiveCatchUpEventDto.parse({
              type: 'unique.outlook-semantic-mcp.live-catch-up.execute',
              payload: { subscriptionId: notification.subscriptionId },
            });
            return this.amqpConnection.publish(MAIN_EXCHANGE.name, payload.type, payload);
          }

          default: {
            traceEvent('lifecycle notification unsupported', {
              type: notification.lifecycleEvent,
            });
            this.logger.warn({
              msg: 'Discarding lifecycle notification with unsupported event type',
              lifecycleNotification: this.withObfuscatedEmails(notification),
              eventType: notification.lifecycleEvent,
            });
            return null;
          }
        }
      })
      // REVIEW: we could just leave the `null` values and then filter on `fulfilled` + `null` to see how many discarded
      .filter((v) => v !== null);

    const publishings = await Promise.allSettled(reauthorizationRequests);
    const successful = publishings.filter((result) => result.status === 'fulfilled');
    const failed = publishings.filter((result) => result.status === 'rejected');

    traceEvent('notifications published', {
      successful: successful.length,
      failed: failed.length,
    });
    this.logger.log({
      msg: 'Successfully processed all lifecycle notifications from Microsoft Graph',
      successful: successful.length,
      failed: failed.length,
    });

    // NOTE: if we fail any, we reject this webhook as microsoft will send this again later
    if (failed.length > 0) {
      failed.forEach((fail) => {
        this.logger.warn({
          msg: 'Failed to publish reauthorization event to message queue',
          err: fail.reason,
        });
        traceError(fail.reason);
      });
      throw new InternalServerErrorException(
        { errors: failed.map((v) => v.reason) },
        {
          description: `internal publishing of ${failed.length} messages failed`,
        },
      );
    }
  }

  @Post('notification')
  @HttpCode(HttpStatus.ACCEPTED)
  @UseInterceptors(ValidationCallInterceptor)
  public async notification(@Body() event: ChangeNotificationCollectionDto) {
    const notificationReceivedAt = new Date();

    this.logger.log({
      msg: 'Received change notification webhook from Microsoft Graph',
      notificationCount: event.value.length,
      eventSource: 'microsoft_graph',
      webhookType: 'change',
    });

    const [notificationsToIgnore, notificationsToProcess] = partition(
      event.value,
      (notification) => notification.changeType === 'deleted',
    );

    traceAttrs({
      notificationsToProcessCount: notificationsToProcess.length,
      notificationsToIgnoreCount: notificationsToIgnore.length,
    });

    if (!notificationsToProcess.length) {
      traceEvent('No notifications to process');
      return;
    }

    const subscriptionIds: string[] = [];
    for (const notification of notificationsToProcess) {
      const isTrusted = this.utils.isWebhookTrustedViaState(notification.clientState);
      if (!isTrusted) {
        traceEvent('change notification invalid');
        this.logger.warn({
          msg: 'Discarding change notification due to invalid authentication state',
          changeNotification: this.withObfuscatedEmails(notification),
        });
        continue;
      }
      const messageId = notification.resourceData?.id;
      if (!messageId) {
        this.logger.warn({
          msg: 'Discarding notification with missing resource data',
          subscriptionId: notification.subscriptionId,
        });
        continue;
      }
      subscriptionIds.push(notification.subscriptionId);
    }

    const publishResult = await Promise.allSettled(
      unique(subscriptionIds).map((subscriptionId) => {
        const payload = LiveCatchUpEventDto.parse({
          type: 'unique.outlook-semantic-mcp.live-catch-up.execute',
          payload: {
            subscriptionId,
            notificationReceivedAt: notificationReceivedAt.toISOString(),
          },
        });
        this.logger.log({
          msg: 'Publishing live catch-up event',
          subscriptionId,
        });
        return this.amqpConnection.publish(MAIN_EXCHANGE.name, payload.type, payload);
      }),
    );
    const successful = publishResult.filter((result) => result.status === 'fulfilled');
    const failed = publishResult.filter((result) => result.status === 'rejected');
    traceEvent('notifications published', {
      successful: successful.length,
      failed: failed.length,
    });
    this.logger.log({
      msg: 'Successfully processed all notifications from Microsoft Graph',
      successful: successful.length,
      failed: failed.length,
    });

    // NOTE: if we fail any, we reject this webhook as microsoft will send this again later
    if (failed.length > 0) {
      failed.forEach((fail) => {
        this.logger.warn({
          msg: 'Failed to publish live catch-up event to message queue',
          err: fail.reason,
        });
        traceError(fail.reason);
      });
      throw new InternalServerErrorException(
        { errors: failed.map((v) => v.reason) },
        {
          description: `internal publishing of ${failed.length} messages failed`,
        },
      );
    }
  }

  @RabbitSubscribe({
    exchange: MAIN_EXCHANGE.name,
    queue: 'unique.outlook-semantic-mcp.mail.lifecycle-notifications',
    routingKey: ['unique.outlook-semantic-mcp.mail.lifecycle-notification.*'],
    createQueueIfNotExists: true,
    queueOptions: {
      deadLetterExchange: DEAD_EXCHANGE.name,
    },
    errorHandler: wrapErrorHandlerOTEL(defaultNackErrorHandler),
  })
  @LogSecretsScope()
  @NewTrace('amqp.lifecycle-notification')
  public async onLifecycleNotification(@RabbitPayload() payload: unknown) {
    const event = await LifecycleEventDto.parseAsync(payload);
    this.logger.log({ event, msg: 'Processing lifecycle event from message queue' });

    switch (event.type) {
      case 'unique.outlook-semantic-mcp.mail.lifecycle-notification.subscription-created': {
        const subscription = await this.db.query.subscriptions.findFirst({
          columns: { userProfileId: true },
          where: eq(subscriptions.subscriptionId, event.subscriptionId),
        });
        assert.ok(subscription, `Subscription missing for: ${event.subscriptionId}`);
        return await this.fullSyncCommand.run(subscription.userProfileId);
      }
      case 'unique.outlook-semantic-mcp.mail.lifecycle-notification.subscription-removed': {
        return this.subscriptionRemove.remove(event.subscriptionId);
      }
      case 'unique.outlook-semantic-mcp.mail.lifecycle-notification.reauthorization-required': {
        return this.subscriptionReauthorize.reauthorize(event.subscriptionId);
      }

      default:
        this.logger.warn({
          msg: 'Received unsupported lifecycle event type and will ignore it',
          eventType: event.type,
        });
        break;
    }
  }

  // Graph addresses a mailbox by id or by address, and an untrusted caller can send anything.
  private withObfuscatedEmails<
    T extends { resource?: string; resourceData?: ChangeNotificationResourceData | null },
  >(notification: T): T {
    return {
      ...notification,
      ...(notification.resource !== undefined && {
        resource: obfuscateEmailsInText(notification.resource),
      }),
      ...(notification.resourceData && {
        resourceData: {
          ...notification.resourceData,
          '@odata.id': obfuscateEmailsInText(notification.resourceData['@odata.id']),
        },
      }),
    };
  }
}
