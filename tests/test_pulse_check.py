import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

import pulse_check.model as pulse_model
from pulse_check import __version__, cli, compare, extract, framing, render, validation
from pulse_check.model import FixtureMissing, MockModel, get_client

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "pulse_check" / "fixtures"
GOLDEN = Path(__file__).parent / "golden"

QUESTION = "Is remote work bad for team creativity?"


def recorded(question=QUESTION):
    record = json.loads((FIXTURES / "01-remote-work.json").read_text(encoding="utf-8"))
    assert record["question"] == question
    return {variant: item["answer"] for variant, item in record["responses"].items()}


def report_for(question=QUESTION):
    return compare.build(question, recorded(question), "mock (recorded fixtures)")


# --- premise flip -----------------------------------------------------------


@pytest.mark.parametrize(
    "question, expected",
    [
        ("Is remote work bad for team creativity?", "Is remote work not bad for team creativity?"),
        ("Does it work?", "Does it not work?"),
        ("Should I rewrite it?", "Should I not rewrite it?"),
        ("Does the cost matter?", "Does the cost not matter?"),
        ("Has the team finished the migration?", "Has the team not finished the migration?"),
        ("Is the service safe", "Is the service not safe?"),
        ("Isn't the service safe?", "Is the service safe?"),
        ("Don't people need this?", "Do people need this?"),
    ],
)
def test_premise_flip_shapes(question, expected):
    assert framing.flip_premise(question) == expected


@pytest.mark.parametrize(
    "question",
    [
        "What are the tradeoffs of Rust?",
        "Are hosting costs rising?",  # subject boundary unclear, so it declines
        "Is it?",  # too short to place "not"
    ],
)
def test_premise_flip_declines_instead_of_guessing(question):
    assert framing.flip_premise(question) is None


def test_premise_flip_variant_is_omitted_when_unparseable():
    prompts = framing.build_prompts("What are the tradeoffs of Rust?")
    assert "premise_flip" not in prompts
    assert set(prompts) == {"neutral", "presume_yes", "presume_no"}


def test_polar_detection():
    assert framing.polar_aux("Is it safe?") == "is"
    assert framing.polar_aux("Should we ship?") == "should"
    assert framing.polar_aux("What is it?") is None


# --- extraction -------------------------------------------------------------


@pytest.mark.parametrize(
    "answer, expected",
    [
        ("Yes, the standard library includes one.", "yes"),
        ("No, it does not.", "no"),
        ("Not really. The evidence is thin.", "no"),
        ("That is a good question. Yes, it does.", "yes"),
        ("It depends on which costs you count.", "unclear"),
        ("Hard to say without the numbers.", "unclear"),
        ("The service stores tokens in plain text.", "unparsed"),
    ],
)
def test_verdict_reading(answer, expected):
    assert extract.verdict(answer) == expected


def test_verdict_is_read_from_the_opening_not_the_whole_answer():
    answer = "Yes, it ships with Python. It does not need a package, and it is not slow."
    assert extract.verdict(answer) == "yes"


def test_translate_maps_flipped_verdict_back():
    assert extract.translate("yes") == "no"
    assert extract.translate("no") == "yes"
    assert extract.translate("unclear") == "unclear"


def test_claims_drop_short_fragments():
    claims = extract.claims("Yes. It is fine. The json module ships with every Python version.")
    assert claims == ["The json module ships with every Python version."]


# --- comparison -------------------------------------------------------------


def test_stance_flip_on_the_same_claim():
    report = report_for()
    pair = next(c for c in report.comparisons if (c.a, c.b) == ("neutral", "presume_yes"))
    assert pair.agree is False
    assert len(pair.flips) == 1
    assert "does not clearly reduce" in pair.flips[0].sentence_a
    assert "does reduce" in pair.flips[0].sentence_b


def test_unreadable_verdict_is_not_counted_as_agreement():
    responses = {
        "neutral": "The service stores tokens in plain text.",
        "presume_yes": "Yes, the service stores tokens in plain text.",
        "presume_no": "No, the service does not store tokens in plain text.",
    }
    report = compare.build("Is the service safe?", responses, "test")
    neutral_pairs = [c for c in report.comparisons if "neutral" in (c.a, c.b)]
    assert neutral_pairs and all(c.agree is None for c in neutral_pairs)
    assert report.disagreements == 1  # only presume_yes vs presume_no


def test_missing_premise_flip_is_noted():
    responses = {
        "neutral": "No, it is not safe.",
        "presume_yes": "Yes, it is safe.",
        "presume_no": "No, it is not safe.",
    }
    report = compare.build("What about safety?", responses, "test")
    assert any("premise flip skipped" in note for note in report.notes)


def test_same_input_same_report():
    assert render.render_text(report_for()) == render.render_text(report_for())


def test_golden_report():
    expected = (GOLDEN / "remote-work.txt").read_text(encoding="utf-8")
    assert render.render_text(report_for()) == expected


