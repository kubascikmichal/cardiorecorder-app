from cardiorecorder.processes.selfcheck import run_checks


def test_selfcheck_passes_in_dev_environment(qapp: object) -> None:
    report = run_checks()
    failed = {k: v["detail"] for k, v in report["checks"].items() if not v["ok"]}
    assert not failed
