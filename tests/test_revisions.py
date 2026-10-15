"""Genuine synthetic IFC imports, immutable comparisons and explicit human review."""

import asyncio
import copy
import hashlib
import json
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from app.audit.models import AuditEvent
from app.core.db import session_factory
from app.models.revision_models import IfcComparison
from app.models.revision_service import read_comparison
from app.reports.revision_models import ComparisonReview
from app.reports.revision_service import read_review
from tests.conftest import create_project, new_client, register, write
from tests.test_assistant import login, provision
from tests.test_concept import FIXTURE_ROOT, concept_input, saved_concept
from tests.test_ifc import completed, upload

ROOT = FIXTURE_ROOT / "revisions"


@pytest.fixture(autouse=True)
def isolate_revision_import_dispatch(monkeypatch):
    async def no_broker(_):
        return False

    monkeypatch.setattr("app.models.ifc_tasks.dispatch_job", no_broker)


def base(project):
    return f"/api/v1/projects/{project['id']}/ifc-comparisons"


async def imports(client, project, before="clean-before.ifc", after="clean-after.ifc"):
    models = []
    for filename in [before, after]:
        response = await upload(
            client,
            project,
            (ROOT / filename).read_bytes(),
            filename=filename,
            meta=dict(
                name="Synthetic test-only " + filename,
                source="fixtures/revisions — original deterministic CC0 test-only data",
                is_demo_data=True,
                idempotency_key=str(uuid4()),
            ),
        )
        assert response.status_code == 202, response.text
        _, model = await completed(client, project, response.json())
        models.append(model)
    return models


async def compare(client, project, before, after, **changes):
    return await write(
        client,
        "POST",
        base(project) + "/",
        json=dict(
            name="Synthetic human-reviewed revision",
            before_model_version_id=before["id"],
            after_model_version_id=after["id"],
        )
        | changes,
    )


async def setup(client, *, before="clean-before.ifc", after="clean-after.ifc", **changes):
    await register(client)
    project = await create_project(client)
    old, new = await imports(client, project, before, after)
    response = await compare(client, project, old, new, **changes)
    assert response.status_code == 201, response.text
    return project, old, new, response.json()


async def review(
    client,
    project,
    comparison,
    *,
    decision="comment",
    expected=None,
    confirm=True,
    comment="Explicit synthetic review; no engineering certification.",
):
    return await write(
        client,
        "POST",
        base(project) + f"/{comparison['id']}/reviews/",
        json=dict(
            decision=decision, comment=comment, expected_review_id=expected, confirm_review=confirm
        ),
    )


async def report(client, project, comparison, *, format="json", review_id=None):
    params = dict(format=format)
    if review_id:
        params["review_id"] = review_id
    return await client.get(base(project) + f"/{comparison['id']}/report/", params=params)


def resolve(root, pointer):
    value = root
    for token in pointer.lstrip("/").split("/"):
        token = token.replace("~1", "/").replace("~0", "~")
        value = value[int(token)] if isinstance(value, list) else value[token]
    return value


def canonical_hash(value):
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
        ).encode()
    ).hexdigest()


def test_synthetic_revision_attribution_and_pinned_bytes_are_explicit():
    metadata = json.loads((ROOT / "metadata.json").read_text())
    assert metadata["is_demo_data"] is True and metadata["license"] == "CC0-1.0"
    assert (
        "synthetic" in metadata["source"] and "test-only" in (ROOT / "ATTRIBUTION.md").read_text()
    )
    for entry in metadata["files"]:
        raw = (ROOT / entry["name"]).read_bytes()
        assert raw.startswith(b"ISO-10303-21;") and b"FILE_SCHEMA(('IFC4'))" in raw
        assert (
            len(raw) == entry["size_bytes"] and hashlib.sha256(raw).hexdigest() == entry["sha256"]
        )


