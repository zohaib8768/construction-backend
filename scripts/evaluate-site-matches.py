#!/usr/bin/env python3
"""Offline evaluation of the pinned reference-photo matcher on withheld labels."""

import argparse
import hashlib
import io
import json
import math
import os
import stat
import sys
import warnings
from collections import Counter
from pathlib import Path
from typing import Literal

import numpy as np
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

from app.sitetwin.match_engine import ENGINE_VERSION, PARAMETERS, match_pixels
from app.sitetwin.registration_engine import (
    ENGINE_VERSION as REGISTRATION_ENGINE,
)
from app.sitetwin.registration_engine import validate_and_project, validate_calibration
from app.sitetwin.registration_schemas import (
    RegistrationNumber,
    RegistrationPixel,
    SiteRegistrationCalibration,
    SiteRegistrationRead,
)

EVALUATION_VERSION = "site-match-evaluation/1.0.0"
MAX_INPUT_BYTES = 8 * 1024 * 1024
MAX_IMAGE_BYTES = 32 * 1024 * 1024
MAX_DATASET_BYTES = 128 * 1024 * 1024


def content_hash(value):
    return hashlib.sha256(
        json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
            allow_nan=False,
        ).encode()
    ).hexdigest()


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Permission(StrictModel):
    evaluation_allowed: StrictBool
    reference: str = Field(min_length=1, max_length=1000)


class PreviewAsset(StrictModel):
    # Flat names only: no URL, traversal, absolute path or nested symlink.
    filename: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}$")
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    is_demo_data: StrictBool


class EvaluationPoint(StrictModel):
    reference_label: str = Field(min_length=1, max_length=100)
    matchability: Literal["visible", "unmatchable"]
    target_pixel: RegistrationPixel | None

    @model_validator(mode="after")
    def label_missingness(self):
        if (self.target_pixel is not None) != (self.matchability == "visible"):
            raise ValueError("Only visible references require a withheld target pixel")
        return self


class Case(StrictModel):
    case_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")
    project_group: str = Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")
    split: Literal["development", "evaluation"]
    reference_registration: SiteRegistrationRead
    reference_preview: PreviewAsset
    target_preview: PreviewAsset
    target_calibration: SiteRegistrationCalibration
    calibration_labels: list[str] = Field(max_length=24)
    evaluation_points: list[EvaluationPoint] = Field(min_length=1, max_length=24)
    label_provenance: str = Field(min_length=1, max_length=2000)
    confirm_target_labels_withheld: StrictBool

    @model_validator(mode="after")
    def validate_reference(self):
        saved = self.reference_registration
        frozen = saved.model_dump(
            mode="json", exclude={"content_hash", "review_status", "latest_review_id"}
        )
        if (
            saved.engine_version != REGISTRATION_ENGINE
            or saved.content_hash != content_hash(frozen)
            or saved.review_status != "verified"
            or saved.latest_review_id is None
            or saved.result.unsupported_count != 0
        ):
            raise ValueError(
                "Require an internally consistent, declared reviewed reference"
            )
        points = [
            point.model_dump(
                mode="json",
                include={
                    "label",
                    "element_id",
                    "vertex_index",
                    "world_point_m",
                    "observed_pixel",
                },
            )
            for point in saved.result.points
        ]
        if validate_and_project(
            saved.calibration.model_dump(mode="json"),
            points,
            saved.provenance.image_width,
            saved.provenance.image_height,
        ) != saved.result.model_dump(mode="json"):
            raise ValueError("Saved projection diagnostics are inconsistent")
        labels = {point["label"] for point in points}
        calibration = set(self.calibration_labels)
        evaluation = {point.reference_label for point in self.evaluation_points}
        if (
            not self.confirm_target_labels_withheld
            or len(calibration) != len(self.calibration_labels)
            or len(evaluation) != len(self.evaluation_points)
            or calibration & evaluation
            or calibration | evaluation != labels
            or len({tuple(point["world_point_m"]) for point in points}) != len(points)
        ):
            raise ValueError(
                "Declare distinct, disjoint complete labels and withheld targets"
            )
        if (
            self.reference_preview.sha256 != saved.provenance.photo_preview_hash
            or self.reference_preview.sha256 == self.target_preview.sha256
            or self.reference_preview.filename == self.target_preview.filename
        ):
            raise ValueError(
                "Reference preview must match provenance and differ from target"
            )
        return self


