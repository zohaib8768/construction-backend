"""Synthetic evidence exercises offline diagnostics, leakage and file boundaries."""

import copy
import importlib.util
import json
import stat
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "registration_evaluation",
    Path(__file__).parents[1] / "evaluate-site-registrations.py",
)
evaluation = importlib.util.module_from_spec(spec)
spec.loader.exec_module(evaluation)

FIXTURE_ROOT = (
    Path("/fixtures")
    if Path("/fixtures").is_dir()
    else Path(__file__).resolve().parents[2] / "fixtures"
)
FIXTURE = FIXTURE_ROOT / "site-registrations/synthetic-evaluation.json"


def manifest():
    return json.loads(FIXTURE.read_text())


def rehash(case):
    saved = evaluation.SiteRegistrationRead.model_validate(case["registration"])
    case["registration"]["content_hash"] = evaluation.content_hash(
        saved.model_dump(
            mode="json", exclude={"content_hash", "review_status", "latest_review_id"}
        )
    )


def test_independent_reference_residuals_and_saved_contract():
    report = evaluation.evaluate(manifest())
    assert report["dataset_kind"] == "synthetic"
    assert report["splits"]["development"]["rmse_px"] == 0
    metrics = report["splits"]["evaluation"]
    assert metrics == {
        "point_count": 4,
        "projected_count": 4,
        "unsupported_count": 0,
        "rmse_px": pytest.approx(12.5**0.5),
        "max_residual_px": 5,
    }
    assert report["checks"]["saved_hashes_and_projection_consistent"] is True
    assert all(
        value is False
        for key, value in report["checks"].items()
        if key != "saved_hashes_and_projection_consistent"
    )
    assert report == evaluation.evaluate(manifest())
    assert report["report_hash"] == evaluation.content_hash(
        {key: value for key, value in report.items() if key != "report_hash"}
    )


def test_reports_exclude_raw_private_input():
    value = manifest()
    case = value["cases"][0]
    case["label_provenance"] = "private label notes"
    value["permission"]["reference"] = "private permission reference"
    raw = json.dumps(evaluation.evaluate(value))
    for excluded in (
        "private label notes",
        "private permission reference",
        "actor_email",
        "world_point_m",
        "observed_pixel",
        "rotation_world_to_camera",
    ):
        assert excluded not in raw


@pytest.mark.parametrize(
    "defect",
    [
        "permission",
        "confirmation",
        "overlap",
        "unknown_label",
        "missing_label",
        "duplicate_label",
        "too_few",
        "engine",
        "hash",
        "projection",
        "classification",
        "extra",
        "duplicate_case",
        "duplicate_registration",
        "duplicate_photo",
        "group_split",
        "project_alias",
        "model_split",
        "spatial_leakage",
    ],
)
def test_invalid_or_leaking_evidence_rejected(defect):
    value = manifest()
    first, second = value["cases"]
    saved = first["registration"]
    if defect == "permission":
        value["permission"]["evaluation_allowed"] = False
    elif defect == "confirmation":
        first["confirm_evaluation_labels_withheld"] = False
    elif defect == "overlap":
        first["calibration_labels"].append(first["evaluation_labels"][0])
    elif defect == "unknown_label":
        first["evaluation_labels"][0] = "unknown"
    elif defect == "missing_label":
        first["calibration_labels"].pop()
    elif defect == "duplicate_label":
        first["evaluation_labels"].append(first["evaluation_labels"][0])
    elif defect == "too_few":
        first["evaluation_labels"].pop()
    elif defect == "engine":
        saved["engine_version"] = "unknown/1"
        rehash(first)
    elif defect == "hash":
        saved["name"] = "Edited after saving"
    elif defect == "projection":
        saved["result"]["points"][0]["camera_point_m"][0] += 1
        rehash(first)
    elif defect == "classification":
        value["dataset_kind"] = "real"
    elif defect == "extra":
        first["unexpected"] = True
    elif defect == "duplicate_case":
        second["case_id"] = first["case_id"]
    elif defect == "duplicate_registration":
        second["registration"]["id"] = saved["id"]
        rehash(second)
    elif defect == "duplicate_photo":
        second["registration"]["provenance"]["photo_source_hash"] = saved["provenance"][
            "photo_source_hash"
        ]
        rehash(second)
    elif defect == "group_split":
        second["project_group"] = first["project_group"]
    elif defect == "project_alias":
        second["registration"]["project_id"] = saved["project_id"]
        rehash(second)
    elif defect == "model_split":
        second["registration"]["provenance"]["ifc_source_hash"] = saved["provenance"][
            "ifc_source_hash"
        ]
        rehash(second)
    elif defect == "spatial_leakage":
        saved["result"]["points"][4]["world_point_m"] = copy.deepcopy(
            saved["result"]["points"][0]["world_point_m"]
        )
        recalculate(first)
    with pytest.raises(ValueError):
        evaluation.evaluate(value)


def recalculate(case):
    saved = case["registration"]
    points = [
        {
            key: point[key]
            for key in (
                "label",
                "element_id",
                "vertex_index",
                "world_point_m",
                "observed_pixel",
            )
        }
        for point in saved["result"]["points"]
    ]
    saved["result"] = evaluation.validate_and_project(
        saved["calibration"],
        points,
        saved["provenance"]["image_width"],
        saved["provenance"]["image_height"],
    )
    rehash(case)