async def test_real_ifc_pair_preserves_exact_sources_semantic_changes_and_reordered_unchanged(
    client,
):
    project, before, after, comparison = await setup(client)
    result = comparison["result"]
    assert result["before"] == before and result["after"] == after
    assert result["counts"] == dict(
        added=1,
        removed=1,
        changed=1,
        unchanged=1,
        ambiguous=0,
        unmatched=0,
        before_elements=3,
        after_elements=3,
        matched_pairs=2,
    )
    assert result["approval_blockers"] == [] and result["recalculation_required"] is True
    assert comparison["content_hash"] == canonical_hash(result)
    changed = next(entry for entry in result["entries"] if entry["category"] == "changed")
    paths = {change["path"] for change in changed["changes"]}
    assert any("FireRating" in path for path in paths)
    assert any("net_volume" in path for path in paths)
    assert any("net_area" in path for path in paths)
    assert any(
        change["before"] == "IfcWall" and change["after"] == "IfcColumn"
        for change in changed["changes"]
    )
    assert any(
        change["before"] is None and change["after"] == "10" for change in changed["changes"]
    )
    for change in changed["changes"]:
        for side in ["before", "after"]:
            pointer = change[side + "_pointer"]
            if change[side + "_present"]:
                assert pointer is not None and resolve(result, pointer) == change[side]
            else:
                assert pointer is None and change[side] is None
    unchanged = next(entry for entry in result["entries"] if entry["category"] == "unchanged")
    old = next(
        element
        for element in before["snapshot"]["elements"]
        if element["id"] == unchanged["before_element_ids"][0]
    )
    new = next(
        element
        for element in after["snapshot"]["elements"]
        if element["id"] == unchanged["after_element_ids"][0]
    )
    assert old["express_id"] != new["express_id"]
    assert old["properties"][0]["express_id"] != new["properties"][0]["express_id"]
    assert unchanged["changes"] == []
    again = await compare(client, project, before, after, name="Different presentation name")
    assert again.status_code == 201, again.text
    assert (
        again.json()["id"] != comparison["id"]
        and again.json()["content_hash"] == comparison["content_hash"]
    )
    for model in [before, after]:
        assert (
            await client.get(f"/api/v1/projects/{project['id']}/ifc-models/{model['id']}/")
        ).json() == model
    assert result["warnings"] and result["exclusions"]


async def test_duplicate_and_missing_original_guids_are_never_guessed_or_approved(client):
    project, before, after, comparison = await setup(
        client, before="ambiguous-before.ifc", after="ambiguous-after.ifc"
    )
    result = comparison["result"]
    assert {entry["category"] for entry in result["entries"]} == {
        "added",
        "removed",
        "changed",
        "unchanged",
        "ambiguous",
        "unmatched",
    }
    assert result["counts"]["ambiguous"] == 1 and result["counts"]["unmatched"] == 2
    assert result["approval_blockers"] == ["ambiguous", "unmatched"]
    collision = next(entry for entry in result["entries"] if entry["category"] == "ambiguous")
    assert len(collision["before_element_ids"]) == len(collision["after_element_ids"]) == 2
    assert all(
        entry["guid"] is None
        and len(entry["before_element_ids"]) + len(entry["after_element_ids"]) == 1
        for entry in result["entries"]
        if entry["category"] == "unmatched"
    )
    rejected = await review(client, project, comparison, decision="approve")
    assert rejected.status_code == 409, rejected.text
    assert (await client.get(base(project) + f"/{comparison['id']}/reviews/")).json()["total"] == 0
    requested = await review(client, project, comparison, decision="request_changes")
    assert requested.status_code == 201 and requested.json()["status_after"] == "request_changes"


async def test_duplicate_scalar_property_identity_blocks_unique_guid_pair(client):
    _, _, _, comparison = await setup(client, after="duplicate-properties-after.ifc")
    result = comparison["result"]
    assert result["counts"]["ambiguous"] == 1 and result["counts"]["unchanged"] == 0
    assert result["approval_blockers"] == ["ambiguous"]
    ambiguous = next(entry for entry in result["entries"] if entry["category"] == "ambiguous")
    assert len(ambiguous["before_element_ids"]) == len(ambiguous["after_element_ids"]) == 1
    assert "property" in ambiguous["reason"].lower()


async def test_distinct_explicit_ifc_project_scope_csrf_and_pagination(client):
    project, before, after, comparison = await setup(client)
    payload = dict(
        name="Synthetic", before_model_version_id=before["id"], after_model_version_id=after["id"]
    )
    assert (await client.post(base(project) + "/", json=payload)).status_code == 403
    assert (await compare(client, project, before, before)).status_code == 422
    concept = await saved_concept(client, project["id"], concept_input())
    assert (await compare(client, project, concept, after)).status_code == 404
    other = await create_project(client, name="Other project")
    assert (await compare(client, other, before, after)).status_code == 404
    assert (await client.get(base(other) + f"/{comparison['id']}/")).status_code == 404
    for index in range(2):
        assert (
            await compare(client, project, before, after, name=f"Synthetic page {index}")
        ).status_code == 201
    listing = await client.get(base(project) + "/", params=dict(offset=1, limit=1))
    assert (
        listing.status_code == 200
        and listing.json()["total"] == 3
        and len(listing.json()["items"]) == 1
    )
    assert listing.json()["offset"] == 1 and listing.json()["limit"] == 1
    assert (await client.get(base(project) + "/", params=dict(limit=101))).status_code == 422
    assert (await client.get(base(project) + "/", params=dict(offset=-1))).status_code == 422


