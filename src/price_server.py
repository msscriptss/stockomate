"""Offers the stock price tools to Codex, which can only use the tools of a separate program."""
import functools
import sys
from contextlib import redirect_stdout

from mcp.server import MCPServer

from .tools import StockTools


def _quiet(function):
    """Codex reads this program's output, so nothing else may be printed there."""
    @functools.wraps(function)
    def call(*args, **kwargs):
        with redirect_stdout(sys.stderr):
            return function(*args, **kwargs)
    return call


server = MCPServer("stocks")
for function in (StockTools.scrape_stock_price, StockTools.scrape_stock_prices):
    server.add_tool(_quiet(function))

if __name__ == "__main__":
    server.run()
