"""Command line interface for the AI Policy Checker.

    python cli.py "Can I use Yak to reword a press release?"   # one question
    python cli.py                                              # interactive mode
    python cli.py --report                                     # summary for the policy team
"""
import argparse
import textwrap

from policy_checker import Answer, check
from policy_checker.logbook import report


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


def main() -> None:
    parser = argparse.ArgumentParser(description="Ask whether an AI use is allowed by policy.")
    parser.add_argument("question", nargs="?", help="your question; leave out for interactive mode")
    parser.add_argument("--report", action="store_true", help="summarise unclear and escalated questions")
    args = parser.parse_args()

    if args.report:
        print(report())
    elif args.question:
        print(format_answer(check(args.question)))
    else:
        print("AI Policy Checker. Type a question, or press Enter on an empty line to quit.")
        while question := input("\n> ").strip():
            print(format_answer(check(question)))


if __name__ == "__main__":
    main()
