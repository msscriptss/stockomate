import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace

import pytest

from src import alerts
from src.main import run_analysis_cycle
from src.models import Portfolio, Stock


@pytest.fixture
def telegram(monkeypatch, tmp_path):
    """A local stand-in for Telegram that records each message it receives."""
    received = []
    server = SimpleNamespace(received=received, status=200)

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            received.append((self.path, body))
            ok = server.status == 200
            reply = {"ok": True, "result": {}} if ok else {
                "ok": False, "error_code": server.status, "description": "Bad Request: chat not found"}
            self.send_response(server.status)
            self.end_headers()
            self.wfile.write(json.dumps(reply).encode())

        def log_message(self, *args):
            pass

    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setattr(alerts, "TELEGRAM_API_URL", f"http://127.0.0.1:{httpd.server_port}")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    monkeypatch.setenv("ALERT_STATE_FILE", str(tmp_path / "alert_state.json"))
    monkeypatch.delenv("GAIN_ALERT_PERCENT", raising=False)
    monkeypatch.delenv("LOSS_ALERT_PERCENT", raising=False)
    yield server
    httpd.shutdown()
    httpd.server_close()


def check(price, symbol="SAMPLE", quantity=5, average=100):
    portfolio = Portfolio(stocks=[Stock(
        symbol=symbol, quantity=quantity, average_price=average, current_price=price)])
    portfolio.calculate_metrics()
    alerts.check_and_alert(portfolio)


def texts(telegram):
    return [body["text"] for _, body in telegram.received]


def test_any_message_reaches_the_configured_chat(telegram):
    alerts.send_alert("Zerodha login failed")
    assert telegram.received == [
        ("/bottest-token/sendMessage", {"chat_id": "42", "text": "Zerodha login failed"})]


@pytest.mark.parametrize("price, word, percent", [
    (110, "gain", "10.00%"), (125, "gain", "25.00%"),
    (90, "loss", "10.00%"), (70, "loss", "30.00%")])
def test_reaching_a_limit_sends_exactly_one_alert_across_daily_runs(telegram, price, word, percent):
    for _ in range(3):
        check(price)
    assert len(telegram.received) == 1
    assert all(part in texts(telegram)[0] for part in ("SAMPLE", word, percent))


@pytest.mark.parametrize("price", [109.9, 100, 90.1, None])
def test_no_alert_inside_the_limits_or_without_a_price(telegram, price):
    check(price)
    assert telegram.received == []


def test_alerts_again_after_returning_inside_the_limits(telegram):
    for price in (112, 105, 112):
        check(price)
    assert len(telegram.received) == 2


def test_swing_from_gain_to_loss_sends_both(telegram):
    check(112)
    check(88)
    assert ["gain" in texts(telegram)[0], "loss" in texts(telegram)[1]] == [True, True]


def test_failed_send_is_retried_on_the_next_check(telegram):
    telegram.status = 400
    check(112)
    telegram.status = 200
    check(112)
    check(112)
    assert len(telegram.received) == 2


@pytest.mark.parametrize("loss_setting", ["5", "-5"])
def test_limits_come_from_the_environment(telegram, monkeypatch, loss_setting):
    monkeypatch.setenv("LOSS_ALERT_PERCENT", loss_setting)
    monkeypatch.setenv("GAIN_ALERT_PERCENT", "20")
    check(94, "FALLER")
    check(115, "RISER")
    assert len(telegram.received) == 1
    assert "FALLER" in texts(telegram)[0]


def test_unreadable_limit_falls_back_to_the_default(telegram, monkeypatch):
    monkeypatch.setenv("LOSS_ALERT_PERCENT", "ten")
    check(89)
    assert len(telegram.received) == 1


def test_sold_holding_is_ignored(telegram):
    check(150, quantity=0)
    assert telegram.received == []


def test_damaged_state_file_does_not_stop_alerts(telegram, tmp_path):
    (tmp_path / "alert_state.json").write_text("{broken")
    check(112)
    assert len(telegram.received) == 1


def test_missing_settings_give_a_clear_error(telegram, monkeypatch):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN")
    with pytest.raises(alerts.AlertError, match="TELEGRAM_BOT_TOKEN"):
        alerts.send_alert("hello")


def test_bot_token_never_appears_in_the_log(telegram, monkeypatch, caplog):
    monkeypatch.setattr(alerts, "TELEGRAM_API_URL", "http://127.0.0.1:1")
    check(112)
    assert "SAMPLE" in caplog.text
    assert "test-token" not in caplog.text


def test_free_shares_do_not_stop_the_other_holdings(telegram):
    portfolio = Portfolio(stocks=[
        Stock(symbol="BONUS", quantity=1, average_price=0, current_price=50),
        Stock(symbol="SAMPLE", quantity=1, average_price=100, current_price=80)])
    portfolio.calculate_metrics()
    alerts.check_and_alert(portfolio)
    assert len(telegram.received) == 1


def test_daily_check_alerts_even_when_the_ai_step_fails(telegram, monkeypatch):
    class BrokenCrew:
        def analyze_portfolio(self, _):
            raise RuntimeError("AI is down")

    monkeypatch.setitem(sys.modules, "src.agents", SimpleNamespace(StockCrew=BrokenCrew))
    portfolio = Portfolio(stocks=[
        Stock(symbol="UP", quantity=1, average_price=100, current_price=120),
        Stock(symbol="FLAT", quantity=1, average_price=100, current_price=101),
        Stock(symbol="DOWN", quantity=1, average_price=100, current_price=80)])
    for _ in range(2):
        with pytest.raises(RuntimeError):  # DailyCheck reports it
            run_analysis_cycle(portfolio)
    assert [t.split()[0] for t in texts(telegram)] == ["UP", "DOWN"]