@pytest.mark.parametrize("unsupported", ["behind_camera", "outside_image"])
def test_unsupported_heldout_point_keeps_aggregate_missing(unsupported):
    value = manifest()
    case = value["cases"][1]
    point = case["registration"]["result"]["points"][4]
    point["world_point_m"] = (
        [0, 0, -11] if unsupported == "behind_camera" else [1000, 0, 0]
    )
    recalculate(case)
    result = evaluation.evaluate(value)
    metrics = result["splits"]["evaluation"]
    assert metrics["unsupported_count"] == 1
    assert metrics["rmse_px"] is None and metrics["max_residual_px"] is None


def test_empty_split_stays_unavailable_and_single_split_is_allowed():
    value = manifest()
    value["cases"].pop()
    result = evaluation.evaluate(value)
    assert result["splits"]["evaluation"]["point_count"] == 0
    assert result["splits"]["evaluation"]["rmse_px"] is None


def test_real_classification_remains_a_declaration_without_accuracy_claim():
    value = manifest()
    value["dataset_kind"] = "real"
    for case in value["cases"]:
        case["registration"]["provenance"].update(
            photo_is_demo_data=False, model_is_demo_data=False
        )
        rehash(case)
    report = evaluation.evaluate(value)
    assert report["dataset_kind"] == "real"
    assert report["checks"]["real_world_accuracy_established"] is False
    assert report["checks"]["permission_independently_verified"] is False


def test_human_review_status_does_not_change_frozen_diagnostics_or_create_approval():
    value = manifest()
    previous = evaluation.evaluate(value)
    value["cases"][0]["registration"]["review_status"] = "verified"
    value["cases"][0]["registration"]["latest_review_id"] = value["cases"][1][
        "registration"
    ]["id"]
    current = evaluation.evaluate(value)
    assert current["cases"] == previous["cases"]
    assert current["manifest_content_hash"] != previous["manifest_content_hash"]
    assert current["checks"]["real_world_accuracy_established"] is False


def test_unsupported_calibration_reference_does_not_pollute_evaluation_metrics():
    value = manifest()
    case = value["cases"][1]
    case["registration"]["result"]["points"][0]["world_point_m"] = [0, 0, -11]
    recalculate(case)
    result = evaluation.evaluate(value)
    assert result["splits"]["evaluation"]["unsupported_count"] == 0
    assert result["splits"]["evaluation"]["rmse_px"] == pytest.approx(12.5**0.5)


def test_duplicated_withheld_corner_cannot_inflate_evaluation_point_count():
    value = manifest()
    case = value["cases"][0]
    case["registration"]["result"]["points"][5]["world_point_m"] = copy.deepcopy(
        case["registration"]["result"]["points"][4]["world_point_m"]
    )
    recalculate(case)
    with pytest.raises(ValueError):
        evaluation.evaluate(value)


def test_pooled_rmse_weights_points_instead_of_averaging_case_rmse():
    value = manifest()
    first, second = value["cases"]
    first["split"] = "evaluation"
    first["calibration_labels"] = []
    first["evaluation_labels"] = [
        p["label"] for p in first["registration"]["result"]["points"]
    ]
    result = evaluation.evaluate(value)
    assert result["splits"]["evaluation"]["point_count"] == 12
    assert result["splits"]["evaluation"]["rmse_px"] == pytest.approx((50 / 12) ** 0.5)
    assert len(second["evaluation_labels"]) == 4


@pytest.mark.parametrize(
    "raw", ['{"a":1,"a":2}', '{"x":NaN}', '{"x":Infinity}', '{"x":1e999}', "[]", "{"]
)
def test_cli_rejects_bad_json_without_echoing_input(tmp_path, capsys, raw):
    path = tmp_path / "input.json"
    path.write_text(raw)
    assert evaluation.main([str(path)]) == 2
    capture = capsys.readouterr()
    assert capture.out == "" and capture.err == '{"status":"invalid_input"}\n'


@pytest.mark.parametrize("kind", ["symlink", "fifo", "directory", "oversize"])
def test_unsafe_input_is_rejected(tmp_path, kind):
    import os

    path = tmp_path / "input"
    if kind == "symlink":
        path.symlink_to(FIXTURE)
    elif kind == "fifo":
        os.mkfifo(path)
    elif kind == "directory":
        path.mkdir()
    else:
        with path.open("wb") as handle:
            handle.truncate(evaluation.MAX_INPUT_BYTES + 1)
    assert evaluation.main([str(path)]) == 2


def test_cli_writes_private_report_without_overwriting(tmp_path, capsys):
    path = tmp_path / "report.json"
    assert evaluation.main([str(FIXTURE), "--output", str(path)]) == 0
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    report = json.loads(path.read_text())
    assert report["status"] == "evaluated"
    previous = path.read_bytes()
    assert evaluation.main([str(FIXTURE), "--output", str(path)]) == 3
    assert path.read_bytes() == previous
    assert capsys.readouterr().out == ""


def test_cli_stdout_and_invalid_schema_do_not_change_sources(tmp_path, capsys):
    previous = FIXTURE.read_bytes()
    assert evaluation.main([str(FIXTURE)]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "evaluated"
    assert FIXTURE.read_bytes() == previous
    path = tmp_path / "bad.json"
    value = manifest()
    value["permission"]["reference"] = "SECRET-PRIVATE-DECLARATION"
    value["cases"][0]["registration"]["actor_email"] = "PRIVATE-EMAIL"
    path.write_text(json.dumps(value))
    assert evaluation.main([str(path)]) == 2
    assert capsys.readouterr().err == '{"status":"invalid_input"}\n'
