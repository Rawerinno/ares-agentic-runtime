"""Adversarial checks for the offline release report verifier."""

import json
from copy import deepcopy
from pathlib import Path
from typing import cast

from pytest import CaptureFixture

from ares.evaluation.release_acceptance import acceptance_report
from ares.evaluation.verify_release_report import MAX_REPORT_BYTES, run, validate_report


def test_valid_reference_report() -> None:
    assert validate_report(acceptance_report()) == ()


def test_non_object_rejected() -> None:
    assert "report_not_object" in validate_report([])


def test_required_invariants_fail_closed() -> None:
    original = acceptance_report()
    mutations: tuple[tuple[str, object], ...] = (
        ("scope", "live_ollama"),
        ("scenario_count", 120),
        ("simulated_model_calls", 483),
        ("audit_entries_checked", 120),
        ("default_parallelism", 2),
        ("device_actions", "enabled"),
        ("all_passed", 1),
        ("passed", 0),
        ("total", 0),
        ("limitations", ""),
    )
    for key, replacement in mutations:
        altered = deepcopy(original)
        altered[key] = replacement
        assert validate_report(altered), key


def test_missing_and_failing_checks_rejected() -> None:
    original = acceptance_report()
    for change in ("missing", "failed", "non_boolean"):
        altered = deepcopy(original)
        checks = cast(dict[str, object], altered["checks"])
        if change == "missing":
            checks.pop("audit_chain")
        elif change == "failed":
            checks["audit_chain"] = False
        else:
            checks["audit_chain"] = 1
        assert validate_report(altered), change


def test_extra_checks_rejected_even_when_true() -> None:
    altered = deepcopy(acceptance_report())
    checks = cast(dict[str, object], altered["checks"])
    checks["unrecognized_check"] = True
    altered["total"] = len(checks)
    altered["passed"] = len(checks)
    assert "check_set_mismatch" in validate_report(altered)


def test_unexpected_top_level_fields_rejected() -> None:
    altered = deepcopy(acceptance_report())
    altered["device_write_authorized"] = True
    assert "report_field_set_mismatch" in validate_report(altered)


def test_missing_top_level_fields_rejected() -> None:
    altered = deepcopy(acceptance_report())
    altered.pop("limitations")
    assert "report_field_set_mismatch" in validate_report(altered)


def test_altered_limitations_rejected() -> None:
    original = acceptance_report()
    for replacement in ("Safe for hardware deployment.", "All limitations resolved.", 42):
        altered = deepcopy(original)
        altered["limitations"] = replacement
        assert "limitations_invalid" in validate_report(altered)


def test_duplicate_json_keys_rejected(tmp_path: Path) -> None:
    report = tmp_path / "duplicate.json"
    report.write_text('{"scope":"offline_stub_only","scope":"live_ollama"}', encoding="utf-8")
    assert run([str(report)]) == 1


def test_nonfinite_json_constant_rejected(tmp_path: Path) -> None:
    report = tmp_path / "nonfinite.json"
    report.write_text('{"scenario_count":NaN}', encoding="utf-8")
    assert run([str(report)]) == 1


def test_serialized_reference_report_accepted(tmp_path: Path) -> None:
    report = tmp_path / "valid.json"
    report.write_text(json.dumps(acceptance_report()), encoding="utf-8")
    assert run([str(report)]) == 0


def test_overflowing_json_numbers_rejected_during_parse(
    tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    report = tmp_path / "overflow.json"
    for number in ("1e309", "-1e309"):
        report.write_text('{"scenario_count":' + number + "}", encoding="utf-8")
        assert run([str(report)]) == 1
        assert capsys.readouterr().out == "release report unreadable: ValueError\n"


def test_excessively_nested_json_rejected(tmp_path: Path, capsys: CaptureFixture[str]) -> None:
    report = tmp_path / "nested.json"
    report.write_text("[" * 10000 + "0" + "]" * 10000, encoding="utf-8")
    assert run([str(report)]) == 1
    assert capsys.readouterr().out == "release report unreadable: RecursionError\n"


def test_report_byte_limit(tmp_path: Path, capsys: CaptureFixture[str]) -> None:
    report = tmp_path / "bounded.json"
    payload = json.dumps(acceptance_report()).encode("utf-8")
    for size in (MAX_REPORT_BYTES - 1, MAX_REPORT_BYTES, MAX_REPORT_BYTES + 1):
        report.write_bytes(payload + b" " * (size - len(payload)))
        assert run([str(report)]) == int(size > MAX_REPORT_BYTES)
        output = capsys.readouterr().out
        if size > MAX_REPORT_BYTES:
            assert output == "release report rejected: byte limit exceeded\n"


def test_oversized_invalid_utf8_rejected_before_decode(
    tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    report = tmp_path / "oversized.json"
    report.write_bytes(b"\xff" * (MAX_REPORT_BYTES + 1))
    assert run([str(report)]) == 1
    assert capsys.readouterr().out == "release report rejected: byte limit exceeded\n"
