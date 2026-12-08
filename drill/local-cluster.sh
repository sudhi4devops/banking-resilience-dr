#!/usr/bin/env bash
# Build a primary + synchronous standby PostgreSQL pair on this machine (no containers needed).
# Usage: drill/local-cluster.sh up|down|bin    (run as a user that can sudo to postgres)
set -euo pipefail
# Use PG_BIN if given, otherwise the newest PostgreSQL installed on this machine
BIN="${PG_BIN:-$(find /usr/lib/postgresql -maxdepth 2 -name bin -type d 2>/dev/null | sort -V | tail -1)}"
BASE="${PG_BASE:-/tmp/pg-drill}"
PRIMARY_PORT=5433
REPLICA_PORT=5434
as_pg() { sudo -u postgres "$@"; }

bin() { echo "$BIN"; }

up() {
  [[ -x "$BIN/initdb" ]] || { echo "PostgreSQL server binaries not found (set PG_BIN)" >&2; exit 1; }
  down >/dev/null 2>&1 || true
  sudo install -d -o postgres -g postgres "$BASE"
  as_pg "$BIN/initdb" -D "$BASE/primary" -U postgres --auth=trust >/dev/null
  cat <<CONF | as_pg tee -a "$BASE/primary/postgresql.conf" >/dev/null
port = $PRIMARY_PORT
listen_addresses = '127.0.0.1'
unix_socket_directories = '$BASE'
wal_level = replica
max_wal_senders = 5
hot_standby = on
synchronous_commit = on
CONF
  echo "host replication replicator 127.0.0.1/32 trust" | as_pg tee -a "$BASE/primary/pg_hba.conf" >/dev/null
  as_pg "$BIN/pg_ctl" -D "$BASE/primary" -l "$BASE/primary.log" -w start >/dev/null
  as_pg psql -h "$BASE" -p $PRIMARY_PORT -U postgres -q \
    -c "CREATE ROLE replicator WITH REPLICATION LOGIN" \
    -c "CREATE ROLE app WITH LOGIN PASSWORD 'app-password'" \
    -c "CREATE DATABASE ledger OWNER app"
  as_pg "$BIN/pg_basebackup" -h 127.0.0.1 -p $PRIMARY_PORT -U replicator -D "$BASE/replica" -R -X stream \
    -d "application_name=replica1"
  as_pg sed -i "s/^port = $PRIMARY_PORT/port = $REPLICA_PORT/" "$BASE/replica/postgresql.conf"
  as_pg "$BIN/pg_ctl" -D "$BASE/replica" -l "$BASE/replica.log" -w start >/dev/null
  # Turn on synchronous replication only once the standby is streaming; enabling it first would
  # block every commit on the primary waiting for a standby that doesn't exist yet.
  for _ in $(seq 1 30); do
    as_pg psql -h "$BASE" -p $PRIMARY_PORT -U postgres -Atc \
      "SELECT 1 FROM pg_stat_replication WHERE application_name = 'replica1' AND state = 'streaming'" | grep -q 1 && break
    sleep 1
  done
  as_pg psql -h "$BASE" -p $PRIMARY_PORT -U postgres -q \
    -c "ALTER SYSTEM SET synchronous_standby_names = 'FIRST 1 (replica1)'" -c "SELECT pg_reload_conf()"
  sleep 1
  echo "primary :$PRIMARY_PORT  standby :$REPLICA_PORT (synchronous)"
  as_pg psql -h "$BASE" -p $PRIMARY_PORT -U postgres -Atc "SELECT application_name, sync_state FROM pg_stat_replication"
}

down() {
  for node in primary replica; do
    as_pg "$BIN/pg_ctl" -D "$BASE/$node" -m immediate stop 2>/dev/null || true
  done
  sudo rm -rf "$BASE"
}

"${1:-up}"
