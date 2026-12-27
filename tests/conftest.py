import os
import sys
from unittest.mock import MagicMock

import pytest

# Set before crewai is imported: tests must not send telemetry.
os.environ["CREWAI_DISABLE_TELEMETRY"] = "true"


@pytest.fixture
def mock_nse(monkeypatch):
    """Stand in for nsepython so price lookups never reach NSE."""
    mock = MagicMock()
    monkeypatch.setitem(sys.modules, "nsepython", mock)
    return mock
