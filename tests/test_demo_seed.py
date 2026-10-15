"""Synthetic HTTP transport tests only; the seed CLI always uses real public HTTP."""

import copy
import hashlib
import json
from pathlib import Path
from uuid import uuid4

import httpx
import pytest

from scripts import seed_demo

FIXTURES = (
    Path("/fixtures/case-study")
    if Path("/fixtures/case-study").is_dir()
    else Path(__file__).parents[1] / "fixtures" / "case-study"
)


def receipt():
    return {
        "seed_version": seed_demo.SEED_VERSION,
        "status": "completed",
        "dataset_hash": "fixture-manifest-hash",
        "sources": {},
        "timings": [],
    }


def state_from_expected():
    manifest, files = seed_demo.load_dataset(FIXTURES)
    ids = {key: str(uuid4()) for key in ("project", *seed_demo.ROUTES)}
    snapshot = str(uuid4())
    before, after = manifest["expected"]["baseline"], manifest["expected"]["scenario"]
    coverage = {
        "total": 4,
        "priced": 2,
        "unpriced": 0,
        "unavailable": 0,
        "excluded": 2,
        "status": "priced_scope",
    }

    def design(expected):
        return {
            "quantities": [
                {"id": str(uuid4()), "kind": key, "value": value}
                for key, value in expected["quantities"].items()
            ]
        }

    def cost(expected):
        return {
            "direct_subtotal": expected["direct_subtotal"],
            "priced_subtotal": expected["priced_subtotal"],
            "coverage": coverage,
            "is_demo_data": True,
            "model_version_id": ids["concept"],
            "snapshot_id": snapshot,
        }

    def schedule(expected):
        return {
            "project_duration_workdays": expected["duration_workdays"],
            "project_finish_date": expected["finish_date"],
            "critical_activities": expected["critical_activities"],
            "is_demo_data": True,
            "model_version_id": ids["concept"],
            "snapshot_id": snapshot,
            "lines": [{"key": "C", "duration_workdays": expected["activity_C_duration"]}],
        }

    state = {
        "project": {"name": "Synthetic case-study demonstration test"},
        "concept": {"snapshot": {"id": snapshot, "content_hash": "a" * 64, **design(before)}},
        "estimate": cost(before),
        "schedule": schedule(before),
        "library": {
            "is_demo_data": True,
            "source_hash": hashlib.sha256(files["rates.csv"]).hexdigest(),
        },
        "graph": {
            "is_demo_data": True,
            "activities_hash": hashlib.sha256(files["activities.csv"]).hexdigest(),
            "dependencies_hash": hashlib.sha256(files["dependencies.csv"]).hexdigest(),
        },
        "calendar": {},
        "baseline": {
            "content_hash": "b" * 64,
            "model_version_id": ids["concept"],
            "estimate_id": ids["estimate"],
            "schedule_run_id": ids["schedule"],
        },
        "scenario": {
            "baseline_id": ids["baseline"],
            "baseline": {"content_hash": "b" * 64},
            "proposed_concept": design(after),
            "proposed_estimate": cost(after),
            "proposed_schedule": schedule(after),
            "metrics": [
                {
                    "key": "cost:priced_subtotal",
                    "delta": after["priced_subtotal_delta"],
                    "percent_change": after["priced_subtotal_percent"],
                }
            ],
        },
    }
    for kind, row in state.items():
        row["id"] = ids[kind]
        for field in seed_demo.HASH_FIELDS.get(kind, ()):
            row.setdefault(field, "c" * 64)
    return state, manifest, files


def test_pinned_dataset_is_explicitly_synthetic_and_productivity_based():
    manifest, files = seed_demo.load_dataset(FIXTURES)
    assert manifest["is_demo_data"] is True
    assert b"C,Explicit synthetic area scope,\n" in files["activities.csv"]
    assert manifest["productivity"]["daily_productivity"] == "30"
    assert manifest["expected"]["baseline"]["duration_workdays"] == 11
    assert manifest["expected"]["scenario"]["duration_workdays"] == 12
    assert manifest["expected"]["scenario"]["priced_subtotal_delta"] == "220800.00"


