# API Gateway Incident Runbook

## Overview
`api-gateway` terminates external TLS connections, enforces rate limits, and routes traffic to backend microservices including `auth-service` and `payment-gateway`.

## HTTP 502 Bad Gateway and TLS Handshake Queue Spikes
### Symptoms
- Sudden rise in HTTP 502 Bad Gateway or 504 Gateway Timeout responses at the edge.
- TLS handshake queue depth or connection reset warnings.
- Upstream route health checks failing (for example `/v2/checkout`).

### Diagnostic Steps
1. Separate edge gateway errors from upstream microservice failures by checking upstream response codes in access logs.
2. Verify TLS certificate expiration dates and OCSP stapling status.
3. Check connection keep-alive timeouts between `api-gateway` and upstream load balancers.

### Recommended Actions (Human Approval Required)
- If 502s originate from a specific upstream service, triage that upstream service first before adjusting gateway timeouts.
- Obtain Network/Edge On-Call approval before modifying rate-limit rules or draining edge PoPs.

## Escalation
Escalate multi-route edge outages to Network & Edge Infrastructure On-Call.
