"""Read-only access to Zerodha through its official command line tool, `kite`.

Mudit signs in once a day with `kite auth login`. The tool keeps the session on
this computer, so Stockomate never sees a password, a 2FA code or a token.
https://github.com/zerodha/kite-cli
"""
import json
import os
import subprocess
from typing import Any, Dict, List, Optional

LOGIN_HINT = "Run `kite auth login` in a terminal on the computer that runs Stockomate."


class KiteError(Exception):
    """Kite could not give us the data."""


class LoginRequired(KiteError):
    """There is no Kite session, or it has expired (every day around 06:00 IST)."""


class KiteCli:
    def __init__(self, binary: Optional[str] = None, timeout: int = 60):
        self.binary = binary or os.getenv("KITE_CLI_PATH") or "kite"
        self.timeout = timeout

    def holdings(self) -> List[Dict[str, Any]]:
        return self._read("portfolio", "holdings")

    def quotes(self, instruments: List[str]) -> Dict[str, Dict[str, Any]]:
        """Full quotes for instruments such as 'NSE:INFY'."""
        return self._read("market", "quote", *instruments)

    def _read(self, *command: str) -> Any:
        try:
            result = subprocess.run(
                [self.binary, "--json", *command],
                capture_output=True, text=True, encoding="utf-8",
                stdin=subprocess.DEVNULL, timeout=self.timeout,
            )
        except FileNotFoundError:
            raise KiteError(
                f"Kite CLI not found at '{self.binary}'. Install it from "
                "https://github.com/zerodha/kite-cli or set KITE_CLI_PATH."
            ) from None
        except (OSError, subprocess.TimeoutExpired) as error:
            raise KiteError(f"Kite CLI did not run: {error}") from error

        # Runtime errors are JSON on stdout. Usage errors (exit code 2) are text on stderr.
        try:
            data = json.loads(result.stdout)
        except ValueError:
            detail = result.stderr.strip() or "its output was not JSON"
            raise KiteError(f"Kite CLI failed (exit code {result.returncode}): {detail}") from None

        if result.returncode != 0:
            error = data.get("error") if isinstance(data, dict) else None
            error = error if isinstance(error, dict) else {}
            message = error.get("message", "unknown error")
            # An expired session has the generic type "Error", so its text is the only sign.
            if error.get("type") in ("MissingSession", "TokenException") or "session expired" in message:
                raise LoginRequired(f"you are not signed in to Kite, or the session expired. {LOGIN_HINT}")
            raise KiteError(message)
        return data
