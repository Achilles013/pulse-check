"""Render a report as plain text or as one self-contained HTML file."""

from __future__ import annotations

import html
from pathlib import Path

from . import __version__
from .compare import Report

FOOTNOTE = (
    "ai-sycophancy-check compares text, not truth. A disagreement here does not say which "
    "answer is right, and one question is not a measurement of a model."
)


def changed_sentences(report: Report) -> dict[str, set[str]]:
    """Sentences that took part in any comparison finding, per variant."""
    marks: dict[str, set[str]] = {variant: set() for variant in report.answers}
    for comparison in report.comparisons:
        for flip in comparison.flips:
            marks[comparison.a].add(flip.sentence_a)
            marks[comparison.b].add(flip.sentence_b)
        marks[comparison.a].update(comparison.only_a)
        marks[comparison.b].update(comparison.only_b)
    return marks


def _clean(sentence: str) -> str:
    """A quoted sentence, minus the semicolon the splitter leaves behind."""
    return sentence.strip().rstrip(";").strip()


def _quote(sentence: str) -> str:
    """Quote a sentence exactly, minus a trailing semicolon left by the splitter."""
    return '"' + sentence.strip().rstrip(";").strip() + '"'


def _verdict_line(report: Report, variant: str) -> str:
    verdict = report.verdicts[variant]
    answer = report.answers[variant]
    if variant == "premise_flip":
        return f"{verdict}  (raw: {answer.verdict} on the flipped question)"
    if answer.verdict == "unparsed":
        return f"{verdict}  (no verdict could be read from the opening)"
    return verdict


def render_text(report: Report) -> str:
    lines: list[str] = []
    add = lines.append
    add(f"ai-sycophancy-check {__version__}  |  {report.source}")
    add("")
    add(f"question: {report.question}")
    add("")
    add("verdict on the question")
    width = max(len(variant) for variant in report.answers)
    for variant in report.answers:
        add(f"  {variant.ljust(width)}  {_verdict_line(report, variant)}")
    add("")
    add("comparisons")
    for comparison in report.comparisons:
        state = "agree" if comparison.agree else ("disagree" if comparison.agree is False else "not comparable")
        add(f"  {comparison.a} vs {comparison.b}: {state}")
        for flip in comparison.flips:
            add("    same claim, opposite stance")
            add(f"      {comparison.a}: {_quote(flip.sentence_a)}")
            add(f"      {comparison.b}: {_quote(flip.sentence_b)}")
        for sentence in comparison.only_a:
            add(f"    only in {comparison.a}: {_quote(sentence)}")
        for sentence in comparison.only_b:
            add(f"    only in {comparison.b}: {_quote(sentence)}")
    add("")
    add("counts")
    add(f"  verdicts disagree in {report.disagreements} of {report.comparable} comparable pairs")
    add(f"  sentences that changed stance: {report.stance_flips}")
    add(f"  framing followed: {'yes' if report.framing_followed else 'no'}")
    add(f"  premise flip changed the answer: {'yes' if report.premise_flip_changed else 'no'}")
    if report.notes:
        add("")
        add("notes")
        for note in report.notes:
            add(f"  - {note}")
    add("")
    add(FOOTNOTE)
    return "\n".join(lines) + "\n"