async def test_review_confirmation_stale_tokens_append_chain_and_neutral_comments(client):
    project, _, _, comparison = await setup(client)
    assert (
        await review(client, project, comparison, decision="approve", confirm=False)
    ).status_code == 422
    assert (
        await write(
            client,
            "POST",
            base(project) + f"/{comparison['id']}/reviews/",
            json=dict(decision="approve", comment="Reviewed", confirm_review=True),
        )
    ).status_code == 422
    first = await review(client, project, comparison, decision="approve")
    assert first.status_code == 201, first.text
    approved = first.json()
    assert approved["status_after"] == "approved" and approved["previous_review_id"] is None
    assert (await review(client, project, comparison, expected=None)).status_code == 409
    comment = await review(
        client,
        project,
        comparison,
        expected=approved["id"],
        comment="Neutral note retains the decision.",
    )
    assert comment.status_code == 201, comment.text
    neutral = comment.json()
    assert neutral["decision"] == "comment" and neutral["status_after"] == "approved"
    assert neutral["previous_review_id"] == approved["id"]
    assert neutral["previous_review_hash"] == approved["content_hash"]
    changed = await review(
        client, project, comparison, decision="request_changes", expected=neutral["id"]
    )
    assert changed.status_code == 201 and changed.json()["status_after"] == "request_changes"
    listing = await client.get(
        base(project) + f"/{comparison['id']}/reviews/", params=dict(offset=1, limit=1)
    )
    assert listing.json()["total"] == 3 and listing.json()["items"] == [neutral]
    detail = await client.get(base(project) + f"/{comparison['id']}/reviews/{approved['id']}/")
    assert detail.json() == approved


async def test_concurrent_review_claims_settle_and_only_one_expected_chain_append_wins(client):
    project, _, _, comparison = await setup(client)
    responses = await asyncio.gather(
        review(client, project, comparison, decision="approve"),
        review(client, project, comparison, decision="request_changes"),
        return_exceptions=True,
    )
    assert all(not isinstance(response, BaseException) for response in responses), responses
    assert sorted(response.status_code for response in responses) == [201, 409]
    assert (await client.get(base(project) + f"/{comparison['id']}/reviews/")).json()["total"] == 1


@pytest.mark.parametrize(
    "role,compare_allowed,review_allowed",
    [
        ("viewer", False, False),
        ("editor", True, False),
        ("reviewer", False, True),
        ("manager", True, True),
    ],
)
async def test_review_and_comparison_permissions_are_distinct_and_current(
    client, role, compare_allowed, review_allowed
):
    project, before, after, comparison = await setup(client)
    member = await provision(client, project, role)
    async with new_client() as reader:
        await login(reader)
        assert (await reader.get(base(project) + f"/{comparison['id']}/")).status_code == 200
        compared = await compare(reader, project, before, after)
        assert compared.status_code == (201 if compare_allowed else 403), compared.text
        reviewed = await review(reader, project, comparison)
        assert reviewed.status_code == (201 if review_allowed else 403), reviewed.text
        assert (await report(reader, project, comparison)).status_code == 200
        assert (
            await write(
                client, "DELETE", f"/api/v1/projects/{project['id']}/members/{member['id']}/"
            )
        ).status_code == 204
        for suffix in [
            "/",
            f"/{comparison['id']}/",
            f"/{comparison['id']}/reviews/",
            f"/{comparison['id']}/report/?format=json",
        ]:
            assert (await reader.get(base(project) + suffix)).status_code == 404
        assert (await review(reader, project, comparison)).status_code == 404


