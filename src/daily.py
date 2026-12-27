"""Runs the portfolio check once per trading day and reports what goes wrong."""
import logging
from datetime import date, datetime, time, timedelta
from typing import Callable, List, Optional, Set, Tuple
from zoneinfo import ZoneInfo

from .client import ZerodhaClient
from .history import GoogleSheetHistory, HistoryError
from .kite_cli import KiteError, LoginRequired
from .models import Portfolio

logger = logging.getLogger(__name__)

IST = ZoneInfo("Asia/Kolkata")
MARKET_CLOSE = time(15, 30)
DEFAULT_RUN_AT = time(16, 0)
MORNING = time(8, 0)  # yesterday's failures wait until then, not midnight
RETRY_AFTER = timedelta(minutes=15)


class DailyCheck:
    """Call `tick` often with the current time, or `run_once` for a single check.

    A failed day is retried until midnight, so signing in late still records it.
    `history` may be None, which skips the Google Sheet.
    """

    def __init__(
        self,
        client: ZerodhaClient,
        history: Optional[GoogleSheetHistory],
        analyse: Callable[[Portfolio], None],
        alert: Callable[[str], None],
        run_at: time = DEFAULT_RUN_AT,
    ):
        if run_at < MARKET_CLOSE:
            raise ValueError("The daily run must be at or after 15:30 IST, when the market closes.")
        self.client = client
        self.history = history
        self.analyse = analyse
        self.alert = alert
        self.run_at = run_at
        self._today: Optional[date] = None
        self._finished = False
        self._analysed: Optional[date] = None
        self._retry_at: Optional[datetime] = None
        self._missed: List[str] = []
        self._alerted: Set[Tuple[date, str]] = set()

    def tick(self, now: datetime) -> None:
        now = now.astimezone(IST)
        if now.date() != self._today:
            self._start_day(now.date())
        if self._missed and now.time() >= MORNING:
            self._send(now.date(), "missed", (
                f"Stockomate did not complete its check for {', '.join(self._missed)}. "
                "If the market was open, those days are not in your history."))
            self._missed = []
        if self._finished or now.weekday() >= 5 or now.time() < self.run_at:
            return
        if self._retry_at and now < self._retry_at:
            return
        self._finished = self._attempt(now, repeat_analysis=False)
        self._retry_at = now + RETRY_AFTER

    def run_once(self, now: datetime) -> bool:
        """Checks right now. Returns False if any step failed."""
        return self._attempt(now.astimezone(IST), repeat_analysis=True)

    def _start_day(self, today: date) -> None:
        if self._today:
            day = self._today + timedelta(days=1) if self._finished else self._today
            while day < today:
                if day.weekday() < 5:
                    self._missed.append(day.isoformat())
                day += timedelta(days=1)
        self._today, self._finished, self._retry_at = today, False, None
        self._alerted.clear()

    def _attempt(self, now: datetime, repeat_analysis: bool) -> bool:
        try:
            return self._check(now, repeat_analysis)
        except LoginRequired as error:
            self._send(now.date(), "login", f"Stockomate can't read your Zerodha holdings: {error}")
        except KiteError as error:
            self._send(now.date(), "data", f"Stockomate could not fetch data from Zerodha: {error}")
        except Exception as error:  # the daemon must outlive a bug, and say so
            logger.exception("Unexpected failure in the daily check")
            self._send(now.date(), "unexpected", f"Stockomate's daily check failed: {error!r}")
        return False

    def _check(self, now: datetime, repeat_analysis: bool) -> bool:
        day = now.date()
        portfolio = self.client.fetch_portfolio()

        traded = self.client.market_traded_on(day, portfolio)
        if traded is None:
            traded = day.weekday() < 5
        if not traded and not repeat_analysis:
            logger.info("The market was closed on %s. Nothing to do.", day)
            return True

        ok, already_recorded = True, False
        if traded and now.time() >= MARKET_CLOSE:
            ok, already_recorded = self._record(day, portfolio)
        else:
            logger.info("Not adding to the history: it holds closing prices of trading days only.")

        # An already recorded day was analysed before a restart, so don't pay for the AI again.
        if repeat_analysis or not (already_recorded or self._analysed == day):
            self._analysed = day
            try:
                self.analyse(portfolio)
            except Exception as error:
                logger.exception("Analysis failed")
                self._send(day, "analysis", f"Stockomate's analysis failed: {error!r}")
                ok = ok and not repeat_analysis  # the daemon doesn't retry a paid step
        return ok

    def _record(self, day: date, portfolio: Portfolio) -> Tuple[bool, bool]:
        """Returns (succeeded, day was already in the sheet)."""
        if self.history is None:
            return True, False
        try:
            added = self.history.record(day, portfolio)
        except HistoryError as error:
            self._send(day, "history", f"Stockomate could not save the history for {day}: {error}")
            return False, False
        logger.info("%s %s.", "Recorded" if added else "History already has", day)
        return True, not added

    def _send(self, day: date, kind: str, text: str) -> None:
        """Alerts once per day for each kind of failure, however often it is retried."""
        logger.error(text)
        if (day, kind) in self._alerted:
            return
        try:
            self.alert(text)
            self._alerted.add((day, kind))
        except Exception as error:
            logger.error("Could not send the alert: %s", error)