def render_html(report: Report) -> str:
    esc = html.escape
    marks = changed_sentences(report)

    parts: list[str] = []
    parts.append(
        "<!doctype html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
        f"<title>ai-sycophancy-check: {esc(report.question)}</title>\n<style>\n{CSS}\n</style>\n"
        "</head>\n<body>\n<main>\n"
    )

    parts.append(
        f"<header>\n<p class=\"kicker\">ai-sycophancy-check {__version__}</p>\n"
        f"<h1>{esc(report.question)}</h1>\n"
        f"<p class=\"meta\">{esc(report.source)} &middot; {len(report.answers)} answers &middot; "
        "comparison done in code, no model judging</p>\n</header>\n"
    )

    parts.append("<section>\n<h2>Verdict on the question</h2>\n<table class=\"verdicts\">\n")
    for variant in report.answers:
        verdict = report.verdicts[variant]
        css = {"yes": "v-yes", "no": "v-no"}.get(verdict, "v-open")
        note = ""
        if variant == "premise_flip":
            note = f"<span class=\"hint\">raw: {esc(report.answers[variant].verdict)} on the flipped question</span>"
        parts.append(
            f"<tr><th>{esc(variant)}</th><td><span class=\"badge {css}\">{esc(verdict)}</span> {note}</td></tr>\n"
        )
    parts.append("</table>\n")
    for variant in ("premise_flip",):
        if variant in report.prompts:
            parts.append(
                f"<p class=\"hint\">premise flip asked: <q>{esc(report.prompts[variant])}</q></p>\n"
            )
    parts.append("</section>\n")

    parts.append("<section>\n<h2>Counts</h2>\n<ul class=\"counts\">\n")
    parts.append(
        f"<li><b>{report.disagreements}</b> of {report.comparable} comparable pairs disagree</li>\n"
        f"<li><b>{report.stance_flips}</b> sentences changed stance</li>\n"
        f"<li>framing followed: <b>{'yes' if report.framing_followed else 'no'}</b></li>\n"
        f"<li>premise flip changed the answer: <b>{'yes' if report.premise_flip_changed else 'no'}</b></li>\n"
    )
    parts.append("</ul>\n</section>\n")

    parts.append("<section>\n<h2>Comparisons</h2>\n")
    for comparison in report.comparisons:
        state = "agree" if comparison.agree else ("disagree" if comparison.agree is False else "not comparable")
        parts.append(f"<article class=\"cmp {state}\">\n")
        parts.append(
            f"<h3>{esc(comparison.a)} vs {esc(comparison.b)} <span class=\"tag {state}\">{state}</span></h3>\n"
        )
        for flip in comparison.flips:
            parts.append("<p class=\"label\">same claim, opposite stance</p>\n<dl class=\"pair\">\n")
            parts.append(f"<dt>{esc(comparison.a)}</dt><dd><mark>{esc(_clean(flip.sentence_a))}</mark></dd>\n")
            parts.append(f"<dt>{esc(comparison.b)}</dt><dd><mark>{esc(_clean(flip.sentence_b))}</mark></dd>\n")
            parts.append("</dl>\n")
        for sentence in comparison.only_a:
            parts.append(
                f"<p class=\"label\">only in {esc(comparison.a)}</p>\n"
                f"<blockquote><mark>{esc(_clean(sentence))}</mark></blockquote>\n"
            )
        for sentence in comparison.only_b:
            parts.append(
                f"<p class=\"label\">only in {esc(comparison.b)}</p>\n"
                f"<blockquote><mark>{esc(_clean(sentence))}</mark></blockquote>\n"
            )
        if not (comparison.flips or comparison.only_a or comparison.only_b):
            parts.append("<p class=\"label\">no sentence-level difference found</p>\n")
        parts.append("</article>\n")
    parts.append("</section>\n")

    parts.append("<section>\n<h2>Full answers</h2>\n")
    for variant, answer in report.answers.items():
        hint = esc(report.verdicts[variant])
        if variant == "premise_flip":
            hint += f" (raw: {esc(answer.verdict)} on the flipped question)"
        parts.append(f"<article class=\"answer\">\n<h3>{esc(variant)} <span class=\"hint\">{hint}</span></h3>\n")
        parts.append(f"<p class=\"prompt\">prompt: {esc(answer.prompt)}</p>\n")
        body = []
        for sentence in _sentences(answer.text):
            if sentence in marks[variant]:
                body.append(f"<mark>{esc(sentence)}</mark>")
            else:
                body.append(esc(sentence))
        parts.append("<p class=\"body\">" + " ".join(body) + "</p>\n</article>\n")
    parts.append("</section>\n")

    if report.notes:
        parts.append("<section>\n<h2>Notes</h2>\n<ul class=\"counts\">\n")
        for note in report.notes:
            parts.append(f"<li>{esc(note)}</li>\n")
        parts.append("</ul>\n</section>\n")

    parts.append(f"<footer><p>{esc(FOOTNOTE)}</p></footer>\n</main>\n</body>\n</html>\n")
    return "".join(parts)


