"""Image-grounded matcher diagnostics and private, bounded evaluation inputs."""

import copy
import hashlib
import importlib.util
import json
import os
import stat
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

spec = importlib.util.spec_from_file_location(
    "match_evaluation", Path(__file__).parents[1] / "evaluate-site-matches.py"
)
evaluation = importlib.util.module_from_spec(spec)
spec.loader.exec_module(evaluation)
FIXTURES = (
    Path("/fixtures")
    if Path("/fixtures").is_dir()
    else Path(__file__).resolve().parents[2] / "fixtures"
)


def rehash(case):
    saved = evaluation.SiteRegistrationRead.model_validate(
        case["reference_registration"]
    )
    case["reference_registration"]["content_hash"] = evaluation.content_hash(
        saved.model_dump(
            mode="json", exclude={"content_hash", "review_status", "latest_review_id"}
        )
    )


def recalculate(case):
    saved = case["reference_registration"]
    points = [
        {
            key: p[key]
            for key in (
                "label",
                "element_id",
                "vertex_index",
                "world_point_m",
                "observed_pixel",
            )
        }
        for p in saved["result"]["points"]
    ]
    saved["result"] = evaluation.validate_and_project(
        saved["calibration"],
        points,
        saved["provenance"]["image_width"],
        saved["provenance"]["image_height"],
    )
    rehash(case)


def make_dataset(folder):
    folder.mkdir(exist_ok=True)
    source = np.random.default_rng(20261019).integers(40, 160, (96, 96), dtype=np.uint8)
    target = np.zeros_like(source)
    target[:93, 4:] = source[3:, :92] + 20
    target[49:, 49:] = 80  # Explicit synthetic occlusion/textureless region.
    Image.fromarray(source).save(folder / "source.png")
    Image.fromarray(target).save(folder / "target.png")
    original = json.loads(
        (FIXTURES / "site-registrations/synthetic-evaluation.json").read_text()
    )
    saved = copy.deepcopy(original["cases"][0]["registration"])
    saved.update(
        name="Synthetic texture matcher fixture; not a physical IFC scene",
        review_status="verified",
        latest_review_id=saved["id"],
    )
    saved["calibration"].update(cx_px=48.0, cy_px=48.0)
    saved["provenance"].update(image_width=96, image_height=96)
    saved["result"]["points"] = saved["result"]["points"][:4]
    pixels = [(28, 28), (68, 28), (28, 68), (68, 68)]
    for point, (u, v) in zip(saved["result"]["points"], pixels, strict=True):
        point.update(
            world_point_m=[u - 48.0, v - 48.0, 0.0], observed_pixel=[float(u), float(v)]
        )
    source_hash = hashlib.sha256((folder / "source.png").read_bytes()).hexdigest()
    target_hash = hashlib.sha256((folder / "target.png").read_bytes()).hexdigest()
    saved["provenance"]["photo_preview_hash"] = source_hash
    case = {
        "case_id": "translated-occluded",
        "project_group": "synthetic-texture-1",
        "split": "development",
        "reference_registration": saved,
        "reference_preview": {
            "filename": "source.png",
            "sha256": source_hash,
            "is_demo_data": True,
        },
        "target_preview": {
            "filename": "target.png",
            "sha256": target_hash,
            "is_demo_data": True,
        },
        "target_calibration": copy.deepcopy(saved["calibration"]),
        "calibration_labels": [],
        "evaluation_points": [
            {
                "reference_label": f"P{i + 1}",
                "matchability": "visible" if i < 3 else "unmatchable",
                "target_pixel": [float(u + 4), float(v - 3)] if i < 3 else None,
            }
            for i, (u, v) in enumerate(pixels)
        ],
        "label_provenance": "CC0 synthetic integer translation (+4,-3), +20 brightness; fourth patch occluded. Invented native references; no physical IFC/photo pair or genuine human review.",
        "confirm_target_labels_withheld": True,
    }
    recalculate(case)
    return {
        "schema_version": evaluation.EVALUATION_VERSION,
        "dataset_kind": "synthetic",
        "permission": {
            "evaluation_allowed": True,
            "reference": "Original CC0-1.0 synthetic development fixture; no real project data.",
        },
        "correctness_tolerance_px": 2.0,
        "cases": [case],
    }


