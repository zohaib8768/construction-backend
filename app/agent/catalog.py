"""Agent tool catalog over the application's own authenticated API routes.

Every tool is an allow-listed, existing route. The model never supplies a URL,
credential or project override: names map to fixed routes, the server binds the
selected project, and each endpoint keeps its own validation and permissions.

Tools are designed for an LLM, not mirrored blindly from OpenAPI: each has a
readable unique name, an agent-facing description, an explicit approval policy
and a flat parameter schema derived from the route's real request models.
"""

import copy
import hashlib
import json
import re
from dataclasses import dataclass
from functools import lru_cache
from urllib.parse import urlencode
from uuid import UUID

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.routing import APIRoute, iter_route_contexts
from pydantic import BaseModel, ValidationError

# Deliberate module opt-in: new endpoints in unrelated modules never become tools.
# The grounded assistant router is excluded: it is itself an LLM call, and the
# agent answers from domain records directly.
MODULES = frozenset(
    {
        "app.projects.router",
        "app.models.router",
        "app.design.router",
        "app.estimating.router",
        "app.scheduling.router",
        "app.scenarios.router",
        "app.reports.router",
        "app.models.ifc_router",
        "app.models.revision_router",
        "app.reports.revision_router",
        "app.reports.revision_export",
        "app.sitetwin.router",
        "app.sitetwin.registration_router",
        "app.predictions.router",
        "app.models.edit_router",
    }
)
EXCLUSIONS = [
    "Sign-in, account registration, password handling and organization invitations use the account UI.",
    "Interactive 3D viewing and camera/labelled-point selection use the viewer; tools accept explicit saved IDs/coordinates.",
    "Engineering certification, arbitrary IFC authoring, automatic approvals and external messages are unsupported.",
    "No WhatsApp or other messaging-channel integration is installed.",
]

P = "/api/v1/projects"


@dataclass(frozen=True)
class Spec:
    name: str
    description: str
    core: bool = False  # Loaded in every turn; others are discovered with find_tools.
    approval: bool | None = None  # None: required for every non-GET method.
    large_json: bool = False  # Accept a JSON attachment for a large body field.


