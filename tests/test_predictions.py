"""Authenticated transient local research, no provider, no domain mutations."""

import pytest
from sqlalchemy import text

from app.core.db import session_factory
from tests.conftest import create_project, new_client, register, write
from tests.test_assistant import login, provision
from tests.test_prediction_engine import payload


def path(project):
    return f"/api/v1/projects/{project['id']}/predictive-research/evaluate/"


async def test_evaluates_supplied_synthetic_data_without_domain_writes(client):
    await register(client)
    project = await create_project(client)
    response = await write(client, "POST", path(project), json=payload())
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["forecast"]["final_cost"] == "2400.00" and result["dataset_kind"] == "synthetic"
    assert result["authoritative"] is False and result["persisted"] is False
    async with session_factory() as db:
        for table in (
            "estimate_versions",
            "schedule_runs",
            "scenario_runs",
            "model_versions",
            "ai_interactions",
        ):
            assert await db.scalar(text(f"SELECT count(*) FROM {table}")) == 0


async def test_research_requires_session_csrf_project_scope_and_consistent_units(client):
    await register(client)
    project = await create_project(client)
    async with new_client() as outsider:
        assert (await write(outsider, "POST", path(project), json=payload())).status_code == 401
        await register(outsider, "outsider@example.com")
        assert (await write(outsider, "POST", path(project), json=payload())).status_code == 404
    assert (await client.post(path(project), json=payload())).status_code == 403
    body = payload()
    body["dataset"]["currency"] = "USD"
    assert (await write(client, "POST", path(project), json=body)).status_code == 422
    body = payload()
    body["dataset"]["hours_per_working_day"] = 7
    assert (await write(client, "POST", path(project), json=body)).status_code == 422


@pytest.mark.parametrize(
    "role,expected", [("viewer", 403), ("reviewer", 403), ("editor", 200), ("manager", 200)]
)
async def test_research_current_roles_and_revoked_membership(client, role, expected):
    await register(client)
    project = await create_project(client)
    member = await provision(client, project, role)
    async with new_client() as actor:
        await login(actor)
        assert (await write(actor, "POST", path(project), json=payload())).status_code == expected
        assert (
            await write(
                client, "DELETE", f"/api/v1/projects/{project['id']}/members/{member['id']}/"
            )
        ).status_code == 204
        assert (await write(actor, "POST", path(project), json=payload())).status_code == 404