@pytest.fixture
def dataset(tmp_path):
    return make_dataset(tmp_path), tmp_path


def test_actual_matcher_translation_occlusion_and_deterministic_report(dataset):
    document, folder = dataset
    before = copy.deepcopy(document)
    report = evaluation.evaluate(document, folder)
    metrics = report["splits"]["development"]
    assert metrics == {
        "point_count": 4,
        "visible_count": 3,
        "unmatchable_count": 1,
        "proposed_count": 3,
        "abstained_count": 1,
        "correct_proposal_count": 3,
        "incorrect_proposal_count": 0,
        "unmatchable_proposal_count": 0,
        "correct_rejection_count": 1,
        "proposal_precision": 1,
        "visible_match_recall": 1,
        "proposed_visible_rmse_px": 0,
        "all_visible_rmse_px": 0,
        "max_proposed_visible_error_px": 0,
        "status_counts": {"proposed": 3, "target_low_texture": 1},
    }
    assert report["splits"]["evaluation"]["point_count"] == 0
    assert report["splits"]["evaluation"]["proposal_precision"] is None
    assert report["splits"]["evaluation"]["all_visible_rmse_px"] is None
    assert report == evaluation.evaluate(document, folder)
    assert report["report_hash"] == evaluation.content_hash(
        {k: v for k, v in report.items() if k != "report_hash"}
    )
    assert document == before
    assert report["checks"]["preview_asset_bytes_verified"] is True
    assert report["checks"]["real_world_accuracy_established"] is False


def test_withheld_truth_never_reaches_matcher_and_wrong_labels_are_measured(
    dataset, monkeypatch
):
    document, folder = dataset
    real_matcher, calls = evaluation.match_pixels, []

    def spy(camera, points, reference_pixels, source, target):
        calls.append(copy.deepcopy((camera, points, reference_pixels)))
        return real_matcher(camera, points, reference_pixels, source, target)

    monkeypatch.setattr(evaluation, "match_pixels", spy)
    original = evaluation.evaluate(document, folder)
    document["cases"][0]["evaluation_points"][0]["target_pixel"] = [
        35.0,
        29.0,
    ]  # 3-4-5 error.
    report = evaluation.evaluate(document, folder)
    assert calls[0] == calls[1]
    assert all("target_pixel" not in json.dumps(call) for call in calls)
    points = report["cases"][0]["points"]
    assert [p["status"] for p in points] == [
        p["status"] for p in original["cases"][0]["points"]
    ]
    assert points[0]["error_px"] == 5
    metrics = report["splits"]["development"]
    assert metrics["incorrect_proposal_count"] == 1
    assert metrics["proposal_precision"] == pytest.approx(2 / 3)
    assert metrics["visible_match_recall"] == pytest.approx(2 / 3)
    assert metrics["all_visible_rmse_px"] == pytest.approx((25 / 3) ** 0.5)


def test_invisible_proposal_is_false_positive_and_visible_abstention_not_dropped(
    dataset,
):
    document, folder = dataset
    points = document["cases"][0]["evaluation_points"]
    points[0].update(matchability="unmatchable", target_pixel=None)
    points[3].update(matchability="visible", target_pixel=[72.0, 65.0])
    report = evaluation.evaluate(document, folder)
    metrics = report["splits"]["development"]
    assert metrics["unmatchable_proposal_count"] == 1
    assert metrics["incorrect_proposal_count"] == 1
    assert metrics["visible_match_recall"] == pytest.approx(2 / 3)
    assert metrics["proposed_visible_rmse_px"] == 0
    assert metrics["all_visible_rmse_px"] is None


def test_metrics_pool_by_point_not_mean_of_case_averages():
    good = {
        "status": "proposed",
        "matchability": "visible",
        "error_px": 0,
        "correct_proposal": True,
    }
    bad = {**good, "error_px": 5, "correct_proposal": False}
    metrics = evaluation.metrics([good] * 3 + [bad])
    assert metrics["proposed_visible_rmse_px"] == 2.5
    assert metrics["proposal_precision"] == 0.75
    assert evaluation.metrics([])["visible_match_recall"] is None
    assert (
        evaluation.metrics(
            [
                {
                    **good,
                    "status": "weak_match",
                    "error_px": None,
                    "correct_proposal": False,
                }
            ]
        )["all_visible_rmse_px"]
        is None
    )


