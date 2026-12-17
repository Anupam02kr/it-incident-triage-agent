# PostgreSQL Primary Database Runbook

## Overview
`postgres-primary` serves transactional writes and feeds streaming replication to read standbys. High connection utilization or lock contention quickly degrades dependent services.

## Connection Pool Exhaustion and Lock Contention
### Symptoms
- Active connections approaching `max_connections` (90%+ utilization).
- Replication lag increasing on standby nodes (e.g., >10 seconds).
- Long-running lock waits on high-traffic tables such as `orders_ledger`.

### Diagnostic Steps
1. Inspect `pg_stat_activity` for idle-in-transaction sessions or blocked queries.
2. Check PgBouncer / application pool saturation metrics and recent deployment diffs.
3. Monitor standby replication lag and WAL disk utilization.

### Recommended Actions (Human Approval Required)
- Identify blocking PIDs from `pg_locks` and obtain DBA/service-owner approval before running `pg_terminate_backend`.
- Avoid increasing `max_connections` during an active CPU/IOPS spike without confirming connection pooler limits.

## Escalation
Escalate sustained replication lag or connection exhaustion in production to Primary DBA On-Call.
