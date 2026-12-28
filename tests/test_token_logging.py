"""Runs the command in its own process, so the real logging setup is what is tested."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = """
import sys
from unittest.mock import MagicMock
import kiteconnect
import requests

kite = MagicMock()
kite.generate_session.return_value = {"access_token": "fake-access-value"}
kite.holdings.return_value = []
kiteconnect.KiteConnect = MagicMock(return_value=kite)

from src import auth, main

mode = sys.argv.pop(1)
if mode == "login_ok":
    auth.perform_zerodha_login = lambda *a: "fake-request-value"
elif mode == "exchange_fails":
    auth.perform_zerodha_login = lambda *a: "fake-request-value"
    kite.generate_session.side_effect = Exception("rejected fake-request-value")
elif mode == "holdings_fail":
    auth.perform_zerodha_login = lambda *a: "fake-request-value"
    kite.holdings.side_effect = Exception("header 'Authorization': 'token key:fake-access-value'")
elif mode == "redirect_fails":
    # The redirect address holds the token, and requests puts it in its error.
    session = MagicMock()
    session.post.return_value.status_code = 200
    session.get.side_effect = [None, requests.ConnectionError(
        "Max retries exceeded with url: /?action=login&request_token=fake-request-value&status=success")]
    auth.requests.Session = lambda: session
    auth.otp.get_totp = lambda secret: 123456
main.main()
"""


@pytest.mark.parametrize("mode, reached", [
    ("login_ok", "Fetched 0 stocks"),
    ("exchange_fails", "Auto-login failed: rejected"),
    ("holdings_fail", "Error in analysis cycle: header"),
    ("redirect_fails", "Max retries exceeded"),
])
def test_tokens_never_reach_the_output(mode, reached):
    env = {**os.environ, "ZERODHA_ACCESS_TOKEN": ""}
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT, mode, "--api-key", "fake-key", "--api-secret", "fake-secret",
         "--username", "XX0000", "--password", "fake-password", "--totp-secret", "fake-totp"],
        cwd=Path(__file__).parent.parent, env=env, capture_output=True, text=True, timeout=60,
    )
    output = result.stdout + result.stderr

    assert reached in output  # the run got as far as the log line under test
    assert "fake-request-value" not in output
    assert "fake-access-value" not in output
