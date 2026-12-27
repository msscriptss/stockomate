from unittest.mock import MagicMock

import requests

from src import tools

RSS = b"""<?xml version="1.0"?><rss><channel>
<item><title>Sample Motors wins order - Example Times</title><pubDate>Fri, 25 Dec 2026 08:00:00 GMT</pubDate></item>
<item><title>Second story - Example Post</title><pubDate>Thu, 24 Dec 2026 08:00:00 GMT</pubDate></item>
</channel></rss>"""


def respond_with(monkeypatch, content):
    get = MagicMock(return_value=MagicMock(content=content))
    monkeypatch.setattr(tools.requests, "get", get)
    return get


def test_news_lists_headlines_with_dates(monkeypatch):
    get = respond_with(monkeypatch, RSS)

    news = tools.get_stock_news("M&M.NS")

    assert news.splitlines() == [
        "Sample Motors wins order - Example Times (Fri, 25 Dec 2026)",
        "Second story - Example Post (Thu, 24 Dec 2026)",
    ]
    assert '"M&M"' in get.call_args.kwargs["params"]["q"]


def test_news_is_marked_missing_when_the_lookup_fails(monkeypatch):
    monkeypatch.setattr(tools.requests, "get", MagicMock(side_effect=requests.ConnectionError("offline")))
    assert tools.get_stock_news("TCS") == "NEWS MISSING: the lookup failed (ConnectionError)"


def test_news_is_marked_missing_when_the_reply_is_not_a_feed(monkeypatch):
    respond_with(monkeypatch, b"<html><p>Consent page</html>")
    assert tools.get_stock_news("TCS").startswith("NEWS MISSING: the lookup failed")


def test_news_is_marked_missing_when_there_are_no_headlines(monkeypatch):
    respond_with(monkeypatch, b"<rss><channel></channel></rss>")
    assert tools.get_stock_news("TCS") == "NEWS MISSING: no headlines found in the last 7 days"


def test_price_pages_are_not_counted_as_news(monkeypatch):
    # Titles of the kinds Google News returned for real NSE symbols.
    titles = [
        "TCS Share Price - Upstox",
        "ITC Share Price, Stock Price Today - NSE/BSE Live - NDTV Profit",
        "Reliance Industries Limited (RELIANCE.NS) Stock Price, News, Quote &amp; History - Yahoo! Finance Canada",
        "HDFC Bank Ltd Share Price Today,, HDFCBANK Share Price NSE, BSE - Business Today",
        "KPITTECH Option Chain: Live NSE Option Chain Data, OI &amp; Price - Kotak Neo",
        "KPIT Technologies Limited Market Cap \u2013 NSE:KPITTECH - TradingView",
        "KPIT Technologies (NSEI:KPITTECH) Stock Forecast &amp; Analyst Predictions - Simply Wall St",
        "Reliance Share Price Faces Its Steepest Annual Decline in 15 Years - Kotak Neo",
    ]
    items = "".join(f"<item><title>{t}</title><pubDate>Thu, 24 Dec 2026 08:00:00 GMT</pubDate></item>" for t in titles)
    respond_with(monkeypatch, f"<rss><channel>{items}</channel></rss>".encode())

    assert tools.get_stock_news("TCS") == (
        "Reliance Share Price Faces Its Steepest Annual Decline in 15 Years - Kotak Neo (Thu, 24 Dec 2026)"
    )
