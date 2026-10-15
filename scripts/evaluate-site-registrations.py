#!/usr/bin/env python3
"""Offline diagnostics over exported supplied-camera registrations; no inference."""

import argparse
import hashlib
import json
import math
import os
import stat
import sys
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

from app.sitetwin.registration_engine import ENGINE_VERSION, validate_and_project
from app.sitetwin.registration_schemas import SiteRegistrationRead

EVALUATION_VERSION = "site-registration-evaluation/1.0.0"
MAX_INPUT_BYTES = 8 * 1024 * 1024


def content_hash(value):
    raw = json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    )
    return hashlib.sha256(raw.encode()).hexdigest()


class Permission(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    evaluation_allowed: StrictBool
    reference: str = Field(min_length=1, max_length=1000)


class Case(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    case_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")
    project_group: str = Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")
    split: Literal["development", "evaluation"]
    registration: SiteRegistrationRead
    calibration_labels: list[str] = Field(max_length=20)
    evaluation_labels: list[str] = Field(min_length=4, max_length=24)
    label_provenance: str = Field(min_length=1, max_length=2000)
    confirm_evaluation_labels_withheld: StrictBool

    @model_validator(mode="after")
    def validate_evidence(self):
        saved = self.registration
        frozen = saved.model_dump(
            mode="json", exclude={"content_hash", "review_status", "latest_review_id"}
        )
        if saved.engine_version != ENGINE_VERSION or saved.content_hash != content_hash(
            frozen
        ):
            raise ValueError("Unsupported engine or inconsistent registration hash")
        calibration = saved.calibration.model_dump(mode="json")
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
        computed = validate_and_project(
            calibration,
            points,
            saved.provenance.image_width,
            saved.provenance.image_height,
        )
        if computed != saved.result.model_dump(mode="json"):
            raise ValueError(
                "Saved diagnostics differ from the pinned projection engine"
            )
        calibration_labels, evaluation_labels = (
            set(self.calibration_labels),
            set(self.evaluation_labels),
        )
        labels = {point["label"] for point in points}
        if (
            not self.confirm_evaluation_labels_withheld
            or len(calibration_labels) != len(self.calibration_labels)
            or len(evaluation_labels) != len(self.evaluation_labels)
            or calibration_labels & evaluation_labels
            or calibration_labels | evaluation_labels != labels
        ):
            raise ValueError(
                "Declare disjoint complete label partitions and withheld evaluation labels"
            )
        used_world = {
            tuple(point["world_point_m"])
            for point in points
            if point["label"] in calibration_labels
        }
        if any(
            tuple(point["world_point_m"]) in used_world
            for point in points
            if point["label"] in evaluation_labels
        ):
            raise ValueError(
                "The same spatial point cannot be both calibration and evaluation data"
            )
        if len({tuple(point["world_point_m"]) for point in points}) != len(points):
            raise ValueError(
                "Choose distinct spatial references, not duplicate mesh corners"
            )
        return self


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["site-registration-evaluation/1.0.0"]
    dataset_kind: Literal["synthetic", "real"]
    permission: Permission
    cases: list[Case] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def validate_dataset(self):
        if not self.permission.evaluation_allowed:
            raise ValueError("Explicit evaluation permission is required")
        identities, registrations, photos = set(), set(), set()
        group_splits, project_groups, model_splits = {}, {}, {}
        for case in self.cases:
            saved = case.registration
            photo = saved.provenance.photo_source_hash
            model = saved.provenance.ifc_source_hash
            if (
                case.case_id in identities
                or saved.id in registrations
                or photo in photos
            ):
                raise ValueError("Duplicate case, registration or original photograph")
            identities.add(case.case_id)
            registrations.add(saved.id)
            photos.add(photo)
            if group_splits.setdefault(case.project_group, case.split) != case.split:
                raise ValueError(
                    "A project group cannot cross development/evaluation splits"
                )
            if (
                project_groups.setdefault(saved.project_id, case.project_group)
                != case.project_group
            ):
                raise ValueError(
                    "A saved project cannot be assigned multiple project groups"
                )
            if model_splits.setdefault(model, case.split) != case.split:
                raise ValueError("The same IFC source cannot cross dataset splits")
            demo = self.dataset_kind == "synthetic"
            if (
                saved.provenance.photo_is_demo_data != demo
                or saved.provenance.model_is_demo_data != demo
            ):
                raise ValueError(
                    "Photo and model classifications must match the declared dataset kind"
                )
        return self


def metrics(points):
    unsupported = sum(point["status"] != "projected" for point in points)
    residuals = [point["residual_px"] for point in points]
    complete = bool(points) and not unsupported
    return {
        "point_count": len(points),
        "projected_count": len(points) - unsupported,
        "unsupported_count": unsupported,
        "rmse_px": math.sqrt(
            math.fsum(value * value for value in residuals) / len(points)
        )
        if complete
        else None,
        "max_residual_px": max(residuals) if complete else None,
    }


def evaluate(document):
    manifest = Manifest.model_validate(document)
    cases, split_points = [], {"development": [], "evaluation": []}
    for case in manifest.cases:
        saved = case.registration
        selected = [
            point.model_dump(mode="json")
            for point in saved.result.points
            if point.label in case.evaluation_labels
        ]
        split_points[case.split].extend(selected)
        cases.append(
            {
                "case_id": case.case_id,
                "project_group": case.project_group,
                "split": case.split,
                "registration_id": str(saved.id),
                "registration_hash": saved.content_hash,
                "source_hashes": saved.provenance.model_dump(
                    include={
                        "photo_source_hash",
                        "photo_preview_hash",
                        "ifc_source_hash",
                        "snapshot_hash",
                        "viewer_hash",
                    }
                ),
                "calibration_label_count": len(case.calibration_labels),
                "evaluation_metrics": metrics(selected),
            }
        )
    report = {
        "schema_version": EVALUATION_VERSION,
        "engine_version": ENGINE_VERSION,
        "status": "evaluated",
        "dataset_kind": manifest.dataset_kind,
        "manifest_content_hash": content_hash(manifest.model_dump(mode="json")),
        "checks": {
            "saved_hashes_and_projection_consistent": True,
            "permission_independently_verified": False,
            "label_independence_verified": False,
            "source_asset_bytes_verified": False,
            "real_world_accuracy_established": False,
        },
        "cases": cases,
        "splits": {split: metrics(points) for split, points in split_points.items()},
        "limitations": [
            "Permission, label provenance and withheld status are operator declarations.",
            "Source bytes, visibility, physical correspondence and near-duplicate scenes are not verified.",
            "Supplied-camera pixel diagnostics only; no pose fitting, detection, approval or progress measurement.",
            "No acceptance threshold or accuracy claim is inferred, including for zero residuals.",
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


def reject_constant(_):
    raise ValueError("Nonfinite JSON number")


def finite_float(value):
    result = float(value)
    if not math.isfinite(result):
        raise ValueError("Nonfinite JSON number")
    return result


def load_document(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_INPUT_BYTES:
            raise ValueError("Input must be a bounded regular JSON file")
        raw = handle.read(MAX_INPUT_BYTES + 1)
    if len(raw) != info.st_size or len(raw) > MAX_INPUT_BYTES:
        raise ValueError("Input changed or exceeded its size limit")
    return json.loads(
        raw,
        object_pairs_hook=unique_object,
        parse_constant=reject_constant,
        parse_float=finite_float,
    )


def write_report(path, report):
    # Exclusive creation prevents accidental overwrite and symlink following.
    with open(path, "x", encoding="utf-8", opener=private_file) as handle:
        handle.write(report)


def private_file(path, flags):
    return os.open(path, flags, 0o600)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument(
        "--output", type=Path, help="Create a new private report; default stdout"
    )
    args = parser.parse_args(argv)
    try:
        report = (
            json.dumps(
                evaluate(load_document(args.manifest)), indent=2, allow_nan=False
            )
            + "\n"
        )
    except (ValueError, OSError, RecursionError, OverflowError):
        print('{"status":"invalid_input"}', file=sys.stderr)
        return 2
    try:
        if args.output:
            write_report(args.output, report)
        else:
            print(report, end="")
    except OSError:
        print('{"status":"output_unavailable"}', file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
