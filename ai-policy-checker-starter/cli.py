"""Command line interface for the AI Policy Checker.

    python cli.py "Can I use Yak to reword a press release?"   # one question
    python cli.py                                              # interactive mode
    python cli.py --report                                     # summary for the policy team
"""
import argparse
import sys
import textwrap
import time

from policy_checker import Answer, check
from policy_checker.llm import LLMUnavailable
from policy_checker.logbook import report


# Turns an Answer into readable text: verdict, explanation, quoted clauses.
# Adds the owner's name and contact when the question was escalated.
def format_answer(answer: Answer) -> str:
    lines = [f"\nVerdict: {answer.verdict.replace('_', ' ').upper()}", ""]
    lines.append(textwrap.fill(answer.explanation, width=88))
    if answer.citations:
        lines += ["", "Based on:"]
        for c in answer.citations:
            quote = textwrap.indent(textwrap.fill(f'"{c["text"]}"', width=82), "    ")
            lines += [f"  {c['id']} ({c['source']})", quote]
    if answer.escalated_to:
        o = answer.escalated_to
        lines += ["", f"Sent to {o['owner_name']} ({o['team']}, {o['contact']}) for a decision."]
    return "\n".join(lines) + "\n"


# Checks one question, timing it, and prints the answer.
# Any error (network, timeout, bad key) is printed as one line instead of a long traceback.
def ask(question: str) -> None:
    """Check one question and print the answer, or a short error."""
    print("Checking the policies...", flush=True)
    start = time.time()
    try:
        answer = check(question)
    except LLMUnavailable as error:  # overloaded, rate limited or timed out
        print(f"The AI service is busy or down right now ({time.time() - start:.0f}s). Try again in a minute.")
        print(f"Details: {error}")
        return
    except Exception as error:  # bad key, wrong model name...
        print(f"Error after {time.time() - start:.0f}s: {type(error).__name__}: {error}")
        return
    print(format_answer(answer) + f"({time.time() - start:.1f}s)")


# Reads the command line: --report prints the report, a question is answered once,
# and with no arguments it loops asking for questions until an empty line.
def main() -> None:
    # Git Bash on Windows buffers output, so print each line as soon as it is written.
    sys.stdout.reconfigure(line_buffering=True)
    parser = argparse.ArgumentParser(description="Ask whether an AI use is allowed by policy.")
    parser.add_argument("question", nargs="?", help="your question; leave out for interactive mode")
    parser.add_argument("--report", action="store_true", help="summarise unclear and escalated questions")
    args = parser.parse_args()

    if args.report:
        print(report())
    elif args.question:
        ask(args.question)
    else:
        print("AI Policy Checker. Type a question, or press Enter on an empty line to quit.")
        while question := input("\n> ").strip():
            ask(question)


if __name__ == "__main__":
    main()
