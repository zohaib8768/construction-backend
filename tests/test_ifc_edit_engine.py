"""Genuine native/sandbox acceptance using licensed IFC and labelled test mutations."""

import base64
import hashlib
from uuid import uuid4

import numpy as np
import pytest
from pydantic import ValidationError

from app.models.edit_schemas import EditApply, EditInput
from app.models.ifc_sandbox import SandboxError, edit_isolated, parse_isolated
from tests.test_ifc import INCH_RAW, changed_step


def run(tmp_path, raw=INCH_RAW, delta=(1.0, 0.5, 0.0)):
    source = tmp_path / f"{uuid4()}.ifc"
    source.write_bytes(raw)
    result = edit_isolated(source, hashlib.sha256(raw).hexdigest(), 71, delta)
    assert source.read_bytes() == raw
    return result


def test_native_inch_edit_reproducible_volume_and_world_translation(tmp_path):
    first, second = run(tmp_path), run(tmp_path)
    assert first == second and first["status"] == "validated"
    proof = first["validation"]
    assert proof["native_version"] == "0.9.0"
    assert proof["selected_vertex_count"] == 8
    assert float(proof["selected_volume_before_m3"]) == pytest.approx(0.125852652)
    assert proof["selected_volume_before_m3"] == proof["selected_volume_after_m3"]
    edited = tmp_path / "edited.ifc"
    edited.write_bytes(base64.b64decode(first["edited_base64"]))
    assert hashlib.sha256(edited.read_bytes()).hexdigest() == first["output_hash"]
    parsed = parse_isolated(edited, first["output_hash"])
    original = tmp_path / "original.ifc"
    original.write_bytes(INCH_RAW)
    before = parse_isolated(original, hashlib.sha256(INCH_RAW).hexdigest())
    assert np.array(parsed["viewer"]["origin_m"]) - np.array(
        before["viewer"]["origin_m"]
    ) == pytest.approx([1, 0.5, 0])
    assert parsed["viewer"]["meshes"][0]["positions"] == pytest.approx(
        before["viewer"]["meshes"][0]["positions"]
    )


def test_rotated_parent_world_vector_and_shared_placement_preserve_other_column(tmp_path):
    raw = changed_step(
        INCH_RAW,
        replacements=[(b"IFCAXIS2PLACEMENT3D(#68,$,$)", b"IFCAXIS2PLACEMENT3D(#68,#119,#290)")],
        inserted="""
#290=IFCDIRECTION((0.,1.,0.));
#72=IFCCOLUMN('1WUGYBphrFv8aLIFJCmiIk',$,'Shared placement column',$,$,#121,#111,$,.COLUMN.);
""",
    )
    result = run(tmp_path, raw)
    assert result["status"] == "validated", result
    assert result["validation"]["all_element_count"] == 2
    assert result["validation"]["other_elements_unchanged"] == 1
    assert result["validation"]["max_vertex_error_m"] < 1e-7


@pytest.mark.parametrize(
    "replacement,inserted,reason",
    [
        ((b"IFCCOLUMN(", b"IFCBEAM("), "", "Only uniquely identified"),
        (
            (
                b"IFCCONVERSIONBASEDUNIT(#14,.LENGTHUNIT.,'inch',#13)",
                b"IFCCONVERSIONBASEDUNIT(#14,.LENGTHUNIT.,'inch',$)",
            ),
            "",
            "length unit",
        ),
        (None, "#290=IFCLOCALPLACEMENT(#121,#126);", "child placements"),
        (
            None,
            "#72=IFCCOLUMN('1WUGYBphrFv8aLIFJCmiIk',$,'Other',$,$,#121,#111,$,.COLUMN.);\n#290=IFCRELCONNECTSELEMENTS('0WUGYBphrFv8aLIFJCmiIk',$,$,$,$,#71,#72);",
            "Connected",
        ),
        ((b"((1,3,2),(1,4,3),", b"((1,4,3),"), "", "closed native geometry volume"),
    ],
)
def test_unsupported_edits_return_reason_without_artifact(tmp_path, replacement, inserted, reason):
    raw = changed_step(
        INCH_RAW, replacements=[replacement] if replacement else [], inserted=inserted
    )
    result = run(tmp_path, raw)
    assert result["status"] == "unsupported" and reason in result["reason"]
    assert result["output_hash"] is None and "edited_base64" not in result


@pytest.mark.parametrize(
    "delta", [(0, 0, 0), (11, 0, 0), (True, 0, 0), (float("nan"), 0, 0), (0, 0)]
)
def test_schema_rejects_nonfinite_boolean_zero_or_unbounded_vector(delta):
    with pytest.raises(ValidationError):
        EditInput(element_id=uuid4(), source_hash="a" * 64, translation_m=delta)


def test_apply_requires_explicit_review_and_rejects_unknown_authoring_operations():
    values = dict(
        element_id=uuid4(),
        source_hash="a" * 64,
        translation_m=[1, 0, 0],
        expected_output_hash="b" * 64,
        expected_proof_hash="c" * 64,
        reason="Reviewed move",
        idempotency_key=uuid4(),
    )
    with pytest.raises(ValidationError):
        EditApply(**values, confirm_human_review=False)
    with pytest.raises(ValidationError):
        EditApply(**values, confirm_human_review=True, rotation=90)


def test_edit_rechecks_source_hash_in_same_fail_closed_sandbox(tmp_path):
    source = tmp_path / "source.ifc"
    source.write_bytes(INCH_RAW)
    with pytest.raises(SandboxError) as error:
        edit_isolated(source, "0" * 64, 71, [1, 0, 0])
    assert error.value.code == "source_integrity"


def test_nonrigid_placement_axes_are_explicitly_unsupported(tmp_path):
    raw = changed_step(
        INCH_RAW, replacements=[(b"IFCDIRECTION((1.,0.,0.))", b"IFCDIRECTION((1.,0.,1.))")]
    )
    result = run(tmp_path, raw)
    assert result["status"] == "unsupported" and "rigid placement" in result["reason"]
