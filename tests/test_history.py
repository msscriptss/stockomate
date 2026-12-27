from datetime import date

import gspread
import pytest

from src.history import HEADER, GoogleSheetHistory, HistoryError
from src.models import Portfolio, Stock
from tests.fakes import FakeSheetsSession

DAY = date(2026, 12, 21)


@pytest.fixture
def session():
    return FakeSheetsSession()


@pytest.fixture
def history(session):
    client = gspread.Client(auth=None, session=session)
    return GoogleSheetHistory(lambda: client, "sheet-1")


def portfolio(price=120.0):
    return Portfolio(stocks=[
        Stock(symbol="SBIN", quantity=10, average_price=100.0, current_price=price),
        Stock(symbol="HALTED", quantity=5, average_price=50.0),
    ])


def test_first_record_creates_the_tab_with_a_header_and_one_row_per_stock(session, history):
    assert history.record(DAY, portfolio()) is True

    assert session.tabs["History"] == [
        HEADER,
        ["2026-12-21", "SBIN", 10, 100.0, 120.0, 1000.0, 1200.0, 200.0, 20.0],
        ["2026-12-21", "HALTED", 5, 50.0, "", 250.0, "", "", ""],
    ]


def test_second_record_for_the_same_day_adds_nothing(session, history):
    history.record(DAY, portfolio())
    before = list(session.tabs["History"])

    assert history.record(DAY, portfolio(price=130.0)) is False
    assert session.tabs["History"] == before


def test_next_day_is_added_below_without_another_header(session, history):
    history.record(DAY, portfolio())
    history.record(date(2026, 12, 22), portfolio())

    assert [row[0] for row in session.tabs["History"]] == [
        "Date", "2026-12-21", "2026-12-21", "2026-12-22", "2026-12-22"]


def test_no_holdings_adds_nothing(session, history):
    assert history.record(DAY, Portfolio()) is False
    assert session.tabs["History"] == []


def test_google_failure_is_a_history_error(session, history):
    session.down = True

    with pytest.raises(HistoryError):
        history.record(DAY, portfolio())


def test_missing_key_file_is_a_history_error(tmp_path):
    history = GoogleSheetHistory.from_key_file("sheet-1", str(tmp_path / "missing.json"))

    with pytest.raises(HistoryError):
        history.record(DAY, portfolio())
