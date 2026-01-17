from crewai import Agent, Task, Crew, Process
from .models import Portfolio
from .tools import StockTools
import logging

logger = logging.getLogger(__name__)

class StockCrew:
    def __init__(self):
        # Define Agents
        self.market_researcher = Agent(
            role='Market Researcher',
            goal='Find current market prices and news for stocks',
            backstory='You are an expert at scraping financial data and finding the latest news on stocks.',
            tools=[StockTools.scrape_stock_price, StockTools.scrape_stock_prices, StockTools.scrape_stock_news],
            verbose=True,
            memory=True
        )

        self.financial_analyst = Agent(
            role='Financial Analyst',
            goal='Analyze stock performance and recommend actions',
            backstory='You are a seasoned financial analyst who looks at portfolio data and market trends to give buy/sell recommendations.',
            verbose=True,
            memory=True
        )

    def analyze_portfolio(self, portfolio: Portfolio):
        """
        Creates and runs the crew for the given portfolio.
        """
        logger.info(f"Analyzing portfolio with {len(portfolio.stocks)} stocks...")
        results = {}
        # For simplicity, let's analyze the high gainers or a subset, OR valid tickers.
        # Analyzing entire portfolio might be slow.
        # Let's create a task to analyze the top stock for now as a demo or iterate.
        
        # Use a cost-effective model if not specified
        # CrewAI uses OPENAI_MODEL_NAME env var, but we can also explictly pass it if we want defaults.
        # We will rely on env var or default to efficient one.
        
        # Construct a meaningful task description
        # Token Saving: Only include essential data
        portfolio_summary = "\n".join([f"{s.symbol}: Avg {s.average_price}, Zerodha {s.current_price}" for s in portfolio.stocks])
        
        task1 = Task(
            description=f"Check prices for:\n{portfolio_summary}\nUse 'Scrape Stock Prices (Bulk)' for all tickers. Verify if Zerodha prices are significantly outdated.",
            expected_output="Table of current market prices.",
            agent=self.market_researcher
        )

        task2 = Task(
            description=f"Analyze portfolio:\n{portfolio_summary}\nHighlight stocks with >10% gain. Keep analysis brief (1 sentence).",
            expected_output="Bulleted list of high gainers with brief analysis.",
            agent=self.financial_analyst
        )

        crew = Crew(
            agents=[self.market_researcher, self.financial_analyst],
            tasks=[task1, task2],
            process=Process.sequential,
            verbose=2 # Reduce verbosity slightly
        )

        result = crew.kickoff()
        logger.info("Crew Analysis Completed.")
        return result
