"""Runs the real two-agent analysis on made-up holdings, against a local stand-in for the AI services."""
import base64
import json
import os
import re
import sys
import time

import pytest

from src import agents, ai, codex, main
from src.models import Portfolio, Stock
from tests.fake_ai import FakeAI

HOLDINGS = Portfolio(stocks=[
    Stock(symbol="SAMPLEUP", quantity=10, average_price=100, current_price=125),
    Stock(symbol="SAMPLEMID", quantity=1, average_price=100, current_price=140),
    Stock(symbol="SAMPLEFLAT", quantity=5, average_price=200, current_price=202),
])


@pytest.fixture
def service(monkeypatch, mock_nse):
    for name in list(os.environ):
        if name.startswith(("AI_", "CLAUDE", "CODEX_", "ANTHROPIC_", "OPENAI_", "OPENROUTER_")):
            monkeypatch.delenv(name)
    monkeypatch.setattr(agents, "get_stock_news", lambda symbol: {
        "SAMPLEUP": "SampleUp wins order - Example Times (Fri, 25 Dec 2026)",
        "SAMPLEFREE": "NEWS MISSING: the lookup failed (ConnectionError)",
    }.get(symbol, "NEWS MISSING: no headlines found in the last 7 days"))
    # A developer's .env may hold a real Telegram bot, so made-up holdings must not reach the alerts.
    monkeypatch.setattr(main, "check_and_alert", lambda portfolio: None)
    mock_nse.nse_eq.return_value = {"priceInfo": {"lastPrice": 126.5}}
    fake = FakeAI()
    yield fake
    fake.close()


@pytest.fixture
def custom(service, monkeypatch):
    """An OpenAI-compatible endpoint such as 9router."""
    monkeypatch.setenv("AI_PROVIDER", "openai")
    monkeypatch.setenv("AI_BASE_URL", service.url + "/v1")
    monkeypatch.setenv("AI_MODEL", "my-combo")
    return service


@pytest.fixture
def claude(service, monkeypatch, tmp_path):
    """The real Claude Code program, signed in with a made-up account token."""
    monkeypatch.setenv("AI_PROVIDER", "claude")
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "made-up-account-token")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC", "1")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", service.url)
    return service


# The price server is a separate program, so the pretend NSE is set up inside it.
PRICE_SERVER = """
import sys, types
nse = types.ModuleType("nsepython")
nse.nse_eq = lambda symbol: {"priceInfo": {"lastPrice": 126.5}}
sys.modules["nsepython"] = nse
from src.price_server import server
server.run()
"""


@pytest.fixture
def chatgpt(service, monkeypatch, tmp_path):
    """The real Codex program, signed in with a made-up ChatGPT account."""
    def encode(data):
        return base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip("=")
    token = ".".join([encode({"alg": "none"}), encode({
        "exp": int(time.time()) + 864000, "email": "sample@example.com",
        "https://api.openai.com/auth": {"chatgpt_plan_type": "plus", "chatgpt_account_id": "made-up"}}), "x"])
    (tmp_path / "auth.json").write_text(json.dumps({
        "auth_mode": "chatgpt", "OPENAI_API_KEY": None, "last_refresh": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "tokens": {"id_token": token, "access_token": token, "refresh_token": "made-up", "account_id": "made-up"}}))
    # Compressed requests could not be read here.
    (tmp_path / "config.toml").write_text(
        f'chatgpt_base_url = "{service.url}/backend-api"\nopenai_base_url = "{service.url}/v1"\n'
        "[features]\nenable_request_compression = false\n")
    monkeypatch.setenv("AI_PROVIDER", "codex")
    monkeypatch.setattr(codex, "HOME", tmp_path)
    monkeypatch.setattr(codex, "PRICE_SERVER", [sys.executable, "-c", PRICE_SERVER])
    service.token, service.home = token, tmp_path
    return service


def check_report(service, capsys):
    main.run_analysis_cycle(HOLDINGS)

    report = capsys.readouterr().out.split("=== AI Analysis Report ===")[1]
    assert "scripted answer 2" in report
    assert "SAMPLEUP:\n  SampleUp wins order - Example Times (Fri, 25 Dec 2026)" in report
    assert "SAMPLEMID:\n  NEWS MISSING: no headlines found in the last 7 days" in report
    assert "SAMPLEFLAT" not in report

    assert any("SAMPLEUP: 126.5" in r.text for r in service.requests)  # the price tool's result
    analyst = service.requests[-1].text
    assert "gain 25.00%" in analyst
    assert "SampleUp wins order" in analyst
    assert "scripted answer 1" in analyst


def test_custom_endpoint_produces_a_report(custom, monkeypatch, capsys):
    monkeypatch.setenv("AI_API_KEY", "router-key")
    check_report(custom, capsys)
    assert {r.path for r in custom.requests} == {"/v1/chat/completions"}
    assert {r.body["model"] for r in custom.requests} == {"my-combo"}
    assert {r.headers["authorization"] for r in custom.requests} == {"Bearer router-key"}