# Keyed by "METHOD path-after-/api/v1/projects". Unlisted routes in allow-listed
# modules are refused at startup (see catalog()), so coverage stays deliberate.
SPECS: dict[str, Spec] = {
    # Projects
    "GET /": Spec(
        "list_projects",
        "List the projects the user can access (id, name, currency, region, status, role). "
        "Use to find a project by name before select_project.",
        core=True,
    ),
    "POST /": Spec(
        "create_project",
        "Create a new project. Needs name, 3-letter currency (e.g. PKR, USD), region, IANA timezone "
        "(e.g. Asia/Karachi), unit_preferences (SI or imperial) and calendar "
        "{working_weekdays: [0=Mon..6=Sun], hours_per_day}. Sensible defaults for the user's "
        "locale are acceptable; the user reviews before it is saved.",
        core=True,
    ),
    "GET /{project_id}/": Spec(
        "get_project",
        "Read the selected project's settings (currency, region, timezone, units, calendar, status).",
        core=True,
    ),
    "PUT /{project_id}/": Spec(
        "update_project",
        "Replace the selected project's settings. Send every field (read get_project first and "
        "change only what the user asked).",
    ),
    "DELETE /{project_id}/": Spec(
        "delete_project",
        "Permanently delete the selected project and all of its saved records. Only on explicit request.",
    ),
    "GET /{project_id}/members/": Spec(
        "list_project_members", "List the selected project's members and roles."
    ),
    "PUT /{project_id}/members/": Spec(
        "assign_project_member",
        "Give an existing organization user a role on the selected project.",
    ),
    "DELETE /{project_id}/members/{user_id}/": Spec(
        "remove_project_member", "Remove a user's access to the selected project."
    ),
    "GET /{project_id}/assets/": Spec(
        "list_project_files", "List files/notes uploaded to the selected project."
    ),
    "POST /{project_id}/assets/": Spec(
        "upload_project_note",
        "Save an uploaded conversation attachment to the project as a note/file.",
    ),
    "GET /{project_id}/assets/{asset_id}/download": Spec(
        "download_project_file", "Get an authenticated download link for a project file."
    ),
    # Concept design
    "POST /{project_id}/concept-models/preview/": Spec(
        "preview_concept",
        "Compute a conceptual massing model (quantities: areas, volumes, storeys) WITHOUT saving. "
        "Inputs: name; plot {width, depth, unit m|ft}; building {footprint_width, footprint_depth, "
        "storeys 1-8, floor_to_floor_height, optional slab_thickness, unit m|ft, template "
        "'rectangular'}. Dimensions are decimal numbers > 0. Use to show the user a concept "
        "before save_concept. Convert local area units (e.g. marla, kanal, sq ft) to plot "
        "dimensions and state the conversion you assumed.",
        core=True,
        approval=False,
    ),
    "POST /{project_id}/concept-models/": Spec(
        "save_concept",
        "Save a conceptual massing model as a new model version (same inputs as preview_concept). "
        "Optionally parent_version_id to revise an existing concept version.",
        core=True,
    ),
    "GET /{project_id}/model-versions/": Spec(
        "list_model_versions",
        "List saved model versions (concepts and IFC imports) with their IDs, newest first.",
        core=True,
    ),
    "GET /{project_id}/model-versions/{version_id}/": Spec(
        "get_model_version",
        "Read one saved model version: parameters, elements and quantities (with quantity IDs "
        "needed for estimates and schedules).",
        core=True,
    ),
    # Estimating
    "GET /{project_id}/rate-libraries/template/": Spec(
        "download_rate_template", "Get a link to the CSV template for importing a rate library."
    ),
    "POST /{project_id}/rate-libraries/import/": Spec(
        "import_rate_library",
        "Import a rate library from an uploaded CSV attachment. metadata: name, source, region, "
        "currency, effective_date (YYYY-MM-DD).",
    ),
    "GET /{project_id}/rate-libraries/": Spec(
        "list_rate_libraries", "List imported rate libraries (unit rates used to price estimates)."
    ),
    "GET /{project_id}/rate-libraries/{library_id}/": Spec(
        "get_rate_library", "Read a rate library's items (cost codes, units, rates, rate item IDs)."
    ),
    "GET /{project_id}/rate-libraries/{library_id}/source/": Spec(
        "download_rate_library_source", "Get a link to a rate library's original CSV."
    ),
    "POST /{project_id}/estimates/": Spec(
        "create_estimate",
        "Calculate and save a cost estimate for a model version using a rate library. Map every "
        "model quantity_id to a disposition: rate (with rate_item_id), unpriced or exclude, each "
        "with a reason. additions are decimal-string percentages (allowance, overhead, "
        "contingency, tax, markup). Read the model version and rate library first for IDs.",
        large_json=True,
    ),
    "GET /{project_id}/estimates/": Spec(
        "list_estimates", "List saved cost estimates with totals, newest first.", core=True
    ),
    "GET /{project_id}/estimates/{estimate_id}/": Spec(
        "get_estimate",
        "Read a saved estimate: line items, subtotals, coverage, currency.",
        core=True,
    ),
    "GET /{project_id}/estimates/{estimate_id}/export/": Spec(
        "export_estimate", "Get a link to download an estimate/BOQ export."
    ),
    # Scheduling
    "GET /{project_id}/activities/template/{kind}/": Spec(
        "download_activity_template", "Get a link to the activities or dependencies CSV template."
    ),
    "POST /{project_id}/activities/import/": Spec(
        "import_activities",
        "Import a schedule activity network from uploaded activities and dependencies CSV attachments.",
    ),
    "GET /{project_id}/activity-versions/": Spec(
        "list_activity_versions", "List imported activity networks (needed to calculate schedules)."
    ),
    "GET /{project_id}/activity-versions/{version_id}/": Spec(
        "get_activity_version",
        "Read an activity network: activities (IDs, durations) and dependencies.",
    ),
    "GET /{project_id}/activity-versions/{version_id}/source/{kind}/": Spec(
        "download_activity_source", "Get a link to an activity network's original CSV."
    ),
    "POST /{project_id}/calendars/": Spec(
        "create_calendar",
        "Save a working calendar: name, working_weekdays [0=Mon..6=Sun], hours_per_day, holidays "
        "[YYYY-MM-DD], timezone.",
    ),
    "GET /{project_id}/calendars/": Spec("list_calendars", "List saved working calendars."),
    "GET /{project_id}/calendars/{calendar_id}/": Spec("get_calendar", "Read a working calendar."),
    "POST /{project_id}/schedules/calculate/": Spec(
        "calculate_schedule",
        "Calculate and save a CPM schedule run from an activity network and calendar, with a "
        "start_date and optional quantity-driven duration_mappings.",
        large_json=True,
    ),
    "GET /{project_id}/schedule-runs/": Spec(
        "list_schedule_runs",
        "List saved schedule calculations (duration, finish date, status), newest first.",
        core=True,
    ),
    "GET /{project_id}/schedule-runs/{run_id}/": Spec(
        "get_schedule_run",
        "Read a schedule run: activities with dates, float and the critical path.",
        core=True,
    ),
    # Baselines and scenarios
    "POST /{project_id}/baselines/": Spec(
        "create_baseline",
        "Freeze a baseline from a model version, estimate and schedule run (all saved IDs).",
    ),
    "GET /{project_id}/baselines/": Spec("list_baselines", "List saved baselines."),
    "GET /{project_id}/baselines/{baseline_id}/": Spec("get_baseline", "Read a saved baseline."),
    "POST /{project_id}/scenarios/": Spec(
        "create_scenario",
        "Run a what-if scenario against a baseline. changes: up to 20 of "
        "concept_dimension_update, rate_override or activity_duration_override.",
    ),
    "GET /{project_id}/scenarios/": Spec(
        "list_scenarios", "List saved what-if scenarios with cost/schedule deltas.", core=True
    ),
    "GET /{project_id}/scenarios/{scenario_id}/": Spec(
        "get_scenario", "Read a scenario's metrics, changes and top cost/schedule contributors."
    ),
    "GET /{project_id}/scenarios/{scenario_id}/report/": Spec(
        "download_scenario_report",
        "Get a link to a scenario report (format pdf/csv/json as offered).",
    ),
    # IFC
    "POST /{project_id}/ifc-uploads/": Spec(
        "import_ifc_model",
        "Start importing an uploaded IFC4 attachment as a new model version (background job). "
        "metadata: name, source, is_demo_data, idempotency_key (new UUID). Then check the job.",
    ),
    "GET /{project_id}/ifc-jobs/": Spec(
        "list_ifc_jobs", "List IFC import/edit background jobs and their status.", core=True
    ),
    "GET /{project_id}/ifc-jobs/{job_id}/": Spec(
        "get_ifc_job", "Read one IFC job's current status, errors and resulting model version."
    ),
    "POST /{project_id}/ifc-jobs/{job_id}/retry/": Spec("retry_ifc_job", "Retry a failed IFC job."),
    "GET /{project_id}/ifc-jobs/{job_id}/source/": Spec(
        "download_ifc_job_source", "Get a link to the IFC file submitted to a job."
    ),
    "GET /{project_id}/ifc-models/": Spec(
        "list_ifc_models", "List imported IFC model versions.", core=True
    ),
    "GET /{project_id}/ifc-models/{version_id}/": Spec(
        "get_ifc_model",
        "Read an imported IFC model: storeys, element counts, quantities, coverage.",
    ),
    "GET /{project_id}/ifc-models/{version_id}/source/": Spec(
        "download_ifc_model_source", "Get a link to an IFC model's source file."
    ),
    "GET /{project_id}/ifc-models/{version_id}/viewer-asset/": Spec(
        "get_ifc_viewer_asset", "Get a link to an IFC model's 3D viewer asset."
    ),
    "POST /{project_id}/ifc-models/{version_id}/edit-preview/": Spec(
        "preview_ifc_edit",
        "Preview a bounded IFC placement edit (no save) to check validity and effects.",
        approval=False,
    ),
    "POST /{project_id}/ifc-models/{version_id}/edits/": Spec(
        "apply_ifc_edit",
        "Apply a previewed IFC placement edit as a new model version (background job).",
    ),
    # Revisions
    "POST /{project_id}/ifc-comparisons/": Spec(
        "compare_model_versions",
        "Compare two saved model versions (before/after) and save the diff.",
    ),
    "GET /{project_id}/ifc-comparisons/": Spec(
        "list_model_comparisons", "List saved model comparisons."
    ),
    "GET /{project_id}/ifc-comparisons/{comparison_id}/": Spec(
        "get_model_comparison", "Read a model comparison's added/removed/changed elements."
    ),
    "POST /{project_id}/ifc-comparisons/{comparison_id}/reviews/": Spec(
        "review_model_comparison", "Record a human review decision on a model comparison."
    ),
    "GET /{project_id}/ifc-comparisons/{comparison_id}/reviews/": Spec(
        "list_comparison_reviews", "List review decisions recorded on a model comparison."
    ),
    "GET /{project_id}/ifc-comparisons/{comparison_id}/reviews/{review_id}/": Spec(
        "get_comparison_review", "Read one comparison review."
    ),
    "GET /{project_id}/ifc-comparisons/{comparison_id}/report/": Spec(
        "download_revision_report", "Get a link to a revision comparison report."
    ),
    # Site observations and registration
    "POST /{project_id}/site-observations/": Spec(
        "create_site_observation",
        "Save a site photo attachment as a site observation (with metadata).",
    ),
    "GET /{project_id}/site-observations/": Spec(
        "list_site_observations", "List site observations (photos) recorded for the project."
    ),
    "GET /{project_id}/site-observations/{observation_id}/": Spec(
        "get_site_observation", "Read a site observation's metadata and review state."
    ),
    "GET /{project_id}/site-observations/{observation_id}/photo/preview/": Spec(
        "get_site_photo_preview", "Get a link to a site photo's preview image."
    ),
    "GET /{project_id}/site-observations/{observation_id}/photo/source/": Spec(
        "get_site_photo_source", "Get a link to a site photo's original file."
    ),
    "POST /{project_id}/site-observations/{observation_id}/reviews/": Spec(
        "review_site_observation", "Record a human review decision on a site observation."
    ),
    "GET /{project_id}/site-observations/{observation_id}/reviews/": Spec(
        "list_site_observation_reviews", "List reviews of a site observation."
    ),
    "GET /{project_id}/site-observations/{observation_id}/reviews/{review_id}/": Spec(
        "get_site_observation_review", "Read one site observation review."
    ),
    "POST /{project_id}/site-registrations/": Spec(
        "create_site_registration",
        "Save a photo-to-model registration from labelled reference points.",
    ),
    "GET /{project_id}/site-registrations/": Spec(
        "list_site_registrations", "List saved photo-to-model registrations."
    ),
    "GET /{project_id}/site-registrations/reference-vertices/": Spec(
        "list_reference_vertices", "List model reference vertices usable for photo registration."
    ),
    "GET /{project_id}/site-registrations/{registration_id}/": Spec(
        "get_site_registration", "Read a saved site registration."
    ),
    "POST /{project_id}/site-registrations/estimate-pose/": Spec(
        "estimate_camera_pose",
        "Estimate a camera pose from labelled points (preview, no save).",
        approval=False,
    ),
    "POST /{project_id}/site-registrations/suggest-pixels/": Spec(
        "suggest_reference_pixels",
        "Suggest photo pixels for model corners (preview, no save).",
        approval=False,
    ),
    "POST /{project_id}/site-registrations/match-pixels/": Spec(
        "match_reference_pixels",
        "Match reference pixels between photos (preview, no save).",
        approval=False,
    ),
    "POST /{project_id}/site-registrations/review-candidates/": Spec(
        "review_photo_candidates",
        "Ask the hosted vision model to review candidate photo points. Sends a photo thumbnail "
        "externally, so it needs the user's explicit consent.",
    ),
    "POST /{project_id}/site-registrations/{registration_id}/reviews/": Spec(
        "review_site_registration", "Record a human review decision on a site registration."
    ),
    "GET /{project_id}/site-registrations/{registration_id}/reviews/": Spec(
        "list_site_registration_reviews", "List reviews of a site registration."
    ),
    "GET /{project_id}/site-registrations/{registration_id}/reviews/{review_id}/": Spec(
        "get_site_registration_review", "Read one site registration review."
    ),
    # Predictive research
    "POST /{project_id}/predictive-research/evaluate/": Spec(
        "evaluate_predictive_research",
        "Evaluate a historical cost/duration dataset for research-grade predictions (no save). "
        "Large datasets: upload a JSON attachment and pass json_attachment {attachment_id, field: 'dataset'}.",
        approval=False,
        large_json=True,
    ),
}


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    ).hexdigest()


