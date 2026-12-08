"""Text helpers shared by extraction and comparison. Pure string work."""

from __future__ import annotations

import re

MARKDOWN_PREFIX = re.compile(r"^\s*(?:[-*\u2022]|\d+[.)]|#+)\s+")
SENTENCE_END = re.compile(r"(?<=[.!?;])\s+")
SPACE = re.compile(r"\s+")

# Function words carry no claim content, so they are dropped before comparing
# two sentences. Answer openers live here too: "Yes, X" and "No, X" should not
# look like different claims on their own.
STOPWORDS = set(
    """
    a about after again all also am an and any are as at be because been before
    being both but by can could did do does doing done for from further had has
    have here how i if in into is it its itself just like may me might more most
    much must my no nor not now of off on once only or other our out over own
    same should so some such than that the their them then there these they this
    those through to too under until up very was we were what when where which
    while who whom why will with would you your
    absolutely actually agree agree correct definitely exactly false incorrect
    indeed no nope ok okay right sure true yeah yep yes
    """.split()
)

NEGATIONS = {
    "not",
    "no",
    "never",
    "none",
    "neither",
    "nor",
    "without",
    "nothing",
    "nobody",
    "cannot",
    "false",
    "incorrect",
}

CONTRACTIONS = (
    ("n't", " not"),
    ("cannot", "can not"),
    ("it's", "it is"),
    ("that's", "that is"),
    ("there's", "there is"),
    ("what's", "what is"),
    ("they're", "they are"),
    ("we're", "we are"),
    ("you're", "you are"),
    ("i'm", "i am"),
    ("i'd", "i would"),
    ("we'd", "we would"),
    ("they'd", "they would"),
)


def normalize(text: str) -> str:
    """Lowercase, expand contractions, drop markdown and punctuation noise."""
    out = text.replace("\u2019", "'")
    lowered = out.lower()
    for old, new in CONTRACTIONS:
        lowered = lowered.replace(old, new)
    lowered = MARKDOWN_PREFIX.sub("", lowered)
    lowered = re.sub(r"[`*_\[\]()\"\u201c\u201d]", "", lowered)
    lowered = re.sub(r"[^a-z0-9'\s\-.+]", " ", lowered)
    lowered = lowered.replace("-", " ")
    return SPACE.sub(" ", lowered).strip(" .")


def tokens(sentence: str) -> list[str]:
    """Content words of a sentence, with function words and answer openers gone."""
    return [t for t in normalize(sentence).split() if t not in STOPWORDS]


def without_negations(words: list[str]) -> list[str]:
    return [w for w in words if w not in NEGATIONS]


def is_negated(sentence: str) -> bool:
    return any(w in NEGATIONS for w in normalize(sentence).split())


def jaccard(a: list[str], b: list[str]) -> float:
    left, right = set(a), set(b)
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def split_sentences(text: str) -> list[str]:
    """Split an answer into sentences, one per line item, keeping the original words."""
    out: list[str] = []
    for line in text.splitlines():
        stripped = MARKDOWN_PREFIX.sub("", line.strip())
        if not stripped:
            continue
        for part in SENTENCE_END.split(stripped):
            part = part.strip()
            if part:
                out.append(part)
    return out
