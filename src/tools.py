import requests
from bs4 import BeautifulSoup
from langchain.tools import tool
import logging

logger = logging.getLogger(__name__)

class StockTools:
  @tool("Scrape Stock Prices (Bulk)")
  def scrape_stock_prices(tickers: str):
    """
    Scrapes the current stock price for multiple ticker symbols concurrently.
    Expects a comma-separated list of tickers (e.g., 'RELIANCE, TCS, INFOSYS').
    Returns a formatted string with results for each.
    """
    from concurrent.futures import ThreadPoolExecutor, as_completed
    
    ticker_list = [t.strip() for t in tickers.split(',') if t.strip()]
    results = {}

    def fetch_single(ticker):
         # Reuse logic or call the single function? 
         # Calling the function logic directly to avoid multiple tool invocations overhead if any
         # But simpler to just use the logic.
         ticker_clean = ticker.replace(".NS", "").replace(".BO", "")
         try:
            from nsepython import nse_eq
            data = nse_eq(ticker_clean)
            if 'priceInfo' in data and 'lastPrice' in data['priceInfo']:
                return ticker, str(data["priceInfo"]["lastPrice"])
            else:
                return ticker, "Failed/Invalid"
         except Exception as e:
            return ticker, f"Error: {str(e)}"

    logger.info(f"Fetching prices concurrently for {len(ticker_list)} stocks...")
    
    with ThreadPoolExecutor(max_workers=10) as executor:
        future_to_ticker = {executor.submit(fetch_single, t): t for t in ticker_list}
        for future in as_completed(future_to_ticker):
            t, price = future.result()
            results[t] = price
            
    # Format output
    output = []
    for t in ticker_list:
        output.append(f"{t}: {results.get(t, 'Unknown')}")
    
    return "\n".join(output)

  @tool("Scrape Stock Price")
  def scrape_stock_price(ticker: str):
    """
    Scrapes the current stock price for a given ticker symbol using nsepython.
    Expects ticker in a common format (e.g., 'RELIANCE', 'TCS').
    """
    # Simply call the bulk one for single item or keep separate. 
    # Keeping separate for simple single calls.
    # nsepython expects symbols without suffixes like .NS
    ticker_clean = ticker.replace(".NS", "").replace(".BO", "")
    
    try:
        from nsepython import nse_eq
        logger.info(f"Fetching price for {ticker_clean} via nsepython")
        
        data = nse_eq(ticker_clean)
        if 'priceInfo' in data and 'lastPrice' in data['priceInfo']:
            price = data["priceInfo"]["lastPrice"]
            return str(price)
        else:
            return f"Failed to fetch data for {ticker}. Response might be empty or invalid symbol."
            
    except Exception as e:
        logger.error(f"Error fetching price for {ticker}: {str(e)}")
        return f"Error fetching price for {ticker}: {str(e)}"

  @tool("Scrape Stock News")
  def scrape_stock_news(ticker: str):
      """
      Scrapes recent news headlines for a stock.
      """
      # Placeholder for news scraping
      return f"Latest news for {ticker}: ... (Scraping implementation pending)"
