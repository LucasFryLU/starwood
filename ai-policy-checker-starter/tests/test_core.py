"""Tests for the deterministic parts. No LLM, no API key, runs in a second."""
from policy_checker import checker  # checker.py: check(), lookup_text(), build_user_message() ...
from policy_checker.checker import CLAUSES, REPLACED_BY, ADDED_TO, POLICY_ISSUES, TOOLS  # data read once in checker.py
from policy_checker.lookups import find_misspelled_tools, find_tools  # lookups.py: tool-name matching


# Checks the parser found clauses from every document and their source file.
# Also checks a bullet list is kept as part of its clause (MAP-3.4).
def test_clauses_are_parsed():
    assert "AUP-3.2" in CLAUSES and "MAP-3.4" in CLAUSES and "DC-6" in CLAUSES
    assert CLAUSES["ADD-2"].source == "addendum.md"
    # A bullet list stays part of its clause.
    assert "board meeting" in CLAUSES["MAP-3.4"].text


# Checks the 'Replaces' and 'Adds to' lines were read correctly
# for ADD-2, ADD-3 and ADD-5.
def test_addendum_overrides():
    assert REPLACED_BY["MAP-3.2"] == "ADD-2"
    assert REPLACED_BY["AUP-4.3"] == "ADD-3"
    assert ADDED_TO["ADD-5"] == "AUP-3.2"


# Checks the checker notices ADD-6 replaces AUP-7.1,
# a clause that does not exist.
def test_dangling_reference_is_flagged():
    # ADD-6 replaces AUP-7.1, which does not exist.
    assert any("AUP-7.1" in issue for issue in POLICY_ISSUES)


# Checks an alias ('Yak') is matched to its official tool name
# (Yakbot) using the CSV.
def test_alias_lookup():
    tools, _ = find_tools("Is Yak OK for a press release?", TOOLS)
    assert [t.name for t in tools] == ["Yakbot"]


# Checks 'MeetScribe' does not also match the alias 'Scribe',
# thanks to the word boundaries in find_tools.
def test_alias_is_not_matched_inside_a_word():
    tools, _ = find_tools("Can I use MeetScribe?", TOOLS)
    assert [t.name for t in tools] == ["MeetScribe"]


# Checks 'Scribe' is reported as ambiguous because both
# MeetScribe and QuickScribe list it as an alias.
def test_ambiguous_alias():
    _, ambiguous = find_tools("Can I use Scribe in a stand-up?", TOOLS)
    assert ambiguous["scribe"] == ["MeetScribe", "QuickScribe"]


# Checks SheetSage's 'Approved' and 'internal' are normalised
# to 'approved' and 'Internal'.
def test_csv_casing_is_normalised():
    sheetsage = next(t for t in TOOLS if t.name == "SheetSage")
    assert (sheetsage.status, sheetsage.max_data_class) == ("approved", "Internal")


# Checks DocuLens is flagged because it is approved
# but has no max_data_class.
def test_missing_data_class_is_flagged():
    doculens = next(t for t in TOOLS if t.name == "DocuLens")
    assert doculens.issues


class FakeLLM:
    """Returns a fixed answer so we can test what the code does with it."""

    # Stores the fixed answer this fake LLM will return.
    # Lets the tests control exactly what the 'model' says.
    def __init__(self, raw):
        self.raw = raw

    # Ignores the prompt and returns the stored answer,
    # so no API key or network is needed.
    def complete_json(self, system, user, schema):
        return self.raw


# Feeds a bad LLM answer through check() and checks the code fixes it:
# replaced clause swapped, made-up clause dropped, duplicate removed, no escalation.
def test_validation_fixes_llm_mistakes():
    raw = {
        "verdict": "not_allowed",
        "cited_clauses": ["MAP-3.2", "XYZ-9", "MAP-3.2"],
        "explanation": "...",
        "escalate_to": "legal",
    }
    answer = checker.check("q", llm=FakeLLM(raw), log=False)  # check() from checker.py, with the fake model
    assert [c["id"] for c in answer.citations] == ["ADD-2"]  # replaced, fake dropped, deduped
    assert answer.escalated_to is None  # only unclear answers escalate
    assert answer.citations[0]["text"].startswith("Replaces MAP-3.2")


