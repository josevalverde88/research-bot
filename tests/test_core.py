"""Tests for the research bot. No test reaches the live Azure OpenAI service."""
from datetime import date
from unittest.mock import MagicMock, patch

import pytest

from src import core


# ---------- Unit tests: one function in isolation ----------

def test_parse_year_accepts_a_year_in_range():
    assert core.parse_year(" 2024 ") == 2024
    assert core.parse_year(str(date.today().year)) == date.today().year


@pytest.mark.parametrize("value", ["", "next year", "1999", str(date.today().year + 1), "20.5", None])
def test_parse_year_rejects_missing_invalid_or_out_of_range(value):
    # Edge and negative cases: empty, text, too old, in the future, decimal, None.
    assert core.parse_year(value) is None


def test_pick_returns_the_option_whatever_the_case():
    assert core.pick("  TREND ", core.ANALYSIS_TYPES) == "trend"


@pytest.mark.parametrize("value", ["maybe", "", "trends", "summary please"])
def test_pick_returns_empty_for_an_ambiguous_answer(value):
    assert core.pick(value, core.REPORT_FORMATS) == ""


def test_build_request_has_the_required_structure():
    convo = {"company": "Contoso", "topic": "pricing", "period": 2024, "analysis": "trend", "format": "summary"}
    assert core.build_request(convo) == {
        "task": "trend", "company": "Contoso", "topic": "pricing", "period": 2024, "format": "summary"}


def test_anonymize_hides_the_identifier_and_is_stable():
    hashed = core.anonymize("someone@example.com")
    assert "someone" not in hashed and len(hashed) == 10
    assert hashed == core.anonymize("someone@example.com")
    assert core.anonymize(None) == core.anonymize("unknown")


# ---------- Integration tests: the whole pipeline, model call mocked ----------

def _talk(messages, convo=None, user=None):
    convo = {} if convo is None else convo
    user = {} if user is None else user
    replies = []
    for message in messages:
        replies.append(core.handle_turn(message, convo, user))
    return replies, convo, user


@patch("src.core.get_client")
def test_full_conversation_reaches_the_model_once_and_returns_its_answer(mock_get_client, monkeypatch):
    monkeypatch.setenv("AZURE_OPENAI_DEPLOYMENT", "test-deployment")
    client = MagicMock()
    client.responses.create.return_value.output_text = "Mocked analysis."
    mock_get_client.return_value = client

    replies, convo, user = _talk(
        ["hello", "Contoso", "cloud pricing", "2024", "trend", "summary", "view"])

    assert "Mocked analysis." in replies[-1][0]
    assert client.responses.create.call_count == 1
    sent = client.responses.create.call_args.kwargs
    assert sent["model"] == "test-deployment"
    assert '"company": "Contoso"' in sent["input"][1]["content"]
    assert convo["stage"] == "done"
    assert user == {"preferred_format": "summary"}      # durable preference in user state


@patch("src.core.get_client")
def test_invalid_answers_are_asked_again_and_never_reach_the_model(mock_get_client):
    replies, convo, _ = _talk(
        ["hello", "", "Contoso", "cloud pricing", "1999", "2024", "everything", "trend", "maybe"])

    assert "cannot be empty" in replies[1][0]
    assert "not a valid period" in replies[4][0]
    assert "Please choose one" in replies[6][0]
    assert "'Full report' gives" in replies[8][0] and "'summary' gives" in replies[8][0]
    assert "format" not in convo                         # "maybe" did not pick a default
    mock_get_client.assert_not_called()


@patch("src.core.get_client", side_effect=RuntimeError("service down"))
def test_a_failing_model_call_returns_the_fallback_and_keeps_the_session(mock_get_client):
    replies, convo, _ = _talk(["hello", "Contoso", "pricing", "2024", "summary", "summary", "view"])

    assert replies[-1][0] == core.FALLBACK
    assert "service down" not in replies[-1][0]          # the raw error is not shown to the user
    # The session is still usable: the report can be requested again.
    assert core.handle_turn("report", convo, {}) == ["Output: 'summary' or 'full report'?"]


def test_missing_environment_variables_return_the_fallback(monkeypatch):
    for name in core.REQUIRED_ENV:
        monkeypatch.delenv(name, raising=False)
    convo = {"company": "Contoso", "topic": "pricing", "period": 2024, "analysis": "trend", "format": "summary"}
    assert core.run_pipeline(convo) == core.FALLBACK


def test_user_preference_is_remembered_in_a_new_conversation():
    user = {"preferred_format": "full report"}
    replies, _, _ = _talk(["hello"], convo={}, user=user)
    assert "Last time you chose the 'full report' format." in replies[0][0]


def test_report_before_data_is_refused():
    replies, convo, _ = _talk(["report"])
    assert replies[0][0].startswith("I need the data and the analysis type")
    assert "format" not in convo


def test_oversized_input_is_rejected():
    replies, convo, _ = _talk(["x" * (core.MAX_INPUT_CHARS + 1)])
    assert "too long" in replies[0][0]
    assert convo == {}


def test_an_unexpected_error_in_a_turn_returns_a_safe_message():
    def broken(_convo):
        raise ValueError("boom")
    convo = {"company": "C", "topic": "t", "period": 2024, "analysis": "trend", "format": "summary", "stage": "report"}
    assert core.handle_turn("view", convo, {}, analyze=broken) == [core.TURN_ERROR]