@pytest.mark.parametrize(
    "defect",
    [
        "permission",
        "confirmation",
        "extra",
        "engine",
        "hash",
        "projection",
        "review",
        "review_id",
        "duplicate_label",
        "unknown_label",
        "missing_label",
        "overlap",
        "duplicate_world",
        "source_hash",
        "same_photo",
        "same_filename",
        "classification",
        "target_classification",
        "duplicate_case",
        "duplicate_target",
        "bounds",
        "missing_pixel",
        "unmatchable_pixel",
        "tolerance",
        "calibration",
        "calibration_confirmation",
    ],
)
def test_invalid_manifest_or_evidence_is_rejected(dataset, defect):
    document, folder = dataset
    case = document["cases"][0]
    saved = case["reference_registration"]
    if defect == "permission":
        document["permission"]["evaluation_allowed"] = False
    elif defect == "confirmation":
        case["confirm_target_labels_withheld"] = False
    elif defect == "extra":
        case["unexpected"] = "private data"
    elif defect == "engine":
        saved["engine_version"] = "unknown/1"
        rehash(case)
    elif defect == "hash":
        saved["name"] = "Changed"
    elif defect == "projection":
        saved["result"]["points"][0]["residual_px"] = 99
        rehash(case)
    elif defect == "review":
        saved["review_status"] = "rejected"
    elif defect == "review_id":
        saved["latest_review_id"] = None
    elif defect == "duplicate_label":
        case["evaluation_points"][1] = copy.deepcopy(case["evaluation_points"][0])
    elif defect == "unknown_label":
        case["evaluation_points"][0]["reference_label"] = "unknown"
    elif defect == "missing_label":
        case["evaluation_points"].pop()
    elif defect == "overlap":
        case["calibration_labels"] = ["P1"]
    elif defect == "duplicate_world":
        saved["result"]["points"][1]["world_point_m"] = saved["result"]["points"][0][
            "world_point_m"
        ]
        recalculate(case)
    elif defect == "source_hash":
        case["reference_preview"]["sha256"] = "a" * 64
    elif defect == "same_photo":
        case["target_preview"]["sha256"] = case["reference_preview"]["sha256"]
    elif defect == "same_filename":
        case["target_preview"]["filename"] = case["reference_preview"]["filename"]
    elif defect == "classification":
        document["dataset_kind"] = "real"
    elif defect == "target_classification":
        case["target_preview"]["is_demo_data"] = False
    elif defect == "duplicate_case":
        document["cases"].append(copy.deepcopy(case))
    elif defect == "duplicate_target":
        other = copy.deepcopy(case)
        other["case_id"] = "other"
        document["cases"].append(other)
    elif defect == "bounds":
        case["evaluation_points"][0]["target_pixel"] = [96.0, 10.0]
    elif defect == "missing_pixel":
        case["evaluation_points"][0]["target_pixel"] = None
    elif defect == "unmatchable_pixel":
        case["evaluation_points"][3]["target_pixel"] = [72.0, 65.0]
    elif defect == "tolerance":
        document["correctness_tolerance_px"] = True
    elif defect == "calibration":
        case["target_calibration"]["rotation_world_to_camera"][0][0] = 0.5
    else:
        case["target_calibration"]["confirm_preview_coordinates"] = False
    with pytest.raises(ValueError):
        evaluation.evaluate(document, folder)


def another_case(document):
    other = copy.deepcopy(document["cases"][0])
    other["case_id"] = "other"
    other["target_preview"].update(filename="other.png", sha256="f" * 64)
    document["cases"].append(other)
    return other


