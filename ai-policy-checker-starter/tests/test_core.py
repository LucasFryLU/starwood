"""Tests for the deterministic parts. No LLM, no API key, runs in a second."""
from policy_checker import checker
from policy_checker.checker import CLAUSES, REPLACED_BY, ADDED_TO, POLICY_ISSUES, TOOLS
from policy_checker.lookups import find_tools


def test_clauses_are_parsed():
    assert "AUP-3.2" in CLAUSES and "MAP-3.4" in CLAUSES and "DC-6" in CLAUSES
    assert CLAUSES["ADD-2"].source == "addendum.md"
    # A bullet list stays part of its clause.
    assert "board meeting" in CLAUSES["MAP-3.4"].text


def test_addendum_overrides():
    assert REPLACED_BY["MAP-3.2"] == "ADD-2"
    assert REPLACED_BY["AUP-4.3"] == "ADD-3"
    assert ADDED_TO["ADD-5"] == "AUP-3.2"


def test_dangling_reference_is_flagged():
    # ADD-6 replaces AUP-7.1, which does not exist.
    assert any("AUP-7.1" in issue for issue in POLICY_ISSUES)


def test_alias_lookup():
    tools, _ = find_tools("Is Yak OK for a press release?", TOOLS)
    assert [t.name for t in tools] == ["Yakbot"]


def test_alias_is_not_matched_inside_a_word():
    tools, _ = find_tools("Can I use MeetScribe?", TOOLS)
    assert [t.name for t in tools] == ["MeetScribe"]


def test_ambiguous_alias():
    _, ambiguous = find_tools("Can I use Scribe in a stand-up?", TOOLS)
    assert ambiguous["scribe"] == ["MeetScribe", "QuickScribe"]


def test_csv_casing_is_normalised():
    sheetsage = next(t for t in TOOLS if t.name == "SheetSage")
    assert (sheetsage.status, sheetsage.max_data_class) == ("approved", "Internal")


def test_missing_data_class_is_flagged():
    doculens = next(t for t in TOOLS if t.name == "DocuLens")
    assert doculens.issues


class FakeLLM:
    """Returns a fixed answer so we can test what the code does with it."""

    def __init__(self, raw):
        self.raw = raw

    def complete_json(self, system, user, schema):
        return self.raw


def test_validation_fixes_llm_mistakes():
    raw = {
        "verdict": "not_allowed",
        "cited_clauses": ["MAP-3.2", "XYZ-9", "MAP-3.2"],
        "explanation": "...",
        "escalate_to": "legal",
    }
    answer = checker.check("q", llm=FakeLLM(raw), log=False)
    assert [c["id"] for c in answer.citations] == ["ADD-2"]  # replaced, fake dropped, deduped
    assert answer.escalated_to is None  # only unclear answers escalate
    assert answer.citations[0]["text"].startswith("Replaces MAP-3.2")


def test_unclear_is_always_escalated():
    raw = {"verdict": "unclear", "cited_clauses": [], "explanation": "...", "escalate_to": "none"}
    answer = checker.check("q", llm=FakeLLM(raw), log=False)
    assert answer.escalated_to["topic"] == "general"
    assert answer.escalated_to["contact"] == "ai-governance@fernhollow.example"


def test_out_of_scope_cites_nothing():
    raw = {"verdict": "out_of_scope", "cited_clauses": ["AUP-1.3"], "explanation": "...", "escalate_to": "none"}
    answer = checker.check("q", llm=FakeLLM(raw), log=False)
    assert answer.citations == [] and answer.escalated_to is None


def test_prompt_contains_lookup_facts():
    message = checker.build_user_message("Can I use NB to record a call?")
    assert "NoteBuddy" in message and "status=prohibited" in message
    assert "MAP-3.2 [REPLACED BY ADD-2]" in message