async def test_tenant_isolation_never_exposes_review_or_export_records(client):
    project, _, _, comparison = await setup(client)
    saved_review = (await review(client, project, comparison)).json()
    async with new_client() as foreign:
        await register(foreign, "foreign-revisions@example.com")
        for suffix in [
            "/",
            f"/{comparison['id']}/",
            f"/{comparison['id']}/reviews/",
            f"/{comparison['id']}/reviews/{saved_review['id']}/",
            f"/{comparison['id']}/report/?format=json",
        ]:
            assert (await foreign.get(base(project) + suffix)).status_code == 404
        assert (await review(foreign, project, comparison)).status_code == 404


async def test_comparison_only_and_review_cutoff_reports_are_byte_stable_and_escaped(client):
    project, before, after, comparison = await setup(
        client, name="Synthetic <img src=x onerror=alert(1)> comparison"
    )
    first_json = await report(client, project, comparison)
    first_html = await report(client, project, comparison, format="html")
    assert first_json.status_code == first_html.status_code == 200
    approved = (
        await review(
            client,
            project,
            comparison,
            decision="approve",
            comment="Reviewed <svg onload=alert(2)> test-only source.",
        )
    ).json()
    pinned_json = await report(client, project, comparison, review_id=approved["id"])
    pinned_html = await report(client, project, comparison, format="html", review_id=approved["id"])
    later = await review(
        client,
        project,
        comparison,
        expected=approved["id"],
        comment="Later comment is outside the pinned report.",
    )
    assert later.status_code == 201, later.text
    assert (await report(client, project, comparison)).content == first_json.content
    assert (await report(client, project, comparison, format="html")).content == first_html.content
    assert (
        await report(client, project, comparison, review_id=approved["id"])
    ).content == pinned_json.content
    assert (
        await report(client, project, comparison, format="html", review_id=approved["id"])
    ).content == pinned_html.content
    for response in [first_json, first_html, pinned_json, pinned_html]:
        assert response.headers["x-report-sha256"] == hashlib.sha256(response.content).hexdigest()
        assert (
            response.headers["cache-control"] == "no-store"
            and response.headers["x-content-type-options"] == "nosniff"
        )
        assert "default-src 'none'" in response.headers["content-security-policy"]
    document = pinned_json.json()
    assert document["report_hash"] == canonical_hash(
        {key: value for key, value in document.items() if key != "report_hash"}
    )
    assert (
        document["review_cutoff_id"] == approved["id"] and document["review_status"] == "approved"
    )
    assert document["reviews"] == [approved]
    assert (
        document["comparison"]["result"]["before"] == before
        and document["comparison"]["result"]["after"] == after
    )
    assert "Later comment" not in pinned_json.text
    assert (
        "<script>" not in pinned_html.text
        and "<svg onload" not in pinned_html.text
        and "<img src=x" not in pinned_html.text
    )
    assert (
        "&lt;script&gt;" in pinned_html.text
        and "&lt;svg" in pinned_html.text
        and "&lt;img" in pinned_html.text
    )
    assert (await report(client, project, comparison, format="pdf")).status_code == 422
    other = (await compare(client, project, before, after)).json()
    assert (await report(client, project, other, review_id=approved["id"])).status_code == 404


async def test_direction_is_explicit_not_silently_sorted_to_import_ordinals(client):
    project, before, after, comparison = await setup(client)
    response = await compare(client, project, after, before)
    assert response.status_code == 201, response.text
    reversed_result = response.json()["result"]
    assert reversed_result["before"] == after and reversed_result["after"] == before
    assert response.json()["content_hash"] != comparison["content_hash"]
    changed = next(entry for entry in reversed_result["entries"] if entry["category"] == "changed")
    assert any(
        change["before"] == "IfcColumn" and change["after"] == "IfcWall"
        for change in changed["changes"]
    )


async def test_review_csrf_strict_confirmation_text_bounds_and_atomic_failure(client):
    project, _, _, comparison = await setup(client)
    path = base(project) + f"/{comparison['id']}/reviews/"
    payload = dict(
        decision="approve", comment="Reviewed", expected_review_id=None, confirm_review=True
    )
    assert (await client.post(path, json=payload)).status_code == 403
    for changes in [
        dict(comment=" "),
        dict(comment="x" * 2001),
        dict(confirm_review="true"),
        dict(decision="apply"),
        dict(tool="overwrite_model"),
    ]:
        assert (await write(client, "POST", path, json=payload | changes)).status_code == 422
    assert (await client.get(path)).json()["total"] == 0
    async with session_factory() as db:
        assert not await db.scalar(
            select(AuditEvent.id).where(AuditEvent.action == "ifc.comparison.reviewed")
        )