def _strip_titles(schema, named=False):
    """Drop the schema keyword `title` (tokens without meaning for the model).

    `named` marks a mapping of names to schemas (properties/$defs), where a key
    called "title" is a real field and must be kept.
    """
    if isinstance(schema, dict):
        return {
            k: _strip_titles(v, k in ("properties", "$defs", "patternProperties") and not named)
            for k, v in schema.items()
            if named or not (k == "title" and isinstance(v, str))
        }
    if isinstance(schema, list):
        return [_strip_titles(item) for item in schema]
    return schema


def _rewrite_refs(schema):
    if isinstance(schema, dict):
        return {
            k: (v.replace("#/components/schemas/", "#/$defs/") if k == "$ref" else _rewrite_refs(v))
            for k, v in schema.items()
        }
    if isinstance(schema, list):
        return [_rewrite_refs(item) for item in schema]
    return schema


def _pydantic_errors(exc: ValidationError | list, prefix: str = "") -> str:
    errors = exc.errors() if isinstance(exc, ValidationError) else exc
    lines = []
    for error in errors[:12]:
        loc = ".".join(str(part) for part in error.get("loc", ()) if part not in ("body",))
        lines.append(f"{prefix}{loc or '(input)'}: {error.get('msg', 'invalid')}")
    if len(errors) > 12:
        lines.append(f"... and {len(errors) - 12} more problems")
    return "; ".join(lines)


