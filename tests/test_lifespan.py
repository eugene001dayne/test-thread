from fastapi.testclient import TestClient

from testthread import server as main


def test_the_scheduler_runs_while_the_app_runs_and_stops_after():
    with TestClient(main.app):
        assert main.scheduler.running
        assert [job.func for job in main.scheduler.get_jobs()] == [main.run_scheduled_suites]
    assert not main.scheduler.running


def test_starting_the_app_again_never_duplicates_the_job():
    for _ in range(2):
        with TestClient(main.app):
            pass
    with TestClient(main.app):
        assert len(main.scheduler.get_jobs()) == 1
