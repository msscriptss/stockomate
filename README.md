# Stockomate 📈

Stockomate is an intelligent CLI application that monitors your Zerodha portfolio and uses AI agents to analyze stock performance.

## Features

- **Portfolio Integration**: Connects with Zerodha Kite Connect to fetch real-time holdings.
- **Performance Tracking**: Automatically identifies and highlights stocks with >10% unrealized gains.
- **AI Analysis**: Uses **CrewAI** (powered by OpenAI) to:
    - Check current prices on NSE (through nsepython).
    - Consider the week's headlines from Google News. The report lists the headlines used, and says `NEWS MISSING` for any stock without them.
    - Provide buy/sell/hold recommendations.
- **Daemon Mode**: Can run continuously to monitor your portfolio daily.

## Prerequisites

- **Python 3.10 to 3.13** (required by CrewAI)
- **Zerodha Account**: You need an `api_key` and `access_token` from [Kite Connect](https://kite.trade/).
- **OpenAI API Key**: Required for the AI agents.

## Installation

1. **Clone the repository** (if applicable) or navigate to the project folder.

2. **Set up Virtual Environment**:
   ```bash
   python3 -m venv venv
   source venv/bin/activate
   pip install -r requirements.txt
   ```

3. **Configure Environment**:
   Export your OpenAI API Key (required for CrewAI agents to initialize the LLM):
   ```bash
   export OPENAI_API_KEY='sk-your-openai-api-key'
   ```
   
   **Alternatively (Recommended)**:
   Create a `.env` file from the example:
   ```bash
   cp .env.example .env
   # Edit .env with your keys
   ```
   This allows you to run the app without passing API keys every time.

## Usage

### Basic Run
Run the tool once (if keys are in `.env`):
```bash
./venv/bin/python3 -m src.main
```

Or with CLI args:
```bash
./venv/bin/python3 -m src.main --api-key YOUR_ZERODHA_API_KEY
```
*Note: If your `api-key` acts as the auth token in your setup, you can omit `--access-token`.*

### Run with Automated Login
If you don't have an access token, provide your credentials and TOTP secret. The app will log in and generate a token for that run. The token is never logged or saved:

```bash
./venv/bin/python3 -m src.main \
  --api-key YOUR_API_KEY \
  --api-secret YOUR_API_SECRET \
  --username YOUR_USER_ID \
  --password YOUR_PASSWORD \
  --totp-secret YOUR_TOTP_SECRET
```
*Tip: Store these in `.env` to avoid typing them.*

### Daemon Mode
Run the tool in the background (checks periodically):

```bash
./venv/bin/python3 -m src.main --api-key YOUR_ZERODHA_API_KEY -d
```
### Cost Optimization
To reduce OpenAI token usage and latency:
1.  **Use a cheaper model**: Set `OPENAI_MODEL_NAME=gpt-4o-mini` or `gpt-3.5-turbo` in your `.env`.
2.  The agents are optimized to use concise prompts.
3.  The concurrent scraper reduces total execution time (latency).
### Help
View all available arguments:

```bash
./venv/bin/python3 -m src.main --help
```

## Tests

The tests use made-up holdings. They do not contact Zerodha, NSE, a news site or an AI model.

```bash
pip install -r requirements-dev.txt
python -m pytest
```

## Project Structure

- `src/main.py`: Application entry point.
- `src/client.py`: Wrapper for Zerodha KiteConnect.
- `src/agents.py`: CrewAI agents configuration.
- `src/tools.py`: Stock price tools and the news lookup.
- `src/log_safety.py`: Keeps tokens out of the log.
- `src/models.py`: Pydantic data models.