class Manifest(StrictModel):
    schema_version: Literal["site-match-evaluation/1.0.0"]
    dataset_kind: Literal["synthetic", "real"]
    permission: Permission
    correctness_tolerance_px: RegistrationNumber = Field(gt=0, le=1000)
    cases: list[Case] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def validate_dataset(self):
        if not self.permission.evaluation_allowed:
            raise ValueError("Explicit evaluation permission is required")
        case_ids, targets = set(), set()
        group_splits, project_groups, evidence_groups, filenames = {}, {}, {}, {}
        record_groups, registration_hashes = {}, {}
        for case in self.cases:
            saved = case.reference_registration
            if case.case_id in case_ids or case.target_preview.sha256 in targets:
                raise ValueError("Duplicate case or target preview")
            case_ids.add(case.case_id)
            targets.add(case.target_preview.sha256)
            if group_splits.setdefault(case.project_group, case.split) != case.split:
                raise ValueError("A physical project group cannot cross splits")
            if (
                project_groups.setdefault(saved.project_id, case.project_group)
                != case.project_group
            ):
                raise ValueError("An exported project cannot have multiple groups")
            for kind, identity in (
                ("registration", saved.id),
                ("observation", saved.observation_id),
                ("model", saved.model_version_id),
                ("snapshot", saved.provenance.snapshot_id),
            ):
                if (
                    record_groups.setdefault((kind, identity), case.project_group)
                    != case.project_group
                ):
                    raise ValueError(
                        "Shared exported records must remain in one project group"
                    )
            if (
                registration_hashes.setdefault(saved.id, saved.content_hash)
                != saved.content_hash
            ):
                raise ValueError(
                    "One immutable registration cannot have different content hashes"
                )
            evidence = [
                saved.provenance.ifc_source_hash,
                saved.provenance.photo_source_hash,
                case.reference_preview.sha256,
                case.target_preview.sha256,
            ]
            for digest in evidence:
                if (
                    evidence_groups.setdefault(digest, case.project_group)
                    != case.project_group
                ):
                    raise ValueError(
                        "Shared source evidence must stay in one project group"
                    )
            demo = self.dataset_kind == "synthetic"
            if any(
                flag != demo
                for flag in (
                    saved.provenance.photo_is_demo_data,
                    saved.provenance.model_is_demo_data,
                    case.reference_preview.is_demo_data,
                    case.target_preview.is_demo_data,
                )
            ):
                raise ValueError(
                    "All source classifications must match the dataset kind"
                )
            for asset in (case.reference_preview, case.target_preview):
                if filenames.setdefault(asset.filename, asset.sha256) != asset.sha256:
                    raise ValueError(
                        "One asset filename cannot declare different hashes"
                    )
        return self


