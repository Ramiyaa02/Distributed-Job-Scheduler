from app.scheduler_runner import SchedulerRunner


def test_scheduler_runner_can_be_constructed_without_starting_loop():
    runner = SchedulerRunner(poll_interval=15.0)

    assert runner.scheduler is not None
    assert runner.scheduler.poll_interval == 15.0
    assert runner.stop_event.is_set() is False

    runner.request_stop()
    assert runner.stop_event.is_set() is True
