# Notification architecture

Persisted domain event -> notification policy -> authorized recipient resolution -> durable notification record -> in-app list/read state.

Recipient policy is explicit by event type and role. Creation is idempotent per event, recipient, and notification type. A notification stores a safe summary and link reference, not unrestricted sensitive content. Reads enforce current visibility so revoked access cannot be bypassed through old notifications.

See ADR-007 and the baseline notification requirements.
