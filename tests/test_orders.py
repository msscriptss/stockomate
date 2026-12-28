import json
import subprocess
import sys
import threading
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest

from src import orders
from src.models import Portfolio, Stock
from src.orders import (
    DuplicateOrder, Limits, LimitExceeded, OrderError, PracticeBook, propose_gain_sells,
)

SRC = Path(__file__).resolve().parent.parent / "src"


class Clock:
    def __init__(self):
        self.now = datetime(2026, 12, 28, 5, 0, tzinfo=timezone.utc)  # 10:30 in India

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def path(tmp_path):
    return tmp_path / "practice.db"


@pytest.fixture
def book(path, clock):
    return PracticeBook(path, Limits(max_order=1000, daily_total=2500), clock)


# --- nothing without approval ---

def test_proposal_alone_records_no_order(book):
    book.propose("BUY", "TCS", 5, 100)
    assert book.orders() == []
    assert [p.status for p in book.proposals()] == ["PENDING"]


def test_approval_records_the_proposed_order(book):
    p = book.propose("BUY", " tcs ", 5, 100.25)
    book.approve(p.id)
    [order] = book.orders()
    assert (order.proposal_id, order.side, order.symbol, order.quantity) == (p.id, "BUY", "TCS", 5)
    assert order.price == Decimal("100.25")
    assert book.proposals() == []


def test_rejected_proposal_cannot_be_approved(book):
    p = book.propose("BUY", "TCS", 5, 100)
    book.reject(p.id)
    with pytest.raises(OrderError, match="rejected"):
        book.approve(p.id)
    assert book.orders() == []


def test_unknown_proposal_cannot_be_approved(book):
    with pytest.raises(OrderError, match="No proposal"):
        book.approve(99)


def test_proposal_expires_at_the_end_of_the_indian_day(book, clock):
    p = book.propose("BUY", "TCS", 5, 100)
    clock.now = datetime(2026, 12, 28, 18, 30, tzinfo=timezone.utc)  # midnight in India
    assert book.proposals() == []
    with pytest.raises(OrderError, match="expired"):
        book.approve(p.id)
    assert book.orders() == []


# --- nothing over a limit ---

def test_order_exactly_at_maximum_is_allowed(book):
    book.approve(book.propose("BUY", "TCS", 10, 100).id)
    assert len(book.orders()) == 1


def test_order_over_maximum_is_refused(book):
    with pytest.raises(LimitExceeded, match="maximum"):
        book.propose("BUY", "TCS", 10, 100.01)
    assert book.proposals() == []


def test_maximum_is_checked_again_at_approval(book, path, clock):
    p = book.propose("BUY", "TCS", 10, 100)
    stricter = PracticeBook(path, Limits(max_order=999, daily_total=2500), clock)
    with pytest.raises(LimitExceeded, match="maximum"):
        stricter.approve(p.id)
    assert book.orders() == []


def test_daily_limit_counts_buys_and_sells_together(book):
    book.approve(book.propose("BUY", "A", 10, 100).id)
    book.approve(book.propose("SELL", "B", 10, 100, held=10).id)
    book.approve(book.propose("BUY", "C", 5, 100).id)  # exactly 2500
    over = book.propose("BUY", "D", 1, "0.01")
    with pytest.raises(LimitExceeded, match="daily"):
        book.approve(over.id)
    assert len(book.orders()) == 3


def test_daily_limit_resets_the_next_day(book, clock):
    for symbol, qty in (("A", 10), ("B", 10), ("C", 5)):
        book.approve(book.propose("BUY", symbol, qty, 100).id)
    clock.now += timedelta(days=1)
    book.approve(book.propose("BUY", "D", 10, 100).id)
    assert len(book.orders()) == 4


@pytest.mark.parametrize("qty", [0, -1, 1.5, True])
def test_bad_quantity_is_refused(book, qty):
    with pytest.raises(OrderError, match="Quantity"):
        book.propose("BUY", "TCS", qty, 100)


@pytest.mark.parametrize("price", [0, -1, "0.001", float("nan"), float("inf"), None, "abc"])
def test_bad_price_is_refused(book, price):
    with pytest.raises(OrderError, match="Price"):
        book.propose("BUY", "TCS", 1, price)


def test_bad_side_is_refused(book):
    with pytest.raises(OrderError, match="Side"):
        book.propose("HOLD", "TCS", 1, 100)


def test_cannot_sell_more_than_held(book):
    with pytest.raises(OrderError, match="only 4"):
        book.propose("SELL", "TCS", 5, 100, held=4)


def test_practice_trades_change_what_can_be_sold(book, clock):
    book.approve(book.propose("BUY", "TCS", 3, 100).id)
    book.approve(book.propose("SELL", "TCS", 5, 100, held=4).id)
    clock.now += timedelta(days=1)
    with pytest.raises(OrderError, match="only 2"):
        book.propose("SELL", "TCS", 3, 100, held=4)


