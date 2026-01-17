from kiteconnect import KiteConnect
from .models import Portfolio, Stock
import logging

logger = logging.getLogger(__name__)

class ZerodhaClient:
    def __init__(self, api_key: str, access_token: str = None):
        self.api_key = api_key
        self.access_token = access_token
        self.kite = KiteConnect(api_key=self.api_key)
        
        if self.access_token:
            self.kite.set_access_token(self.access_token)
        # Note: If no access_token is provided, we assume the user might need to handle login flows/request token exchange.
        # But for this CLI automation, we stick to requiring pre-generated tokens often or just api_key acting as auth for sim.
        
    def fetch_portfolio(self) -> Portfolio:
        """
        Fetches holdings from Zerodha and converts to Portfolio model.
        """
        try:
            # holdings = self.kite.holdings()
            # For development without real credentials, we might need a mock mode.
            # But implementing the real call:
            if not self.access_token:
                logger.warning("No access token provided. Calls might fail if not authenticated.")
            
            # Real call
            # holdings_response = self.kite.holdings()
            
            # MOCKING for initial run if call fails or just to have structure
            # In a real scenario, we'd uncomment the above.
            # For now, let's wrap it in a try-catch that raises or mocks if dev mode.
            # Let's assume we want real code.
            holdings_response = self.kite.holdings()
            logger.info(f"Raw holdings response received. Count: {len(holdings_response)}")
            logger.debug(f"Holdings Payload: {holdings_response}")
            
            stocks = []
            for h in holdings_response:
                stock = Stock(
                    symbol=h['tradingsymbol'],
                    quantity=h['quantity'],
                    average_price=h['average_price'],
                    current_price=h['last_price']
                )
                stocks.append(stock)
                logger.debug(f"Parsed Stock: {stock}")
            
            return Portfolio(stocks=stocks)

        except Exception as e:
            logger.error(f"Failed to fetch holdings: {e}")
            # Reraise or return empty?
            raise e
