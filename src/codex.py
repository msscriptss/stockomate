"""Runs the agents through OpenAI's Codex, signed in with a ChatGPT account.

Sign in once with `python -m src.codex`. Stockomate keeps this sign-in apart from any other
Codex on the computer, so your own Codex settings and connected tools never reach the agents.
"""
import os
import subprocess
import sys
from pathlib import Path

HOME = Path.home() / ".stockomate" / "codex"
SIGN_IN = "python -m src.codex"
DEFAULT_MODEL = "gpt-6.2-sol"
PRICE_SERVER = [sys.executable, "-m", "src.price_server"]
KEEP_SIGN_IN_IN_HOME = 'cli_auth_credentials_store="file"'
# An empty value counts as not set. Codex would bill these instead of the account.
NO_KEYS = {"OPENAI_API_KEY": "", "CODEX_API_KEY": ""}

# The agents read headlines written by strangers, so they get none of Codex's own abilities.
LOCKED_DOWN = {
    "web_search": "disabled",
    "analytics": {"enabled": False},
    "skills": {"include_instructions": False, "bundled": {"enabled": False}},
    "features": {
        # Without this, Codex retries forever while there is no connection.
        "unbounded_connection_retries": False,
        **dict.fromkeys((
            "apps", "browser_use", "computer_use", "goals", "hooks", "image_generation", "multi_agent", "plugins",
            "remote_plugin", "shell_tool", "sleep_tool", "tool_suggest", "unified_exec", "view_image",
        ), False),
    },
}


def signed_in() -> bool:
    return (HOME / "auth.json").is_file()


def build_agent(name: str, instructions: str, model: str, with_prices: bool):
    from agno.agents.codex import CodexAgent
    from openai_codex import CodexConfig

    workspace = HOME / "workspace"  # an empty folder, so there is nothing of yours to look at
    workspace.mkdir(parents=True, exist_ok=True)
    servers = {}
    if with_prices:
        servers["stocks"] = {
            "command": PRICE_SERVER[0], "args": PRICE_SERVER[1:], "cwd": str(Path(__file__).parent.parent),
            "required": True, "startup_timeout_sec": 60, "default_tools_approval_mode": "approve",
        }
    return CodexAgent(
        name=name,
        base_instructions=instructions,
        model=model or DEFAULT_MODEL,
        sandbox_mode="read-only",
        approval_mode="deny_all",
        ephemeral=True,
        cwd=str(workspace),
        config=LOCKED_DOWN,
        mcp_servers=servers,
        client_options=CodexConfig(
            env={"CODEX_HOME": str(HOME), **NO_KEYS}, config_overrides=(KEEP_SIGN_IN_IN_HOME,)),
    )


def sign_in(arguments) -> int:
    from codex_cli_bin import bundled_codex_path

    HOME.mkdir(parents=True, exist_ok=True, mode=0o700)
    return subprocess.run(
        [str(bundled_codex_path()), "login", "-c", KEEP_SIGN_IN_IN_HOME, *arguments],
        env={**os.environ, "CODEX_HOME": str(HOME), **NO_KEYS},
    ).returncode


if __name__ == "__main__":
    sys.exit(sign_in(sys.argv[1:]))
