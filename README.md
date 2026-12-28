# Stockomate 📈

Stockomate is an intelligent CLI application that monitors your Zerodha portfolio and uses AI agents to analyze stock performance.

## Features

- **Portfolio Integration**: Reads your holdings through Zerodha's official [Kite CLI](https://github.com/zerodha/kite-cli).
- **Performance Tracking**: Automatically identifies and highlights stocks with >10% unrealized gains.
- **AI Analysis**: Uses two **[Agno](https://docs.agno.com)** agents, on your Claude or ChatGPT account, OpenRouter, OpenAI or your own endpoint, to:
    - Check current prices on NSE (through nsepython).
    - Consider the week's headlines from Google News. The report lists the headlines used, and says `NEWS MISSING` for any stock without them.
    - Provide buy/sell/hold recommendations.
- **Daemon Mode**: Checks once per trading day, after the market closes.
- **History**: Adds each trading day's holdings to a Google Sheet.

## Prerequisites

- **Python 3.10 or newer**
- **Zerodha account and [Kite CLI](https://github.com/zerodha/kite-cli)**: No API key is needed.
- **An AI service**: a Claude or ChatGPT subscription, an OpenRouter or OpenAI key, or an endpoint such as 9router. See [AI Service](#ai-service).

## Installation

1. **Clone the repository** (if applicable) or navigate to the project folder.

2. **Set up Virtual Environment**:
   ```bash
   python3 -m venv venv
   source venv/bin/activate
   pip install -r requirements.txt
   ```

3. **Configure Environment**:
   Create a `.env` file from the example:
   ```bash
   cp .env.example .env
   # Edit .env with your keys
   ```
   Git ignores `.env`. Keep keys and endpoint addresses there only.

## AI Service

Set these in `.env`. To switch service, change them and run Stockomate again.

| `AI_PROVIDER` | Uses | Also set |
| --- | --- | --- |
| `claude` (default) | Your Claude account | Nothing. `AI_MODEL` is optional (default `claude-opus-5-6`) |
| `codex` | Your ChatGPT account | Nothing. `AI_MODEL` is optional (default `gpt-6.2-sol`) |
| `openrouter` | An [OpenRouter](https://openrouter.ai/settings/keys) key | `AI_API_KEY`, `AI_MODEL` (such as `anthropic/claude-sonnet-5.6`) |
| `openai` | An OpenAI key | `AI_API_KEY`, `AI_MODEL` |
| `openai` | Any endpoint that speaks the OpenAI protocol, such as [9router](https://github.com/decolua/9router) | `AI_BASE_URL` (9router: `http://localhost:20128/v1`), `AI_MODEL`, and `AI_API_KEY` if the endpoint asks for one |

The model must support tool calls, because the first agent looks up prices with a tool.

### Claude account
Sign in once on the computer that runs Stockomate: install [Claude Code](https://code.claude.com/docs/en/setup), run `claude auth login`, and choose your Claude subscription. For a computer without a browser, run `claude setup-token` elsewhere and put the token in `CLAUDE_CODE_OAUTH_TOKEN` in `.env`. It lasts one year.

- Each analysis counts toward the usage limits of your plan. `ANTHROPIC_API_KEY` is ignored, so a forgotten key is never billed.
- The agents run with all of Claude Code's own tools turned off. They can only look up stock prices.
- This is for running Stockomate yourself, with your own account. Anthropic [does not allow](https://code.claude.com/docs/en/legal-and-compliance#authentication-and-credential-use) an app to serve other people through a subscription.

### ChatGPT account
This runs the agents through OpenAI's Codex. Install it (about 450 MB) and sign in once on the computer that runs Stockomate:

```bash
pip install -r requirements-codex.txt
python -m src.codex
```

Add `--device-auth` to the second command on a computer without a browser.

- Each analysis counts toward the Codex limits of your ChatGPT plan. `OPENAI_API_KEY` is ignored, so a forgotten key is never billed.
- The sign-in is kept in `~/.stockomate/codex`, apart from any other Codex you use. Treat that folder like a password.
- The agents cannot run commands, read your files or browse the web. They can only look up stock prices.
- OpenAI [recommends an API key](https://learn.chatgpt.com/docs/auth) for automated use. If the sign-in stops working, run `python -m src.codex` again.

## Usage

### Basic Run
Run the tool once, after signing in with `kite auth login`:
```bash
./venv/bin/python3 -m src.main
```

### Daily Login
Zerodha ends every session around 06:00 IST, and exchange rules ask you to log in yourself once a day. Stockomate therefore never handles your password or 2FA code. Once a day, on the computer that runs Stockomate:

```bash
kite auth login
```

`kite doctor` shows whether you are signed in. If `kite` is not on the `PATH` of the program, set `KITE_CLI_PATH` in `.env`.

### Daemon Mode
Keep the tool running. It checks once per trading day at 16:00 IST:

```bash
./venv/bin/python3 -m src.main -d
```

- Change the time with `--run-at 17:30` or `STOCKOMATE_RUN_AT`. It must be 15:30 or later, so that the history holds closing prices.
- If a login, data fetch or history write fails, you get one alert for that kind of failure and the check tries again every 15 minutes until midnight. Signing in late still records the day.
- If a weekday passes without a completed check, you are told the next morning.
- Market holidays are recognised from the last trade times of your holdings. If you are not signed in on a holiday, you still get the login alert.
- The computer must be on and awake for the check to run.

### History in Google Sheets
Each trading day adds one row per holding to a tab named `History`. A day is never added twice.

1. In [Google Cloud](https://console.cloud.google.com/), create a project, enable the **Google Sheets API**, create a **service account**, and download a JSON key for it.
2. Save the key as `service_account.json` in this folder (git ignores that name) and set `GOOGLE_SERVICE_ACCOUNT_FILE=service_account.json` in `.env`. Never commit it.
3. Create a Google Sheet and share it with the service account's email address as an **Editor**.
4. Copy the long id from the sheet's address, `https://docs.google.com/spreadsheets/d/<id>/edit`, into `GOOGLE_SHEET_ID`.

A single run (without `-d`) also adds the day if the market has closed.

### Phone Alerts
Each check sends one Telegram message when a holding reaches a 10% gain or a 10% loss, measured from your average price. It alerts again only after the holding has been back inside the limits, or has reached the other limit.

1. In Telegram, message `@BotFather`, send `/newbot`, and copy the token into `TELEGRAM_BOT_TOKEN` in `.env`.
2. Send your new bot any message, then open `https://api.telegram.org/bot<token>/getUpdates` in a browser. Copy the number at `message.chat.id` into `TELEGRAM_CHAT_ID`.
3. Send a test message:
   ```bash
   ./venv/bin/python3 -c "from dotenv import load_dotenv; load_dotenv('.env'); from src.alerts import send_alert; send_alert('Stockomate test')"
   ```

Change the limits with `GAIN_ALERT_PERCENT` and `LOSS_ALERT_PERCENT`. Alerts already sent are remembered in `alert_state.json` (move it with `ALERT_STATE_FILE`); keep that file between runs, or alerts will repeat.

### Practice Trades
Practice trades are simulated. Nothing in this app sends an order to Zerodha.

```bash
python -m src.main --practice-trades          # propose sells for stocks up more than 10%
python -m src.orders propose buy TCS 2 3100   # propose a trade yourself
python -m src.orders list                     # see what waits for you
python -m src.orders approve 1                # asks you to type yes
python -m src.orders reject 1
```

- A practice trade is saved only after you approve it. A proposal expires at midnight, India time.
- **Limits (guesses, please set your own in `.env`)**: `PRACTICE_MAX_ORDER_INR=10000` for one order and `PRACTICE_DAILY_LIMIT_INR=25000` for all approved buys and sells in a day.
- Each stock can be bought once and sold once per day.
- If [Kite CLI](https://github.com/zerodha/kite-cli) is installed, `approve` first shows its dry run of the order. It runs with `--dry-run` and without your Kite login token.
- Trades are kept in `practice_trades.db`, which git ignores.

### Cost
The AI runs only when a holding has gained more than 10%. To spend less, set `AI_MODEL` to a smaller model, such as `claude-haiku-5-5` with a Claude account.

### Help
View all available arguments:

```bash
./venv/bin/python3 -m src.main --help
```

## Tests

The tests use made-up holdings. They do not contact Zerodha, Google, NSE, a news site or an AI model.

```bash
pip install -r requirements-dev.txt
python -m pytest
```

## Project Structure

- `src/main.py`: Application entry point.
- `src/daily.py`: Decides when the check runs, and reports failures.
- `src/kite_cli.py`: Read-only calls to Zerodha's Kite CLI.
- `src/client.py`: Turns Kite's holdings into a portfolio.
- `src/history.py`: Google Sheet history.
- `src/orders.py`: Practice trades, limits and approval.
- `src/agents.py`: The two agents and their instructions.
- `src/ai.py`: Chooses the AI service from the settings.
- `src/codex.py`: Codex setup and its ChatGPT sign-in.
- `src/price_server.py`: Gives Codex the stock price tools.
- `src/tools.py`: Stock price tools and the news lookup.
- `src/models.py`: Pydantic data models.
- `src/alerts.py`: Gain and loss checks, and the Telegram alert sender.
