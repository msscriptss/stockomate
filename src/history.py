"""Keeps one set of rows per trading day in a Google Sheet."""
import logging
from datetime import date
from typing import Any, Callable, List

import gspread
from google.auth.exceptions import GoogleAuthError
from gspread.exceptions import GSpreadException
from requests.exceptions import RequestException

from .models import Portfolio, Stock

logger = logging.getLogger(__name__)

TAB = "History"
HEADER = ["Date", "Symbol", "Quantity", "Average price", "Last price",
          "Invested", "Current value", "Gain", "Gain %"]
SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]
TIMEOUT_SECONDS = 60


class HistoryError(Exception):
    """The day could not be written to the Google Sheet."""


class GoogleSheetHistory:
    def __init__(self, connect: Callable[[], gspread.Client], sheet_id: str):
        self._connect = connect
        self._sheet_id = sheet_id

    @classmethod
    def from_key_file(cls, sheet_id: str, key_file: str) -> "GoogleSheetHistory":
        return cls(lambda: gspread.service_account(filename=key_file, scopes=SCOPES), sheet_id)

    def record(self, day: date, portfolio: Portfolio) -> bool:
        """Adds the day's rows. Returns False if there is nothing new to add."""
        try:
            tab = self._open_tab()
            dates = tab.col_values(1)
            if day.isoformat() in dates:
                return False
            rows = [_row(day, stock) for stock in portfolio.stocks]
            if not rows:
                return False
            # One request, so a failure can't leave half a day behind. Raw input keeps
            # dates as plain text, which the check above depends on.
            tab.append_rows(rows if dates else [HEADER] + rows, value_input_option="RAW")
            return True
        except (GSpreadException, GoogleAuthError, RequestException, OSError, ValueError) as error:
            raise HistoryError(f"Could not write to the Google Sheet: {error!r}") from error

    def _open_tab(self) -> gspread.Worksheet:
        client = self._connect()
        client.set_timeout(TIMEOUT_SECONDS)  # gspread waits forever by default
        sheet = client.open_by_key(self._sheet_id)
        try:
            return sheet.worksheet(TAB)
        except gspread.WorksheetNotFound:
            return sheet.add_worksheet(title=TAB, rows=1000, cols=len(HEADER))


def _row(day: date, stock: Stock) -> List[Any]:
    row = [day.isoformat(), stock.symbol, stock.quantity, stock.average_price]
    invested, value = stock.investment_value, stock.current_value
    if value is None:
        return row + ["", round(invested, 2), "", "", ""]
    gain = value - invested
    percent = round(gain / invested * 100, 2) if invested else ""
    return row + [stock.current_price, round(invested, 2), round(value, 2), round(gain, 2), percent]