@pytest.mark.parametrize(
    "defect",
    [
        "group_split",
        "project_alias",
        "ifc_alias",
        "preview_alias",
        "source_alias",
        "filename_hash",
    ],
)
def test_cross_split_or_group_leakage_rejected_before_image_loading(
    dataset, defect, monkeypatch
):
    document, folder = dataset
    first = document["cases"][0]
    other = another_case(document)
    if defect == "group_split":
        other["split"] = "evaluation"
    elif defect == "project_alias":
        other["project_group"] = "other-group"
    elif defect in {"ifc_alias", "preview_alias", "source_alias"}:
        other["project_group"] = "other-group"
        saved = other["reference_registration"]
        saved["project_id"] = "00000000-0000-0000-0000-000000000001"
        if defect != "ifc_alias":
            saved["provenance"]["ifc_source_hash"] = "e" * 64
        if defect == "preview_alias":
            saved["provenance"]["photo_source_hash"] = "d" * 64
        else:
            saved["provenance"]["photo_preview_hash"] = "c" * 64
            other["reference_preview"].update(filename="different.png", sha256="c" * 64)
        rehash(other)
    else:
        other["target_preview"]["filename"] = first["target_preview"]["filename"]
    monkeypatch.setattr(
        evaluation,
        "load_preview",
        lambda *_: pytest.fail("leakage reached image decoder"),
    )
    with pytest.raises(ValueError):
        evaluation.evaluate(document, folder)


@pytest.mark.parametrize(
    "kind",
    [
        "symlink",
        "fifo",
        "directory",
        "oversize",
        "missing",
        "tampered",
        "jpeg",
        "rgba",
        "palette",
        "dimension",
        "corrupt",
        "large_dimensions",
    ],
)
def test_unsafe_or_unsupported_image_rejected(dataset, kind):
    document, folder = dataset
    path = folder / "target.png"
    path.unlink()
    if kind == "symlink":
        path.symlink_to(folder / "source.png")
    elif kind == "fifo":
        os.mkfifo(path)
    elif kind == "directory":
        path.mkdir()
    elif kind == "oversize":
        with path.open("wb") as handle:
            handle.truncate(evaluation.MAX_IMAGE_BYTES + 1)
    elif kind == "missing":
        pass
    elif kind in {"tampered", "corrupt"}:
        path.write_bytes(b"not a canonical PNG")
    else:
        mode, size = (
            ("RGBA" if kind == "rgba" else "P" if kind == "palette" else "RGB"),
            ((4097, 1) if kind == "large_dimensions" else (96, 96)),
        )
        Image.new(mode, size).save(path, format="JPEG" if kind == "jpeg" else "PNG")
    if (
        path.is_file()
        and not path.is_symlink()
        and kind not in {"oversize", "tampered"}
    ):
        document["cases"][0]["target_preview"]["sha256"] = hashlib.sha256(
            path.read_bytes()
        ).hexdigest()
    if kind == "dimension":
        document["cases"][0]["reference_registration"]["provenance"]["image_width"] = 97
        recalculate(document["cases"][0])
    with pytest.raises((ValueError, OSError)):
        evaluation.evaluate(document, folder)


@pytest.mark.parametrize(
    "filename",
    [
        "../source.png",
        "/tmp/source.png",
        "nested/source.png",
        "https://example.com/a.png",
        ".",
        "..",
    ],
)
def test_asset_names_cannot_escape_directory(dataset, filename):
    document, folder = dataset
    document["cases"][0]["target_preview"]["filename"] = filename
    with pytest.raises(ValueError):
        evaluation.evaluate(document, folder)


def test_dataset_budget_and_symlinked_asset_root(dataset, tmp_path, monkeypatch):
    document, folder = dataset
    monkeypatch.setattr(evaluation, "MAX_DATASET_BYTES", 1)
    with pytest.raises(ValueError, match="budget"):
        evaluation.evaluate(document, folder)
    link = tmp_path / "linked-root"
    link.symlink_to(folder, target_is_directory=True)
    with pytest.raises(OSError):
        evaluation.evaluate(document, link)


def test_private_output_redacts_notes_paths_actors_coordinates(dataset):
    document, folder = dataset
    document["permission"]["reference"] = "PRIVATE-PERMISSION"
    document["cases"][0]["label_provenance"] = "PRIVATE-LABEL-NOTES"
    raw = json.dumps(evaluation.evaluate(document, folder))
    for excluded in [
        "PRIVATE-PERMISSION",
        "PRIVATE-LABEL-NOTES",
        "actor_email",
        "world_point_m",
        "target_pixel",
        "observed_pixel",
        "rotation_world_to_camera",
        "source.png",
        str(folder),
    ]:
        assert excluded not in raw


