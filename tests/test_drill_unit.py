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
