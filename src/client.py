import logging
from datetime import date
from typing import Any, Dict, Optional

from .kite_cli import KiteCli, KiteError
from .models import Portfolio, Stock

logger = logging.getLogger(__name__)

# Enough holdings to see whether the market traded, even if a few of them did not.
QUOTE_SAMPLE = 20


class ZerodhaClient:
    def __init__(self, cli: Optional[KiteCli] = None):
        self.cli = cli or KiteCli()

    def fetch_portfolio(self) -> Portfolio:
        """Fetches holdings from Zerodha. Raises KiteError or LoginRequired."""
        holdings = self.cli.holdings()
        try:
            return Portfolio(stocks=[_to_stock(holding) for holding in holdings])
        except (AttributeError, KeyError, TypeError, ValueError) as error:
            raise KiteError(f"Kite returned holdings in an unexpected format: {error!r}") from error

    def market_traded_on(self, day: date, portfolio: Portfolio) -> Optional[bool]:
        """Whether any held stock traded on `day`, or None if quotes can't tell."""
        instruments = [f"{s.exchange}:{s.symbol}" for s in portfolio.stocks[:QUOTE_SAMPLE]]
        if not instruments:
            return None
        try:
            quotes = self.cli.quotes(instruments)
            trades = [q["last_trade_time"] for q in quotes.values() if q.get("last_trade_time")]
        except (AttributeError, KiteError) as error:
            logger.warning("Could not check whether the market was open: %s", error)
            return None
        if not trades:
            return None
        return any(str(trade).startswith(day.isoformat()) for trade in trades)


def _to_stock(holding: Dict[str, Any]) -> Stock:
    # `quantity` is only the free shares. Kite's own total adds these other three.
    quantity = (
        holding["quantity"]
        + (holding.get("t1_quantity") or 0)
        + (holding.get("collateral_quantity") or 0)
        + ((holding.get("mtf") or {}).get("quantity") or 0)
    )
    return Stock(
        symbol=holding["tradingsymbol"],
        exchange=holding.get("exchange") or "NSE",
        quantity=quantity,
        average_price=holding["average_price"],
        current_price=holding["last_price"] or None,  # Kite sends 0 for an unpriced holding
    )
