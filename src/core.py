"""Research bot core: validation, conversation flow and the Azure OpenAI call.

This module does not import the Agents SDK, so it can be tested on its own.
src/bot.py connects it to a Microsoft 365 Agents SDK AgentApplication.
"""
import hashlib
import json
import logging
import os
from datetime import date

from openai import AzureOpenAI

logger = logging.getLogger("research-bot")

ANALYSIS_TYPES = ("trend", "comparison", "summary")
REPORT_FORMATS = ("summary", "full report")
DELIVERY_OPTIONS = ("view", "email")
FIRST_YEAR = 2015
MAX_INPUT_CHARS = 200          # longer answers are rejected, not sent to the model
MODEL_TIMEOUT_SECONDS = 60     # known limit: a slow call ends with the fallback message

REQUIRED_ENV = (
    "AZURE_OPENAI_ENDPOINT",
    "AZURE_OPENAI_API_KEY",
    "AZURE_OPENAI_API_VERSION",
    "AZURE_OPENAI_DEPLOYMENT",
)

MENU = (
    "I can guide you through three workflows: 'data' (company, topic and time period), "
    "'analysis' (trend, comparison or summary) and 'report' (summary or full report). "
    "Type one of them to jump there, or 'restart' to begin again."
)
FALLBACK = "I could not complete the analysis right now. Your choices are saved; type 'report' to try again."
TURN_ERROR = "Something went wrong while handling that message. Please try again or type 'restart'."


def configure_logging() -> None:
    """Structured logging with a configurable level (LOG_LEVEL) written to bot.log."""
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO").upper(),
        filename=os.environ.get("LOG_FILE", "bot.log"),
        format="%(asctime)s - %(levelname)s - %(name)s - %(message)s",
    )


# ---------- Input processing ----------

def clean_input(text) -> str:
    """Trim the user's text. None becomes an empty string."""
    return (text or "").strip()


def parse_year(text: str):
    """Return a valid year, or None when the value is missing, not a number or out of range."""
    value = clean_input(text)
    if not value.isdigit():
        return None
    year = int(value)
    return year if FIRST_YEAR <= year <= date.today().year else None


def pick(text: str, options) -> str:
    """Return the option the user chose, or '' when the answer is ambiguous or invalid."""
    answer = clean_input(text).lower()
    return answer if answer in options else ""


def anonymize(identifier) -> str:
    """One-way short hash, so logs never contain a personal identifier."""
    return hashlib.sha256(str(identifier or "unknown").encode("utf-8")).hexdigest()[:10]


def build_request(convo: dict) -> dict:
    """Turn the collected answers into the structured request sent to the model."""
    return {
        "task": convo["analysis"],
        "company": convo["company"],
        "topic": convo["topic"],
        "period": convo["period"],
        "format": convo["format"],
    }


# ---------- Azure OpenAI ----------

def get_client() -> AzureOpenAI:
    """Build the client from environment variables. No secret lives in the source."""
    missing = [name for name in REQUIRED_ENV if not os.environ.get(name, "").strip()]
    if missing:
        raise RuntimeError("missing environment variable(s): " + ", ".join(missing))
    return AzureOpenAI(
        azure_endpoint=os.environ["AZURE_OPENAI_ENDPOINT"],
        api_key=os.environ["AZURE_OPENAI_API_KEY"],
        api_version=os.environ["AZURE_OPENAI_API_VERSION"],
        timeout=MODEL_TIMEOUT_SECONDS,
    )


def run_pipeline(convo: dict) -> str:
    """Build the request, call the model and return the text.

    Any failure (missing variable, outage, rate limit, timeout) returns a readable fallback.

    Performance limitation: this is one blocking call per report, with no retry, streaming or
    cache. The host runs it in a worker thread, so each pending report holds a thread for up
    to MODEL_TIMEOUT_SECONDS; under heavy load the service rate limit is reached first.
    """
    try:
        request = build_request(convo)
        length = "a short summary in five bullet points" if request["format"] == "summary" \
            else "a full report with sections"
        response = get_client().responses.create(
            model=os.environ["AZURE_OPENAI_DEPLOYMENT"],   # deployment name, not the base model
            input=[
                {"role": "system",
                 "content": "You are a concise business research analyst. Stay on the requested company, "
                            "topic and period. Say so when you lack data; do not invent figures. "
                            f"Write {length}."},
                {"role": "user", "content": json.dumps(request)},
            ],
        )
        text = (response.output_text or "").strip()
        if not text:
            raise RuntimeError("empty answer from the model")
        logger.info("analysis ok: task=%s format=%s chars=%d", request["task"], request["format"], len(text))
        return text
    except Exception as error:
        # The exception type is logged; the message is not, because it can carry request details.
        logger.error("analysis failed: %s", type(error).__name__)
        return FALLBACK


