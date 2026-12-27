"""Simulated runs over several days: a clock, a fake `kite` and a fake Google Sheet."""
from datetime import datetime, time, timedelta

import gspread
import pytest

from src.client import ZerodhaClient
from src.daily import IST, DailyCheck
from src.history import GoogleSheetHistory
from src.kite_cli import KiteCli
from tests.fakes import FakeKite, FakeSheetsSession, holding

MONDAY = datetime(2026, 12, 21, 9, 0, tzinfo=IST)
EXPIRED = "session expired; run `kite auth login`"


class World:
    """Everything outside the daily check, moved forward one minute at a time."""

    def __init__(self, folder):
        self.kite = FakeKite(folder)
        self.session = FakeSheetsSession()
        self.alerts = []
        self.analysed = []
        self.now = MONDAY
        self.closed_days = set()
        self.logins = None  # None: Mudit signs in every morning. Else {date: time}.
        self.price = 120.0
        self.check = self.new_check()

    def new_check(self, **options):
        client = gspread.Client(auth=None, session=self.session)
        return DailyCheck(
            client=ZerodhaClient(KiteCli(str(self.kite.path))),
            history=GoogleSheetHistory(lambda: client, "sheet-1"),
            analyse=lambda portfolio: self.analysed.append(self.now.date().isoformat()),
            alert=self.alerts.append,
            **options,
        )

    def _update_services(self):
        day = self.now.date()
        login = time(8, 0) if self.logins is None else self.logins.get(day.isoformat())
        if login is None or self.now.time() < login:
            self.kite.fail("portfolio holdings", EXPIRED)
            self.kite.fail("market quote", EXPIRED)
            return
        self.kite.reply("portfolio holdings", [holding("SBIN", last=self.price), holding("INFY")])
        last_open = day
        while last_open.weekday() >= 5 or last_open.isoformat() in self.closed_days:
            last_open -= timedelta(days=1)
        self.kite.reply("market quote", {"NSE:SBIN": {"last_trade_time": f"{last_open} 15:29:59"}})

    def run_until(self, end, step=timedelta(minutes=5)):
        while self.now < end:
            self._update_services()
            self.check.tick(self.now)
            self.now += step

    @property
    def recorded(self):
        return [row[0] for row in self.session.tabs.get("History", [])[1:]]


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def at(day, hour, minute=0):
    return datetime(2026, 12, day, hour, minute, tzinfo=IST)


def test_each_trading_day_adds_one_set_of_rows(world):
    world.closed_days = {"2026-12-25"}

    world.run_until(at(29, 23))

    days = ["2026-12-21", "2026-12-22", "2026-12-23", "2026-12-24", "2026-12-28", "2026-12-29"]
    assert world.recorded == [day for day in days for _ in range(2)]
    assert world.analysed == days
    assert world.alerts == []


def test_nothing_runs_before_the_set_time(world):
    world.run_until(at(21, 16))
    assert world.recorded == []


def test_expired_login_alerts_once_and_records_after_the_sign_in(world):
    world.logins = {"2026-12-21": time(8), "2026-12-22": time(20)}

    world.run_until(at(22, 19))
    assert set(world.recorded) == {"2026-12-21"}
    assert len(world.alerts) == 1
    assert "kite auth login" in world.alerts[0]

    world.run_until(at(22, 23))
    assert world.recorded == ["2026-12-21"] * 2 + ["2026-12-22"] * 2
    assert len(world.alerts) == 1


def test_day_that_never_completes_is_reported_the_next_day(world):
    world.logins = {"2026-12-22": time(8)}

    world.run_until(at(22, 23))

    assert set(world.recorded) == {"2026-12-22"}
    assert len(world.alerts) == 2
    assert "2026-12-21" in world.alerts[1]


def test_missed_day_is_not_reported_in_the_middle_of_the_night(world):
    world.logins = {}
    world.run_until(at(22, 8))
    assert len(world.alerts) == 1

    world.run_until(at(22, 8, 30))
    assert len(world.alerts) == 2


def test_day_slept_through_is_reported(world):
    world.run_until(at(21, 18))
    world.now = at(23, 9)
    world.run_until(at(23, 10))

    assert len(world.alerts) == 1
    assert "2026-12-22" in world.alerts[0]


def test_data_failure_alerts_with_the_reason(world):
    world.kite.fail("portfolio holdings", "OMS is down", "NetworkException")

    world.check.tick(at(21, 16))

    assert len(world.alerts) == 1
    assert "OMS is down" in world.alerts[0]


def test_sheet_failure_alerts_and_is_retried_without_analysing_twice(world):
    world.session.down = True
    world.run_until(at(21, 17))
    assert len(world.alerts) == 1
    assert world.analysed == ["2026-12-21"]

    world.session.down = False
    world.run_until(at(21, 18))
    assert world.recorded == ["2026-12-21"] * 2
    assert world.analysed == ["2026-12-21"]


def test_analysis_failure_alerts_but_keeps_the_history(world):
    def broken(portfolio):
        raise RuntimeError("no AI today")
    world.check.analyse = broken

    world.run_until(at(21, 18))

    assert world.recorded == ["2026-12-21"] * 2
    assert len(world.alerts) == 1
    assert "no AI today" in world.alerts[0]


def test_restart_on_the_same_day_does_nothing_twice(world):
    world.run_until(at(21, 17))
    world.check = world.new_check()
    world.run_until(at(21, 23))

    assert world.recorded == ["2026-12-21"] * 2
    assert world.analysed == ["2026-12-21"]


def test_a_failing_alert_does_not_stop_the_check(world):
    def broken_alert(text):
        raise OSError("no network")
    world.check.alert = broken_alert
    world.logins = {"2026-12-21": time(18)}

    world.run_until(at(21, 20))

    assert world.recorded == ["2026-12-21"] * 2


def test_weekday_counts_as_trading_day_when_quotes_are_unavailable(world):
    world._update_services()
    world.kite.fail("market quote", "no permission", "PermissionException")

    world.check.tick(at(21, 16))

    assert world.recorded == ["2026-12-21"] * 2


def test_single_run_during_market_hours_analyses_but_does_not_record(world):
    world._update_services()

    assert world.check.run_once(at(21, 11)) is True

    assert world.analysed == ["2026-12-21"]
    assert world.recorded == []


def test_single_run_after_close_records_the_day(world):
    world._update_services()

    assert world.check.run_once(at(21, 15, 45)) is True

    assert world.recorded == ["2026-12-21"] * 2


def test_single_run_reports_failure(world):
    world.kite.fail("portfolio holdings", EXPIRED)

    assert world.check.run_once(at(21, 16)) is False
    assert len(world.alerts) == 1


def test_run_time_before_market_close_is_refused(world):
    with pytest.raises(ValueError):
        world.new_check(run_at=time(14, 0))