@pytest.mark.parametrize(
    "raw", ['{"a":1,"a":2}', '{"x":NaN}', '{"x":Infinity}', '{"x":1e999}', "[]", "{"]
)
def test_cli_malformed_json_is_generic_and_quiet(tmp_path, capsys, raw):
    path = tmp_path / "manifest.json"
    path.write_text(raw)
    assert evaluation.main([str(path), "--assets", str(tmp_path)]) == 2
    capture = capsys.readouterr()
    assert capture.out == "" and capture.err == '{"status":"invalid_input"}\n'


def test_cli_private_exclusive_output_and_stdout(dataset, capsys):
    document, folder = dataset
    path, output = folder / "manifest.json", folder / "report.json"
    path.write_text(json.dumps(document))
    args = [str(path), "--assets", str(folder)]
    assert evaluation.main(args + ["--output", str(output)]) == 0
    assert stat.S_IMODE(output.stat().st_mode) == 0o600
    previous = output.read_bytes()
    assert evaluation.main(args + ["--output", str(output)]) == 3
    assert output.read_bytes() == previous
    assert capsys.readouterr().err == '{"status":"output_unavailable"}\n'
    assert evaluation.main(args) == 0
    assert json.loads(capsys.readouterr().out)["dataset_kind"] == "synthetic"
    link = folder / "output-link"
    link.symlink_to(output)
    assert evaluation.main(args + ["--output", str(link)]) == 3
    assert output.read_bytes() == previous


@pytest.mark.parametrize("kind", ["symlink", "fifo", "directory", "oversize"])
def test_manifest_file_boundary(tmp_path, kind):
    path = tmp_path / "manifest"
    if kind == "symlink":
        path.symlink_to(FIXTURES / "site-registrations/synthetic-evaluation.json")
    elif kind == "fifo":
        os.mkfifo(path)
    elif kind == "directory":
        path.mkdir()
    else:
        with path.open("wb") as handle:
            handle.truncate(evaluation.MAX_INPUT_BYTES + 1)
    assert evaluation.main([str(path), "--assets", str(tmp_path)]) == 2


def test_real_classification_and_review_flags_never_establish_accuracy(dataset):
    document, folder = dataset
    document["dataset_kind"] = "real"
    case = document["cases"][0]
    for key in ["reference_preview", "target_preview"]:
        case[key]["is_demo_data"] = False
    case["reference_registration"]["provenance"].update(
        photo_is_demo_data=False, model_is_demo_data=False
    )
    rehash(case)
    report = evaluation.evaluate(document, folder)
    assert report["dataset_kind"] == "real"
    assert report["checks"]["real_world_accuracy_established"] is False
    assert report["checks"]["review_authenticity_verified"] is False


@pytest.mark.parametrize("transform", ["rotation", "scale", "unrelated"])
def test_view_changes_abstain_without_hiding_missing_coverage(dataset, transform):
    document, folder = dataset
    case = document["cases"][0]
    with Image.open(folder / "source.png") as image:
        if transform == "rotation":
            target = image.transpose(Image.Transpose.ROTATE_90)
            pixels = [[28, 67], [28, 27], [68, 67], [68, 27]]
        elif transform == "scale":
            target = image.resize((144, 144), Image.Resampling.BILINEAR).crop(
                (24, 24, 120, 120)
            )
            pixels = [[18.25, 18.25], [78.25, 18.25], [18.25, 78.25], [78.25, 78.25]]
        else:
            target = Image.fromarray(
                np.random.default_rng(99).integers(0, 256, (96, 96), dtype=np.uint8)
            )
            pixels = [[28, 28], [68, 28], [28, 68], [68, 68]]
        target.save(folder / "target.png")
    case["target_preview"]["sha256"] = hashlib.sha256(
        (folder / "target.png").read_bytes()
    ).hexdigest()
    for truth, pixel in zip(case["evaluation_points"], pixels, strict=True):
        truth.update(matchability="visible", target_pixel=pixel)
    report = evaluation.evaluate(document, folder)
    metrics = report["splits"]["development"]
    assert metrics["visible_count"] == 4
    assert metrics["abstained_count"] == 4
    assert metrics["visible_match_recall"] == 0
    assert metrics["proposal_precision"] is None
    assert metrics["all_visible_rmse_px"] is None
    assert metrics["status_counts"] == {"weak_match": 4}


