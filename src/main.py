import argparse
import time
import sys
import logging
import os
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

from .client import ZerodhaClient
from .log_safety import RedactingFormatter, hide_from_logs
from .models import Portfolio
from .alerts import check_and_alert
# from .agents import StockAnalyst # Will be implemented later

log_handler = logging.StreamHandler()
log_handler.setFormatter(RedactingFormatter('%(asctime)s - %(levelname)s - %(message)s'))
logging.basicConfig(level=logging.INFO, handlers=[log_handler])
logger = logging.getLogger(__name__)

def main():
    parser = argparse.ArgumentParser(description="Stockomate: AI-powered Portfolio Analyzer")
    parser.add_argument("--api-key", required=False, default=os.getenv("ZERODHA_API_KEY"), help="Zerodha API Key")
    parser.add_argument("--api-secret", required=False, default=os.getenv("ZERODHA_API_SECRET"), help="Zerodha API Secret")
    parser.add_argument("--access-token", required=False, default=os.getenv("ZERODHA_ACCESS_TOKEN"), help="Zerodha Access Token")
    parser.add_argument("--username", required=False, default=os.getenv("ZERODHA_USERNAME"), help="Zerodha Username (for auto-login)")
    parser.add_argument("--password", required=False, default=os.getenv("ZERODHA_PASSWORD"), help="Zerodha Password (for auto-login)")
    parser.add_argument("--totp-secret", required=False, default=os.getenv("ZERODHA_TOTP_SECRET"), help="Zerodha TOTP Secret (for auto-login)")
    parser.add_argument("--practice-trades", action="store_true", help="Propose practice sells for high gainers (nothing is recorded until you approve it)")
    parser.add_argument("-d", "--daemon", action="store_true", help="Run in daemon mode")
    
    args = parser.parse_args()

    # Logic: 
    # 1. If access_token provided, use it.
    # 2. If not, and creds provided, try to generate it.
    # 3. Else, fail.
    
    api_key = args.api_key
    access_token = args.access_token

    if not api_key:
        parser.error("--api-key is required")

    if not access_token:
        if args.username and args.password and args.totp_secret and args.api_secret:
            logger.info("Access token not found. Attempting to generate via auto-login...")
            from .auth import perform_zerodha_login
            from kiteconnect import KiteConnect
            
            try:
                request_token = perform_zerodha_login(api_key, args.username, args.password, args.totp_secret)
                hide_from_logs(request_token)
                
                # Exchange for access token
                logger.info("Exchanging Request Token for Access Token...")
                kite = KiteConnect(api_key=api_key)
                data = kite.generate_session(request_token, api_secret=args.api_secret)
                access_token = data["access_token"]
                logger.info("Successfully generated Access Token!")
                logger.info("The token is used for this run only. It is not logged or saved.")
                
            except Exception as e:
                logger.error(f"Auto-login failed: {e}")
                sys.exit(1)
        else:
             parser.error("Access Token is missing. Provide either --access-token OR (--username, --password, --totp-secret, --api-secret) for auto-login.")

    hide_from_logs(access_token)
    logger.info("Starting Stockomate...")
    
    # Initialize Client
    client = ZerodhaClient(api_key=api_key, access_token=access_token)

    practice_book = None
    if args.practice_trades:
        from .orders import OrderError, open_book
        try:
            practice_book = open_book()
        except OrderError as e:
            parser.error(str(e))

    if args.daemon:
        logger.info("Running in daemon mode. Press Ctrl+C to exit.")
        try:
            while True:
                run_analysis_cycle(client, practice_book)
                # Sleep for a day or configurable interval? 
                # Requirement says "fetch portfolio stocks once per day"
                # For demo purposes, let's say we check periodically or user wants to keep it running.
                # Just sleeping 24h might be too naive, but starting with a simplified loop.
                logger.info("Sleeping for 24 hours...")
                time.sleep(86400) 
        except KeyboardInterrupt:
            logger.info("Stopping daemon...")
    else:
        run_analysis_cycle(client, practice_book)

def run_analysis_cycle(client: ZerodhaClient, practice_book=None):
    logger.info("Fetching portfolio...")
    try:
        portfolio = client.fetch_portfolio()
        logger.info(f"Fetched {len(portfolio.stocks)} stocks.")
        
        print("\n--- Current Portfolio ---")
        for stock in portfolio.stocks:
            print(f"{stock.symbol}: Qty {stock.quantity} | Avg {stock.average_price} | CMP {stock.current_price}")
        print("-------------------------\n")
        
        # Identify stocks with > 10% gain
        portfolio.calculate_metrics() # Ensure metrics are updated
        check_and_alert(portfolio)
        high_gainers = [s for s in portfolio.stocks if s.profit_loss_percent is not None and s.profit_loss_percent > 10]
        
        if high_gainers:
            print("\nHigh Gainers (>10%):")
            for stock in high_gainers:
                print(f"- {stock.symbol}: {stock.profit_loss_percent:.2f}% gain")
        else:
            logger.info("No stocks with > 10% gain found. Skipping AI analysis.")
            return

        if practice_book is not None:
            from .orders import propose_gain_sells
            proposed, skipped = propose_gain_sells(practice_book, portfolio)
            print("\nPractice trades waiting for your approval:")
            for p in proposed:
                print(f"- {p}\n  python -m src.orders approve {p.id}")
            for message in skipped:
                print(f"- Skipped {message}")

        # Trigger CrewAI Agents
        from .agents import StockCrew
        crew = StockCrew()
        logger.info("Starting AI Analysis...")
        analysis_result = crew.analyze_portfolio(Portfolio(stocks=high_gainers))
        print("\n=== AI Analysis Report ===")
        print(analysis_result)

    except Exception as e:
        logger.error(f"Error in analysis cycle: {e}")

if __name__ == "__main__":
    main()
