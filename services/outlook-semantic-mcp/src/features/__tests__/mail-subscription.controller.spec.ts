/** biome-ignore-all lint/suspicious/noExplicitAny: Construct the controller with stub dependencies and read its private logger */
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { obfuscateEmail } from '~/utils/obfuscate-email';
import { Redacted } from '~/utils/redacted';
import { MailSubscriptionController } from '../mail-subscription.controller';

const mailboxAddress = 'jane.doe@contoso.example';
const hashedMailbox = obfuscateEmail(mailboxAddress);

const resourceData = {
  id: 'AAMkMessage=',
  '@odata.type': '#Microsoft.Graph.Message',
  '@odata.id': `Users/${mailboxAddress}/Messages/AAMkMessage=`,
};

describe('MailSubscriptionController', () => {
  let unit: MailSubscriptionController;
  let warn: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    const untrustedUtils = { isWebhookTrustedViaState: vi.fn().mockReturnValue(false) };
    unit = new MailSubscriptionController(
      {} as any,
      {} as any,
      untrustedUtils as any,
      {} as any,
      {} as any,
      {} as any,
    );
    warn = (unit as any).logger.warn;
  });

  it('hashes the mailbox address in a discarded change notification', async () => {
    await unit.notification({
      value: [
        {
          changeType: 'created',
          clientState: new Redacted('wrong-secret'),
          resource: `Users/${mailboxAddress}/Messages/AAMkMessage=`,
          resourceData,
          subscriptionExpirationDateTime: new Date('2027-01-01T00:00:00Z'),
          subscriptionId: 'subscription-1',
          tenantId: 'tenant-1',
        },
      ],
    });

    expect(warn).toHaveBeenCalledWith(
      expect.objectContaining({
        changeNotification: expect.objectContaining({
          resource: `Users/${hashedMailbox}/Messages/AAMkMessage=`,
          resourceData: {
            ...resourceData,
            '@odata.id': `Users/${hashedMailbox}/Messages/AAMkMessage=`,
          },
          subscriptionId: 'subscription-1',
        }),
      }),
    );
    expect(JSON.stringify(warn.mock.calls)).not.toContain(mailboxAddress);
  });

  it('hashes the mailbox address in a discarded lifecycle notification', async () => {
    await unit.lifecycle({
      value: [
        {
          clientState: new Redacted('wrong-secret'),
          lifecycleEvent: 'reauthorizationRequired',
          resourceData,
          subscriptionExpirationDateTime: new Date('2027-01-01T00:00:00Z'),
          subscriptionId: 'subscription-1',
          tenantId: 'tenant-1',
        },
      ],
    });

    expect(warn).toHaveBeenCalledWith(
      expect.objectContaining({
        lifecycleNotification: expect.objectContaining({
          resourceData: {
            ...resourceData,
            '@odata.id': `Users/${hashedMailbox}/Messages/AAMkMessage=`,
          },
          subscriptionId: 'subscription-1',
        }),
      }),
    );
    expect(JSON.stringify(warn.mock.calls)).not.toContain(mailboxAddress);
  });
});