def test_calibration_points_are_excluded_and_reference_sharing_allowed(dataset):
    document, folder = dataset
    first = document["cases"][0]
    first["calibration_labels"] = ["P4"]
    first["evaluation_points"].pop()
    other = copy.deepcopy(first)
    other["case_id"] = "same-group-second-view"
    # Different target bytes; same physical project/reference must stay in its split.
    with Image.open(folder / "target.png") as target:
        array = np.asarray(target).copy()
    array[0, 0] = 1
    Image.fromarray(array).save(folder / "second.png")
    other["target_preview"].update(
        filename="second.png",
        sha256=hashlib.sha256((folder / "second.png").read_bytes()).hexdigest(),
    )
    document["cases"].append(other)
    report = evaluation.evaluate(document, folder)
    assert report["splits"]["development"]["point_count"] == 6
    assert report["splits"]["development"]["correct_proposal_count"] == 6


def test_supported_reference_cannot_claim_review_for_behind_camera_point(dataset):
    document, folder = dataset
    case = document["cases"][0]
    case["reference_registration"]["result"]["points"][0]["world_point_m"][2] = -20.0
    recalculate(case)
    with pytest.raises(ValueError):
        evaluation.evaluate(document, folder)


def test_retained_example_matches_regeneration_and_has_no_evaluation_holdout(tmp_path):
    document = make_dataset(tmp_path)
    retained = FIXTURES / "site-matches"
    assert document == json.loads((retained / "synthetic-matches.json").read_text())
    for name in ["source.png", "target.png"]:
        assert (tmp_path / name).read_bytes() == (retained / name).read_bytes()
    report = evaluation.evaluate(document, retained)
    assert report["splits"]["development"]["correct_proposal_count"] == 3
    assert report["splits"]["evaluation"]["point_count"] == 0


def test_independent_group_can_use_evaluation_split_and_pooled_metrics(dataset):
    document, folder = dataset
    other = copy.deepcopy(document["cases"][0])
    other.update(
        case_id="independent-synthetic-group",
        project_group="synthetic-texture-2",
        split="evaluation",
    )
    saved = other["reference_registration"]
    # Explicitly independent invented record identities and marker source hashes.
    from uuid import NAMESPACE_URL, uuid5

    for key in ["id", "project_id", "observation_id", "model_version_id"]:
        saved[key] = str(uuid5(NAMESPACE_URL, "match-evaluation-second-" + key))
    saved["provenance"].update(
        snapshot_id=str(uuid5(NAMESPACE_URL, "match-evaluation-second-snapshot")),
        ifc_source_hash="e" * 64,
        photo_source_hash="d" * 64,
    )
    for role, old_name, new_name in [
        ("reference_preview", "source.png", "source2.png"),
        ("target_preview", "target.png", "target2.png"),
    ]:
        with Image.open(folder / old_name) as image:
            array = np.asarray(image).copy() + 1
        Image.fromarray(array).save(folder / new_name)
        other[role].update(
            filename=new_name,
            sha256=hashlib.sha256((folder / new_name).read_bytes()).hexdigest(),
        )
    saved["provenance"]["photo_preview_hash"] = other["reference_preview"]["sha256"]
    rehash(other)
    document["cases"].append(other)
    report = evaluation.evaluate(document, folder)
    assert report["splits"]["evaluation"] == report["splits"]["development"]
    assert report["splits"]["evaluation"]["point_count"] == 4
    assert report["checks"]["real_world_accuracy_established"] is False


def test_scoring_tolerance_is_inclusive_and_recorded_without_changing_matches(dataset):
    document, folder = dataset
    document["cases"][0]["evaluation_points"][0]["target_pixel"] = [35.0, 29.0]
    document["correctness_tolerance_px"] = 5.0
    report = evaluation.evaluate(document, folder)
    assert report["correctness_tolerance_px"] == 5
    assert report["splits"]["development"]["correct_proposal_count"] == 3
    document["correctness_tolerance_px"] = 4.999
    report = evaluation.evaluate(document, folder)
    assert report["splits"]["development"]["correct_proposal_count"] == 2
    assert report["splits"]["development"]["proposed_count"] == 3


def test_one_source_registration_cannot_change_frozen_payload_between_cases(dataset):
    document, folder = dataset
    other = another_case(document)
    other["reference_registration"]["name"] = "Different immutable payload"
    rehash(other)
    with pytest.raises(ValueError, match="content hashes"):
        evaluation.evaluate(document, folder)
