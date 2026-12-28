"""Runs the real two-agent crew on made-up holdings, with a scripted model."""
from unittest.mock import MagicMock

import pytest
from crewai import BaseLLM

from src import agents, main
from src.models import Portfolio, Stock


class ScriptedLLM(BaseLLM):
    """Answers each agent in turn and keeps the prompts it was sent."""

    def __init__(self):
        super().__init__(model="scripted")
        self._prompts = []

    def call(self, messages, *args, **kwargs):
        self._prompts.append(str(messages))
        n = len(self._prompts)
        return f"Thought: I now can give a great answer\nFinal Answer: scripted answer {n}"


@pytest.fixture
def llm():
    return ScriptedLLM()


@pytest.fixture
def client(monkeypatch, llm):
    monkeypatch.setattr(agents, "get_stock_news", lambda symbol: {
        "SAMPLEUP": "SampleUp wins order - Example Times (Fri, 25 Dec 2026)",
        "SAMPLEFREE": "NEWS MISSING: the lookup failed (ConnectionError)",
    }.get(symbol, "NEWS MISSING: no headlines found in the last 7 days"))
    crew_class = agents.StockCrew
    monkeypatch.setattr(agents, "StockCrew", lambda: crew_class(llm=llm))
    # A developer's .env may hold a real Telegram bot, so made-up holdings must not reach the alerts.
    monkeypatch.setattr(main, "check_and_alert", MagicMock())
    return MagicMock()


def test_sample_holdings_produce_a_report(client, llm, capsys):
    client.fetch_portfolio.return_value = Portfolio(stocks=[
        Stock(symbol="SAMPLEUP", quantity=10, average_price=100, current_price=125),
        Stock(symbol="SAMPLEMID", quantity=1, average_price=100, current_price=140),
        Stock(symbol="SAMPLEFLAT", quantity=5, average_price=200, current_price=202),
    ])

    main.run_analysis_cycle(client.fetch_portfolio())

    report = capsys.readouterr().out.split("=== AI Analysis Report ===")[1]
    assert "scripted answer 2" in report
    assert "SAMPLEUP:\n  SampleUp wins order - Example Times (Fri, 25 Dec 2026)" in report
    assert "SAMPLEMID:\n  NEWS MISSING: no headlines found in the last 7 days" in report
    assert "SAMPLEFLAT" not in report

    analyst_prompt = llm._prompts[-1]
    assert "gain 25.00%" in analyst_prompt
    assert "SampleUp wins order" in analyst_prompt
    assert "scripted answer 1" in analyst_prompt


def test_no_model_call_when_nothing_gained_enough(client, llm, capsys):
    client.fetch_portfolio.return_value = Portfolio(stocks=[
        Stock(symbol="SAMPLEFLAT", quantity=5, average_price=200, current_price=202),
    ])

    main.run_analysis_cycle(client.fetch_portfolio())

    assert llm._prompts == []
    assert "AI Analysis Report" not in capsys.readouterr().out
