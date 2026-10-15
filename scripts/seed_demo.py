"""Explicit, authenticated HTTP seeding of a synthetic local case study.

This standalone CLI never imports the application, database or test helpers.
Every normal run creates a new project. --reuse only verifies a completed receipt
through GET requests after login; it never repairs or overwrites partial work.
"""

import argparse
import csv
import getpass
import hashlib
import io
import json
import os
import sys
import time
import warnings
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import httpx

SEED_VERSION = "synthetic-case-study-seed/1.0.0"
DATASET_VERSION = "synthetic-case-study/1.0.0"
FILES = ("rates.csv", "activities.csv", "dependencies.csv")
ROUTES = {
    "concept": "model-versions",
    "library": "rate-libraries",
    "graph": "activity-versions",
    "calendar": "calendars",
    "estimate": "estimates",
    "schedule": "schedule-runs",
    "baseline": "baselines",
    "scenario": "scenarios",
}
HASH_FIELDS = {
    "library": ("source_hash",),
    "graph": ("activities_hash", "dependencies_hash"),
    "calendar": ("content_hash",),
    "estimate": ("content_hash",),
    "schedule": ("content_hash",),
    "baseline": ("content_hash",),
    "scenario": ("content_hash",),
}
MAX_CALLS = 32
MAX_RESPONSE_BYTES = 2 * 1024 * 1024


class SeedError(Exception):
    pass


def require(condition, message):
    if not condition:
        raise SeedError(message)


def digest(value):
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
        ).encode()
    ).hexdigest()


def local_url(value, label):
    parts = urlsplit(value)
    require(
        parts.scheme == "http"
        and parts.hostname in {"api", "localhost", "127.0.0.1"}
        and not parts.username
        and not parts.password
        and not parts.query
        and not parts.fragment
        and parts.path in {"", "/"},
        label + " must be an explicit local HTTP origin",
    )
    return value.rstrip("/")


def load_dataset(directory):
    raw = (directory / "manifest.json").read_bytes()
    require(len(raw) <= 256 * 1024, "Demo manifest exceeds its supported size")
    manifest = json.loads(raw)
    require(
        manifest["dataset_version"] == DATASET_VERSION and manifest["is_demo_data"] is True,
        "Only the explicitly classified synthetic case-study dataset is supported",
    )
    files = {}
    for name in FILES:
        data = (directory / name).read_bytes()
        require(len(data) <= 1024 * 1024, "Demo CSV exceeds its supported size")
        expected = manifest["files"][name]
        require(
            len(data) == expected["bytes"]
            and hashlib.sha256(data).hexdigest() == expected["sha256"],
            "Demo fixture bytes differ from the pinned manifest",
        )
        files[name] = data
    rows = list(csv.DictReader(io.StringIO(files["rates.csv"].decode("utf-8"))))
    require(
        bool(rows) and all(row["is_demo_data"] == "true" for row in rows),
        "Every demonstration rate must explicitly declare is_demo_data=true",
    )
    require(
        manifest["activity_metadata"]["is_demo_data"] is True,
        "Demonstration activities must be explicitly classified",
    )
    return manifest, files


class PublicAPI:
    def __init__(self, client, receipt):
        self.client = client
        self.receipt = receipt

    def call(self, method, path, expected=200, **kwargs):
        require(len(self.receipt["timings"]) < MAX_CALLS, "Demo HTTP call limit reached")
        require(
            method in {"GET", "POST"} and path.startswith("/api/v1/") and "//" not in path,
            "Demo command only supports fixed public read/create endpoints",
        )
        headers = {}
        if method == "POST" and not path.startswith("/api/v1/auth/"):
            token = self.client.cookies.get("csrf", "")
            require(bool(token), "Authenticated CSRF cookie is required for demo creation")
            headers["X-CSRF-Token"] = token
        started = time.perf_counter()
        status = None
        try:
            with self.client.stream(method, path, headers=headers, **kwargs) as response:
                status = response.status_code
                require(
                    status == expected,
                    f"HTTP {method} {path} rejected ({status}); no response body recorded",
                )
                raw = bytearray()
                for block in response.iter_bytes(chunk_size=8192):
                    raw.extend(block)
                    require(
                        len(raw) <= MAX_RESPONSE_BYTES, "Demo HTTP response exceeds supported size"
                    )
                value = json.loads(raw)
                require(isinstance(value, dict), "Demo API returned an unsupported response shape")
                return value
        finally:
            self.receipt["timings"].append(
                {
                    "method": method,
                    "path": path,
                    "status": status,
                    "elapsed_seconds": round(time.perf_counter() - started, 6),
                }
            )

    def create(self, path, payload):
        return self.call("POST", path, 201, json=payload)


