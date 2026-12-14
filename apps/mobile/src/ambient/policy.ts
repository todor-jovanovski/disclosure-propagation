// The delivery policy that every update passes through (spec 16.2): the seam of the Ambient
// Intelligence component, which will weigh each update's Urgency against the user's
// Interruptibility to choose its Delivery mode. Until it is built, every update notifies at once.
import type { components } from '@disprop/shared';

export type Update = components['schemas']['Update'];

/** How an update reaches the user: a notification now, the next Digest, or only the widget. */
export type DeliveryMode = 'notify' | 'digest' | 'widget';

export type DeliveryPolicy = (update: Update) => Promise<DeliveryMode>;

export const deliveryPolicy: DeliveryPolicy = async () => 'notify';
