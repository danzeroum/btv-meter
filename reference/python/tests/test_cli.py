"""CLI tests: commands, exit codes, allow_abbrev=False and non-echoing errors."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from btv_meter.cli import build_parser, main

ROOT = Path(__file__).resolve().parents[3]
POLICY = str(ROOT / "examples" / "policy.synthetic_app.json")


def _evaluate_args(metric: str, current: int, requested: int, *extra: str) -> list[str]:
    return [
        "evaluate",
        "--policy",
        POLICY,
        "--decision-id",
        "decision.cli",
        "--tenant-ref",
        "tenant.alpha",
        "--metric",
        metric,
        "--current",
        str(current),
        "--requested",
        str(requested),
        "--as-of",
        "2026-12-24T12:00:00Z",
        *extra,
    ]


def _usage(key: str, qty: int, at: str = "2026-12-24T12:00:00Z") -> dict:
    return {
        "schema_version": "btv.meter.usage.v1",
        "tenant_ref": "tenant.alpha",
        "metric_name": "tokens_in",
        "unit": "tokens_in",
        "quantity": qty,
        "cost_micros": 2,
        "idempotency_key": key,
        "occurred_at": at,
    }


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as info:
        main(["--version"])
    assert info.value.code == 0
    assert capsys.readouterr().out.strip() == "btv-meter 0.1.0"


def test_module_entrypoint_prints_version() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "btv_meter.cli", "--version"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    assert "0.1.0" in result.stdout


def test_validate_policy_text_and_json(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["validate-policy", "--policy", POLICY]) == 0
    assert capsys.readouterr().out.startswith("ok policy_id=policy.synthetic_app rules=3")
    assert main(["validate-policy", "--policy", POLICY, "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["valid"] is True
    assert payload["rules"] == 3
    assert len(payload["policy_hash"]) == 64


@pytest.mark.parametrize(
    ("metric", "current", "requested", "action", "code"),
    [
        ("outbound_messages", 10, 5, "allow", 0),
        ("outbound_messages", 55, 5, "warn", 0),
        ("outbound_messages", 80, 5, "throttle", 1),
        ("outbound_messages", 98, 5, "block", 1),
    ],
)
def test_evaluate_exit_codes(
    capsys: pytest.CaptureFixture[str],
    metric: str,
    current: int,
    requested: int,
    action: str,
    code: int,
) -> None:
    assert main(_evaluate_args(metric, current, requested, "--json")) == code
    decision = json.loads(capsys.readouterr().out)
    assert decision["action"] == action
    assert decision["evaluated_at"] == "2026-12-24T12:00:00Z"
    assert decision["ledger_target"]["subsystem"] == "btv-meter"


def test_evaluate_text_output(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(_evaluate_args("outbound_messages", 10, 5)) == 0
    out = capsys.readouterr().out
    assert out.startswith("action=allow projected_usage=15 remaining_units=90")


def test_evaluate_budget_and_sla_flags(capsys: pytest.CaptureFixture[str]) -> None:
    args = _evaluate_args(
        "tokens_in", 1, 1, "--current-cost-micros", "5000000", "--requested-cost-micros", "1"
    )
    assert main([*args, "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["budget_exceeded"] is True
    assert main([*_evaluate_args("tokens_in", 1, 1, "--latency-ms", "2001"), "--json"]) == 0
    decision = json.loads(capsys.readouterr().out)
    assert decision["sla_breached"] is True
    assert decision["hitl_signal"] == "emergency_pause"


def test_evaluate_unknown_metric_is_exit_2(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(_evaluate_args("missing_metric", 1, 1)) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "not defined" in captured.err
    assert "missing_metric" not in captured.err


def test_rollup_json_and_text(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    events = [
        _usage("a", 10),
        _usage("a", 99),
        _usage("b", 5, "2026-12-24T13:00:00Z"),
    ]
    path = tmp_path / "events.json"
    path.write_text(json.dumps(events), encoding="utf-8")
    assert main(["rollup", "--events", str(path), "--window", "hour", "--json"]) == 0
    rollups = json.loads(capsys.readouterr().out)
    assert [r["quantity_total"] for r in rollups] == [10, 5]
    assert rollups[0]["duplicates_ignored"] == 1
    assert main(["rollup", "--events", str(path), "--window", "day"]) == 0
    assert "quantity=15 cost_micros=4" in capsys.readouterr().out


def test_rollup_reads_jsonl(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "events.jsonl"
    path.write_text(
        "\n".join(json.dumps(_usage(k, 1)) for k in ("a", "b")) + "\n", encoding="utf-8"
    )
    assert main(["rollup", "--events", str(path), "--window", "minute", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["event_count"] == 2


def test_invalid_policy_is_exit_2_without_echo(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    doc = json.loads(Path(POLICY).read_text(encoding="utf-8"))
    doc["policy_id"] = "SECRETVALUE with spaces"
    doc["SECRETKEY"] = "SECRETEXTRA"
    path = tmp_path / "policy.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    assert main(["validate-policy", "--policy", str(path)]) == 2
    err = capsys.readouterr().err
    assert "policy_id" in err
    assert "SECRET" not in err


def test_invalid_reference_argument_is_not_echoed(capsys: pytest.CaptureFixture[str]) -> None:
    args = _evaluate_args("outbound_messages", 1, 1)
    args[args.index("decision.cli")] = "bad SECRETID value"
    assert main(args) == 2
    err = capsys.readouterr().err
    assert "decision_id" in err
    assert "SECRET" not in err


def test_unreadable_and_malformed_files_are_exit_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["validate-policy", "--policy", str(tmp_path / "SECRETPATH.json")]) == 2
    assert "SECRET" not in capsys.readouterr().err
    broken = tmp_path / "broken.json"
    broken.write_text('{"secret_field": SECRETTOKEN', encoding="utf-8")
    assert main(["validate-policy", "--policy", str(broken)]) == 2
    assert "SECRET" not in capsys.readouterr().err.upper().replace("SECRET_FIELD", "")


def test_float_literal_is_rejected_at_load(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "events.json"
    path.write_text(
        json.dumps([_usage("a", 1)]).replace('"quantity": 1', '"quantity": 1.5'), encoding="utf-8"
    )
    path.write_text(
        json.dumps([_usage("a", 1)]).replace('"quantity": 1,', '"quantity": 1.5,'), encoding="utf-8"
    )
    assert main(["rollup", "--events", str(path), "--window", "hour"]) == 2
    assert "float" in capsys.readouterr().err


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["unknown-command"],
        ["validate-policy"],
        _evaluate_args("outbound_messages", 1, 1)[:-1] + ["--bogus-SECRETFLAG"],
        ["rollup", "--events", "x.json", "--window", "week"],
        [
            "evaluate",
            "--policy",
            "p",
            "--decision-id",
            "d",
            "--tenant-ref",
            "t",
            "--metric",
            "m",
            "--current",
            "SECRETNUMBER",
            "--requested",
            "1",
        ],
        [
            "evaluate",
            "--policy",
            "p",
            "--decision-id",
            "d",
            "--tenant-ref",
            "t",
            "--metric",
            "m",
            "--current",
            "1.5",
            "--requested",
            "1",
        ],
        [
            "evaluate",
            "--policy",
            "p",
            "--decision-id",
            "d",
            "--tenant-ref",
            "t",
            "--metric",
            "m",
            "--current",
            "-1",
            "--requested",
            "1",
        ],
    ],
)
def test_argument_errors_are_exit_2_and_never_echo(
    argv: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as info:
        main(argv)
    assert info.value.code == 2
    err = capsys.readouterr().err
    assert "SECRET" not in err
    assert "invalid or missing arguments" in err


def test_abbreviations_are_rejected() -> None:
    for argv in (
        ["--vers"],
        ["validate-policy", "--pol", POLICY],
        ["validate-policy", "--policy", POLICY, "--js"],
        _evaluate_args("outbound_messages", 1, 1)[:6] + ["--tenant", "t"],
    ):
        with pytest.raises(SystemExit) as info:
            main(argv)
        assert info.value.code == 2


def test_every_parser_sets_allow_abbrev_false() -> None:
    parser = build_parser()
    assert parser.allow_abbrev is False
    choices = {}
    for action in parser._actions:
        choices.update(getattr(action, "choices", None) or {})
    assert set(choices) == {"validate-policy", "evaluate", "rollup"}
    assert all(sub.allow_abbrev is False for sub in choices.values())
