"""Chooses which AI service runs the agents, from the AI_* settings in .env."""
import asyncio
import os
from typing import Callable, Sequence

from agno.agent import Agent
from agno.run.base import RunStatus

DEFAULT_CLAUDE_MODEL = "claude-opus-5-6"
# Claude Code prefers these over the account it is signed in with, and would bill them instead.
CLAUDE_KEY_VARIABLES = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")


class AIError(Exception):
    """The AI service is not set up correctly, or did not answer."""


def build_agent(name: str, instructions: str, tools: Sequence[Callable[[str], str]] = ()):
    """An agent on the chosen service. Each tool takes one string, described by its docstring."""
    provider = _setting("AI_PROVIDER").lower() or "claude"
    if provider not in ("claude", "codex", "openrouter", "openai"):
        raise AIError(f"AI_PROVIDER is '{provider}'. Use claude, codex, openrouter or openai.")
    base_url = _setting("AI_BASE_URL")
    if base_url and provider != "openai":
        raise AIError("AI_BASE_URL only works with AI_PROVIDER=openai. Remove one of them.")
    if provider == "claude":
        return _claude_agent(name, instructions, tools)
    if provider == "codex":
        return _codex_agent(name, instructions, tools)
    # telemetry=False: Agno otherwise reports each run to its makers.
    return Agent(name=name, instructions=instructions, tools=list(tools),
                 model=_chat_model(provider, base_url), telemetry=False)


def ask(agent, prompt: str) -> str:
    try:
        result = agent.run(prompt)
    except Exception as error:
        raise AIError(f"{agent.name} failed: {error}") from error
    # Agno reports most failures in the result, with the error text as its content.
    if result.status != RunStatus.completed or not result.content:
        raise AIError(f"{agent.name} failed: {result.content or 'the answer was empty'}")
    return str(result.content)


def _setting(name: str) -> str:
    return os.getenv(name, "").strip()


def _chat_model(provider: str, base_url: str):
    from agno.models.openai.like import OpenAILike
    from agno.models.openrouter import OpenRouter

    model, key = _setting("AI_MODEL"), _setting("AI_API_KEY")
    if not model:
        raise AIError(f"AI_MODEL is not set. AI_PROVIDER={provider} needs the name of a model.")
    if not key and not base_url:
        raise AIError(f"AI_API_KEY is not set. AI_PROVIDER={provider} needs a key.")
    if provider == "openrouter":
        return OpenRouter(id=model, api_key=key)
    # A local router may not ask for a key, but the client library insists on some value.
    return OpenAILike(id=model, api_key=key or "not-needed", base_url=base_url or "https://api.openai.com/v1")


def _codex_agent(name: str, instructions: str, tools: Sequence[Callable[[str], str]]):
    from . import codex

    if not codex.signed_in():
        raise AIError(f"Codex is not signed in. Run `{codex.SIGN_IN}` in the Stockomate folder.")
    try:
        return codex.build_agent(name, instructions, _setting("AI_MODEL"), with_prices=bool(tools))
    except ImportError as error:
        raise AIError("Codex is not installed. Run `pip install -r requirements-codex.txt`.") from error


def _claude_agent(name: str, instructions: str, tools: Sequence[Callable[[str], str]]):
    """Runs Claude Code, which signs in with the account of whoever runs Stockomate."""
    from agno.agents.claude import ClaudeAgent
    from claude_agent_sdk import ClaudeAgentOptions, create_sdk_mcp_server

    servers = {}
    if tools:
        servers["stocks"] = create_sdk_mcp_server("stocks", tools=[_claude_tool(t) for t in tools])
    return ClaudeAgent(
        name=name,
        model=_setting("AI_MODEL") or DEFAULT_CLAUDE_MODEL,
        system_prompt=instructions,
        tools=[],  # none of Claude Code's own tools: no files, commands or web
        mcp_servers=servers,
        allowed_tools=[f"mcp__stocks__{t.__name__}" for t in tools],
        permission_mode="dontAsk",
        setting_sources=[],
        strict_mcp_config=True,
        max_turns=10,
        options=ClaudeAgentOptions(env={variable: "" for variable in CLAUDE_KEY_VARIABLES}),
    )


def _claude_tool(function: Callable[[str], str]):
    from claude_agent_sdk import tool

    parameter = function.__code__.co_varnames[0]

    @tool(function.__name__, function.__doc__, {parameter: str})
    async def call(arguments):
        text = await asyncio.to_thread(function, arguments[parameter])
        return {"content": [{"type": "text", "text": text}]}

    return call