# Checks an unclear answer with no topic is still sent to an owner,
# falling back to the 'general' owner from owners.csv.
def test_unclear_is_always_escalated():
    raw = {"verdict": "unclear", "cited_clauses": [], "explanation": "...", "escalate_to": "none"}
    answer = checker.check("q", llm=FakeLLM(raw), log=False)  # check() from checker.py, with the fake model
    assert answer.escalated_to["topic"] == "general"
    assert answer.escalated_to["contact"] == "ai-governance@fernhollow.example"


# Checks out-of-scope answers have their citations removed
# and are not escalated.
def test_out_of_scope_cites_nothing():
    raw = {"verdict": "out_of_scope", "cited_clauses": ["AUP-1.3"], "explanation": "...", "escalate_to": "none"}
    answer = checker.check("q", llm=FakeLLM(raw), log=False)  # check() from checker.py, with the fake model
    assert answer.citations == [] and answer.escalated_to is None


# Checks the user message includes the CSV facts for an alias (NB),
# and the system prompt marks MAP-3.2 as replaced by ADD-2.
def test_prompt_contains_lookup_facts():
    message = checker.build_user_message("Can I use NB to record a call?")
    assert "NoteBuddy" in message and "status=prohibited" in message
    assert "MAP-3.2 [REPLACED BY ADD-2]" in checker.build_system_prompt()


# Checks a Gemini 504 on the main model makes the checker try the backup model,
# and that a bad request (400) is raised straight away instead of being retried.
def test_gemini_falls_back_on_outage():
    from google.genai import errors  # the google-genai SDK's error classes
    from policy_checker.llm import GeminiLLM  # llm.py: the Gemini provider under test

    gemini = object.__new__(GeminiLLM)  # skip __init__, so no API key is needed
    gemini.models = ["main", "backup"]
    calls = []

    def fake_ask(model, system, user, schema):
        calls.append(model)
        if model == "main":
            raise errors.ServerError(504, {"error": {"code": 504, "message": "Deadline expired", "status": "DEADLINE_EXCEEDED"}})
        return {"verdict": "allowed"}

    gemini._ask = fake_ask
    assert gemini.complete_json("s", "u", {}) == {"verdict": "allowed"}
    assert calls == ["main", "backup"]
    assert not GeminiLLM._is_outage(errors.ClientError(400, {"error": {"code": 400, "message": "bad key"}}))



# Checks a misspelled tool name is matched to the closest listed tool ('Doculense' -> DocuLens),
# also when split in two words, and that the lookup tells the LLM what was assumed.
def test_misspelled_tool_is_guessed():
    for question in ["Can I use Doculense on a contract?", "Can I use Docu Lense?"]:
        guesses = find_misspelled_tools(question, TOOLS, [])
        assert [tool.name for _, tool in guesses] == ["DocuLens"]
    text = checker.lookup_text("Can I use Doculense on a contract?")
    assert "assumed from 'Doculense'" in text and "max_data_class=NOT GIVEN" in text
    assert "names no tool" not in text


# Checks fuzzy matching leaves other words and unlisted tools alone (no false matches),
# and never guesses a name shared by two tools ('Scrib' could be MeetScribe or QuickScribe).
def test_fuzzy_match_avoids_false_matches():
    for question in [
        "Can I use ChatGPT for emails?",
        "Can I use Google Sheets for budgets?",
        "Can I share documents in meetings?",
        "Can I use Scrib in a stand-up?",
    ]:
        assert find_misspelled_tools(question, TOOLS, []) == [], question
    # An exact match is left to find_tools, not guessed again.
    tools, _ = find_tools("Can I use DocuLens?", TOOLS)
    assert find_misspelled_tools("Can I use DocuLens?", TOOLS, tools) == []