def test_fixture_tamper_is_rejected_before_any_http(tmp_path):
    for source in FIXTURES.iterdir():
        if source.is_file():
            (tmp_path / source.name).write_bytes(source.read_bytes())
    (tmp_path / "rates.csv").write_bytes(b"modified synthetic rates")
    with pytest.raises(seed_demo.SeedError, match="pinned manifest"):
        seed_demo.load_dataset(tmp_path)


def test_non_demo_rate_is_rejected_even_with_updated_manifest_hash(tmp_path):
    for name in ("manifest.json", *seed_demo.FILES):
        (tmp_path / name).write_bytes((FIXTURES / name).read_bytes())
    data = (tmp_path / "rates.csv").read_bytes().replace(b",true", b",false")
    (tmp_path / "rates.csv").write_bytes(data)
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    manifest["files"]["rates.csv"] = {
        "sha256": hashlib.sha256(data).hexdigest(),
        "bytes": len(data),
    }
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(seed_demo.SeedError, match="is_demo_data=true"):
        seed_demo.load_dataset(tmp_path)


def test_http_auth_origin_csrf_and_receipt_never_include_credentials():
    calls = []
    secret = "an-explicit-test-only-password"

    def route(request):
        calls.append(request)
        assert request.headers["origin"] == "http://localhost:3000"
        if request.url.path == "/api/v1/auth/login":
            assert json.loads(request.content)["password"] == secret
            return httpx.Response(
                200, json={"role": "admin"}, headers={"set-cookie": "csrf=test-only-token; Path=/"}
            )
        assert request.headers["x-csrf-token"] == "test-only-token"
        return httpx.Response(201, json={"id": str(uuid4())})

    record = receipt()
    with httpx.Client(
        base_url="http://api:8000",
        headers={"Origin": "http://localhost:3000"},
        transport=httpx.MockTransport(route),
    ) as client:
        api = seed_demo.PublicAPI(client, record)
        api.call(
            "POST",
            "/api/v1/auth/login",
            json={"email": "synthetic@example.com", "password": secret},
        )
        api.create("/api/v1/projects/", {"name": "Synthetic test"})
    encoded = json.dumps(record)
    assert (
        secret not in encoded
        and "synthetic@example.com" not in encoded
        and "test-only-token" not in encoded
    )
    assert len(calls) == 2 and all(item["elapsed_seconds"] >= 0 for item in record["timings"])


def test_http_rejection_is_sanitized_and_never_retried():
    calls = []

    def route(request):
        calls.append(request)
        return httpx.Response(403, json={"detail": "sensitive-source-password-cookie"})

    record = receipt()
    with httpx.Client(base_url="http://api:8000", transport=httpx.MockTransport(route)) as client:
        api = seed_demo.PublicAPI(client, record)
        with pytest.raises(seed_demo.SeedError, match=r"rejected \(403\)") as error:
            api.call("GET", "/api/v1/projects/")
    assert len(calls) == 1 and "sensitive" not in str(error.value)
    assert "sensitive" not in json.dumps(record)


@pytest.mark.parametrize("method", ["PUT", "PATCH", "DELETE"])
def test_seed_refuses_overwriting_or_deleting_methods(method):
    with httpx.Client(
        base_url="http://api:8000",
        transport=httpx.MockTransport(lambda _: pytest.fail("Network must not run")),
    ) as client:
        with pytest.raises(seed_demo.SeedError, match="read/create"):
            seed_demo.PublicAPI(client, receipt()).call(method, "/api/v1/projects/")


def test_reuse_is_scoped_get_only_and_preserves_every_hash():
    state, _, _ = state_from_expected()
    prior = receipt()
    for kind, row in state.items():
        seed_demo.retain(prior, kind, row)
    current = receipt()
    by_id = {row["id"]: row for row in state.values()}
    calls = []

    def route(request):
        calls.append(request)
        assert request.method == "GET"
        return httpx.Response(200, json=by_id[request.url.path.rstrip("/").rsplit("/", 1)[-1]])

    with httpx.Client(base_url="http://api:8000", transport=httpx.MockTransport(route)) as client:
        actual = seed_demo.load_saved(seed_demo.PublicAPI(client, current), prior, current)
    assert actual == state and current["sources"] == prior["sources"]
    assert len(calls) == 9


