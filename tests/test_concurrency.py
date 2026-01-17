import pytest
from unittest.mock import MagicMock
import sys
import time

# Mock nsepython
mock_nse = MagicMock()
sys.modules['nsepython'] = mock_nse
from src.tools import StockTools

class TestConcurrency:
    
    def test_concurrent_execution_speed(self):
        """
        Verify that scraping 5 items executes concurrently.
        Each item takes 0.5s. Sequential would be 2.5s. Concurrent should be ~0.5s.
        """
        def slow_fetch(ticker):
            time.sleep(0.5)
            return {"priceInfo": {"lastPrice": 100}}
        
        mock_nse.nse_eq.side_effect = slow_fetch
        
        tickers = "A,B,C,D,E"
        start_time = time.time()
        StockTools.scrape_stock_prices(tickers)
        end_time = time.time()
        
        duration = end_time - start_time
        print(f"Duration: {duration}s")
        
        # Assert it took less than 1.5s (allowing overhead) but definitely less than 2.5s
        assert duration < 1.5
        assert mock_nse.nse_eq.call_count == 5