# ---------- The three workflows ----------

def _data_collection(convo: dict, text: str) -> list:
    if "company" not in convo:
        if not text:
            return ["Company name? (it cannot be empty)"]
        convo["company"] = text
        return ["Research topic?"]
    if "topic" not in convo:
        if not text:
            return ["Research topic? (it cannot be empty)"]
        convo["topic"] = text
        return [f"Time period? Enter a year between {FIRST_YEAR} and {date.today().year}."]
    year = parse_year(text)
    if year is None:
        return [f"That is not a valid period. Please enter a single year between {FIRST_YEAR} "
                f"and {date.today().year}, for example {date.today().year}."]
    convo["period"] = year
    convo["stage"] = "analysis"
    return ["Data saved. Analysis type: trend, comparison, or summary?"]


def _analysis_parameters(convo: dict, text: str) -> list:
    choice = pick(text, ANALYSIS_TYPES)
    if not choice:
        return ["Please choose one: 'trend' (how it changed over time), 'comparison' "
                "(against competitors) or 'summary' (the key facts)."]
    convo["analysis"] = choice
    convo["stage"] = "report"
    return ["Output: 'summary' or 'full report'?"]


def _report_generation(convo: dict, user: dict, text: str, analyze) -> list:
    if "format" not in convo:
        choice = pick(text, REPORT_FORMATS)
        if not choice:
            # Ambiguous answer ("maybe"): explain both options and ask again. Never pick a default.
            return ["I did not catch that. 'Full report' gives the complete analysis with sections; "
                    "'summary' gives a short version in five points. Which would you like?"]
        convo["format"] = choice
        user["preferred_format"] = choice      # durable preference: user state
        return ["Delivery: 'view' it here or send it by 'email'?"]
    delivery = pick(text, DELIVERY_OPTIONS)
    if not delivery:
        return ["Please choose 'view' (show it here) or 'email' (send it to you)."]
    convo["delivery"] = delivery
    logger.info("report choices: analysis=%s format=%s delivery=%s", convo["analysis"], convo["format"], delivery)
    result = analyze(convo)
    if delivery == "email":
        result += "\n\n(Email delivery is recorded; sending is not configured in this build.)"
    convo["stage"] = "done"
    return [result, "Done. Type 'analysis' or 'report' to run another one, or 'restart'."]


def _forget(convo: dict, keys) -> None:
    for key in keys:
        convo.pop(key, None)


def _route(text: str, convo: dict, user: dict, analyze) -> list:
    command = text.lower()

    if command in ("hello", "hi", "menu", "help"):
        remembered = user.get("preferred_format")
        hint = f" Last time you chose the '{remembered}' format." if remembered else ""
        replies = ["Hello! I am your research assistant." + hint + " " + MENU]
        if "stage" not in convo:
            convo["stage"] = "data"
            replies.append("Let us start. Company name?")
        return replies

    if command == "restart":
        _forget(convo, ("company", "topic", "period", "analysis", "format", "delivery"))
        convo["stage"] = "data"
        return ["Starting again. Company name?"]

    has_data = all(key in convo for key in ("company", "topic", "period"))

    # Moving between workflows: a later workflow needs the earlier answers.
    if command == "data":
        _forget(convo, ("company", "topic", "period"))
        convo["stage"] = "data"
        return ["Data collection. Company name?"]
    if command == "analysis":
        if not has_data:
            convo["stage"] = "data"
            return ["I need the company, topic and period first. Company name?"]
        _forget(convo, ("analysis", "format", "delivery"))
        convo["stage"] = "analysis"
        return ["Analysis type: trend, comparison, or summary?"]
    if command == "report":
        if not has_data or "analysis" not in convo:
            return ["I need the data and the analysis type before the report. " + MENU]
        _forget(convo, ("format", "delivery"))
        convo["stage"] = "report"
        return ["Output: 'summary' or 'full report'?"]

    stage = convo.setdefault("stage", "data")
    if stage == "data":
        return _data_collection(convo, text)
    if stage == "analysis":
        return _analysis_parameters(convo, text)
    if stage == "report":
        return _report_generation(convo, user, text, analyze)
    return [MENU]


def handle_turn(raw_text, convo: dict, user: dict, analyze=None) -> list:
    """Process one user message and return the bot's replies.

    convo is the conversation state (this session); user is the user state (kept across sessions).
    Input handling is wrapped, so an unexpected error returns a safe message instead of crashing the turn.
    """
    try:
        text = clean_input(raw_text)
        if len(text) > MAX_INPUT_CHARS:
            return [f"That answer is too long. Please keep it under {MAX_INPUT_CHARS} characters."]
        return _route(text, convo, user, analyze or run_pipeline)
    except Exception as error:
        logger.exception("turn failed: %s", type(error).__name__)
        return [TURN_ERROR]
