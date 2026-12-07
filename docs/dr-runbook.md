# Disaster recovery runbook: payments platform

## Recovery objectives

| Tier | Services | RTO | RPO | How it's met |
|---|---|---|---|---|
| 0 | Payments API, payments ledger | 15 min | **0** (no acknowledged transaction lost) | Synchronous standby; zone-redundant pods and database; automatic failover |
| 1 | Fraud scoring, notifications | 1 h | 15 min | Stateless across 3 zones; queue replay |
| 2 | Reporting, analytics | 24 h | 24 h | Restore from immutable backups |

**Measured, not assumed.** CI kills the primary database under write load every week and checks RTO ≤ 30 s
and RPO = 0 acknowledged rows. The latest measured result is in the run summary and kept as evidence for
400 days.

## Regional design constraint

Azure **Qatar Central** has three availability zones and **no paired region**. QCB rules keep customer data in
Qatar, so:

1. **Primary resilience is zone-level**: every tier-0 component spans zones 1–3 (topology spread, ZRS
   storage, zone-redundant SQL Business Critical, zone-redundant Recovery Services vault).
2. **A site-level secondary stays in-country**, for example the bank's own data centre, unless the QCB
   approves cross-border replication. Terraform refuses to create a foreign geo-secondary without a recorded
   approval reference.

## Scenarios

### A. Loss of one availability zone
- **Detection:** node NotReady in one zone, zone-scoped alerts.
- **Automatic:** pods reschedule onto zones 2–3 (PDB `minAvailable: 4` of 6); the SQL BC replica in another
  zone takes over.
- **Operator:** confirm capacity (cluster autoscaler), watch the error rate; no failover decision needed.

### B. Database primary failure
- **Automatic:** the synchronous standby is promoted; clients reconnect through the multi-host connection
  string (`target_session_attrs=read-write`).
- **Operator:** confirm the new primary, then rebuild a fresh standby before re-enabling synchronous commit,
  **otherwise the primary blocks waiting for a standby that isn't there**.

### C. Bad release
- **Automatic:** Argo Rollouts analysis (success rate ≥ 99.5%, p95 ≤ 300 ms) aborts the canary and shifts
  traffic back to stable.
- **Operator:** open an incident with the analysis run attached; fix forward through a normal PR.

### D. Ransomware or destructive admin action
- **Protection:** immutable, soft-deleted backups; `CanNotDelete` locks; WORM audit archive; separation of
  duties (key admins can't read data).
- **Recovery:** restore into a clean, isolated resource group, then verify with SQL Ledger digests before
  reconnecting.

## Game days

Monthly (Chaos Mesh `Schedule`): pod loss, database latency, zone partition, Vault unreachable. Each game
day records: hypothesis, blast radius, observed behaviour, RTO/RPO measured, follow-up actions.
