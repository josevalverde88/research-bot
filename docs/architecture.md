# Architecture

## The two parts

| Part | File | What it does |
|---|---|---|
| Host | `src/bot.py` | Creates the `AgentApplication`, receives each activity, loads and saves state, logs the turn and sends the replies. |
| Core | `src/core.py` | Decides what to answer: validates the input, moves through the three workflows and calls Azure OpenAI. |

The core does not import the Agents SDK. That is deliberate: the conversation logic can be
tested on its own, quickly and without a running bot.

## One turn, step by step

```mermaid
sequenceDiagram
    participant U as Analyst
    participant A as AgentApplication (bot.py)
    participant C as Conversation flow (core.py)
    participant M as Azure OpenAI

    U->>A: message
    A->>A: before_turn: log the activity once, user anonymized
    A->>A: load conversation and user state
    A->>C: handle_turn(text, conversation, user)
    alt the answer is missing or not valid
        C-->>A: ask again, explaining the options
    else the answer is valid
        C->>C: save it and move to the next step
        opt all answers collected
            C->>M: structured request (company, topic, period, task, format)
            alt the call works
                M-->>C: analysis text
            else the call fails
                C-->>C: readable fallback message
            end
        end
        C-->>A: replies
    end
    A->>A: save state
    A-->>U: replies
```

## The three workflows

```mermaid
stateDiagram-v2
    [*] --> Data
    Data --> Data: empty answer or year out of range
    Data --> Analysis: company, topic and period saved
    Analysis --> Analysis: unknown option
    Analysis --> Report: trend, comparison or summary
    Report --> Report: ambiguous answer ("maybe")
    Report --> Done: format and delivery chosen, report generated
    Done --> Analysis: "analysis"
    Done --> Report: "report"
    Done --> Data: "restart"
```

## Where each piece of state lives

| Layer | Lives for | What is stored | Why there |
|---|---|---|---|
| User state | Across sessions | Preferred report format | The analyst should not choose it again every time. |
| Conversation state | This session | Company, topic, period, analysis type, current step | The analyst should not repeat the topic within a session. |
| Turn state | This exchange | The text just received | Only needed while the turn runs. |

## Error handling

- **Input**: `handle_turn` is wrapped. An unexpected error returns a safe message and the turn ends cleanly.
- **Model call**: `run_pipeline` is wrapped. Missing variables, outages, rate limits, timeouts and
  empty answers all end with the same readable fallback. The raw error is never shown to the analyst.
- **Host**: the application's error handler catches anything that escapes a handler.

## Performance limitation

One blocking model call per report, with a 60-second timeout and no retry, streaming or cache.
It runs in a worker thread (`asyncio.to_thread`), so each pending report holds one thread.
Throughput is bounded by the thread pool and by the service rate limit; past that, analysts
receive the fallback message.

## Logging

- Configured once, with a level taken from `LOG_LEVEL` and written to `bot.log`.
- One line per turn, written in the turn lifecycle (`before_turn`), not in each handler.
- The user identifier is replaced by a short one-way hash.
- For a failed model call the log records the error type, not its message, because the message can
  contain request details.

## Secrets

The four Azure OpenAI values are read from environment variables. `.env` is ignored by git, and
`.env.example` documents the names without any value.
