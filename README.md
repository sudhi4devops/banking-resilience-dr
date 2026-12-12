# Banking Resilience & DR: Measured RTO/RPO, Canary Rollbacks, Chaos Game Days

![ci](https://github.com/sudhi4devops/banking-resilience-dr/actions/workflows/ci.yml/badge.svg)
![RPO](https://img.shields.io/badge/RPO-0%20acknowledged%20txns-2E7D32)
![Argo Rollouts](https://img.shields.io/badge/Argo%20Rollouts-canary%20%2B%20analysis-EF7B4D?logo=argo)

Regulators and auditors ask banks to **prove** they can recover, not just say so. This repo makes resilience
testable: a **database failover drill that measures RTO and RPO** on every run and weekly, **canary releases
that roll back on SLO breach**, **chaos experiments** for game days, and DR infrastructure designed around
**Qatar's single-region, no-pair reality**.

## Measured result

The failover drill kills the PostgreSQL primary while a writer commits ledger rows, promotes the
synchronous standby, and checks every acknowledged transaction on the new primary:

| Metric | Target | Measured |
|---|---|---|
| RTO (failure → next successful write) | ≤ 30 s | **3.3 s** |
| RPO (acknowledged transactions lost) | 0 | **0** of 697 |

The CI job repeats this on every push and **every week**, publishes the table to the run summary, and keeps
the evidence for 400 days.

### Why synchronous: the async comparison

A second CI job runs the same drill against an **asynchronous** standby (no `synchronous_standby_names`)
whose replication link has 20 ms of one-way latency (`drill/lag_proxy.py`), like a standby at a second site.
It reports the loss but never fails the build; it exists to show what the synchronous setting buys.

| Replication | RTO | Acknowledged rows lost | Enforced |
|---|---|---|---|
| Synchronous (`FIRST 1 (replica1)`) | 3.28 s | **0** of 730 | yes, RPO = 0 |
| Asynchronous, 20 ms link | 3.28 s | **2** of 744 | no, report only |

Measured in one local run on PostgreSQL 16 (writer committing every 10 ms). With async, every commit
acknowledged inside the replication delay before the failure is gone; the exact count varies run to run
and grows with write rate and link latency. Each CI run's numbers are in its summary.

## Components

```mermaid
flowchart TB
  subgraph QC["Qatar Central: 3 availability zones, no paired region"]
    subgraph Z1[Zone 1]
      P1[payments pods]
    end
    subgraph Z2[Zone 2]
      P2[payments pods]
    end
    subgraph Z3[Zone 3]
      P3[payments pods]
    end
    DBP[(Ledger primary)] -- synchronous replication --> DBS[(Standby)]
    RSV[(Recovery vault<br/>ZRS · immutable · soft delete)]
  end
  AR[Argo Rollouts<br/>5→25→50→100%] -->|Prometheus SLO analysis| P1 & P2 & P3
  CH[Chaos Mesh game days] -.pod kill · DB latency · zone partition · Vault loss.-> QC
  DR[(In-country secondary site)] -.QCB-approved geo option only.- DBP
```

| Area | What | Where |
|---|---|---|
| **Failover drill** | Writer under load, kill primary, promote standby, verify every acknowledged row; pass/fail on RTO/RPO; async variant reports what would be lost | `drill/failover_drill.py`, `drill/local-cluster.sh`, `drill/lag_proxy.py` |
| **Progressive delivery** | Canary 5 → 25 → 50 → 100%; auto-abort if success rate < 99.5% or p95 > 300 ms | `rollouts/payments-rollout.yaml` |
| **Zone resilience** | Topology spread across zones, PDB (4 of 6 always up) | Rollout spec |
| **Chaos engineering** | Pod loss, DB latency, availability-zone partition, Vault outage; monthly game-day schedule | `chaos/experiments.yaml` |
| **Backups** | Zone-redundant Recovery Services vault, **immutable**, soft delete, 4-hourly tier-0 backups, retention 35d / 12m / 7y | `terraform/backup.tf` |
| **Regulatory guardrail** | Geo-failover outside Qatar is only created with a recorded **QCB approval reference** (Terraform precondition) | `terraform/sql-failover.tf` |
| **Runbook** | Objectives per tier, scenarios A–D, game-day template | `docs/dr-runbook.md` |

## Lessons the drill caught

Building the drill surfaced a classic production trap. With `synchronous_standby_names` set **before** the
standby was streaming, the primary **blocked every commit**. The cluster script now turns synchronous
replication on only after the standby is confirmed `streaming`, and the runbook says to rebuild a standby
before re-enabling it after a failover.

## Run the drill

```bash
./drill/local-cluster.sh up            # primary :5433 + synchronous standby :5434 (newest installed PostgreSQL)
PG_BIN=$(./drill/local-cluster.sh bin)
pip install -r requirements.txt
python drill/failover_drill.py --hosts 127.0.0.1:5433,127.0.0.1:5434 \
  --kill-cmd "sudo -u postgres $PG_BIN/pg_ctl -D /tmp/pg-drill/primary -m immediate stop" \
  --promote-cmd "sudo -u postgres $PG_BIN/pg_ctl -D /tmp/pg-drill/replica promote"
./drill/local-cluster.sh down

# async comparison: same drill, standby behind a delayed link, loss reported but not enforced
REPLICATION_DELAY_MS=20 ./drill/local-cluster.sh up --async
python drill/failover_drill.py --hosts 127.0.0.1:5433,127.0.0.1:5434 \
  --kill-cmd "sudo -u postgres $PG_BIN/pg_ctl -D /tmp/pg-drill/primary -m immediate stop" \
  --promote-cmd "sudo -u postgres $PG_BIN/pg_ctl -D /tmp/pg-drill/replica promote" \
  --replication async --report-only
./drill/local-cluster.sh down
```

## License

MIT