def test_custom_endpoint_without_a_key_is_not_sent_another_services_key(custom, monkeypatch, capsys):
    monkeypatch.setenv("OPENAI_API_KEY", "openai-secret")
    main.run_analysis_cycle(HOLDINGS)
    assert custom.requests
    assert not any("openai-secret" in str(r.headers) for r in custom.requests)


def test_claude_account_produces_a_report(claude, monkeypatch, capsys):
    # A key left in the environment would be billed instead of the account.
    monkeypatch.setenv("ANTHROPIC_API_KEY", "made-up-api-key")
    check_report(claude, capsys)
    assert {r.headers.get("authorization") for r in claude.requests} == {"Bearer made-up-account-token"}
    assert not any("made-up-api-key" in str(r.headers) for r in claude.requests)


def test_claude_can_only_use_the_price_tools(claude, capsys):
    main.run_analysis_cycle(HOLDINGS)
    offered = [{t["name"].split("__")[-1] for t in r.body.get("tools", [])} for r in claude.requests]
    # Claude Code adds the placeholder itself. It has no function behind it.
    assert set().union(*offered) - {"DeferredToolPlaceholder"} == {"scrape_stock_price", "scrape_stock_prices"}
    assert offered[-1] == set()  # the analyst reads headlines from outside, so it gets no tools


def test_chatgpt_account_produces_a_report_with_only_the_price_tools(chatgpt, monkeypatch, capsys):
    monkeypatch.setenv("OPENAI_API_KEY", "made-up-api-key")
    check_report(chatgpt, capsys)
    assert {r.headers.get("authorization") for r in chatgpt.requests} == {f"Bearer {chatgpt.token}"}

    offered = [set(found.split()) for r in chatgpt.requests for found in re.findall(r"tools: ([\w ]+)", r.text)]
    # Codex always has these. None of them reads files, runs commands or opens a connection.
    built_in = {"apply_patch", "clock__curr_time", "list_mcp_resources", "list_mcp_resource_templates",
                "message_user__request_user_input", "read_mcp_resource"}
    assert offered[0] - built_in == {"mcp__stocks__scrape_stock_price", "mcp__stocks__scrape_stock_prices"}
    assert offered[-1] - built_in == set()  # the analyst
    assert "patch refused" in chatgpt.requests[-1].text
    assert not list(chatgpt.home.rglob("made-by-ai.txt"))


def test_codex_without_a_sign_in_says_how_to_sign_in(chatgpt):
    (chatgpt.home / "auth.json").unlink()
    with pytest.raises(ai.AIError, match="python -m src.codex"):
        main.run_analysis_cycle(HOLDINGS)
    assert chatgpt.requests == []


@pytest.mark.parametrize("provider", ["custom", "claude", "chatgpt"])
def test_a_refused_request_fails_the_analysis(provider, request, capsys):
    service = request.getfixturevalue(provider)
    service.status = 400
    with pytest.raises(ai.AIError, match="sample refusal"):  # DailyCheck reports it
        main.run_analysis_cycle(HOLDINGS)
    assert "AI Analysis Report" not in capsys.readouterr().out


def test_openrouter_and_openai_go_to_their_own_addresses(service, monkeypatch):
    monkeypatch.setenv("AI_API_KEY", "sample-key")
    monkeypatch.setenv("AI_MODEL", "maker/model")
    for provider, host in (("openrouter", "openrouter.ai"), ("openai", "api.openai.com")):
        monkeypatch.setenv("AI_PROVIDER", provider)
        client = ai.build_agent("Sample", "Sample").model.get_client()
        assert client.base_url.host == host
        assert client.api_key == "sample-key"


@pytest.mark.parametrize("settings, message", [
    ({"AI_PROVIDER": "gemini"}, "AI_PROVIDER"),
    ({"AI_PROVIDER": "openrouter", "AI_MODEL": "m"}, "AI_API_KEY"),
    ({"AI_PROVIDER": "openai", "AI_MODEL": "m"}, "AI_API_KEY"),
    ({"AI_PROVIDER": "openai", "AI_API_KEY": "k"}, "AI_MODEL"),
    ({"AI_PROVIDER": "openrouter", "AI_API_KEY": "k", "AI_MODEL": "m", "AI_BASE_URL": "http://x/v1"}, "AI_BASE_URL"),
])
def test_wrong_settings_say_what_to_change(service, monkeypatch, settings, message):
    for name, value in settings.items():
        monkeypatch.setenv(name, value)
    with pytest.raises(ai.AIError, match=message):
        main.run_analysis_cycle(HOLDINGS)


def test_no_model_call_when_nothing_gained_enough(custom, capsys):
    main.run_analysis_cycle(Portfolio(stocks=[
        Stock(symbol="SAMPLEFLAT", quantity=5, average_price=200, current_price=202),
    ]))

    assert custom.requests == []
    assert "AI Analysis Report" not in capsys.readouterr().out
