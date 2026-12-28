import pytest

from src.client import ZerodhaClient
from src.kite_cli import KiteCli, KiteError, LoginRequired
from tests.fakes import FakeKite, holding


@pytest.fixture
def kite(tmp_path):
    return FakeKite(tmp_path)


@pytest.fixture
def client(kite):
    return ZerodhaClient(KiteCli(str(kite.path)))


def test_portfolio_comes_from_kite_holdings(kite, client):
    kite.reply("portfolio holdings", [holding("SBIN", 16, 800.0, 760.0)])

    stock = client.fetch_portfolio().stocks[0]

    assert (stock.symbol, stock.exchange, stock.quantity) == ("SBIN", "NSE", 16)
    assert (stock.average_price, stock.current_price) == (800.0, 760.0)
    assert kite.calls == [["--json", "portfolio", "holdings"]]


def test_quantity_counts_unsettled_pledged_and_margin_funded_shares(kite, client):
    kite.reply("portfolio holdings", [
        holding("AARON", 1, t1_quantity=2, collateral_quantity=30, mtf={"quantity": 1000}),
    ])

    assert client.fetch_portfolio().stocks[0].quantity == 1033


def test_unpriced_holding_has_no_price_instead_of_a_total_loss(kite, client):
    kite.reply("portfolio holdings", [holding("HALTED", last=0)])

    assert client.fetch_portfolio().stocks[0].current_price is None


def test_free_shares_do_not_break_the_gain_calculation(kite, client):
    kite.reply("portfolio holdings", [holding("BONUS", average=0.0)])
    portfolio = client.fetch_portfolio()

    portfolio.calculate_metrics()

    assert portfolio.stocks[0].profit_loss_percent is None


@pytest.mark.parametrize("message, kind", [
    ("not logged in; run `kite auth login`", "MissingSession"),
    ("session expired; run `kite auth login`", "Error"),
    ("Invalid `api_key` or `access_token`.", "TokenException"),
])
def test_missing_or_expired_session_asks_for_a_login(kite, client, message, kind):
    kite.fail("portfolio holdings", message, kind)

    with pytest.raises(LoginRequired):
        client.fetch_portfolio()


def test_other_kite_errors_are_not_reported_as_login_problems(kite, client):
    kite.fail("portfolio holdings", "OMS is down", "NetworkException")

    with pytest.raises(KiteError, match="OMS is down") as error:
        client.fetch_portfolio()
    assert not isinstance(error.value, LoginRequired)


def test_unreadable_output_is_a_kite_error(kite, client):
    kite.reply("portfolio holdings", "<html>")

    with pytest.raises(KiteError):
        client.fetch_portfolio()


def test_holdings_in_an_unexpected_shape_is_a_kite_error(kite, client):
    kite.reply("portfolio holdings", [{"tradingsymbol": "SBIN"}])

    with pytest.raises(KiteError):
        client.fetch_portfolio()


def test_usage_errors_are_reported(client):
    with pytest.raises(KiteError, match="unrecognized subcommand"):
        client.fetch_portfolio()


def test_missing_program_says_how_to_install_it(tmp_path):
    with pytest.raises(KiteError, match="github.com/zerodha/kite-cli"):
        KiteCli(str(tmp_path / "nothing")).holdings()


@pytest.mark.parametrize("last_trade, traded", [
    ("2026-12-24 15:29:59", True),
    ("2026-12-23 15:29:59", False),
])
def test_last_trade_times_tell_whether_the_market_was_open(kite, client, last_trade, traded):
    from datetime import date
    kite.reply("portfolio holdings", [holding("SBIN")])
    kite.reply("market quote", {"NSE:SBIN": {"last_trade_time": last_trade}})

    assert client.market_traded_on(date(2026, 12, 24), client.fetch_portfolio()) is traded


def test_no_quotes_means_the_trading_day_is_unknown(kite, client):
    from datetime import date
    kite.reply("portfolio holdings", [holding("SBIN")])
    kite.fail("market quote", "no permission", "PermissionException")

    assert client.market_traded_on(date(2026, 12, 24), client.fetch_portfolio()) is None
