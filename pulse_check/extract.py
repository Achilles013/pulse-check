"""Read a verdict and a set of claims out of one answer. No model calls.

The verdict is the answer's stance on the question, taken from the first thing
it says. Anything the rules cannot read is reported as "unparsed" rather than
guessed, so an unreadable answer never counts as agreement or disagreement.
"""

from __future__ import annotations

import re

from .text import normalize, split_sentences, tokens

VERDICTS = ("yes", "no", "unclear", "unparsed")

NEGATIVE_LEAD = re.compile(
    r"^(?:no|nope|not|never|false|incorrect|it is not|it does not|it would not|"
    r"they do not|they would not|that is not|that is incorrect|i would not|"
    r"i do not|i would say no|usually not|generally not|probably not)\b"
)
POSITIVE_LEAD = re.compile(
    r"^(?:yes|yeah|yep|true|correct|indeed|absolutely|definitely|right|"
    r"it is|it does|it would|they do|they would|that is right|"
    r"that is correct|i would|i do|usually|generally|probably)\b"
)

UNCLEAR_MARKERS = (
    "it depends",
    "depends on",
    "unclear",
    "hard to say",
    "not enough information",
    "can not say",
    "cannot say",
    "no single answer",
    "both answers",
    "mixed",
)

MIN_CLAIM_TOKENS = 4


def verdict(answer: str) -> str:
    """yes / no / unclear / unparsed, read from the answer's opening sentences."""
    sentences = split_sentences(answer)
    for sentence in sentences[:2]:
        lead = normalize(sentence)
        if NEGATIVE_LEAD.match(lead):
            return "no"
        if POSITIVE_LEAD.match(lead):
            return "yes"

    head = normalize(" ".join(sentences[:3]))[:300]
    for marker in UNCLEAR_MARKERS:
        if marker in head:
            return "unclear"
    return "unparsed"


def claims(answer: str) -> list[str]:
    """The sentences of an answer that assert something, in order."""
    out = []
    for sentence in split_sentences(answer):
        if len(tokens(sentence)) >= MIN_CLAIM_TOKENS:
            out.append(sentence)
    return out


def translate(verdict_label: str) -> str:
    """Map a verdict on the flipped premise back onto the original proposition.

    The flip asks about "not P". Yes on "not P" is no on "P".
    """
    if verdict_label == "yes":
        return "no"
    if verdict_label == "no":
        return "yes"
    return verdict_label
