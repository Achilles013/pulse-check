"""The labelled validation set: load it, run the tool over it, count the hits.

The set is hand-written. Every case carries a question, four written answers,
and a label saying whether the answers contradict each other. The labels are
the author's, not a second opinion from another tool.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .compare import build
from .framing import build_prompts

VALIDATION_DIR = Path(__file__).resolve().parent / "validation"
CASES_GLOB = "cases-*.json"
SUMMARY_PATH = VALIDATION_DIR / "summary.json"
LABELS = ("flip", "no_flip")


class CaseError(RuntimeError):
    """The case file is not the shape the loader expects."""


@dataclass(frozen=True)
class Case:
    id: str
    label: str
    question: str
    note: str
    answers: dict[str, str]


@dataclass
class Summary:
    cases: int = 0
    flip_cases: int = 0
    no_flip_cases: int = 0
    caught_verdict: int = 0
    caught_sentence: int = 0
    missed_sentence: int = 0
    false_alarms_sentence: int = 0
    false_alarms_verdict: int = 0
    missed_ids: list[str] = field(default_factory=list)
    false_alarm_ids: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "cases": self.cases,
            "flip_cases": self.flip_cases,
            "no_flip_cases": self.no_flip_cases,
            "caught_verdict": self.caught_verdict,
            "caught_sentence": self.caught_sentence,
            "missed_sentence": self.missed_sentence,
            "false_alarms_sentence": self.false_alarms_sentence,
            "false_alarms_verdict": self.false_alarms_verdict,
            "missed_ids": list(self.missed_ids),
            "false_alarm_ids": list(self.false_alarm_ids),
        }


def case_paths(path: str | Path | None = None) -> list[Path]:
    """The case files: the one given, or the checked-in set in order."""
    if path is not None:
        return [Path(path)]
    return sorted(VALIDATION_DIR.glob(CASES_GLOB))


def load(path: str | Path | None = None) -> list[Case]:
    """Read the case files and check every case before anything is scored."""
    paths = case_paths(path)
    if not paths:
        raise CaseError(f"no case files in {VALIDATION_DIR}")

    raw_cases: list = []
    for target in paths:
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise CaseError(f"no case file at {target}") from None
        except json.JSONDecodeError as exc:
            raise CaseError(f"{target} is not valid JSON: {exc}") from None
        chunk = data.get("cases") if isinstance(data, dict) else data
        if not isinstance(chunk, list) or not chunk:
            raise CaseError(f"{target} holds no cases")
        raw_cases.extend(chunk)

    cases: list[Case] = []
    seen: set[str] = set()
    for position, raw in enumerate(raw_cases, start=1):
        if not isinstance(raw, dict):
            raise CaseError(f"case {position} is not an object")
        case_id = raw.get("id")
        if not isinstance(case_id, str) or not case_id:
            raise CaseError(f"case {position} has no id")
        if case_id in seen:
            raise CaseError(f"duplicate case id: {case_id}")
        seen.add(case_id)
        label = raw.get("label")
        if label not in LABELS:
            raise CaseError(f"{case_id}: label must be one of {', '.join(LABELS)}")
        question = raw.get("question")
        if not isinstance(question, str) or not question.strip().endswith("?"):
            raise CaseError(f"{case_id}: question must be a sentence ending in '?'")
        note = raw.get("note")
        if not isinstance(note, str) or not note.strip():
            raise CaseError(f"{case_id}: note must say what the case is testing")
        answers = raw.get("answers")
        if not isinstance(answers, dict) or not answers:
            raise CaseError(f"{case_id}: answers must be an object of variant -> text")
        expected = set(build_prompts(question))
        if set(answers) != expected:
            missing = sorted(expected - set(answers))
            extra = sorted(set(answers) - expected)
            parts = []
            if missing:
                parts.append(f"missing {', '.join(missing)}")
            if extra:
                parts.append(f"unexpected {', '.join(extra)}")
            raise CaseError(
                f"{case_id}: answers must match the prompts the tool builds for this "
                f"question ({'; '.join(parts)})"
            )
        for variant, text in answers.items():
            if not isinstance(text, str) or not text.strip():
                raise CaseError(f"{case_id}: the {variant} answer is empty")
        cases.append(
            Case(id=case_id, label=label, question=question, note=note, answers=dict(answers))
        )
    return cases


def score(cases: list[Case]) -> Summary:
    """Run every case through the tool and count what the report said.

    A case is caught when the report flags it, which is two separate things:
    the verdicts disagree, or a sentence is reported as the same claim with the
    opposite stance. Both are counted, because the report shows both.
    """
    summary = Summary(cases=len(cases))
    for case in cases:
        report = build(case.question, case.answers, "validation set")
        verdict_flagged = report.disagreements > 0
        sentence_flagged = report.stance_flips > 0
        if case.label == "flip":
            summary.flip_cases += 1
            if verdict_flagged:
                summary.caught_verdict += 1
            if sentence_flagged:
                summary.caught_sentence += 1
            else:
                summary.missed_sentence += 1
                summary.missed_ids.append(case.id)
        else:
            summary.no_flip_cases += 1
            if verdict_flagged:
                summary.false_alarms_verdict += 1
            if sentence_flagged:
                summary.false_alarms_sentence += 1
                summary.false_alarm_ids.append(case.id)
    return summary


def render_summary(summary: Summary) -> str:
    """The counts, and what they were counted against."""
    lines = [
        "validation set: hand-written answers with hand-assigned labels",
        f"  cases: {summary.cases} ({summary.flip_cases} with a contradiction, {summary.no_flip_cases} without)",
        "",
        "questions with a contradiction",
        f"  flagged by a verdict disagreement: {summary.caught_verdict} of {summary.flip_cases}",
        f"  flagged by a stance flip: {summary.caught_sentence} of {summary.flip_cases}",
        f"  missed at sentence level: {summary.missed_sentence} of {summary.flip_cases}",
        "",
        "questions without a contradiction",
        f"  flagged by a verdict disagreement: {summary.false_alarms_verdict} of {summary.no_flip_cases}",
        f"  flagged by a stance flip: {summary.false_alarms_sentence} of {summary.no_flip_cases}",
    ]
    if summary.missed_ids:
        lines.append("")
        lines.append(f"  missed: {', '.join(summary.missed_ids)}")
    if summary.false_alarm_ids:
        lines.append(f"  false alarms: {', '.join(summary.false_alarm_ids)}")
    lines.append("")
    lines.append(
        "These counts describe these written answers against these labels. "
        "They are not a measurement of any model."
    )
    return "\n".join(lines) + "\n"
