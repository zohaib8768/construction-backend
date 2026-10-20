"""Fixed application-operation catalog. No arbitrary paths or externally supplied credentials."""

import hashlib
import json
import re
from dataclasses import dataclass
from urllib.parse import urlencode
from uuid import UUID

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.routing import APIRoute, iter_route_contexts
from pydantic import BaseModel, ValidationError

# Deliberate module opt-in: new endpoints in unrelated modules never become tools.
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
        "app.assistant.router",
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


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    ).hexdigest()


@dataclass(frozen=True)
class Tool:
    name: str
    method: str
    path: str
    route: APIRoute
    operation: dict
    components: dict

    @property
    def group(self):
        return (
            self.route.endpoint.__module__.removeprefix("app.")
            .removesuffix(".router")
            .replace(".", "_")
        )

    @property
    def confirm(self):
        return self.method != "GET"

    @property
    def multipart(self):
        return "multipart/form-data" in self.operation.get("requestBody", {}).get("content", {})

    @property
    def artifact(self):
        return self.method == "GET" and self.route.response_model is None

    def summary(self):
        return {
            "name": self.name,
            "group": self.group,
            "title": self.operation.get("summary", self.route.name),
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

    def describe(self):
        roots = {
            "parameters": self.operation.get("parameters", []),
            "requestBody": self.operation.get("requestBody"),
        }
        needed = {}

        def collect(value):
            if isinstance(value, dict):
                ref = value.get("$ref", "").removeprefix("#/components/schemas/")
                if ref in self.components and ref not in needed:
                    needed[ref] = self.components[ref]
                    collect(needed[ref])
                for item in value.values():
                    collect(item)
            elif isinstance(value, list):
                for item in value:
                    collect(item)

        collect(roots)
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
        }

    def validate(self, arguments, project_id):
        if not isinstance(arguments, dict) or set(arguments) - {"path", "query", "body", "files"}:
            raise HTTPException(422, "Tool arguments use only path, query, body and files")
        clean = {}
        for section, fields in (
            ("path", self.route.dependant.path_params),
            ("query", self.route.dependant.query_params),
        ):
            values = arguments.get(section, {})
            if not isinstance(values, dict) or set(values) - {
                field.alias for field in fields if field.alias != "project_id"
            }:
                raise HTTPException(422, f"Unknown {section} parameter; project_id is server bound")
            clean[section] = {}
            for field in fields:
                if field.alias == "project_id":
                    if project_id is None:
                        raise HTTPException(422, "Select an authorized project first")
                    value = project_id
                elif field.alias in values:
                    value = values[field.alias]
                elif field.field_info.is_required():
                    raise HTTPException(422, f"Missing {section}.{field.alias}")
                else:
                    continue
                value, errors = field.validate(value, {}, loc=(section, field.alias))
                if errors:
                    raise HTTPException(422, f"Invalid {section}.{field.alias}")
                clean[section][field.alias] = jsonable_encoder(value)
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
            if (
                not isinstance(files, dict)
                or set(files) != file_names
                or not isinstance(body or {}, dict)
                or set(body or {}) - (set(properties) - file_names)
            ):
                raise HTTPException(
                    422, "Provide exactly the documented multipart files and text fields"
                )
            if any(field not in {**(body or {}), **files} for field in schema.get("required", [])):
                raise HTTPException(422, "Missing required multipart field")
            try:
                clean["files"] = {key: str(UUID(value)) for key, value in files.items()}
            except (ValueError, TypeError, AttributeError):
                raise HTTPException(422, "Files must reference attachment UUIDs") from None
            if any(not isinstance(value, str) for value in (body or {}).values()):
                raise HTTPException(
                    422, "Multipart metadata must be a JSON string, not a nested object"
                )
            clean["body"] = dict(body or {})
            if self.metadata_model():
                from app.assistant.provider import strict_json

                try:
                    metadata = clean["body"]["metadata"]
                    strict_json(metadata)
                    validated = self.metadata_model().model_validate_json(metadata)
                    clean["body"]["metadata"] = validated.model_dump_json()
                except (ValueError, KeyError, ValidationError, RecursionError):
                    raise HTTPException(
                        422, "Invalid form metadata: inspect form_metadata_schema"
                    ) from None
        elif self.route.body_field:
            if files:
                raise HTTPException(422, "This tool does not accept files")
            value, errors = self.route.body_field.validate(body, {}, loc=("body",))
            if errors:
                # Never persist secrets or expose arbitrary Pydantic input in errors.
                raise HTTPException(
                    422, "Invalid body: inspect the tool schema and supply all required fields"
                )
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
                raise HTTPException(422, "Unsafe path parameter")
            path = path.replace("{" + key + "}", str(value))
        if "{" in path:
            raise HTTPException(422, "Unresolved route parameter")
        query = urlencode(
            {key: value for key, value in arguments["query"].items() if value is not None},
            doseq=True,
        )
        return path + ("?" + query if query else "")


def catalog(app):
    schema = app.openapi()
    result = {}
    for context in iter_route_contexts(app.routes):
        route = context.original_route
        if (
            not isinstance(route, APIRoute)
            or route.endpoint.__module__ not in MODULES
            or not context.path.startswith("/api/v1/projects/")
        ):
            continue
        for method in sorted(route.methods & {"GET", "POST", "PUT", "DELETE"}):
            name = (
                re.sub(r"[^A-Za-z0-9_]", "_", route.name)[:45]
                + "_"
                + hashlib.sha256((method + context.path).encode()).hexdigest()[:8]
            )
            result[name] = Tool(
                name,
                method,
                context.path,
                route,
                schema["paths"][context.path][method.lower()],
                schema.get("components", {}).get("schemas", {}),
            )
    return result


def get_tool(app, name):
    tool = catalog(app).get(name)
    if tool is None:
        raise HTTPException(422, "Unknown agent tool")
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
