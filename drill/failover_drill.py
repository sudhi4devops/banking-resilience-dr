"""Database failover drill: measures real RTO and RPO instead of assuming them.

A writer commits ledger rows continuously and records every commit the database acknowledged.
The drill then kills the primary, promotes the standby, and measures:

  RTO  - seconds from the failure until the application's next successful write
  RPO  - acknowledged (committed) rows missing on the new primary; must be 0 for payments

The writer uses a multi-host connection string with target_session_attrs=read-write, the same
way a production client finds the current primary after a failover.

    python drill/failover_drill.py --hosts 127.0.0.1:5433,127.0.0.1:5434 \\
        --kill-cmd "pg_ctl -D /data/primary -m immediate stop" \\
        --promote-cmd "pg_ctl -D /data/replica promote"

Pass --replication async --report-only to run the same drill against an asynchronous standby and
report how many acknowledged rows were lost without failing the run.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import shlex
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

import psycopg


@dataclass
class DrillResult:
    acknowledged_writes: int = 0
    failed_attempts: int = 0
    rto_seconds: float | None = None
    lost_acknowledged_rows: int | None = None
    new_primary: str | None = None
    timeline: list[str] = field(default_factory=list)

    def passed(self, max_rto: float, max_lost: int) -> bool:
        return (
            self.rto_seconds is not None
            and self.rto_seconds <= max_rto
            and self.lost_acknowledged_rows is not None
            and self.lost_acknowledged_rows <= max_lost
        )


def conninfo(hosts: str, dbname: str, user: str, password: str) -> str:
    names, ports = zip(*(h.rsplit(":", 1) for h in hosts.split(",")), strict=True)
    return (
        f"host={','.join(names)} port={','.join(ports)} dbname={dbname} user={user} password={password} "
        "target_session_attrs=read-write connect_timeout=2"
    )


class Writer(threading.Thread):
    def __init__(self, dsn: str, interval: float) -> None:
        super().__init__(daemon=True)
        self.dsn, self.interval = dsn, interval
        self.acked: list[str] = []
        self.failures = 0
        self.first_success_after: dict[float, float] = {}
        self.failure_marker: float | None = None
        self.outage_seen = False  # recovery only counts once the writer has actually hit the outage
        self.stop = threading.Event()
        self.lock = threading.Lock()

    def mark_failure(self, t: float) -> None:
        with self.lock:
            self.failure_marker = t
            self.outage_seen = False

    def run(self) -> None:
        conn = None
        while not self.stop.is_set():
            try:
                if conn is None or conn.closed:
                    conn = psycopg.connect(self.dsn, autocommit=True)
                tx_id = str(uuid.uuid4())
                conn.execute("INSERT INTO ledger (id, amount) VALUES (%s, %s)", (tx_id, 100))
                now = time.monotonic()
                with self.lock:
                    self.acked.append(tx_id)  # only after the commit returned successfully
                    if (
                        self.failure_marker is not None
                        and self.outage_seen
                        and self.failure_marker not in self.first_success_after
                    ):
                        self.first_success_after[self.failure_marker] = now
            except psycopg.Error:
                self.failures += 1
                with self.lock:
                    if self.failure_marker is not None:
                        self.outage_seen = True
                if conn is not None:
                    with contextlib.suppress(psycopg.Error):
                        conn.close()
                conn = None
                time.sleep(0.2)
                continue
            time.sleep(self.interval)
        if conn is not None:
            conn.close()


def run_cmd(cmd: str) -> None:
    subprocess.run(shlex.split(cmd), check=True, timeout=60)  # noqa: S603 - operator-supplied drill command


def setup_schema(dsn: str) -> None:
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS ledger (id uuid PRIMARY KEY, amount numeric NOT NULL, "
            "created_at timestamptz NOT NULL DEFAULT now())"
        )


def drill(args: argparse.Namespace) -> DrillResult:
    dsn = conninfo(args.hosts, args.dbname, args.user, args.password)
    setup_schema(dsn)
    result = DrillResult()
    log = result.timeline.append

    writer = Writer(dsn, args.interval)
    writer.start()
    time.sleep(args.warmup)
    log(f"steady state: {len(writer.acked)} acknowledged writes")

    t_fail = time.monotonic()
    writer.mark_failure(t_fail)
    run_cmd(args.kill_cmd)
    log("primary killed")

    time.sleep(args.detect_delay)  # time a failover manager would take to declare the primary dead
    run_cmd(args.promote_cmd)
    log(f"standby promoted after {time.monotonic() - t_fail:.1f}s")

    deadline = time.monotonic() + args.max_rto * 3
    while t_fail not in writer.first_success_after and time.monotonic() < deadline:
        time.sleep(0.1)
    if t_fail in writer.first_success_after:
        result.rto_seconds = round(writer.first_success_after[t_fail] - t_fail, 2)
        log(f"writes resumed: RTO {result.rto_seconds}s")
    else:
        log("writes did not resume")

    time.sleep(args.cooldown)
    writer.stop.set()
    writer.join(timeout=10)

    with psycopg.connect(dsn, autocommit=True) as conn:
        result.new_primary = f"{conn.info.host}:{conn.info.port}"
        present = {str(r[0]) for r in conn.execute("SELECT id FROM ledger").fetchall()}
    result.acknowledged_writes = len(writer.acked)
    result.failed_attempts = writer.failures
    result.lost_acknowledged_rows = len(set(writer.acked) - present)
    log(f"verified on new primary {result.new_primary}: {result.lost_acknowledged_rows} acknowledged rows lost")
    return result


def report(result: DrillResult, args: argparse.Namespace, out: Path | None) -> str:
    ok = result.passed(args.max_rto, args.max_lost)
    replication = getattr(args, "replication", "sync")
    report_only = getattr(args, "report_only", False)
    verdict = "PASSED" if ok else "FAILED"
    if report_only:
        verdict += " (report only, not enforced)"
    mode = "synchronous" if replication == "sync" else "asynchronous"
    md = "\n".join(
        [
            f"## Failover drill, {mode} replication: {verdict}",
            "",
            "| Metric | Target | Measured |",
            "|---|---|---|",
            f"| RTO (failure → next successful write) | ≤ {args.max_rto}s | {result.rto_seconds}s |",
            f"| RPO (acknowledged rows lost) | ≤ {args.max_lost} | {result.lost_acknowledged_rows} |",
            f"| Acknowledged writes during drill | | {result.acknowledged_writes} |",
            f"| Failed write attempts (retried) | | {result.failed_attempts} |",
            f"| New primary | | {result.new_primary} |",
            "",
            "Timeline:",
            *[f"1. {t}" for t in result.timeline],
        ]
    )
    if out:
        out.mkdir(parents=True, exist_ok=True)
        (out / "drill.json").write_text(
            json.dumps(
                {**asdict(result), "replication": replication, "passed": ok, "enforced": not report_only}, indent=2
            )
        )
        (out / "drill.md").write_text(md + "\n")
    return md


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--hosts", required=True, help="primary,standby as host:port,host:port")
    ap.add_argument("--dbname", default="ledger")
    ap.add_argument("--user", default="app")
    ap.add_argument("--password", default="app-password")
    ap.add_argument("--kill-cmd", required=True)
    ap.add_argument("--promote-cmd", required=True)
    ap.add_argument("--warmup", type=float, default=5)
    ap.add_argument("--detect-delay", type=float, default=3)
    ap.add_argument("--cooldown", type=float, default=3)
    ap.add_argument("--interval", type=float, default=0.01)
    ap.add_argument("--max-rto", type=float, default=30)
    ap.add_argument("--max-lost", type=int, default=0)
    ap.add_argument("--out", type=Path)
    ap.add_argument(
        "--replication",
        choices=["sync", "async"],
        default="sync",
        help="replication mode of the cluster under test (labels the report)",
    )
    ap.add_argument(
        "--report-only",
        action="store_true",
        help="always exit 0; use for the async comparison run, where data loss is expected",
    )
    args = ap.parse_args(argv)

    result = drill(args)
    print(report(result, args, args.out))
    if args.report_only:
        return 0
    return 0 if result.passed(args.max_rto, args.max_lost) else 1


if __name__ == "__main__":
    sys.exit(main())
