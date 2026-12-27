"""Starts the real program as Mudit would, with a fake `kite` command."""
import os
import subprocess
import sys

import pytest

from tests.fakes import FakeKite, holding


@pytest.fixture
def run(tmp_path):
    kite = FakeKite(tmp_path)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GOOGLE_", "TELEGRAM_", "STOCKOMATE_"))}
    env.update(KITE_CLI_PATH=str(kite.path), ALERT_STATE_FILE=str(tmp_path / "alerts.json"),
               GOOGLE_SHEET_ID="", TELEGRAM_BOT_TOKEN="")

    def start(*args):
        return subprocess.run([sys.executable, "-m", "src.main", *args],
                              env=env, capture_output=True, text=True, timeout=60)
    start.kite = kite
    return start


def test_single_run_prints_the_portfolio(run):
    run.kite.reply("portfolio holdings", [holding("SBIN", last=101.0)])

    result = run()

    assert result.returncode == 0, result.stderr
    assert "SBIN: Qty 10" in result.stdout
    assert "no history will be kept" in result.stderr


def test_expired_login_exits_with_an_error_and_says_what_to_do(run):
    run.kite.fail("portfolio holdings", "session expired; run `kite auth login`")

    result = run()

    assert result.returncode == 1
    assert "kite auth login" in result.stderr


def test_bad_run_time_is_a_usage_error(run):
    assert run("-d", "--run-at", "09:00").returncode == 2