def read_regular(path, limit, *, directory_fd=None):
    descriptor = os.open(
        path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd
    )
    with os.fdopen(descriptor, "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= limit:
            raise ValueError("Input must be a bounded regular file")
        raw = handle.read(limit + 1)
    if len(raw) != info.st_size or len(raw) > limit:
        raise ValueError("Input changed or exceeded its size limit")
    return raw


def load_preview(asset, directory_fd):
    raw = read_regular(asset.filename, MAX_IMAGE_BYTES, directory_fd=directory_fd)
    if hashlib.sha256(raw).hexdigest() != asset.sha256:
        raise ValueError("Preview bytes differ from the declared hash")
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        with Image.open(io.BytesIO(raw)) as image:
            width, height = image.size
            if (
                image.format != "PNG"
                or image.mode not in {"L", "RGB", "RGBA"}
                or getattr(image, "n_frames", 1) != 1
                or not (1 <= width <= 4096 and 1 <= height <= 4096)
                or width * height > 12000000
                or "transparency" in image.info
            ):
                raise ValueError("Require a bounded opaque canonical PNG preview")
            image.load()
            if image.mode == "RGBA" and image.getchannel("A").getextrema() != (
                255,
                255,
            ):
                raise ValueError("Transparent previews are unsupported")
            gray = np.asarray(image.convert("L"), dtype=np.uint8).copy()
    return gray, len(raw)


def metrics(points):
    visible = [p for p in points if p["matchability"] == "visible"]
    proposed = [p for p in points if p["status"] == "proposed"]
    errors = [p["error_px"] for p in proposed if p["error_px"] is not None]
    correct = sum(p["correct_proposal"] for p in points)
    unmatchable = len(points) - len(visible)
    return {
        "point_count": len(points),
        "visible_count": len(visible),
        "unmatchable_count": unmatchable,
        "proposed_count": len(proposed),
        "abstained_count": len(points) - len(proposed),
        "correct_proposal_count": correct,
        "incorrect_proposal_count": len(proposed) - correct,
        "unmatchable_proposal_count": sum(
            p["matchability"] == "unmatchable" for p in proposed
        ),
        "correct_rejection_count": sum(
            p["matchability"] == "unmatchable" and p["status"] != "proposed"
            for p in points
        ),
        "proposal_precision": correct / len(proposed) if proposed else None,
        "visible_match_recall": correct / len(visible) if visible else None,
        "proposed_visible_rmse_px": math.sqrt(
            math.fsum(e * e for e in errors) / len(errors)
        )
        if errors
        else None,
        "all_visible_rmse_px": math.sqrt(
            math.fsum(e * e for e in errors) / len(visible)
        )
        if visible and len(errors) == len(visible)
        else None,
        "max_proposed_visible_error_px": max(errors) if errors else None,
        "status_counts": dict(sorted(Counter(p["status"] for p in points).items())),
    }


def evaluate(document, asset_directory):
    manifest = Manifest.model_validate(document)
    cases, splits = [], {"development": [], "evaluation": []}
    total_bytes = 0
    directory_fd = os.open(
        asset_directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    )
    try:
        for case in manifest.cases:
            source, source_bytes = load_preview(case.reference_preview, directory_fd)
            target, target_bytes = load_preview(case.target_preview, directory_fd)
            total_bytes += source_bytes + target_bytes
            if total_bytes > MAX_DATASET_BYTES:
                raise ValueError("Dataset exceeds the per-run encoded-image budget")
            saved = case.reference_registration
            if source.shape != (
                saved.provenance.image_height,
                saved.provenance.image_width,
            ):
                raise ValueError(
                    "Source preview dimensions differ from saved provenance"
                )
            height, width = target.shape
            calibration = case.target_calibration.model_dump(mode="json")
            validate_calibration(calibration, width, height)
            references = {point.label: point for point in saved.result.points}
            selected = [
                references[point.reference_label] for point in case.evaluation_points
            ]
            # Withheld target labels never enter the matcher or camera fitting.
            result = match_pixels(
                calibration,
                [
                    point.model_dump(
                        mode="json",
                        include={
                            "label",
                            "element_id",
                            "vertex_index",
                            "world_point_m",
                        },
                    )
                    for point in selected
                ],
                [list(point.observed_pixel) for point in selected],
                source,
                target,
            )
            evaluated = []
            for index, (truth, prediction) in enumerate(
                zip(case.evaluation_points, result["points"], strict=True), start=1
            ):
                pixel = truth.target_pixel
                if pixel is not None and not (
                    0 <= pixel[0] < width and 0 <= pixel[1] < height
                ):
                    raise ValueError(
                        "Withheld pixel must use the target preview coordinates"
                    )
                proposed = prediction["status"] == "proposed"
                error = (
                    math.dist(prediction["observed_pixel"], pixel)
                    if proposed and pixel
                    else None
                )
                evaluated.append(
                    {
                        "point_index": index,
                        "matchability": truth.matchability,
                        "status": prediction["status"],
                        "error_px": error,
                        "correct_proposal": proposed
                        and error is not None
                        and error <= manifest.correctness_tolerance_px,
                    }
                )
            splits[case.split].extend(evaluated)
            cases.append(
                {
                    "case_id": case.case_id,
                    "project_group": case.project_group,
                    "split": case.split,
                    "registration_hash": saved.content_hash,
                    "source_hashes": {
                        "reference_preview": case.reference_preview.sha256,
                        "target_preview": case.target_preview.sha256,
                        "ifc_source": saved.provenance.ifc_source_hash,
                    },
                    "points": evaluated,
                    "metrics": metrics(evaluated),
                }
            )
    finally:
        os.close(directory_fd)
    report = {
        "schema_version": EVALUATION_VERSION,
        "engine_version": ENGINE_VERSION,
        "parameters": dict(PARAMETERS),
        "status": "evaluated",
        "dataset_kind": manifest.dataset_kind,
        "correctness_tolerance_px": manifest.correctness_tolerance_px,
        "manifest_content_hash": content_hash(manifest.model_dump(mode="json")),
        "checks": {
            "reference_hashes_and_projection_consistent": True,
            "preview_asset_bytes_verified": True,
            "withheld_targets_passed_to_matcher": False,
            "permission_independently_verified": False,
            "label_independence_verified": False,
            "review_authenticity_verified": False,
            "ifc_vertex_source_bytes_verified": False,
            "real_world_accuracy_established": False,
        },
        "cases": cases,
        "splits": {split: metrics(points) for split, points in splits.items()},
        "limitations": [
            "Permission, reviewed status, native vertices and label independence are declarations.",
            "Exact hash/group checks cannot discover undeclared related scenes, crops or revisions.",
            "Conditional proposal error excludes abstentions; inspect recall and all-visible missingness.",
            "Tolerance scores proposals only; it is not a calibrated production acceptance threshold.",
            "No semantic identification, visibility inference, training, approval or progress measurement.",
        ],
    }
    return {**report, "report_hash": content_hash(report)}


def unique_object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("Duplicate JSON key")
        value[key] = item
    return value


def finite_float(value):
    result = float(value)
    if not math.isfinite(result):
        raise ValueError("Nonfinite JSON number")
    return result


def reject_constant(_):
    raise ValueError("Nonfinite JSON number")


def load_document(path):
    return json.loads(
        read_regular(path, MAX_INPUT_BYTES),
        object_pairs_hook=unique_object,
        parse_constant=reject_constant,
        parse_float=finite_float,
    )


def private_file(path, flags):
    return os.open(path, flags, 0o600)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument(
        "--assets", required=True, type=Path, help="Read-only preview directory"
    )
    parser.add_argument(
        "--output", type=Path, help="Exclusively create a private report"
    )
    args = parser.parse_args(argv)
    try:
        report = (
            json.dumps(
                evaluate(load_document(args.manifest), args.assets),
                indent=2,
                allow_nan=False,
            )
            + "\n"
        )
    except (
        ValueError,
        OSError,
        RecursionError,
        OverflowError,
        Image.DecompressionBombWarning,
        Image.DecompressionBombError,
    ):
        print('{"status":"invalid_input"}', file=sys.stderr)
        return 2
    try:
        if args.output:
            with open(
                args.output, "x", encoding="utf-8", opener=private_file
            ) as handle:
                handle.write(report)
        else:
            print(report, end="")
    except OSError:
        print('{"status":"output_unavailable"}', file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
