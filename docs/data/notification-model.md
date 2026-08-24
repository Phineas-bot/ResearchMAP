# Notification model

A notification records recipient, type/version, safe title/summary, resource reference, originating event, creation time, read time, and current delivery state. Uniqueness prevents duplicate delivery on event retry.

The notification list is recipient-scoped and revalidates referenced-resource visibility. Notification deletion/read state does not delete the underlying audit or domain event.