def retain(receipt, kind, row):
    record = {"id": str(UUID(row["id"]))}
    if kind == "concept":
        record["content_hash"] = row["snapshot"]["content_hash"]
    else:
        for field in HASH_FIELDS.get(kind, ()):
            record[field] = row[field]
    receipt["sources"][kind] = record
    return row


def create_dataset(api, manifest, files, receipt):
    state = {}

    def saved(kind, row):
        state[kind] = retain(receipt, kind, row)
        return row

    project = saved(
        "project",
        api.create(
            "/api/v1/projects/",
            {**manifest["project"], "name": manifest["project"]["name"] + " " + str(uuid4())[:8]},
        ),
    )
    base = f"/api/v1/projects/{project['id']}"
    concept = saved("concept", api.create(base + "/concept-models/", manifest["concept"]))
    library = saved(
        "library",
        api.call(
            "POST",
            base + "/rate-libraries/import/",
            201,
            files={"file": ("rates.csv", files["rates.csv"], "text/csv")},
            data={"metadata": json.dumps(manifest["rate_library"])},
        ),
    )
    rates = {item["cost_code"]: item["id"] for item in library["items"]}
    mappings = []
    for quantity in concept["snapshot"]["quantities"]:
        code = manifest["mapped_quantities"].get(quantity["kind"])
        mappings.append(
            {
                "quantity_id": quantity["id"],
                "disposition": "rate" if code else "exclude",
                "rate_item_id": rates[code] if code else None,
                "reason": "Explicit synthetic demonstration scope"
                if code
                else "Explicitly excluded overlapping gross measurement; not priced as additional scope",
            }
        )
    estimate = saved(
        "estimate",
        api.create(
            base + "/estimates/",
            {
                "name": "Synthetic case-study priced scope",
                "model_version_id": concept["id"],
                "rate_library_id": library["id"],
                "mappings": mappings,
                "additions": manifest["additions"],
            },
        ),
    )
    graph = saved(
        "graph",
        api.call(
            "POST",
            base + "/activities/import/",
            201,
            files={
                key: (key + ".csv", files[key + ".csv"], "text/csv")
                for key in ("activities", "dependencies")
            },
            data={"metadata": json.dumps(manifest["activity_metadata"])},
        ),
    )
    calendar = saved("calendar", api.create(base + "/calendars/", manifest["calendar"]))
    rule = manifest["productivity"]
    activity = next(item for item in graph["activities"] if item["key"] == rule["activity_key"])
    quantity = next(
        item for item in concept["snapshot"]["quantities"] if item["kind"] == rule["quantity_kind"]
    )
    require(
        activity["duration_workdays"] is None,
        "Synthetic mapped activity must have an explicitly missing CSV duration",
    )
    schedule = saved(
        "schedule",
        api.create(
            base + "/schedules/calculate/",
            {
                "name": "Synthetic case-study productivity schedule",
                "activity_version_id": graph["id"],
                "calendar_id": calendar["id"],
                "start_date": manifest["start_date"],
                "model_version_id": concept["id"],
                "duration_mappings": [
                    {
                        "activity_id": activity["id"],
                        "quantity_id": quantity["id"],
                        "unit": rule["unit"],
                        "daily_productivity": rule["daily_productivity"],
                        "reason": rule["reason"],
                    }
                ],
            },
        ),
    )
    baseline = saved(
        "baseline",
        api.create(
            base + "/baselines/",
            {
                "name": "Synthetic case-study immutable baseline",
                "model_version_id": concept["id"],
                "estimate_id": estimate["id"],
                "schedule_run_id": schedule["id"],
            },
        ),
    )
    saved(
        "scenario",
        api.create(
            base + "/scenarios/",
            {
                "name": "Synthetic case-study width alternative",
                "baseline_id": baseline["id"],
                "changes": [manifest["scenario_change"]],
            },
        ),
    )
    return state


def load_saved(api, prior, receipt):
    require(
        prior["seed_version"] == SEED_VERSION and prior["status"] in {"completed", "verified"},
        "Reuse requires a completed demo receipt; partial runs are never repaired",
    )
    require(
        prior["dataset_hash"] == receipt["dataset_hash"],
        "Receipt dataset does not match pinned demo inputs",
    )
    ids = prior["sources"]
    require(set(ids) == {"project", *ROUTES}, "Demo receipt must contain every saved source")
    project_id = str(UUID(ids["project"]["id"]))
    base = f"/api/v1/projects/{project_id}"
    state = {"project": retain(receipt, "project", api.call("GET", base + "/"))}
    require(
        state["project"]["name"].startswith("Synthetic case-study demonstration "),
        "Receipt must select a clearly labeled synthetic demo project",
    )
    for kind, route in ROUTES.items():
        row = api.call("GET", f"{base}/{route}/{UUID(ids[kind]['id'])}/")
        retain(receipt, kind, row)
        require(
            receipt["sources"][kind] == ids[kind],
            "Saved source IDs or hashes differ from immutable demo receipt",
        )
        state[kind] = row
    return state