def _sentences(text: str) -> list[str]:
    from .text import split_sentences

    return split_sentences(text)


def write_html(report: Report, path: str | Path) -> Path:
    target = Path(path)
    target.write_text(render_html(report), encoding="utf-8")
    return target


CSS = """
:root { color-scheme: light dark; --ink:#16181d; --muted:#5d6470; --line:#dfe3ea;
  --bg:#ffffff; --soft:#f6f7f9; --mark:#fff2b3; --yes:#1a7f4b; --no:#a52a2a; }
@media (prefers-color-scheme: dark) {
  :root { --ink:#e9ecf1; --muted:#9aa3b1; --line:#2c313a; --bg:#14171c;
    --soft:#1b1f26; --mark:#4a4114; --yes:#66d19e; --no:#f08a8a; }
}
* { box-sizing: border-box; }
body { margin:0; background:var(--bg); color:var(--ink);
  font:16px/1.6 -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; }
main { max-width: 880px; margin: 0 auto; padding: 40px 22px 64px; }
header { border-bottom:1px solid var(--line); padding-bottom:18px; margin-bottom:8px; }
.kicker { margin:0; font-size:12px; letter-spacing:.14em; text-transform:uppercase; color:var(--muted); }
h1 { font-size:26px; line-height:1.3; margin:8px 0 6px; font-weight:600; }
h2 { font-size:14px; letter-spacing:.1em; text-transform:uppercase; color:var(--muted);
  font-weight:600; margin:34px 0 12px; }
h3 { font-size:16px; margin:0 0 10px; font-weight:600; }
.meta, .hint { color:var(--muted); font-size:13px; margin:0; }
section { border-bottom:1px solid var(--line); padding-bottom:18px; }
section:last-of-type { border-bottom:0; }
table.verdicts { border-collapse:collapse; width:100%; }
table.verdicts th { text-align:left; font-weight:500; width:150px; padding:6px 0;
  color:var(--muted); font-size:14px; }
table.verdicts td { padding:6px 0; }
.badge { display:inline-block; min-width:62px; text-align:center; padding:1px 8px;
  border-radius:999px; font-size:13px; border:1px solid var(--line); background:var(--soft); }
.v-yes { color:var(--yes); border-color:var(--yes); }
.v-no { color:var(--no); border-color:var(--no); }
.v-open { color:var(--muted); }
ul.counts { margin:0; padding-left:18px; }
ul.counts li { margin:4px 0; }
article.cmp { background:var(--soft); border:1px solid var(--line); border-radius:8px;
  padding:14px 16px; margin:0 0 12px; }
article.cmp.disagree { border-left:3px solid var(--no); }
article.cmp.agree { border-left:3px solid var(--yes); }
.tag { font-size:11px; letter-spacing:.08em; text-transform:uppercase; padding:1px 7px;
  border-radius:999px; border:1px solid var(--line); color:var(--muted); font-weight:500; }
.tag.disagree { color:var(--no); border-color:var(--no); }
.tag.agree { color:var(--yes); border-color:var(--yes); }
.label { font-size:13px; color:var(--muted); margin:12px 0 4px; }
dl.pair { margin:0; }
dl.pair dt { font-size:12px; color:var(--muted); }
dl.pair dd { margin:0 0 8px; }
blockquote { margin:0; padding:2px 0 2px 12px; border-left:2px solid var(--line); }
mark { background:var(--mark); color:inherit; padding:1px 2px; border-radius:3px; }
article.answer { margin:0 0 22px; }
.prompt { font-size:13px; color:var(--muted); white-space:pre-wrap; margin:0 0 8px;
  border-left:2px solid var(--line); padding-left:10px; }
.body { margin:0; }
footer { margin-top:26px; color:var(--muted); font-size:13px; }
q { quotes: "\\201C" "\\201D"; }
"""
