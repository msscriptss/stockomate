import pytest

from src.models import Portfolio, Stock


def gain(average_price, current_price):
    portfolio = Portfolio(stocks=[
        Stock(symbol="SAMPLE", quantity=10, average_price=average_price, current_price=current_price)
    ])
    portfolio.calculate_metrics()
    return portfolio.stocks[0].profit_loss_percent


@pytest.mark.parametrize("average_price, current_price, expected", [
    (100, 125, 25),
    (200, 150, -25),
    (100, 100, 0),
    (80, 0, -100),
])
def test_gain_is_percent_change_from_average_price(average_price, current_price, expected):
    assert gain(average_price, current_price) == pytest.approx(expected)


def test_gain_is_unknown_without_a_current_price():
    assert gain(100, None) is None


def test_gain_is_unknown_when_shares_cost_nothing():
    # Bonus or gifted shares can show an average price of 0.
    assert gain(0, 50) is None
