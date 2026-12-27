import argparse
import time
import sys
import logging
import os
from datetime import datetime
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

from .client import ZerodhaClient
from .daily import DEFAULT_RUN_AT, IST, DailyCheck
from .history import GoogleSheetHistory
from .models import Portfolio

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

def main():
    parser = argparse.ArgumentParser(description="Stockomate: AI-powered Portfolio Analyzer")
    parser.add_argument("-d", "--daemon", action="store_true", help="Keep running and check once per trading day")
    parser.add_argument("--run-at", default=os.getenv("STOCKOMATE_RUN_AT", f"{DEFAULT_RUN_AT:%H:%M}"),
                        help="Time of the daily check in IST, 15:30 or later (default: %(default)s)")
    args = parser.parse_args()

    try:
        run_at = datetime.strptime(args.run_at, "%H:%M").time()
        check = DailyCheck(ZerodhaClient(), open_history(), run_analysis_cycle, send_alert, run_at)
    except ValueError as error:
        parser.error(f"--run-at: {error}")

    logger.info("Starting Stockomate...")
    if not args.daemon:
        sys.exit(0 if check.run_once(datetime.now(IST)) else 1)

    logger.info(f"Checking every trading day at {args.run_at} IST. Press Ctrl+C to exit.")
    try:
        while True:
            # Short sleeps follow the clock even if the computer was suspended.
            check.tick(datetime.now(IST))
            time.sleep(60)
    except KeyboardInterrupt:
        logger.info("Stopping daemon...")

def open_history():
    sheet_id = os.getenv("GOOGLE_SHEET_ID")
    key_file = os.getenv("GOOGLE_SERVICE_ACCOUNT_FILE")
    if sheet_id and key_file:
        return GoogleSheetHistory.from_key_file(sheet_id, key_file)
    logger.warning("GOOGLE_SHEET_ID or GOOGLE_SERVICE_ACCOUNT_FILE is not set, so no history will be kept.")
    return None

def send_alert(text: str):
    try:
        from . import alerts
    except ImportError:
        return  # the phone alerts are not installed; the failure is already in the log
    alerts.send_alert(text)

def run_analysis_cycle(portfolio: Portfolio):
    logger.info(f"Fetched {len(portfolio.stocks)} stocks.")

    print("\n--- Current Portfolio ---")
    for stock in portfolio.stocks:
        print(f"{stock.symbol}: Qty {stock.quantity} | Avg {stock.average_price} | CMP {stock.current_price}")
    print("-------------------------\n")

    # Identify stocks with > 10% gain
    portfolio.calculate_metrics() # Ensure metrics are updated
    high_gainers = [s for s in portfolio.stocks if s.profit_loss_percent is not None and s.profit_loss_percent > 10]

    if high_gainers:
        print("\nHigh Gainers (>10%):")
        for stock in high_gainers:
            print(f"- {stock.symbol}: {stock.profit_loss_percent:.2f}% gain")
    else:
        logger.info("No stocks with > 10% gain found. Skipping AI analysis.")
        return

    # Trigger CrewAI Agents
    from .agents import StockCrew
    crew = StockCrew()
    logger.info("Starting AI Analysis...")
    analysis_result = crew.analyze_portfolio(Portfolio(stocks=high_gainers))
    print("\n=== AI Analysis Report ===")
    print(analysis_result)

if __name__ == "__main__":
    main()
