import pytest
from unittest.mock import MagicMock
import sys

# Mock nsepython before importing src.tools
mock_nse = MagicMock()
sys.modules['nsepython'] = mock_nse
from src.tools import StockTools

class TestStockTools:
    
    def test_scrape_stock_price_success(self):
        # Setup mock
        mock_nse.nse_eq.return_value = {
            "priceInfo": {
                "lastPrice": 2500.50
            }
        }

        price = StockTools.scrape_stock_price("RELIANCE")
        assert price == "2500.5"
        mock_nse.nse_eq.assert_called_with("RELIANCE")

    def test_scrape_stock_price_suffix_handling(self):
        mock_nse.nse_eq.return_value = {"priceInfo": {"lastPrice": 3200}}

        price = StockTools.scrape_stock_price("TCS.NS")
        assert price == "3200"
        mock_nse.nse_eq.assert_called_with("TCS")

    def test_scrape_stock_price_failure(self):
        mock_nse.nse_eq.return_value = {}

        result = StockTools.scrape_stock_price("INVALID")
        assert "Failed to fetch data" in result

    def test_scrape_stock_price_exception(self):
        mock_nse.nse_eq.side_effect = Exception("API Error")

        result = StockTools.scrape_stock_price("ERROR")
        assert "Error fetching price" in result
        
        # Reset side effect for other tests
        mock_nse.nse_eq.side_effect = None

    def test_scrape_stock_prices_concurrent(self):
        # Mock nse_eq to return different values based on input
        def side_effect(ticker):
            prices = {"RELIANCE": 2500, "TCS": 3200}
            if ticker in prices:
                return {"priceInfo": {"lastPrice": prices[ticker]}}
            return {}
        
        mock_nse.nse_eq.side_effect = side_effect
        
        tickers = "RELIANCE, TCS.NS, UNKNOWN"
        result = StockTools.scrape_stock_prices(tickers)
        
        assert "RELIANCE: 2500" in result
        assert "TCS.NS: 3200" in result
        assert "UNKNOWN: Failed/Invalid" in result
        
        # Reset side effect
        mock_nse.nse_eq.side_effect = None