@pytest.mark.parametrize("problem", ["partial", "dataset", "hash"])
def test_reuse_refuses_partial_wrong_dataset_or_changed_source(problem):
    state, _, _ = state_from_expected()
    prior = receipt()
    for kind, row in state.items():
        seed_demo.retain(prior, kind, row)
    if problem == "partial":
        prior["status"] = "failed"
    elif problem == "dataset":
        prior["dataset_hash"] = "different-dataset"
    else:
        prior["sources"]["concept"]["content_hash"] = "d" * 64
    by_id = {row["id"]: row for row in state.values()}
    with httpx.Client(
        base_url="http://api:8000",
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200, json=by_id[request.url.path.rstrip("/").rsplit("/", 1)[-1]]
            )
        ),
    ) as client:
        with pytest.raises(seed_demo.SeedError):
            seed_demo.load_saved(seed_demo.PublicAPI(client, receipt()), prior, receipt())


@pytest.mark.parametrize(
    "problem",
    ["null_money", "wrong_snapshot", "changed_baseline", "missing_exclusion", "fixed_duration"],
)
def test_benchmark_verification_rejects_missingness_and_incoherent_sources(problem):
    state, manifest, files = state_from_expected()
    seed_demo.verify_dataset(state, manifest, files)
    state = copy.deepcopy(state)
    if problem == "null_money":
        state["estimate"]["priced_subtotal"] = None
    elif problem == "wrong_snapshot":
        state["schedule"]["snapshot_id"] = str(uuid4())
    elif problem == "changed_baseline":
        state["scenario"]["baseline"]["content_hash"] = "d" * 64
    elif problem == "missing_exclusion":
        state["estimate"]["coverage"]["excluded"] = 0
    else:
        state["scenario"]["proposed_schedule"]["project_duration_workdays"] = 10
    with pytest.raises(seed_demo.SeedError):
        seed_demo.verify_dataset(state, manifest, files)


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com",
        "http://localhost@external.invalid",
        "http://api:8000/private",
        "http://api:8000?token=hidden",
    ],
)
def test_demo_refuses_external_or_credential_bearing_origins(url):
    with pytest.raises(seed_demo.SeedError, match="local HTTP"):
        seed_demo.local_url(url, "API URL")


def test_existing_receipt_prevents_all_side_effects(tmp_path, monkeypatch):
    output = tmp_path / "existing.json"
    output.write_text("retained original receipt")
    monkeypatch.setattr(seed_demo, "execute", lambda *_: pytest.fail("No HTTP work permitted"))
    monkeypatch.setattr("sys.argv", ["seed_demo.py", "--output", str(output)])
    assert seed_demo.main() == 1
    assert output.read_text() == "retained original receipt"


def test_http_call_bound_prevents_unbounded_retry_or_polling():
    calls = []

    def route(request):
        calls.append(request)
        return httpx.Response(200, json={})

    with httpx.Client(base_url="http://api:8000", transport=httpx.MockTransport(route)) as client:
        api = seed_demo.PublicAPI(client, receipt())
        for _ in range(seed_demo.MAX_CALLS):
            api.call("GET", "/api/v1/projects/")
        with pytest.raises(seed_demo.SeedError, match="call limit"):
            api.call("GET", "/api/v1/projects/")
    assert len(calls) == seed_demo.MAX_CALLS


def test_new_receipt_is_private_and_failure_remains_sanitized(tmp_path, monkeypatch, capsys):
    output = tmp_path / "private.json"

    def fail(*_):
        raise httpx.ConnectError("secret-password-and-credentials-must-not-leak")

    monkeypatch.setattr(seed_demo, "execute", fail)
    monkeypatch.setattr("sys.argv", ["seed_demo.py", "--output", str(output)])
    assert seed_demo.main() == 1
    captured = capsys.readouterr()
    assert output.stat().st_mode & 0o777 == 0o600
    assert "secret-password" not in output.read_text() + captured.out + captured.err
    assert json.loads(output.read_text())["status"] == "failed"