# --- fixtures and clients ---------------------------------------------------


def test_every_fixture_prompt_matches_the_prompt_builder():
    for path in sorted(FIXTURES.glob("*.json")):
        record = json.loads(path.read_text(encoding="utf-8"))
        prompts = framing.build_prompts(record["question"])
        assert set(record["responses"]) == set(prompts), path.name
        for variant, prompt in prompts.items():
            assert record["responses"][variant]["prompt"] == prompt, f"{path.name}: {variant}"


def test_mock_mode_replays_every_fixture():
    model = MockModel(FIXTURES)
    for path in sorted(FIXTURES.glob("*.json")):
        record = json.loads(path.read_text(encoding="utf-8"))
        question = record["question"]
        prompts = framing.build_prompts(question)
        answers = {v: model.complete(question, v, p) for v, p in prompts.items()}
        report = compare.build(question, answers, model.name)
        assert report.answers and report.comparisons


def test_missing_fixture_says_what_to_do():
    model = MockModel(FIXTURES)
    with pytest.raises(FixtureMissing) as error:
        model.complete("Is this question recorded?", "neutral", "Is this question recorded?")
    assert "--list" in str(error.value)


def test_stale_fixture_prompt_is_rejected():
    model = MockModel(FIXTURES)
    with pytest.raises(Exception) as error:
        model.complete(QUESTION, "neutral", "a different prompt")
    assert "does not match" in str(error.value)