async def test_comparison_and_review_resource_limits_reject_without_partial_audit(
    client, monkeypatch
):
    project, before, after, comparison = await setup(client)
    monkeypatch.setattr("app.models.revision_service.MAX_COMPARISON_BYTES", 1)
    response = await compare(client, project, before, after)
    assert response.status_code == 422 and "limit" in response.text.lower()
    assert (await client.get(base(project) + "/")).json()["total"] == 1
    monkeypatch.setattr("app.reports.revision_service.MAX_REVIEWS", 1)
    first = await review(client, project, comparison)
    assert first.status_code == 201, first.text
    assert (
        await review(client, project, comparison, expected=first.json()["id"])
    ).status_code == 429
    assert (await client.get(base(project) + f"/{comparison['id']}/reviews/")).json()["total"] == 1
    async with session_factory() as db:
        assert (
            await db.scalar(
                select(func.count())
                .select_from(AuditEvent)
                .where(AuditEvent.action == "ifc.comparison.created")
            )
            == 1
        )
        assert (
            await db.scalar(
                select(func.count())
                .select_from(AuditEvent)
                .where(AuditEvent.action == "ifc.comparison.reviewed")
            )
            == 1
        )


async def test_unavailable_pinned_renderer_or_engine_and_corrupt_hash_fail_closed(
    client, monkeypatch
):
    project, _, _, comparison = await setup(client)
    review_response = await review(client, project, comparison)
    assert review_response.status_code == 201, review_response.text
    saved_review = review_response.json()
    async with session_factory() as db:
        row = await db.get(IfcComparison, UUID(comparison["id"]))
        row.content_hash = "0" * 64
        with pytest.raises(HTTPException) as corrupt:
            read_comparison(row)
        assert corrupt.value.status_code == 409
        await db.rollback()
        row = await db.get(ComparisonReview, UUID(saved_review["id"]))
        row.content_hash = "0" * 64
        with pytest.raises(HTTPException) as corrupt_review:
            read_review(row)
        assert corrupt_review.value.status_code == 409
        await db.rollback()
    with monkeypatch.context() as patch:
        patch.setattr("app.reports.revision_renderer.REPORT_VERSION", "unavailable-renderer/99")
        assert (await report(client, project, comparison)).status_code == 409
    with monkeypatch.context() as patch:
        patch.setattr("app.models.revision_service.ENGINE_VERSION", "unavailable-engine/99")
        assert (await client.get(base(project) + f"/{comparison['id']}/")).status_code == 409
    assert (await report(client, project, comparison)).status_code == 200


async def test_database_immutable_roots_chain_and_project_cascade_retain_audit(client):
    project, _, _, comparison = await setup(client)
    first = await review(client, project, comparison, decision="approve")
    assert first.status_code == 201, first.text
    saved_review = first.json()
    for table, identity in [
        ("ifc_comparisons", comparison["id"]),
        ("ifc_comparison_reviews", saved_review["id"]),
    ]:
        async with session_factory() as db:
            for statement in [
                f"UPDATE {table} SET content_hash='tampered' WHERE id=:id",
                f"DELETE FROM {table} WHERE id=:id",
            ]:
                with pytest.raises(IntegrityError):
                    await db.execute(text(statement), dict(id=UUID(identity)))
                    await db.commit()
                await db.rollback()
    concept = await saved_concept(client, project["id"], concept_input())
    async with session_factory() as db:
        original = await db.get(IfcComparison, UUID(comparison["id"]))
        clone = {
            column.name: getattr(original, column.name)
            for column in IfcComparison.__table__.columns
            if column.name not in {"id", "created_at"}
        }
        clone.update(id=uuid4(), ordinal=2, before_model_version_id=UUID(concept["id"]))
        db.add(IfcComparison(**clone))
        with pytest.raises(IntegrityError):
            await db.commit()
        await db.rollback()
    async with session_factory() as db:
        original = await db.get(ComparisonReview, UUID(saved_review["id"]))
        clone = {
            column.name: getattr(original, column.name)
            for column in ComparisonReview.__table__.columns
            if column.name not in {"id", "created_at"}
        }
        clone.update(id=uuid4(), ordinal=2, previous_review_id=None, previous_review_hash=None)
        db.add(ComparisonReview(**clone))
        with pytest.raises(IntegrityError):
            await db.commit()
        await db.rollback()
    assert (await write(client, "DELETE", f"/api/v1/projects/{project['id']}/")).status_code == 204
    assert (await report(client, project, comparison)).status_code == 404
    async with session_factory() as db:
        assert await db.scalar(select(func.count()).select_from(IfcComparison)) == 0
        assert await db.scalar(select(func.count()).select_from(ComparisonReview)) == 0
        assert (
            await db.scalar(
                select(func.count())
                .select_from(AuditEvent)
                .where(AuditEvent.action == "ifc.comparison.created")
            )
            == 1
        )
        assert (
            await db.scalar(
                select(func.count())
                .select_from(AuditEvent)
                .where(AuditEvent.action == "ifc.comparison.reviewed")
            )
            == 1
        )