@pytest.mark.parametrize("symbol", ["", "  ", "--CONFIRM", "TCS --x", None])
def test_bad_symbol_is_refused(book, symbol):
    with pytest.raises(OrderError, match="Symbol"):
        book.propose("BUY", symbol, 1, 100)


# --- nothing twice ---

def test_second_approval_is_refused(book):
    p = book.propose("BUY", "TCS", 1, 100)
    book.approve(p.id)
    with pytest.raises(OrderError, match="approved"):
        book.approve(p.id)
    assert len(book.orders()) == 1


def test_same_trade_cannot_be_proposed_while_one_is_waiting(book):
    book.propose("BUY", "TCS", 1, 100)
    with pytest.raises(DuplicateOrder):
        book.propose("BUY", "tcs", 2, 101)


def test_same_trade_cannot_be_proposed_again_the_same_day(book, clock):
    book.approve(book.propose("BUY", "TCS", 1, 100).id)
    with pytest.raises(DuplicateOrder):
        book.propose("BUY", "TCS", 1, 100)
    clock.now += timedelta(days=1)
    book.propose("BUY", "TCS", 1, 100)


def test_simultaneous_approvals_record_one_order(book, path, clock):
    p = book.propose("BUY", "TCS", 1, 100)
    barrier, results = threading.Barrier(8), []

    def approve():
        mine = PracticeBook(path, book.limits, clock)
        barrier.wait()
        try:
            mine.approve(p.id)
            results.append("ok")
        except OrderError:
            results.append("refused")

    threads = [threading.Thread(target=approve) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(results) == ["ok"] + ["refused"] * 7
    assert len(book.orders()) == 1


# --- limits from settings ---

def test_limits_come_from_environment(monkeypatch):
    monkeypatch.setenv("PRACTICE_MAX_ORDER_INR", "500")
    monkeypatch.setenv("PRACTICE_DAILY_LIMIT_INR", "750")
    assert Limits.from_env() == Limits(max_order=500, daily_total=750)


@pytest.mark.parametrize("value", ["abc", "0", "-5", "nan", "inf", ""])
def test_bad_limit_stops_instead_of_removing_the_limit(monkeypatch, value):
    monkeypatch.setenv("PRACTICE_MAX_ORDER_INR", value)
    with pytest.raises(OrderError, match="PRACTICE_MAX_ORDER_INR"):
        Limits.from_env()


# --- the app proposes ---

def holdings(*stocks):
    portfolio = Portfolio(stocks=[
        Stock(symbol=s, quantity=q, average_price=100, current_price=p) for s, q, p in stocks
    ])
    portfolio.calculate_metrics()
    return portfolio


def test_app_proposes_sells_only_for_gainers_sized_to_the_limit(book):
    proposed, skipped = propose_gain_sells(
        book, holdings(("UP", 50, 120), ("SMALL", 2, 120), ("FLAT", 5, 110), ("DEAR", 1, 1001)))
    assert [(p.side, p.symbol, p.quantity) for p in proposed] == [("SELL", "UP", 8), ("SELL", "SMALL", 2)]
    assert len(skipped) == 1 and "DEAR" in skipped[0]
    assert book.orders() == []


def test_app_run_twice_does_not_propose_twice(book):
    portfolio = holdings(("UP", 5, 120))
    propose_gain_sells(book, portfolio)
    proposed, skipped = propose_gain_sells(book, portfolio)
    assert proposed == [] and "UP" in skipped[0]
    assert len(book.proposals()) == 1


def test_app_does_not_sell_shares_already_sold_in_practice(book, clock):
    portfolio = holdings(("UP", 5, 120))
    [p], _ = propose_gain_sells(book, portfolio)
    book.approve(p.id)
    clock.now += timedelta(days=1)
    assert propose_gain_sells(book, portfolio)[0] == []


@pytest.fixture
def cycle(monkeypatch):
    from unittest.mock import MagicMock
    monkeypatch.setitem(sys.modules, "src.agents", MagicMock())
    from src import main
    monkeypatch.setattr(main, "check_and_alert", lambda portfolio: None)  # no Telegram, no history file
    return main.run_analysis_cycle


def test_app_run_proposes_but_records_nothing(cycle, book, capsys):
    cycle(holdings(("UP", 5, 120)), practice_book=book)
    assert [p.symbol for p in book.proposals()] == ["UP"]
    assert book.orders() == []
    assert "approve 1" in capsys.readouterr().out


# --- command line ---

@pytest.fixture
def cli(monkeypatch, path):
    monkeypatch.setenv("PRACTICE_DB", str(path))
    monkeypatch.setenv("PRACTICE_MAX_ORDER_INR", "1000")
    monkeypatch.setenv("PRACTICE_DAILY_LIMIT_INR", "2500")

    def run(*args, answer=None):
        monkeypatch.setattr(sys.stdin, "isatty", lambda: answer is not None, raising=False)
        monkeypatch.setattr("builtins.input", lambda prompt="": answer)
        return orders.main(list(args))
    run.orders = lambda: PracticeBook(path, Limits.from_env()).orders()
    return run


def test_cli_approves_only_after_yes(cli):
    assert cli("propose", "buy", "TCS", "1", "100") == 0
    assert cli("approve", "1", answer="") == 1
    assert cli.orders() == []
    assert cli("approve", "1", answer="yes") == 0
    assert len(cli.orders()) == 1


def test_cli_approval_needs_a_person_at_a_terminal(cli, capsys):
    cli("propose", "buy", "TCS", "1", "100")
    assert cli("approve", "1") == 1
    assert cli.orders() == []
    assert "terminal" in capsys.readouterr().err


def test_cli_reports_refusals(cli, capsys):
    assert cli("propose", "buy", "TCS", "11", "100") == 1
    assert "maximum" in capsys.readouterr().err


def test_cli_lists_and_rejects(cli, capsys):
    cli("propose", "buy", "TCS", "1", "100")
    capsys.readouterr()
    assert cli("list") == 0
    assert "BUY 1 TCS" in capsys.readouterr().out
    assert cli("reject", "1") == 0
    assert cli("approve", "1", answer="yes") == 1
    assert cli.orders() == []


# --- Kite CLI preview (made-up output, never the real program) ---

@pytest.fixture
def fake_kite(tmp_path, monkeypatch):
    """Puts a stand-in `kite` on PATH that saves how it was called."""
    folder = tmp_path / "bin"
    folder.mkdir()
    calls = tmp_path / "calls.jsonl"

    def install(output='{"path": "/orders/regular"}', code=0):
        script = folder / "kite"
        script.write_text(
            f"#!{sys.executable}\nimport json, os, sys\n"
            f"open({str(calls)!r}, 'a').write(json.dumps("
            "{'args': sys.argv[1:], 'token': os.environ.get('KITE_ACCESS_TOKEN')}) + '\\n')\n"
            f"print({output!r})\nsys.exit({code})\n")
        script.chmod(0o755)
        monkeypatch.setenv("PATH", str(folder))
        monkeypatch.setenv("KITE_ACCESS_TOKEN", "secret")
        return lambda: [json.loads(line) for line in calls.read_text().splitlines()]
    return install


def test_every_kite_call_is_a_dry_run_without_the_login_token(cli, fake_kite):
    calls = fake_kite()
    cli("propose", "buy", "TCS", "2", "100.50")
    assert cli("approve", "1", answer="yes") == 0
    [call] = calls()
    assert call["args"] == [
        "--json", "orders", "place", "--dry-run", "--exchange", "NSE", "--tradingsymbol", "TCS",
        "--transaction-type", "BUY", "--order-type", "LIMIT", "--quantity", "2",
        "--product", "CNC", "--price", "100.50", "--validity", "DAY"]
    assert call["token"] is None


def test_preview_uses_the_same_kite_program_as_the_daily_check(cli, fake_kite, tmp_path, monkeypatch, capsys):
    calls = fake_kite()
    monkeypatch.setenv("KITE_CLI_PATH", str(tmp_path / "bin" / "kite"))
    monkeypatch.setenv("PATH", str(tmp_path))
    cli("propose", "buy", "TCS", "1", "100")
    cli("approve", "1", answer="no")
    assert len(calls()) == 1


def test_preview_is_shown_before_approval(cli, fake_kite, capsys):
    fake_kite()
    cli("propose", "buy", "TCS", "1", "100")
    cli("approve", "1", answer="no")
    assert "/orders/regular" in capsys.readouterr().out
    assert cli.orders() == []


@pytest.mark.parametrize("output,code", [("not json", 0), ('{"ok": false}', 1)])
def test_failed_preview_does_not_stop_a_practice_trade(cli, fake_kite, capsys, output, code):
    fake_kite(output, code)
    cli("propose", "buy", "TCS", "1", "100")
    assert cli("approve", "1", answer="yes") == 0
    assert "preview not available" in capsys.readouterr().out
    assert len(cli.orders()) == 1


def test_preview_is_optional(cli, monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("PATH", str(tmp_path))
    cli("propose", "buy", "TCS", "1", "100")
    assert cli("approve", "1", answer="yes") == 0
    assert "preview not available" in capsys.readouterr().out


# --- no route to Zerodha ---

def test_practice_module_never_loads_the_zerodha_client():
    code = "import sys, src.orders; print([m for m in sys.modules if 'kiteconnect' in m or m == 'src.client'])"
    out = subprocess.run([sys.executable, "-c", code], cwd=SRC.parent, capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "[]"


def test_no_source_file_calls_a_zerodha_order_method():
    text = "\n".join(f.read_text() for f in SRC.glob("*.py"))
    for name in ("place_order", "modify_order", "place_gtt", "place_mf_order", "convert_position", "--confirm"):
        assert name not in text