def verify_dataset(state, manifest, files):
    concept, estimate, schedule = (state[key] for key in ("concept", "estimate", "schedule"))
    baseline, scenario = state["baseline"], state["scenario"]
    require(
        estimate["is_demo_data"] is True
        and schedule["is_demo_data"] is True
        and state["library"]["is_demo_data"] is True
        and state["graph"]["is_demo_data"] is True,
        "Saved calculations must preserve synthetic classification",
    )
    require(
        estimate["model_version_id"] == concept["id"]
        and estimate["snapshot_id"] == concept["snapshot"]["id"],
        "Saved estimate must use the selected concept snapshot",
    )
    require(
        schedule["model_version_id"] == concept["id"]
        and schedule["snapshot_id"] == concept["snapshot"]["id"],
        "Saved schedule must use the selected concept snapshot",
    )
    require(
        baseline["model_version_id"] == concept["id"]
        and baseline["estimate_id"] == estimate["id"]
        and baseline["schedule_run_id"] == schedule["id"]
        and scenario["baseline_id"] == baseline["id"]
        and scenario["baseline"]["content_hash"] == baseline["content_hash"],
        "Baseline and scenario must preserve coherent immutable sources",
    )
    for field, name, root in (
        ("source_hash", "rates.csv", state["library"]),
        ("activities_hash", "activities.csv", state["graph"]),
        ("dependencies_hash", "dependencies.csv", state["graph"]),
    ):
        require(
            root[field] == hashlib.sha256(files[name]).hexdigest(), "Saved CSV source hash mismatch"
        )
    for label, design, cost, timing in (
        ("baseline", concept["snapshot"], estimate, schedule),
        (
            "scenario",
            scenario["proposed_concept"],
            scenario["proposed_estimate"],
            scenario["proposed_schedule"],
        ),
    ):
        expected = manifest["expected"][label]
        require(
            {q["kind"]: q["value"] for q in design["quantities"]} == expected["quantities"],
            "Saved conceptual quantities differ from benchmark",
        )
        for field in ("direct_subtotal", "priced_subtotal"):
            require(cost[field] == expected[field], "Saved exact subtotal differs from benchmark")
        require(
            cost["coverage"]
            == {
                "total": 4,
                "priced": 2,
                "unpriced": 0,
                "unavailable": 0,
                "excluded": 2,
                "status": "priced_scope",
            },
            "Saved priced scope must retain its explicit exclusions and coverage",
        )
        require(
            timing["project_duration_workdays"] == expected["duration_workdays"]
            and timing["project_finish_date"] == expected["finish_date"]
            and timing["critical_activities"] == expected["critical_activities"],
            "Saved CPM result differs from benchmark",
        )
        c = next(
            line
            for line in timing["lines"]
            if line["key"] == manifest["productivity"]["activity_key"]
        )
        require(
            c["duration_workdays"] == expected["activity_C_duration"],
            "Saved productivity duration differs from benchmark",
        )
    metric = next(item for item in scenario["metrics"] if item["key"] == "cost:priced_subtotal")
    require(
        metric["delta"] == manifest["expected"]["scenario"]["priced_subtotal_delta"],
        "Saved scenario money delta differs from benchmark",
    )
    require(
        metric["percent_change"] == manifest["expected"]["scenario"]["priced_subtotal_percent"],
        "Saved scenario percentage differs from benchmark",
    )


def project_links(state, web_url):
    base = f"{web_url}/projects/{state['project']['id']}"
    scenario = state["scenario"]["id"]
    return {
        "overview": base + "/overview",
        "concept": base + f"/concept?version={state['concept']['id']}",
        "estimating": base + f"/estimating?estimate={state['estimate']['id']}",
        "schedule": base + f"/schedule?run={state['schedule']['id']}",
        "scenarios": base + f"/scenarios?scenario={scenario}",
        "assistant": base + "/assistant",
        "ifc_manual_import": base + "/ifc",
        "revision_manual_review": base + "/revisions",
        "report_html": f"{web_url}/api/v1/projects/{state['project']['id']}/scenarios/{scenario}/report/?format=html",
        "report_json": f"{web_url}/api/v1/projects/{state['project']['id']}/scenarios/{scenario}/report/?format=json",
    }


def password_value():
    value = os.environ.get("DEMO_PASSWORD")
    if value is None:
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                value = getpass.getpass("Demo account password (never recorded): ")
        except (getpass.GetPassWarning, EOFError) as exc:
            raise SeedError(
                "Secure interactive entry requires a terminal; alternatively set DEMO_PASSWORD"
            ) from exc
    require(12 <= len(value) <= 128, "Use an explicit account password of 12 to 128 characters")
    return value


