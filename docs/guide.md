# Install, run and test

## 1. Install

Requires Python 3.10 or later.

```bash
python -m venv venv
# Windows: venv\Scripts\activate    macOS/Linux: source venv/bin/activate
pip install -r requirements.txt
```

## 2. Configure

1. Copy `.env.example` to `.env`.
2. Fill in `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_API_VERSION` and
   `AZURE_OPENAI_DEPLOYMENT` with the values of your own Azure OpenAI deployment.
3. Do not commit `.env`. It is already listed in `.gitignore`.

Optional: set `LOG_LEVEL` (for example `DEBUG`) and `LOG_FILE`.

`CONNECTIONS__SERVICE_CONNECTION__SETTINGS__ANONYMOUS_ALLOWED=true` is already in the example
file. It allows local testing without Microsoft Entra credentials; do not use it on a deployed bot.

## 3. Run

```bash
python -m src.bot
```

The bot listens on `http://localhost:3978/api/messages`. In a second terminal run the test
client and type `hello`:

```bash
python tools/local_client.py
```

Type `exit` to close the client, and press Ctrl+C in the first terminal to stop the bot.

If the bot does not answer, check first that the process is running and that the client points to
the right local address and port.

## 4. Test

```bash
python -m pytest -q
```

The tests do not need a `.env` file or an Azure resource: the model call is mocked.

## 5. Try the error handling

Remove or rename one of the Azure variables in `.env`, restart the bot and complete a
conversation. The bot answers "I could not complete the analysis right now..." and keeps
running. The reason is written to `bot.log`.