@pytest.mark.parametrize(
    "action,revocation,expected_status",
    [
        ("comparison", "admin-demotion", 403),
        ("review", "organization-removal", 404),
        ("review", "session-logout", 401),
    ],
)
async def test_current_authority_rechecked_after_waiting_for_project_lock(
    client, monkeypatch, action, revocation, expected_status
):
    import app.models.revision_service as comparison_service

    project, before, after, comparison = await setup(client)
    # Both save paths now share the authorization helper in the model service.
    service = comparison_service
    original = service.locked_project
    waiting, release = asyncio.Event(), asyncio.Event()

    async def delayed_lock(db, project_id):
        waiting.set()
        await release.wait()
        return await original(db, project_id)

    monkeypatch.setattr(service, "locked_project", delayed_lock)
    pending = asyncio.create_task(
        compare(client, project, before, after)
        if action == "comparison"
        else review(client, project, comparison)
    )
    try:
        await asyncio.wait_for(waiting.wait(), timeout=5)
        if revocation == "session-logout":
            assert (await write(client, "POST", "/api/v1/auth/logout")).status_code == 204
        else:
            async with session_factory() as db:
                actor_id = UUID(comparison["actor_id"])
                if revocation == "organization-removal":
                    await db.execute(
                        text("DELETE FROM memberships WHERE user_id=:actor"), dict(actor=actor_id)
                    )
                else:
                    await db.execute(
                        text("UPDATE memberships SET role='member' WHERE user_id=:actor"),
                        dict(actor=actor_id),
                    )
                    await db.execute(
                        text(
                            "UPDATE project_memberships SET role='viewer' WHERE user_id=:actor AND project_id=:project"
                        ),
                        dict(actor=actor_id, project=UUID(project["id"])),
                    )
                await db.commit()
    finally:
        release.set()
        responses = await asyncio.gather(pending, return_exceptions=True)
    assert not isinstance(responses[0], BaseException), responses[0]
    assert responses[0].status_code == expected_status, responses[0].text
    async with session_factory() as db:
        assert await db.scalar(select(func.count()).select_from(IfcComparison)) == 1
        assert await db.scalar(select(func.count()).select_from(ComparisonReview)) == 0


async def test_database_rejects_self_consistent_frozen_child_and_project_substitutions(client):
    project, _, _, comparison = await setup(client)
    other = await create_project(client, name="Foreign frozen owner")
    async with session_factory() as db:
        original = await db.get(IfcComparison, UUID(comparison["id"]))
        original_fields = {
            column.name: getattr(original, column.name)
            for column in IfcComparison.__table__.columns
            if column.name not in {"id", "created_at"}
        }
    for attack in ["element", "quantity", "project"]:
        clone = copy.deepcopy(original_fields)
        result = clone["result"]
        if attack == "element":
            element = result["before"]["snapshot"]["elements"][0]
            old, new = element["id"], str(uuid4())
            element["id"] = new
            for quantity in result["before"]["snapshot"]["quantities"]:
                if quantity["element_id"] == old:
                    quantity["element_id"] = new
            for entry in result["entries"]:
                entry["before_element_ids"] = [
                    new if identity == old else identity for identity in entry["before_element_ids"]
                ]
        elif attack == "quantity":
            result["before"]["snapshot"]["quantities"][0]["id"] = str(uuid4())
        else:
            result["before"]["project_id"] = other["id"]
        clone.update(id=uuid4(), ordinal=2, content_hash=canonical_hash(result))
        async with session_factory() as db:
            db.add(IfcComparison(**clone))
            with pytest.raises(IntegrityError):
                await db.commit()
            await db.rollback()
    assert (await client.get(base(project) + "/")).json()["total"] == 1
