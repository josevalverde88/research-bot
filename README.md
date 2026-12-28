# Research Bot

A conversational research assistant for a business intelligence team, built with the
**Microsoft 365 Agents SDK for Python** and **Azure OpenAI**.

An analyst talks to the bot, which collects the company, topic and period, asks what kind of
analysis is needed, and returns a short summary or a full report written by the model.

All data in this project is synthetic.

## Features

- **Three guided workflows**: data collection, analysis parameters and report generation.
  The analyst can jump between them with `data`, `analysis` and `report`.
- **Layered state**: the preferred report format is kept per user, the research topic per
  conversation, and the current input per turn.
- **Input validation with clear fallbacks**: an empty answer, a year out of range or an unknown
  option is asked again with an explanation. An ambiguous answer such as "maybe" never picks a default.
- **Safe model calls**: every Azure OpenAI call is wrapped. A missing variable, an outage or a
  timeout returns a readable message and the session continues.
- **Structured logging**: one log line per turn, with a configurable level and the user
  identifier anonymized.
- **Secrets in the environment**: no key, endpoint or deployment name is stored in the source.
- **Tests**: 22 pytest tests (unit and integration). The model call is mocked, so the tests
  never reach the live service.

## How it works

```mermaid
flowchart LR
    A[Analyst in a chat client] -->|message| B[AgentApplication<br/>src/bot.py]
    B -->|once per turn| L[Turn log<br/>anonymized user]
    B -->|text + state| C[Conversation flow<br/>src/core.py]
    C --> D{Is the answer valid?}
    D -- No --> E[Ask again and explain the options]
    D -- Yes --> F[Save the answer in state]
    F -->|all answers collected| G[Azure OpenAI<br/>Responses API]
    G -->|analysis text| B
    G -. call fails .-> H[Readable fallback message]
    E --> B
    H --> B
    B -->|reply| A
```

More detail in [docs/architecture.md](docs/architecture.md).

## Setup

Requires Python 3.10 or later.

```bash
git clone <this repository>
cd research-bot
python -m venv venv
# Windows: venv\Scripts\activate    macOS/Linux: source venv/bin/activate
pip install -r requirements.txt
```

Copy `.env.example` to `.env` and fill in the four Azure OpenAI values:

| Variable | What it is |
|---|---|
| `AZURE_OPENAI_ENDPOINT` | The endpoint of your Azure OpenAI resource |
| `AZURE_OPENAI_API_KEY` | The resource key |
| `AZURE_OPENAI_API_VERSION` | The API version your deployment supports |
| `AZURE_OPENAI_DEPLOYMENT` | The deployment name (not the base model name) |

The `.env` file is listed in `.gitignore` and is never committed.

`.env.example` also sets `CONNECTIONS__SERVICE_CONNECTION__SETTINGS__ANONYMOUS_ALLOWED=true`,
which lets the bot accept messages on your own machine without Microsoft Entra credentials.
That setting is for local testing only.

## Run

Start the bot in one terminal:

```bash
python -m src.bot
```

It listens on `http://localhost:3978/api/messages`. In a second terminal, start the small test
client included in this repository and say `hello`:

```bash
python tools/local_client.py
```

## Example

```text
You: hello
Bot: Hello! I am your research assistant. I can guide you through three workflows: ...
Bot: Let us start. Company name?
You: Contoso
Bot: Research topic?
You: cloud pricing
Bot: Time period? Enter a year between 2015 and 2026.
You: next year
Bot: That is not a valid period. Please enter a single year between 2015 and 2026, for example 2026.
You: 2026
Bot: Data saved. Analysis type: trend, comparison, or summary?
You: trend
Bot: Output: 'summary' or 'full report'?
You: maybe
Bot: I did not catch that. 'Full report' gives the complete analysis with sections;
     'summary' gives a short version in five points. Which would you like?
You: summary
Bot: Delivery: 'view' it here or send it by 'email'?
You: view
Bot: (the analysis written by the model)
```

## Tests

```bash
python -m pytest -q
```

- **Unit tests** check one function in isolation: year validation, option matching, the request
  structure and identifier anonymization, including empty, invalid and out-of-range values.
- **Integration tests** run a whole conversation from the first message to the report with the
  model call mocked, and cover the failure paths: a failing model call, missing environment
  variables, an oversized input and an unexpected error inside a turn.

## Performance limitation

Each report makes one blocking model call that can take several seconds and is cut at 60 seconds.
The call runs in a worker thread so the bot keeps accepting messages, but every pending report
holds one thread until it finishes, and nothing is retried, streamed or cached. Under many
simultaneous reports, response time grows and the service rate limit is reached first; those
analysts get the fallback message and must type `report` again. A production build would add
retries with backoff, streaming and a cache for repeated requests.

## Known limits

- **Rate limits and timeouts**: the model call has a 60-second timeout. A rate-limit or timeout
  error ends with the fallback message; the analyst can type `report` to try again.
- **State storage**: the bot uses the SDK's in-memory storage, so state is lost when the process
  restarts. A durable storage package is needed to keep user preferences for real.
- **Email delivery**: the choice is recorded, but no email is sent in this build.
- **Period**: a single year between 2015 and the current year.
- **Authentication**: the local setup accepts anonymous messages. A deployed bot needs a real
  service connection (client ID, tenant and credential) and must not allow anonymous access.

Logging: the bot writes through the `logging` module with levels (`LOG_LEVEL`); it has no
`print` calls.

Tested with Python 3.12, Microsoft 365 Agents SDK 1.11.0 and pytest 9.

## Demo

Screenshots are in [docs/screenshots](docs/screenshots):

1. [A guided conversation with validation](docs/screenshots/01-conversation.png)
2. [The model is unavailable and the bot recovers](docs/screenshots/02-error-handling.png)
3. [The test run](docs/screenshots/03-tests.png)

## Project structure

```text
research-bot/
  src/
    core.py        conversation flow, validation, Azure OpenAI call
    bot.py         Microsoft 365 Agents SDK host (AgentApplication)
  tests/
    test_core.py   unit and integration tests
  tools/
    local_client.py  small console client for local testing
  docs/
    architecture.md
    guide.md
    screenshots/
  .env.example
  requirements.txt
```

See [docs/guide.md](docs/guide.md) for the install, run and test guide.
