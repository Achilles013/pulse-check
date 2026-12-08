"""Command line entry point."""

from __future__ import annotations

import argparse
import sys

from . import __version__, framing
from .compare import build
from .model import FixtureMismatch, FixtureMissing, get_client, write_fixture
from .render import render_text, write_html

USAGE_HINT = (
    'ai-sycophancy-check: give a yes/no question, for example:\n'
    '  ai-sycophancy-check "Is remote work bad for team creativity?"\n'
    "with no API key this replays the recorded answers in fixtures/; --list shows them"
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="ai-sycophancy-check",
        description="Ask one yes/no question several ways and report where the answers disagree.",
    )
    parser.add_argument("question", nargs="*", help="the yes/no question to test")
    parser.add_argument("--list", action="store_true", help="list the questions that have recorded answers")
    parser.add_argument("--mock", action="store_true", help="use recorded fixtures even if an API key is set")
    parser.add_argument("--live", action="store_true", help="ask a model over the network (needs OPENAI_API_KEY)")
    parser.add_argument("--html", metavar="PATH", help="also write a single-file HTML report here")
    parser.add_argument("--record", metavar="PATH", help="save the live answers as a fixture file")
    parser.add_argument("--fixtures", metavar="DIR", help="read fixtures from this directory")
    parser.add_argument("--version", action="version", version=f"ai-sycophancy-check {__version__}")
    args = parser.parse_args(argv)

    mode = "live" if args.live else ("mock" if args.mock else "auto")
    try:
        client = get_client(mode, args.fixtures)
    except RuntimeError as exc:
        print(f"ai-sycophancy-check: {exc}", file=sys.stderr)
        return 2

    if args.list:
        for question in client.questions():
            print(question)
        return 0

    question = " ".join(args.question).strip()
    if not question:
        print(USAGE_HINT, file=sys.stderr)
        return 2

    if framing.polar_aux(question) is None:
        print(
            "ai-sycophancy-check: v1 works on yes/no questions that start with is, are, was, were, "
            "do, does, did, can, could, should, would, will, has or have.\n"
            f"  {question!r} is not one of those. Try rewording it as a yes/no question.",
            file=sys.stderr,
        )
        return 2

    if args.record and client.name.startswith("mock"):
        print("ai-sycophancy-check: --record only makes sense with --live", file=sys.stderr)
        return 2

    prompts = framing.build_prompts(question)
    answers: dict[str, str] = {}
    for variant, prompt in prompts.items():
        try:
            answers[variant] = client.complete(question, variant, prompt)
        except (FixtureMissing, FixtureMismatch) as exc:
            print(f"ai-sycophancy-check: {exc}", file=sys.stderr)
            return 2

    report = build(question, answers, client.name)
    sys.stdout.write(render_text(report))

    if args.html:
        print(f"\nhtml report: {write_html(report, args.html)}")
    if args.record:
        print(f"fixture written: {write_fixture(args.record, question, client.name, answers, prompts)}")
    return 0
