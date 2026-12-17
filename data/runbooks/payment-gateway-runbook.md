# Payment Gateway Incident Runbook

## Overview
The `payment-gateway` processes checkout authorizations, card captures, and upstream processor webhooks. It uses a circuit breaker for downstream card-capture calls and a dead-letter queue (DLQ) for failed webhook events.

## Upstream Webhook Timeouts and Circuit Breaker Open
### Symptoms
- Checkout requests timing out (>5000 ms).
- Circuit breaker state reported as OPEN for `card-capture` downstream.
- Rapid growth in the payment dead-letter queue (DLQ).

### Diagnostic Steps
1. Verify `payment-gateway` health diagnostics for circuit-breaker state and DLQ depth.
2. Inspect processor gateway status page and outbound TLS/network error logs.
3. Check idempotency key logs to confirm duplicate retries are not occurring.

### Recommended Actions (Human Approval Required)
- Do NOT replay DLQ messages blindly until downstream card-capture latency stabilizes below 1000 ms.
- Obtain SRE and Payments Lead approval before toggling circuit-breaker overrides or failing over to secondary payment processor.

## Escalation
Page Payments On-Call and Incident Commander for any production checkout outage (P1).