def execute(args, receipt):
    api_url = local_url(args.base_url, "API URL")
    web_url = local_url(args.web_url, "Web URL")
    local_url(args.origin, "Origin")
    manifest, files = load_dataset(Path(args.fixtures))
    receipt["dataset_version"] = manifest["dataset_version"]
    receipt["dataset_hash"] = digest(manifest)
    require(
        bool(args.email) and len(args.email) <= 254 and "@" in args.email,
        "Supply your explicit account email with --email or DEMO_EMAIL",
    )
    password = password_value()
    with httpx.Client(
        base_url=api_url,
        headers={"Origin": args.origin},
        timeout=httpx.Timeout(30, connect=5),
        trust_env=False,
        follow_redirects=False,
    ) as client:
        api = PublicAPI(client, receipt)
        credentials = {"email": args.email, "password": password}
        if args.register:
            account = api.create(
                "/api/v1/auth/register",
                {**credentials, "organization_name": "Synthetic case-study demonstration"},
            )
        else:
            account = api.call("POST", "/api/v1/auth/login", json=credentials)
        if args.reuse:
            state = load_saved(api, json.loads(Path(args.reuse).read_text()), receipt)
        else:
            require(
                account["role"] == "admin",
                "Creating a new demo project requires your existing organization admin role, or explicit --register for a fresh organization",
            )
            state = create_dataset(api, manifest, files, receipt)
            # Re-read every immutable source to verify persisted results and the
            # original baseline after the alternative has been calculated.
            prior = {**receipt, "status": "completed", "sources": dict(receipt["sources"])}
            state = load_saved(api, prior, receipt)
        verify_dataset(state, manifest, files)
        receipt["links"] = project_links(state, web_url)
        receipt["expected_results"] = manifest["expected"]
        receipt["limitations"] = manifest["limitations"]
        receipt["status"] = "verified" if args.reuse else "completed"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://api:8000")
    parser.add_argument("--web-url", default="http://localhost:3000")
    parser.add_argument(
        "--origin",
        default=os.environ.get("ALLOWED_ORIGINS", "http://localhost:3000").split(",")[0].strip(),
    )
    parser.add_argument("--fixtures", default="/fixtures/case-study")
    parser.add_argument("--email", default=os.environ.get("DEMO_EMAIL"))
    parser.add_argument(
        "--register",
        action="store_true",
        help="Explicitly create a fresh organization/account using supplied credentials",
    )
    parser.add_argument(
        "--reuse", help="Verify a completed receipt through public GETs only after login"
    )
    parser.add_argument("--output", default="/receipts/demo-" + str(uuid4()) + ".json")
    args = parser.parse_args()
    if args.register and args.reuse:
        parser.error("--register and --reuse are mutually exclusive")
    receipt = {
        "seed_version": SEED_VERSION,
        "is_demo_data": True,
        "started_at": datetime.now(UTC).isoformat(),
        "status": "failed",
        "sources": {},
        "timings": [],
    }
    try:
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        # Reserve a new receipt before any HTTP side effect. Never replace an
        # earlier receipt, even if the requested creation later fails.
        file = output.open("x")
        os.fchmod(file.fileno(), 0o600)
    except OSError:
        print(
            "Receipt could not be created without replacing an existing file; no HTTP request made",
            file=sys.stderr,
        )
        return 1
    started = time.perf_counter()
    exit_code = 0
    try:
        execute(args, receipt)
    except SeedError as exc:
        receipt["error"] = str(exc)
        exit_code = 1
    except KeyboardInterrupt:
        receipt["error"] = (
            "Demo interrupted; already created records remain and are listed in this receipt"
        )
        exit_code = 1
    except (httpx.HTTPError, OSError, ValueError, KeyError, TypeError, StopIteration):
        receipt["error"] = (
            "Demo authentication, HTTP, fixture or saved-result validation failed; no credentials or response body recorded"
        )
        exit_code = 1
    receipt["elapsed_seconds"] = round(time.perf_counter() - started, 6)
    receipt["completed_at"] = datetime.now(UTC).isoformat()
    try:
        with file:
            json.dump(receipt, file, indent=2)
            file.write("\n")
    except OSError:
        print(
            "Receipt could not be written; no credentials or response body recorded",
            file=sys.stderr,
        )
        return 1
    print(
        json.dumps(
            {
                "status": receipt["status"],
                "receipt": str(output),
                "sources": receipt["sources"],
                "links": receipt.get("links", {}),
                "elapsed_seconds": receipt["elapsed_seconds"],
            },
            indent=2,
        )
    )
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