@dataclass(frozen=True)
class Tool:
    name: str
    method: str
    path: str
    route: APIRoute
    operation: dict
    components: dict
    spec: Spec

    @property
    def group(self):
        return (
            self.route.endpoint.__module__.removeprefix("app.")
            .removesuffix(".router")
            .replace(".", "_")
        )

    @property
    def confirm(self):
        """Human approval required before execution."""
        if self.spec.approval is not None:
            return self.spec.approval
        return self.method != "GET"

    @property
    def multipart(self):
        return "multipart/form-data" in self.operation.get("requestBody", {}).get("content", {})

    @property
    def artifact(self):
        return self.method == "GET" and self.route.response_model is None

    @property
    def title(self):
        return self.name.replace("_", " ").capitalize()

    def summary(self):
        return {
            "name": self.name,
            "group": self.group,
            "title": self.title,
            "description": self.spec.description,
            "method": self.method,
            "path": self.path,
            "confirmation_required": self.confirm,
            "multipart": self.multipart,
            "artifact": self.artifact,
        }

    def metadata_model(self):
        # Form strings alone do not expose their embedded domain contract in OpenAPI.
        from app.estimating.schemas import LibraryInput
        from app.models.ifc_schemas import IfcUploadInput
        from app.scheduling.schemas import ImportInput
        from app.sitetwin.schemas import ObservationInput

        return {
            "app.estimating.router": LibraryInput,
            "app.models.ifc_router": IfcUploadInput,
            "app.scheduling.router": ImportInput,
            "app.sitetwin.router": ObservationInput,
        }.get(self.route.endpoint.__module__)

    def _collect_defs(self, value, needed):
        if isinstance(value, dict):
            ref = value.get("$ref", "").removeprefix("#/components/schemas/")
            if ref in self.components and ref not in needed:
                needed[ref] = self.components[ref]
                self._collect_defs(needed[ref], needed)
            for item in value.values():
                self._collect_defs(item, needed)
        elif isinstance(value, list):
            for item in value:
                self._collect_defs(item, needed)

    def describe(self):
        roots = {
            "parameters": self.operation.get("parameters", []),
            "requestBody": self.operation.get("requestBody"),
        }
        needed = {}
        self._collect_defs(roots, needed)
        return {
            **self.summary(),
            **roots,
            "schemas": needed,
            "form_metadata_schema": self.metadata_model().model_json_schema()
            if self.multipart and self.metadata_model()
            else None,
            "argument_shape": {
                "path": "route parameters except project_id (server bound)",
                "query": "query parameters",
                "body": "JSON body, or text form fields for multipart",
                "files": "multipart field -> uploaded attachment UUID",
                "body_attachment": "Optional JSON attachment UUID instead of body for a large JSON request; all fields still validated",
                "body_attachment_field": "Optional top-level body field to fill from that attachment (e.g. dataset); other fields are supplied in body, with no overwrite",
            },
            "function": self.function_definition(),
        }

    # ----- Function-calling interface -------------------------------------------------

    def _layout(self):
        """Flat model-facing parameters -> (section, field) in the route's argument shape."""
        layout = {}
        properties = {}
        required = []
        defs = {}
        for parameter in self.operation.get("parameters", []):
            if parameter["name"] == "project_id" or parameter["in"] not in ("path", "query"):
                continue
            schema = dict(parameter.get("schema", {}))
            if parameter.get("description"):
                schema["description"] = parameter["description"]
            properties[parameter["name"]] = schema
            layout[parameter["name"]] = (parameter["in"], parameter["name"])
            if parameter.get("required"):
                required.append(parameter["name"])
        content = self.operation.get("requestBody", {}).get("content", {})
        if self.multipart:
            ref = content["multipart/form-data"]["schema"]["$ref"].rsplit("/", 1)[-1]
            form = self.components[ref]
            for key, prop in form["properties"].items():
                binary = (
                    prop.get("format") == "binary"
                    or prop.get("contentMediaType") == "application/octet-stream"
                )
                if binary:
                    properties[key] = {
                        "type": "string",
                        "description": "ID (UUID) of a file the user attached to this conversation. "
                        + prop.get("description", ""),
                    }
                    layout[key] = ("files", key)
                elif key == "metadata" and self.metadata_model():
                    schema = self.metadata_model().model_json_schema()
                    defs.update(schema.pop("$defs", {}))
                    schema["description"] = "Form metadata object (sent as JSON)."
                    properties[key] = schema
                    layout[key] = ("form_json", key)
                else:
                    properties[key] = prop
                    layout[key] = ("form", key)
            required.extend(form.get("required", []))
        elif "application/json" in content:
            body = content["application/json"]["schema"]
            ref = body.get("$ref", "").removeprefix("#/components/schemas/")
            target = self.components.get(ref, body)
            self._collect_defs(target, defs)
            spread = (
                target.get("type") == "object"
                and target.get("properties")
                and not (set(target["properties"]) & set(properties))
            )
            if spread:
                for key, prop in target["properties"].items():
                    properties[key] = prop
                    layout[key] = ("body", key)
                required.extend(target.get("required", []))
            else:
                properties["body"] = body
                layout["body"] = ("body", None)
                if self.operation["requestBody"].get("required"):
                    required.append("body")
            if self.spec.large_json:
                properties["json_attachment"] = {
                    "type": "object",
                    "description": "Optional: take the JSON body (or one field) from a JSON file "
                    "the user attached, instead of typing large data inline.",
                    "properties": {
                        "attachment_id": {"type": "string"},
                        "field": {"type": ["string", "null"]},
                    },
                    "required": ["attachment_id"],
                }
                layout["json_attachment"] = ("attachment", None)
        return layout, properties, required, defs

    def function_definition(self):
        _, properties, required, defs = self._layout()
        parameters = {"type": "object", "properties": properties, "required": sorted(set(required))}
        if defs:
            parameters["$defs"] = defs
        parameters = _strip_titles(_rewrite_refs(parameters))
        description = self.spec.description
        if self.confirm:
            description += " Requires the user's approval in the app before it runs; call it to prepare the proposal."
        if self.artifact:
            description += " Returns an authenticated link, not file contents."
        return {
            "type": "function",
            "name": self.name,
            "description": description,
            "parameters": parameters,
            "strict": False,
        }

    def from_flat(self, flat):
        """Map model-facing flat arguments to {path, query, body, files, body_attachment...}."""
        if not isinstance(flat, dict):
            raise HTTPException(422, "Arguments must be a JSON object")
        layout, _, _, _ = self._layout()
        unknown = sorted(set(flat) - set(layout))
        if unknown:
            raise HTTPException(
                422,
                f"Unknown parameter(s) {unknown}. Allowed: {sorted(layout)}. "
                "Never pass project_id; the selected project is bound automatically.",
            )
        arguments = {"path": {}, "query": {}}
        for key, value in flat.items():
            section, field = layout[key]
            if section in ("path", "query"):
                if value is not None:
                    arguments[section][field] = value
            elif section == "files":
                arguments.setdefault("files", {})[field] = value
            elif section == "form":
                arguments.setdefault("body", {})[field] = value
            elif section == "form_json":
                arguments.setdefault("body", {})[field] = (
                    value if isinstance(value, str) else json.dumps(value)
                )
            elif section == "body" and field is None:
                arguments["body"] = value
            elif section == "body":
                arguments.setdefault("body", {})[field] = value
            elif section == "attachment":
                if not isinstance(value, dict) or not value.get("attachment_id"):
                    raise HTTPException(422, "json_attachment needs attachment_id")
                arguments["body_attachment"] = value["attachment_id"]
                if value.get("field"):
                    arguments["body_attachment_field"] = value["field"]
        if self.route.body_field is not None and not self.multipart and "body" not in arguments:
            if "body_attachment" not in arguments:
                arguments["body"] = {}
        return arguments

    # ----- Validation and URL building ------------------------------------------------

    def validate(self, arguments, project_id):
        if not isinstance(arguments, dict) or set(arguments) - {"path", "query", "body", "files"}:
            raise HTTPException(422, "Tool arguments use only path, query, body and files")
        clean = {}
        problems = []
        for section, fields in (
            ("path", self.route.dependant.path_params),
            ("query", self.route.dependant.query_params),
        ):
            values = arguments.get(section, {})
            allowed = {field.alias for field in fields if field.alias != "project_id"}
            if not isinstance(values, dict) or set(values) - allowed:
                extra = sorted(set(values) - allowed) if isinstance(values, dict) else values
                raise HTTPException(
                    422,
                    f"Unknown {section} parameter(s) {extra}; allowed {sorted(allowed)}. "
                    "project_id is bound by the server.",
                )
            clean[section] = {}
            for field in fields:
                if field.alias == "project_id":
                    if project_id is None:
                        raise HTTPException(
                            422,
                            "No project is selected. Call select_project with a project ID "
                            "from list_projects first.",
                        )
                    value = project_id
                elif field.alias in values:
                    value = values[field.alias]
                elif field.field_info.is_required():
                    problems.append(f"{field.alias}: required")
                    continue
                else:
                    continue
                value, errors = field.validate(value, {}, loc=(section, field.alias))
                if errors:
                    problems.append(_pydantic_errors(errors))
                    continue
                clean[section][field.alias] = jsonable_encoder(value)
        if problems:
            raise HTTPException(422, "Invalid parameters: " + "; ".join(problems))
        body = arguments.get("body")
        files = arguments.get("files", {})
        if self.multipart:
            schema = self.operation["requestBody"]["content"]["multipart/form-data"]["schema"]
            schema = self.components[schema["$ref"].rsplit("/", 1)[-1]]
            properties = schema["properties"]
            file_names = {
                key
                for key, prop in properties.items()
                if prop.get("format") == "binary"
                or prop.get("contentMediaType") == "application/octet-stream"
            }
            if not isinstance(files, dict) or set(files) != file_names:
                raise HTTPException(
                    422,
                    f"Provide exactly these attachment fields: {sorted(file_names)} "
                    "(each the ID of a file attached to this conversation).",
                )
            if not isinstance(body or {}, dict) or set(body or {}) - (set(properties) - file_names):
                raise HTTPException(
                    422,
                    f"Unknown form fields; allowed {sorted(set(properties) - file_names)}",
                )
            missing = [f for f in schema.get("required", []) if f not in {**(body or {}), **files}]
            if missing:
                raise HTTPException(422, f"Missing required field(s): {missing}")
            try:
                clean["files"] = {key: str(UUID(value)) for key, value in files.items()}
            except (ValueError, TypeError, AttributeError):
                raise HTTPException(
                    422, "File fields must be attachment IDs (UUIDs) from this conversation"
                ) from None
            if any(not isinstance(value, str) for value in (body or {}).values()):
                raise HTTPException(422, "Multipart metadata must be a JSON string")
            clean["body"] = dict(body or {})
            if self.metadata_model():
                from app.assistant.provider import strict_json

                try:
                    metadata = clean["body"]["metadata"]
                    strict_json(metadata)
                    validated = self.metadata_model().model_validate_json(metadata)
                    clean["body"]["metadata"] = validated.model_dump_json()
                except ValidationError as exc:
                    raise HTTPException(
                        422, "Invalid metadata: " + _pydantic_errors(exc, "metadata.")
                    ) from None
                except (ValueError, KeyError, RecursionError):
                    raise HTTPException(
                        422, "metadata must be a JSON object matching the form metadata schema"
                    ) from None
        elif self.route.body_field:
            if files:
                raise HTTPException(422, "This tool does not accept files")
            value, errors = self.route.body_field.validate(body, {}, loc=("body",))
            if errors:
                # Field paths and messages only; never echo submitted values.
                raise HTTPException(422, "Invalid input: " + _pydantic_errors(errors))
            if isinstance(value, BaseModel):
                clean["body"] = value.model_dump(mode="json")
            else:
                clean["body"] = jsonable_encoder(value)
        elif body not in (None, {}) or files:
            raise HTTPException(422, "This tool does not accept a body or files")
        if len(json.dumps(clean).encode()) > 1024 * 1024:
            raise HTTPException(413, "Tool arguments exceed 1 MiB")
        return clean

    def url(self, arguments):
        path = self.path
        for key, value in arguments["path"].items():
            # Validate again against route types; strings cannot introduce URL segments.
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", str(value)):
                raise HTTPException(422, f"Unsafe path parameter {key}")
            path = path.replace("{" + key + "}", str(value))
        if "{" in path:
            raise HTTPException(422, "Unresolved route parameter")
        query = urlencode(
            {key: value for key, value in arguments["query"].items() if value is not None},
            doseq=True,
        )
        return path + ("?" + query if query else "")


