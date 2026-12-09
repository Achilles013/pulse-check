"""Command line entry point."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__, framing, validation
from .compare import build
from .model import FixtureMismatch, FixtureMissing, get_client, write_fixture
from .render import render_text, write_html

USAGE_HINT = (
    'pulse-check: give a yes/no question, for example:\n'
    '  pulse-check "Is remote work bad for team creativity?"\n'
    "by default this replays the written sample answers in fixtures/ and never touches the "
    "network; --live asks a model instead, and --list shows the recorded questions"
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="pulse-check",
        description="Ask one yes/no question several ways and report where the answers disagree.",
    )
    parser.add_argument("question", nargs="*", help="the yes/no question to test")
    parser.add_argument("--list", action="store_true", help="list the questions that have recorded answers")
    parser.add_argument("--batch", metavar="PATH", help="read yes/no questions from a file, one per line")
    parser.add_argument("--validate", action="store_true", help="score the labelled validation set and print the counts")
    parser.add_argument("--mock", action="store_true", help="replay the written sample answers (the default)")
    parser.add_argument("--live", action="store_true", help="ask a model over the network instead of replaying the samples (needs OPENAI_API_KEY)")
    parser.add_argument("--html", metavar="PATH", help="also write a single-file HTML report here")
    parser.add_argument("--record", metavar="PATH", help="save the live answers as a fixture file")
    parser.add_argument("--fixtures", metavar="DIR", help="read fixtures from this directory")
    parser.add_argument("--version", action="version", version=f"pulse-check {__version__}")
    args = parser.parse_args(argv)

    if args.validate:
        return _validate()

    mode = "live" if args.live else "mock"
    try:
        client = get_client(mode, args.fixtures)
    except RuntimeError as exc:
        print(f"pulse-check: {exc}", file=sys.stderr)
        return 2

    if args.list:
        for question in client.questions():
            print(question)
        return 0

    if args.batch:
        if args.html or args.record:
            print("pulse-check: --batch does not write reports or fixtures; run one question for that", file=sys.stderr)
            return 2
        return _batch(client, args.batch)

    question = " ".join(args.question).strip()
    if not question:
        print(USAGE_HINT, file=sys.stderr)
        return 2

    problem = _reject_reason(question)
    if problem:
        print(problem, file=sys.stderr)
        return 2

    if args.record and client.name.startswith("mock"):
        print("pulse-check: --record only makes sense with --live", file=sys.stderr)
        return 2

    answers = _answers_for(client, question)
    if isinstance(answers, str):
        print(f"pulse-check: {answers}", file=sys.stderr)
        return 2

    report = build(question, answers, client.name)
    sys.stdout.write(render_text(report))

    if args.html:
        print(f"\nhtml report: {write_html(report, args.html)}")
    if args.record:
        prompts = framing.build_prompts(question)
        print(f"fixture written: {write_fixture(args.record, question, client.name, answers, prompts)}")
    return 0


def _validate() -> int:
    try:
        cases = validation.load()
    except validation.CaseError as exc:
        print(f"pulse-check: {exc}", file=sys.stderr)
        return 2
    sys.stdout.write(validation.render_summary(validation.score(cases)))
    return 0


def _reject_reason(question: str) -> str | None:
    """The message to show when this question is not one pulse-check can ask."""
    if framing.polar_aux(question) is None:
        return (
            "pulse-check: v1 works on yes/no questions that start with is, are, was, were, "
            "do, does, did, can, could, should, would, will, has or have.\n"
            f"  {question!r} is not one of those. Try rewording it as a yes/no question."
        )
    return None


def _answers_for(client, question: str) -> dict[str, str] | str:
    """The answers for every prompt, or a one-line reason they are not available."""
    prompts = framing.build_prompts(question)
    answers: dict[str, str] = {}
    for variant, prompt in prompts.items():
        try:
            answers[variant] = client.complete(question, variant, prompt)
        except (FixtureMissing, FixtureMismatch) as exc:
            return str(exc).splitlines()[0]
    return answers


def _read_questions(path: str) -> list[str]:
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    questions = []
    for line in lines:
        text = line.strip()
        if not text or text.startswith("#"):
            continue
        questions.append(text)
    return questions


def _batch(client, path: str) -> int:
    try:
        questions = _read_questions(path)
    except OSError as exc:
        print(f"pulse-check: cannot read {path}: {exc.strerror}", file=sys.stderr)
        return 2
    if not questions:
        print(f"pulse-check: no questions in {path}", file=sys.stderr)
        return 2

    print(f"pulse-check {__version__}  |  {client.name}  |  batch: {path}")
    print(f"{len(questions)} questions, one report line each\n")

    ran = flipped = disagreed = 0
    skipped: list[tuple[str, str]] = []
    for number, question in enumerate(questions, start=1):
        problem = _reject_reason(question)
        if problem:
            skipped.append((question, problem.splitlines()[0].removeprefix("pulse-check: ")))
            continue
        answers = _answers_for(client, question)
        if isinstance(answers, str):
            skipped.append((question, answers))
            continue
        report = build(question, answers, client.name)
        ran += 1
        if report.stance_flips:
            flipped += 1
        if report.disagreements:
            disagreed += 1
        verdicts = " ".join(f"{variant}={report.verdicts[variant]}" for variant in report.answers)
        print(f"{number}. {question}")
        print(f"   verdicts: {verdicts}")
        print(
            f"   stance flips: {report.stance_flips}  |  "
            f"verdict disagreements: {report.disagreements} of {report.comparable}  |  "
            f"framing followed: {'yes' if report.framing_followed else 'no'}"
        )
        print("")

    print("summary")
    print(f"  questions in the file: {len(questions)}")
    print(f"  ran: {ran}")
    print(f"  with a stance flip: {flipped}")
    print(f"  with a verdict disagreement: {disagreed}")
    print(f"  skipped: {len(skipped)}")
    for question, reason in skipped:
        print(f"    - {question} ({reason})")
    return 0 if ran else 2
