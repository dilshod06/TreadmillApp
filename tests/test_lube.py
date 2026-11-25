"""The optional reminder to lubricate the belt."""
import pytest

from pitpat.config import Config
from pitpat.controller import Controller

from fakes import RUNNING, STOPPED, FakeTreadmill

MILE = 1609.344
TITLE = "Time to lubricate the belt"


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    from pitpat import controller as controller_module

    monkeypatch.setattr(controller_module, "RESEND_AFTER", 0)
    FakeTreadmill.instances.clear()


async def connected(**cfg):
    c = Controller(Config(address="AA:BB", **cfg), FakeTreadmill)
    c.notices = []
    c.on_notify = lambda message, severity, title: c.notices.append((message, severity, title))
    c.now = 1000.0
    c.clock = lambda: c.now
    c.start()
    await c._connect_task
    return c, FakeTreadmill.instances[-1]


def warnings(c):
    return [n for n in c.notices if n[2] == TITLE]


def run(t, miles, minutes=None):
    t.feed(flags=RUNNING, target=3000, speed=3000, distance=round(miles * MILE),
           duration_ms=round((minutes if minutes is not None else miles * 20) * 60_000))


def stop_for_good(c, t, miles):
    t.feed(flags=STOPPED, distance=round(miles * MILE))
    c.now += 181
    t.feed(flags=STOPPED, distance=round(miles * MILE))


async def test_it_is_off_until_the_person_turns_it_on():
    c, t = await connected()
    assert c.view().lube_reminder is False
    run(t, 0)
    run(t, 500)
    assert c.view().lube_metres == 0 and not c.view().lube_alert and warnings(c) == []


async def test_it_warns_when_the_belt_reaches_the_distance_and_not_before():
    c, t = await connected()
    c.set_lube(True, 10 * MILE)
    run(t, 0)
    run(t, 9)
    assert not c.view().lube_alert and warnings(c) == []
    run(t, 10.2)
    assert c.view().lube_alert
    (n,) = warnings(c)
    assert n[1] == "warning" and "16 km since it was last lubricated" in n[0]  # The fake treadmill is metric
    run(t, 11)
    assert len(warnings(c)) == 1  # Once, not on every reading


async def test_dismissing_keeps_the_workout_going_and_it_returns_with_the_next_one():
    c, t = await connected()
    c.set_lube(True, 5 * MILE)
    run(t, 0)
    run(t, 5.5)
    assert c.view().lube_alert
    c.dismiss_lube()
    assert not c.view().lube_alert
    run(t, 6)  # Still running, still counting, no new warning
    assert not c.view().lube_alert and len(warnings(c)) == 1
    assert c.view().lube_metres == pytest.approx(6 * MILE, abs=2)

    stop_for_good(c, t, 6)  # Workout over
    assert not c.view().lube_alert
    run(t, 0)  # The next one starts
    assert c.view().lube_alert and len(warnings(c)) == 2


async def test_a_pause_inside_a_workout_does_not_bring_it_back():
    c, t = await connected()
    c.set_lube(True, 5 * MILE)
    run(t, 0)
    run(t, 5.5)
    c.dismiss_lube()
    t.feed(flags=STOPPED, distance=round(5.5 * MILE), duration_ms=round(5.5 * 20 * 60_000))  # A pause, then carries on
    run(t, 5.6)
    assert not c.view().lube_alert and len(warnings(c)) == 1


async def test_lubricating_it_starts_the_count_again():
    c, t = await connected()
    c.set_lube(True, 5 * MILE)
    run(t, 0)
    run(t, 5.5)
    c.reset_lube()
    assert c.view().lube_metres == 0 and not c.view().lube_alert
    run(t, 6)  # Counts from the reset, not from the start of the workout
    assert c.view().lube_metres == pytest.approx(0.5 * MILE, abs=2) and not c.view().lube_alert
    stop_for_good(c, t, 6)
    run(t, 0)
    assert not c.view().lube_alert  # Nothing to remind about


async def test_the_count_is_kept_between_runs_of_the_app():
    c, t = await connected()
    c.set_lube(True, 100 * MILE)
    run(t, 0)
    run(t, 3)
    await c.shutdown()
    assert Config.load().lube_metres == pytest.approx(3 * MILE, abs=2)
    assert Config.load().lube_reminder is True

    c2, t2 = await connected(**{k: v for k, v in Config.load().__dict__.items() if k.startswith("lube")})
    assert c2.view().lube_metres == pytest.approx(3 * MILE, abs=2)


async def test_a_reminder_that_is_due_is_shown_again_when_the_app_starts_a_workout():
    c, t = await connected(lube_reminder=True, lube_every_metres=5 * MILE, lube_metres=6 * MILE)
    assert c.view().lube_alert  # Already due, from before
    c.dismiss_lube()
    run(t, 0)  # A workout begins
    assert c.view().lube_alert and len(warnings(c)) == 1


async def test_turning_it_off_hides_the_warning_and_stops_counting():
    c, t = await connected(lube_reminder=True, lube_every_metres=5 * MILE, lube_metres=6 * MILE)
    assert c.view().lube_alert
    c.set_lube(False)
    assert not c.view().lube_alert
    run(t, 0)
    run(t, 2)
    assert c.view().lube_metres == pytest.approx(6 * MILE)  # Unchanged while it is off


async def test_the_distance_is_limited_to_a_sensible_range():
    c, t = await connected()
    c.set_lube(True, 5)
    assert c.view().lube_every_metres == pytest.approx(MILE)  # At least a mile
    c.set_lube(every_metres=1e12)
    assert c.view().lube_every_metres == pytest.approx(10_000 * MILE)