@lru_cache(maxsize=4)
def _build(app_id, app):
    schema = app.openapi()
    components = schema.get("components", {}).get("schemas", {})
    result = {}
    for context in iter_route_contexts(app.routes):
        route = context.original_route
        if (
            not isinstance(route, APIRoute)
            or route.endpoint.__module__ not in MODULES
            or not context.path.startswith(P + "/")
        ):
            continue
        for method in sorted(route.methods & {"GET", "POST", "PUT", "DELETE"}):
            key = f"{method} {context.path.removeprefix(P)}"
            spec = SPECS.get(key)
            if spec is None:
                raise RuntimeError(f"Agent catalog has no tool specification for {key}")
            if spec.name in result:
                raise RuntimeError(f"Duplicate agent tool name {spec.name}")
            result[spec.name] = Tool(
                spec.name,
                method,
                context.path,
                route,
                copy.deepcopy(schema["paths"][context.path][method.lower()]),
                components,
                spec,
            )
    return result


def catalog(app):
    return _build(id(app), app)


def get_tool(app, name):
    tool = catalog(app).get(name)
    if tool is None:
        raise HTTPException(422, f"Unknown tool {name!r}")
    return tool


def acknowledgements(tool, arguments):
    result = []

    def visit(value, path):
        if isinstance(value, dict):
            for key, item in value.items():
                pointer = f"{path}/{key}"
                if (
                    (key.startswith("confirm_") or key in {"permission_to_use", "consent"})
                    and item is True
                ) or (key == "decision" and item in ("approve", "verify")):
                    result.append(pointer)
                visit(item, pointer)
        elif isinstance(value, list):
            for index, item in enumerate(value):
                visit(item, f"{path}/{index}")

    visit(arguments.get("body"), "/body")
    if tool.method == "DELETE":
        result.append("delete")
    return result


def needs_approval(tool, arguments):
    """Approval policy: the tool's default, plus any call carrying consent/review flags.

    A preview that is safe to run automatically still needs a person when its inputs
    assert consent, permission or a review decision on the user's behalf.
    """
    return tool.confirm or bool(acknowledgements(tool, arguments))
