# Notification Worker Runbook

## Overview
`notification-worker` consumes asynchronous events from the notification queue and dispatches transactional emails, SMS alerts, and webhooks via external SMTP/messaging relays.

## Queue Consumer Lag and Delivery Delays
### Symptoms
- Delayed password-reset or receipt emails reported by customers.
- Growing notification queue depth or consumer lag metrics.
- SMTP relay 421/451 throttling responses or bounce spikes.

### Diagnostic Steps
1. Check `notification-worker` health endpoint for queue lag and SMTP relay status.
2. Inspect worker logs for rate-limiting or invalid template rendering exceptions.
3. Verify dead-letter queue count for malformed notification payloads.

### Recommended Actions (Human Approval Required)
- If SMTP relay throttling is active, adjust worker concurrency only after Messaging Team approval.
- Quarantine poison-pill payloads before restarting consumer pods.

## Escalation
Route sustained P2/P3 notification delays to the Messaging Platform L2 queue.
