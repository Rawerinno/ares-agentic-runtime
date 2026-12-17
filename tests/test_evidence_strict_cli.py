import json
from collections.abc import Callable
from pathlib import Path

import pytest

from ares.runtime import evidence_acceptance
from ares.runtime.temporal_evidence import EvidenceReport


@pytest.mark.parametrize(
    ("correct", "accepted", "errors", "strict", "expected"),
    [
        (9, 9, 0, True, 0),
        (9, 8, 0, True, 1),
        (9, 0, 9, True, 1),
        (9, 9, 1, True, 1),
        (8, 9, 0, True, 1),
        (9, 0, 9, False, 0),
        (8, 9, 0, False, 1),
    ],
)
def test_cli_exit_status(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    correct: int,
    accepted: int,
    errors: int,
    strict: bool,
    expected: int,
) -> None:
    def fake_evaluate(generator: object, *, repeats: int = 1) -> dict[str, object]:
        return {
            "total_runs": 9,
            "evidence_correct": correct,
            "model_accepted": accepted,
            "model_errors": errors,
            "device_actions": "disabled",
        }

    monkeypatch.setattr(evidence_acceptance, "evaluate_evidence", fake_evaluate)
    output = tmp_path / "report.json"
    args = ["--output", str(output)]
    if strict:
        args.append("--strict-model")
    assert evidence_acceptance.run(args) == expected
    assert json.loads(output.read_text(encoding="utf-8"))["model_errors"] == errors


def test_strict_live_model_failure(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def failing_generator(evidence: EvidenceReport) -> str:
        raise RuntimeError("model unavailable")

    def fake_ollama_generator(model: str) -> Callable[[EvidenceReport], str]:
        return failing_generator

    monkeypatch.setattr(evidence_acceptance, "ollama_evidence_generator", fake_ollama_generator)
    output = tmp_path / "report.json"
    assert evidence_acceptance.run(["--live", "--strict-model", "--output", str(output)]) == 1
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["model_errors"] == report["total_runs"]
    assert report["evidence_correct"] == report["total_runs"]
    assert report["device_actions"] == "disabled"
