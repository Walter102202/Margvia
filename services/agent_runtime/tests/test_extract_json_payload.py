"""``extract_json_payload`` finds the answer object in whatever a reasoning model wrapped it in.

Reasoning models reached through LiteLLM merge their thinking into the text
before the JSON answer, and that thinking may itself quote a JSON fragment — a
draft, a field being weighed. The answer is the LAST top-level object; schema
validation downstream remains the only correctness gate.
"""

import json

import pytest
from margvia_agents.graph import extract_json_payload

ANSWER = {"decision": "hold", "confidence": 0.8, "notes": {"why": "stock covers the horizon"}}


def test_a_plain_object_is_returned_as_is() -> None:
    assert extract_json_payload(json.dumps(ANSWER)) == ANSWER


def test_a_fenced_block_is_unwrapped() -> None:
    assert extract_json_payload("```json\n" + json.dumps(ANSWER) + "\n```") == ANSWER


def test_prose_before_and_after_the_object_is_ignored() -> None:
    text = "Let me think this through.\n" + json.dumps(ANSWER) + "\nThat is my answer."
    assert extract_json_payload(text) == ANSWER


def test_the_last_object_is_the_answer_not_a_fragment_the_reasoning_quoted() -> None:
    text = (
        'At first I leaned towards {"decision": "act", "confidence": 0.4}, but the\n'
        "margin floor rules it out. Final answer:\n" + json.dumps(ANSWER)
    )
    assert extract_json_payload(text) == ANSWER


def test_a_nested_object_is_never_mistaken_for_the_answer() -> None:
    # The scan resumes AFTER each decoded object, so the {"why": ...} inside the
    # answer is not visited as a candidate of its own.
    text = "Reasoning first.\n" + json.dumps(ANSWER)
    assert extract_json_payload(text) == ANSWER


def test_a_brace_fragment_after_the_answer_does_not_displace_it() -> None:
    text = json.dumps(ANSWER) + "\n(see {notes} above)"
    assert extract_json_payload(text) == ANSWER


def test_valid_json_that_is_not_an_object_is_refused() -> None:
    with pytest.raises(ValueError, match="not an object"):
        extract_json_payload("[1, 2, 3]")


def test_text_without_an_object_raises_the_decode_error() -> None:
    with pytest.raises(json.JSONDecodeError):
        extract_json_payload("no answer here {oops")
