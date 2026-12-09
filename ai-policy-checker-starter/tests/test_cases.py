"""Run the example cases and my own cases against the real checker (calls the LLM).

    pytest tests/test_cases.py -v

Skipped when no API key is set, and a case is skipped (not failed) when the
provider is down or rate limiting.
Each case checks verdict, citations and escalation owner directly in code.
"""
import os
from pathlib import Path

import pytest
import yaml
from dotenv import load_dotenv

from policy_checker import check  # checker.py: the real checker, which calls the real LLM
from policy_checker.llm import LLMUnavailable  # llm.py: raised on an outage, so the case is skipped

TESTS_DIR = Path(__file__).parent
CASES = [
    case
    for file in ["example_cases.yaml", "my_cases.yaml"]
    for case in yaml.safe_load((TESTS_DIR / file).read_text(encoding="utf-8"))
]

load_dotenv()
KEY_NAME = {"gemini": "GEMINI_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}[os.getenv("LLM_PROVIDER", "gemini")]
needs_key = pytest.mark.skipif(not os.getenv(KEY_NAME), reason=f"set {KEY_NAME} in .env to run the LLM cases")


# Runs one YAML case through the real checker and compares the result with 'expect'.
# Checks the exact verdict, that every expected clause is cited, and the escalation topic.
@needs_key
@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_case(case):
    expect = case["expect"]
    try:
        answer = check(case["question"], log=False)  # check() from checker.py
    except LLMUnavailable as error:
        pytest.skip(f"LLM unavailable, not a wrong answer: {error}")
    cited = [c["id"] for c in answer.citations]
    escalated = answer.escalated_to["topic"] if answer.escalated_to else None

    assert answer.verdict == expect["verdict"], f"verdict {answer.verdict}: {answer.explanation}"
    missing = [c for c in expect["cites"] if c not in cited]
    assert not missing, f"missing citations {missing}; cited {cited}"
    assert escalated == expect["escalate_to"], f"escalated to {escalated}"
