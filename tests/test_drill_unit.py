from argparse import Namespace

from drill.failover_drill import DrillResult, conninfo, report


def test_conninfo_lists_all_hosts_and_requires_read_write():
    dsn = conninfo("10.0.0.1:5432,10.0.0.2:6432", "ledger", "app", "pw")
    assert "host=10.0.0.1,10.0.0.2" in dsn
    assert "port=5432,6432" in dsn
    assert "target_session_attrs=read-write" in dsn


def test_pass_fail_thresholds():
    assert DrillResult(rto_seconds=4.0, lost_acknowledged_rows=0).passed(30, 0)
    assert not DrillResult(rto_seconds=45.0, lost_acknowledged_rows=0).passed(30, 0)
    assert not DrillResult(rto_seconds=4.0, lost_acknowledged_rows=3).passed(30, 0)
    assert not DrillResult(rto_seconds=None, lost_acknowledged_rows=0).passed(30, 0)


def test_report_written(tmp_path):
    args = Namespace(max_rto=30, max_lost=0)
    md = report(
        DrillResult(
            acknowledged_writes=10,
            rto_seconds=3.3,
            lost_acknowledged_rows=0,
            new_primary="db2:5432",
            timeline=["primary killed"],
        ),
        args,
        tmp_path,
    )
    assert "PASSED" in md and (tmp_path / "drill.json").exists()


def test_report_labels_async_run_as_not_enforced(tmp_path):
    import json

    args = Namespace(max_rto=30, max_lost=0, replication="async", report_only=True)
    md = report(DrillResult(rto_seconds=3.0, lost_acknowledged_rows=12), args, tmp_path)
    assert "asynchronous replication" in md
    assert "FAILED (report only, not enforced)" in md
    data = json.loads((tmp_path / "drill.json").read_text())
    assert data["replication"] == "async" and data["enforced"] is False and data["lost_acknowledged_rows"] == 12


def test_report_only_exits_zero_even_when_rows_are_lost(monkeypatch):
    from drill import failover_drill

    monkeypatch.setattr(failover_drill, "drill", lambda args: DrillResult(rto_seconds=3.0, lost_acknowledged_rows=5))
    base = ["--hosts", "a:1,b:2", "--kill-cmd", "true", "--promote-cmd", "true"]
    assert failover_drill.main([*base, "--replication", "async", "--report-only"]) == 0
    assert failover_drill.main(base) == 1
