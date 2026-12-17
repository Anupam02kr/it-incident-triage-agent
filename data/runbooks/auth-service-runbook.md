# Auth Service Incident Runbook

## Overview
The `auth-service` handles user authentication, SSO callbacks, JWT issuance, and `/oauth/token` refresh flows backed by Redis session cache and the identity database.

## HTTP 503 and Readiness Probe Failures
### Symptoms
- Elevated HTTP 503 or 401 errors on `/oauth/token` or `/sso/callback`.
- Readiness probe failures or pod restarts in `auth-service`.
- Spikes in login latency above 500 ms.

### Diagnostic Steps
1. Check `auth-service` health endpoint and pod readiness status.
2. Inspect Redis session cache hit rate and connection saturation metrics.
3. Review `/oauth/token` error logs for upstream identity provider timeouts or signing-key fetch failures.

### Recommended Actions (Human Approval Required)
- If Redis cache hit rate drops below 75%, verify Redis memory eviction policy and cluster failover state before flushing stale keys.
- If JWT signing-key rotation caused 401 spikes, validate JWKS endpoint cache TTL and coordinate key rollback with identity admins.

## Escalation
Escalate P1 authentication outages blocking all user logins to the Identity & Access On-Call Lead immediately.
