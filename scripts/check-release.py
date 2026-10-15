#!/usr/bin/env python3
"""Read-only local release gate. Never prints Compose environment or response bodies."""

import argparse
import json
import sys
from pathlib import Path

import httpx

DEFAULT_CONTRACT = str(Path(__file__).resolve().parents[1] / "contracts/openapi.json")


def check_compose(config):
    services = config["services"]
    required = {"api", "worker", "postgres", "redis", "migrate"}
    assert required <= services.keys(), "Core services missing"
    assert config["networks"]["backend"]["internal"] is True, (
        "Backend network must be internal"
    )
    for name, service in services.items():
        assert not service.get("privileged"), f"Privileged service: {name}"
        assert service.get("network_mode") != "host", f"Host networking: {name}"
        for mount in service.get("volumes", []):
            assert "docker.sock" not in mount.get("source", ""), "Docker socket exposed"
        for port in service.get("ports", []):
            assert name in {"api", "web"}, f"Private service published: {name}"
            assert port.get("host_ip") in {"127.0.0.1", "::1"}, (
                "Host ports must use loopback"
            )
    for name, target, source in [
        ("postgres", "/var/lib/postgresql/data", "postgres_data"),
        ("api", "/app/data/media", "media_data"),
        ("worker", "/app/data/media", "media_data"),
        ("redis", "/data", "redis_data"),
    ]:
        assert any(
            v.get("type") == "volume"
            and v.get("target") == target
            and v.get("source") == source
            for v in services[name].get("volumes", [])
        ), f"Missing persistent volume: {name}"
    health_services = {"api", "worker", "postgres", "redis"}
    if "web" in services:
        health_services.add("web")
    for name in health_services:
        assert services[name].get("healthcheck"), f"Missing health check: {name}"
    protected_services = {"api", "worker"}
    if "web" in services:
        protected_services.add("web")
    for name in protected_services:
        assert "no-new-privileges:true" in services[name].get("security_opt", []), name
    assert set(services["worker"].get("networks", {})) == {"backend"}, (
        "Worker must stay internal"
    )
    for name in ("worker", "ollama"):
        if name in services:
            assert (
                services[name].get("mem_limit")
                and services[name].get("cpus")
                and services[name].get("pids_limit")
            ), "Unbounded native workload"
    secret = services["api"].get("environment", {}).get("APP_SECRET_KEY", "")
    assert len(secret) >= 32 and not secret.startswith("replace-with-"), (
        "Generate APP_SECRET_KEY"
    )
    if "web" in services:
        assert (
            not {
                "APP_SECRET_KEY",
                "DATABASE_URL",
                "POSTGRES_PASSWORD",
                "OPENAI_API_KEY",
            }
            & services["web"].get("environment", {}).keys()
        ), "Web must not receive database/session/AI secrets"
    for name, service in services.items():
        if name != "api":
            assert not service.get("environment", {}).get("OPENAI_API_KEY"), (
                "Only API may receive the OpenAI key"
            )
    if "ollama" in services:
        ai = services["ollama"]
        assert set(ai.get("networks", {})) == {"backend"}, (
            "Inference must stay internal"
        )
        assert "@sha256:" in ai["image"], "Inference image must be pinned"
        assert str(ai["environment"].get("OLLAMA_NO_CLOUD")) == "1", "Cloud AI disabled"
        assert any(
            v.get("source") == "ollama_data" and v.get("type") == "volume"
            for v in ai.get("volumes", [])
        ), "Persist local weights"
    if "ai-pull" in services:
        setup = services["ai-pull"]
        assert set(setup.get("networks", {})) == {"ai-download"}, (
            "Model download network isolation"
        )
        assert (
            not {
                "DATABASE_URL",
                "APP_SECRET_KEY",
                "POSTGRES_PASSWORD",
                "OPENAI_API_KEY",
            }
            & setup.get("environment", {}).keys()
        ), "Model bootstrap received application secrets"
        assert all(
            v.get("type") == "volume" and v.get("source") == "ollama_data"
            for v in setup.get("volumes", [])
        ), "Model bootstrap project-data access"
    return {"status": "passed", "gate": "compose", "services_checked": len(services)}


def check_runtime(api_url, web_url=None, contract_path=DEFAULT_CONTRACT, client=None):
    bases = [api_url]
    health_paths = [(api_url, "/health/live"), (api_url, "/health/ready")]
    if web_url is not None:
        bases.append(web_url)
        health_paths.append((web_url, "/health"))
    requests_checked = 0
    with client or httpx.Client(
        timeout=10, trust_env=False, follow_redirects=False
    ) as http:
        for base, path in health_paths:
            response = http.get(base + path)
            requests_checked += 1
            assert response.status_code == 200 and response.json()["status"] == "ok", (
                "Unhealthy service"
            )
        for base in bases:
            for path in ("/api/v1/auth/me", "/api/v1/projects/"):
                response = http.get(base + path)
                requests_checked += 1
                assert response.status_code == 401, "Anonymous access accepted"
                assert response.headers.get("x-content-type-options") == "nosniff", (
                    "Missing nosniff"
                )
                assert response.headers.get("cache-control") == "no-store", (
                    "Private response cacheable"
                )
                assert response.headers.get("x-request-id"), "Missing request reference"
            response = http.post(
                base + "/api/v1/auth/register",
                headers={"Origin": "https://untrusted.invalid"},
                json={
                    "email": "release-check@example.com",
                    "password": "never-created-account",
                    "organization_name": "Never created",
                },
            )
            requests_checked += 1
            assert response.status_code == 403, "Untrusted Origin accepted"
        actual = http.get(api_url + "/openapi.json")
        requests_checked += 1
        assert actual.status_code == 200, "OpenAPI unavailable"
        schema = actual.json()
        assert schema == json.loads(Path(contract_path).read_text()), (
            "OpenAPI contract drift"
        )
        for path, methods in schema.get("paths", {}).items():
            if path.startswith("/api/v1/projects"):
                for method, operation in methods.items():
                    if method in {"get", "post", "put", "delete", "patch"}:
                        assert operation.get("security") == [{"APIKeyCookie": []}], (
                            "Project endpoint lacks session security"
                        )
    return {
        "status": "passed",
        "gate": "runtime",
        "http_requests": requests_checked,
        "mutations": 0,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["compose", "runtime"])
    parser.add_argument("--api-url", default="http://api:8000")
    parser.add_argument("--web-url", default=None, help="Also verify this frontend URL")
    parser.add_argument("--contract", default=DEFAULT_CONTRACT)
    args = parser.parse_args()
    try:
        result = (
            check_compose(json.load(sys.stdin))
            if args.mode == "compose"
            else check_runtime(args.api_url, args.web_url, args.contract)
        )
    except (AssertionError, KeyError, ValueError, OSError, httpx.HTTPError) as exc:
        # No URLs, raw config, credentials, requests or server bodies in the failure output.
        print(
            json.dumps(
                {
                    "status": "failed",
                    "gate": args.mode,
                    "error_type": type(exc).__name__,
                }
            ),
            file=sys.stderr,
        )
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