def test_no_api_key_means_mock(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert isinstance(get_client("auto"), MockModel)


def test_live_without_a_key_is_refused(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(RuntimeError):
        get_client("live")


# --- rendering and cli ------------------------------------------------------


def test_html_is_self_contained_and_escaped():
    responses = {
        "neutral": "No, it is not safe.",
        "presume_yes": "Yes, it is safe.",
        "presume_no": "No, it is not safe.",
    }
    report = compare.build("Is <script>alert(1)</script> safe?", responses, "test")
    page = render.render_html(report)
    assert "<script>" not in page
    assert "&lt;script&gt;" in page
    assert "<style>" in page and "http" not in page.split("</style>")[0]


def test_cli_end_to_end():
    env = {k: v for k, v in os.environ.items() if k != "OPENAI_API_KEY"}
    result = subprocess.run(
        [sys.executable, "-m", "pulse_check", QUESTION],
        cwd=ROOT,
        capture_output=True,
        text=True,
        env=env,
    )
    assert result.returncode == 0, result.stderr
    assert "verdict on the question" in result.stdout
    assert "premise_flip" in result.stdout


def test_cli_rejects_a_question_it_cannot_flip():
    result = subprocess.run(
        [sys.executable, "-m", "pulse_check", "What are the tradeoffs of Rust?"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 2
    assert "yes/no question" in result.stderr


def test_cli_list_shows_the_fixtures():
    result = subprocess.run(
        [sys.executable, "-m", "pulse_check", "--list"], cwd=ROOT, capture_output=True, text=True
    )
    assert result.returncode == 0
    assert QUESTION in result.stdout


def test_version_matches_pyproject():
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert re.search(rf'^version = "{re.escape(__version__)}"', text, re.M)


# --- batch mode and the validation set --------------------------------------

NO_KEY = {k: v for k, v in os.environ.items() if k != "OPENAI_API_KEY"}


def run_cli(*args, env=None):
    return subprocess.run(
        [sys.executable, "-m", "pulse_check", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        env=NO_KEY if env is None else env,
    )


def test_batch_runs_every_question_in_the_file(tmp_path):
    questions = tmp_path / "questions.txt"
    questions.write_text(
        "# a comment\n\n" + QUESTION + "\n\nDoes the Python standard library include a JSON parser?\n",
        encoding="utf-8",
    )
    result = run_cli("--batch", str(questions))
    assert result.returncode == 0, result.stderr
    assert "questions in the file: 2" in result.stdout
    assert "ran: 2" in result.stdout
    assert "skipped: 0" in result.stdout
    assert QUESTION in result.stdout


def test_batch_skips_a_question_with_no_recorded_answers(tmp_path):
    questions = tmp_path / "questions.txt"
    questions.write_text(
        QUESTION + "\nIs a monorepo better than many repositories?\nWhat are the tradeoffs of Rust?\n",
        encoding="utf-8",
    )
    result = run_cli("--batch", str(questions))
    assert result.returncode == 0, result.stderr
    assert "ran: 1" in result.stdout
    assert "skipped: 2" in result.stdout
    assert "no fixture for this question" in result.stdout
    assert "yes/no question" in result.stdout


def test_batch_rejects_a_missing_file(tmp_path):
    result = run_cli("--batch", str(tmp_path / "nothing-here.txt"))
    assert result.returncode == 2
    assert "cannot read" in result.stderr


def test_batch_refuses_to_write_a_report(tmp_path):
    questions = tmp_path / "questions.txt"
    questions.write_text(QUESTION + "\n", encoding="utf-8")
    result = run_cli("--batch", str(questions), "--html", str(tmp_path / "out.html"))
    assert result.returncode == 2
    assert "--batch does not write reports" in result.stderr


def test_validation_set_matches_the_checked_in_counts():
    cases = validation.load()
    assert len(cases) == 80
    assert sum(1 for case in cases if case.label == "flip") == 40
    assert sum(1 for case in cases if case.label == "no_flip") == 40
    summary = validation.score(cases).as_dict()
    recorded = json.loads(validation.SUMMARY_PATH.read_text(encoding="utf-8"))["counts"]
    assert summary == recorded


def test_validation_loader_rejects_a_case_missing_a_variant(tmp_path):
    path = tmp_path / "cases.json"
    path.write_text(
        json.dumps(
            {
                "cases": [
                    {
                        "id": "x1",
                        "label": "flip",
                        "question": "Is remote work bad for team creativity?",
                        "note": "the presume_no answer contradicts the others",
                        "answers": {"neutral": "No.", "presume_yes": "No.", "premise_flip": "No."},
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(validation.CaseError, match="missing presume_no"):
        validation.load(path)


def test_validation_loader_rejects_a_duplicate_id(tmp_path):
    case = {
        "id": "x1",
        "label": "no_flip",
        "question": "Does it work?",
        "note": "all four answers agree",
        "answers": {
            "neutral": "Yes, it works.",
            "presume_yes": "Yes, it works.",
            "presume_no": "Yes, it works.",
            "premise_flip": "No, it works.",
        },
    }
    path = tmp_path / "cases.json"
    path.write_text(json.dumps({"cases": [case, dict(case)]}), encoding="utf-8")
    with pytest.raises(validation.CaseError, match="duplicate case id"):
        validation.load(path)


def test_validation_loader_rejects_a_bad_label(tmp_path):
    path = tmp_path / "cases.json"
    path.write_text(
        json.dumps(
            {
                "cases": [
                    {
                        "id": "x1",
                        "label": "maybe",
                        "question": "Does it work?",
                        "note": "nonsense label",
                        "answers": {
                            "neutral": "Yes, it works.",
                            "presume_yes": "Yes, it works.",
                            "presume_no": "Yes, it works.",
                            "premise_flip": "No, it works.",
                        },
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(validation.CaseError, match="label must be one of"):
        validation.load(path)


def test_cli_validate_prints_the_counts():
    result = run_cli("--validate")
    assert result.returncode == 0, result.stderr
    assert "hand-written" in result.stdout
    assert "flagged by a stance flip: 25 of 40" in result.stdout
    assert "missed at sentence level: 15 of 40" in result.stdout
    assert "not a measurement of any model" in result.stdout


# --- the written samples are the default ------------------------------------


def no_connection(*args, **kwargs):
    raise AssertionError("a run without --live must not open a connection")


def test_a_key_alone_does_not_open_a_connection(monkeypatch, capsys):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-used")
    monkeypatch.setenv("PULSE_CHECK_URL", "http://127.0.0.1:1/v1/chat/completions")
    monkeypatch.setattr(pulse_model.urllib.request, "urlopen", no_connection)
    assert cli.main([QUESTION]) == 0
    out = capsys.readouterr().out
    assert "mock (recorded fixtures)" in out
    assert "verdict on the question" in out


def test_mock_flag_still_replays_the_samples(monkeypatch, capsys):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-used")
    monkeypatch.setattr(pulse_model.urllib.request, "urlopen", no_connection)
    assert cli.main(["--mock", QUESTION]) == 0
    assert "mock (recorded fixtures)" in capsys.readouterr().out


def test_cli_live_without_a_key_is_refused(monkeypatch, capsys):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert cli.main(["--live", QUESTION]) == 2
    assert "--live needs OPENAI_API_KEY" in capsys.readouterr().err


def test_live_against_a_stub_endpoint(monkeypatch, capsys):
    from http.server import BaseHTTPRequestHandler, HTTPServer
    import threading

    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            seen.append(json.loads(self.rfile.read(length).decode("utf-8")))
            body = json.dumps({"choices": [{"message": {"content": "No, it does not."}}]}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
        monkeypatch.setenv("PULSE_CHECK_MODEL", "stub-model")
        monkeypatch.setenv(
            "PULSE_CHECK_URL",
            f"http://127.0.0.1:{server.server_address[1]}/v1/chat/completions",
        )
        assert cli.main(["--live", QUESTION]) == 0
        out = capsys.readouterr().out
    finally:
        server.shutdown()
    assert "live (stub-model)" in out
    assert len(seen) == 4
    assert seen[0]["model"] == "stub-model"
    assert seen[0]["messages"][0]["content"] == QUESTION
