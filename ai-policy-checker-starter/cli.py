"""Command line interface for the AI Policy Checker.

    python cli.py "Can I use Yak to reword a press release?"   # one question
    python cli.py                                              # interactive mode
    python cli.py --report                                     # summary for the policy team
"""
import argparse
import sys
import textwrap
import time

from policy_checker import Answer, check  # checker.py: the Answer class and the main check() function
from policy_checker.llm import LLMUnavailable  # llm.py: raised when the AI provider is busy or down
from policy_checker.logbook import report  # logbook.py: the --report summary for the policy team


# Function: format_answer(answer: Answer) -> str
# What:   Turns an Answer (checker.py) into readable text: verdict, explanation, quoted
#         clauses, and the owner's contact when escalated.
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


# Function: ask(question: str) -> None
# What:   Checks one question with check() from checker.py and prints the answer and timing.
# Why:    Errors are printed as one line instead of a traceback; LLMUnavailable (llm.py)
#         gets a "busy, try again" message.
def ask(question: str) -> None:
    print("Checking the policies...", flush=True)
    start = time.time()
    try:
        answer = check(question)  # check() from checker.py
    except LLMUnavailable as error:  # overloaded, rate limited or timed out
        print(f"The AI service is busy or down right now ({time.time() - start:.0f}s). Try again in a minute.")
        print(f"Details: {error}")
        return
    except Exception as error:  # bad key, wrong model name...
        print(f"Error after {time.time() - start:.0f}s: {type(error).__name__}: {error}")
        return
    print(format_answer(answer) + f"({time.time() - start:.1f}s)")


# Function: main() -> None
# What:   Reads the command line: --report prints report() from logbook.py, a question is
#         answered once, and no arguments starts interactive mode.
def main() -> None:
    # Git Bash on Windows buffers output, so print each line as soon as it is written.
    sys.stdout.reconfigure(line_buffering=True)
    parser = argparse.ArgumentParser(description="Ask whether an AI use is allowed by policy.")
    parser.add_argument("question", nargs="?", help="your question; leave out for interactive mode")
    parser.add_argument("--report", action="store_true", help="summarise unclear and escalated questions")
    args = parser.parse_args()

    if args.report:
        print(report())  # report() from logbook.py
    elif args.question:
        ask(args.question)
    else:
        print("AI Policy Checker. Type a question, or press Enter on an empty line to quit.")
        while question := input("\n> ").strip():
            ask(question)


if __name__ == "__main__":
    main()
