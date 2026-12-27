import json
import logging
import os
from typing import Dict, Optional

import requests

from .models import Portfolio, Stock

logger = logging.getLogger(__name__)

TELEGRAM_API_URL = "https://api.telegram.org"
DEFAULT_LIMIT_PERCENT = 10.0


class AlertError(Exception):
    """An alert could not be delivered."""


def send_alert(message: str) -> None:
    """Sends any text to the configured Telegram chat, or raises AlertError."""
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        raise AlertError("Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID to receive alerts")

    try:
        response = requests.post(
            f"{TELEGRAM_API_URL}/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": message},
            timeout=15,
        )
        reply = response.json()
    except (requests.RequestException, ValueError) as e:
        # The request URL contains the bot token, so the original error must not be shown.
        raise AlertError(f"Could not reach Telegram ({type(e).__name__})") from None
    if not reply.get("ok"):
        raise AlertError(f"Telegram refused the message: {reply.get('description')}")


def check_and_alert(portfolio: Portfolio) -> None:
    """
    Sends one alert when a holding reaches the gain or loss limit. It alerts again only
    after the holding has been back inside the limits, or has reached the other limit.
    Expects portfolio.calculate_metrics() to have been called.
    """
    gain_limit = _limit_percent("GAIN_ALERT_PERCENT")
    loss_limit = _limit_percent("LOSS_ALERT_PERCENT")
    alerted = _load_state()

    for stock in portfolio.stocks:
        if stock.quantity <= 0 or stock.profit_loss_percent is None:
            continue
        side = _limit_reached(stock, gain_limit, loss_limit)
        if side == alerted.get(stock.symbol):
            continue
        if side is None:
            del alerted[stock.symbol]
        else:
            try:
                send_alert(_describe(stock, side, gain_limit if side == "gain" else loss_limit))
            except AlertError as e:
                logger.error(f"Alert for {stock.symbol} not sent, will retry on the next check: {e}")
                continue
            alerted[stock.symbol] = side
        # Saved after every change so that a crash cannot repeat alerts already sent.
        _save_state(alerted)


def _limit_reached(stock: Stock, gain_limit: float, loss_limit: float) -> Optional[str]:
    percent = round(stock.profit_loss_percent, 2)
    if percent >= gain_limit:
        return "gain"
    if percent <= -loss_limit:
        return "loss"
    return None


def _describe(stock: Stock, side: str, limit: float) -> str:
    return (
        f"{stock.symbol} is at a {abs(stock.profit_loss_percent):.2f}% {side} (limit {limit:g}%).\n"
        f"Average price {stock.average_price:.2f}, last price {stock.current_price:.2f}, "
        f"quantity {stock.quantity}."
    )


def _limit_percent(name: str) -> float:
    value = os.getenv(name)
    if not value:
        return DEFAULT_LIMIT_PERCENT
    try:
        return abs(float(value))
    except ValueError:
        logger.error(f"{name} is not a number, using {DEFAULT_LIMIT_PERCENT:g}%")
        return DEFAULT_LIMIT_PERCENT


def _state_path() -> str:
    return os.getenv("ALERT_STATE_FILE") or "alert_state.json"


def _load_state() -> Dict[str, str]:
    """Returns the limit each holding was last alerted for, as {symbol: "gain" or "loss"}."""
    try:
        with open(_state_path()) as f:
            return dict(json.load(f))
    except FileNotFoundError:
        return {}
    except (ValueError, TypeError) as e:
        logger.error(f"Alert history is unreadable, starting again: {e}")
        return {}


def _save_state(alerted: Dict[str, str]) -> None:
    path = _state_path()
    temporary = f"{path}.tmp"
    with open(temporary, "w") as f:
        json.dump(alerted, f)
    os.replace(temporary, path)
