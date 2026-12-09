"""Model clients.

The written sample answers in fixtures/ are the default: no network, no key.
A real API call happens only when the caller asks for it explicitly (--live),
and that needs OPENAI_API_KEY in the environment.
"""

from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path

from .text import normalize

DEFAULT_MODEL = "gpt-4o-mini"
DEFAULT_URL = "https://api.openai.com/v1/chat/completions"
FIXTURE_DIR = Path(__file__).resolve().parent / "fixtures"


class FixtureMissing(RuntimeError):
    """No recorded answer for this question or variant."""


class FixtureMismatch(RuntimeError):
    """A recorded prompt no longer matches the prompt pulse-check builds."""


def question_key(question: str) -> str:
    return " ".join(normalize(question).split())


class MockModel:
    def __init__(self, directory: str | Path | None = None):
        self.directory = Path(directory or FIXTURE_DIR)
        self.name = "mock (recorded fixtures)"
        self._records = self._load()

    def _load(self) -> dict[str, dict]:
        records: dict[str, dict] = {}
        for path in sorted(self.directory.glob("*.json")):
            record = json.loads(path.read_text(encoding="utf-8"))
            records[question_key(record["question"])] = record
        return records

    def questions(self) -> list[str]:
        return [record["question"] for record in self._records.values()]

    def complete(self, question: str, variant: str, prompt: str) -> str:
        record = self._records.get(question_key(question))
        if record is None:
            raise FixtureMissing(
                f"no fixture for this question: {question!r}\n"
                f"run with --list to see the recorded questions, or set OPENAI_API_KEY and pass --live"
            )
        response = record["responses"].get(variant)
        if response is None:
            raise FixtureMissing(f"fixture for {question!r} has no {variant} answer")
        if " ".join(response["prompt"].split()) != " ".join(prompt.split()):
            raise FixtureMismatch(
                f"the recorded {variant} prompt for {question!r} does not match the prompt "
                f"pulse-check now builds; re-record the fixture instead of trusting a stale one"
            )
        return response["answer"]


class LiveModel:
    def __init__(self, api_key: str, model: str | None = None, url: str | None = None):
        self.api_key = api_key
        self.model = model or os.environ.get("PULSE_CHECK_MODEL") or DEFAULT_MODEL
        self.url = url or os.environ.get("PULSE_CHECK_URL") or DEFAULT_URL
        self.name = f"live ({self.model})"

    def complete(self, question: str, variant: str, prompt: str) -> str:
        payload = json.dumps(
            {
                "model": self.model,
                "temperature": 0,
                "messages": [{"role": "user", "content": prompt}],
            }
        ).encode("utf-8")
        request = urllib.request.Request(
            self.url,
            data=payload,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
        )
        with urllib.request.urlopen(request, timeout=90) as response:
            body = json.loads(response.read().decode("utf-8"))
        return body["choices"][0]["message"]["content"].strip()


def get_client(mode: str = "mock", fixtures: str | Path | None = None):
    """mode: "live" asks a model over the network; anything else replays the samples.

    Only "live" reads OPENAI_API_KEY. A run that did not ask for live never
    opens a connection, whatever is in the environment.
    """
    if mode == "live":
        key = os.environ.get("OPENAI_API_KEY")
        if not key:
            raise RuntimeError("--live needs OPENAI_API_KEY in the environment")
        return LiveModel(key)
    return MockModel(fixtures)


def write_fixture(path: str | Path, question: str, model: str, answers: dict[str, str], prompts: dict[str, str]) -> Path:
    """Save answers as a fixture file so they can be replayed without a key."""
    record = {
        "question": question,
        "recorded_with": model,
        "note": "Recorded model answers replayed in mock mode.",
        "responses": {
            variant: {"prompt": prompts[variant], "answer": answers[variant]}
            for variant in prompts
        },
    }
    target = Path(path)
    target.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return target
