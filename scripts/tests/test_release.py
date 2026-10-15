"""Exercise release gates against insecure configurations and HTTP regressions."""

import copy
import importlib.util
import json
from pathlib import Path

import httpx
import pytest

spec = importlib.util.spec_from_file_location(
    "release", Path(__file__).parents[1] / "check-release.py"
)
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)


def config():
    result = {"networks": {"backend": {"internal": True}}, "services": {}}
    for name in ("api", "web", "worker", "postgres", "redis", "migrate"):
        result["services"][name] = {
            "healthcheck": {"test": ["CMD", "true"]},
            "security_opt": ["no-new-privileges:true"],
        }
    for name, target, source in [
        ("postgres", "/var/lib/postgresql/data", "postgres_data"),
        ("api", "/app/data/media", "media_data"),
        ("worker", "/app/data/media", "media_data"),
        ("redis", "/data", "redis_data"),
    ]:
        result["services"][name]["volumes"] = [
            {"type": "volume", "target": target, "source": source}
        ]
    result["services"]["api"]["environment"] = {
        "APP_SECRET_KEY": "unit-test-secret-only-" * 3
    }
    result["services"]["web"]["ports"] = [{"host_ip": "127.0.0.1", "published": "3000"}]
    result["services"]["worker"].update(
        networks={"backend": {}}, mem_limit=1073741824, cpus=1, pids_limit=256
    )
    return result


@pytest.mark.parametrize(
    "change",
    [
        "port",
        "private_port",
        "volume",
        "network",
        "privileged",
        "socket",
        "secret",
        "health",
        "web_secret",
    ],
)
def test_insecure_compose_rejected(change):
    original = config()
    assert release.check_compose(original)["status"] == "passed"
    broken = copy.deepcopy(original)
    if change == "port":
        broken["services"]["web"]["ports"][0]["host_ip"] = "0.0.0.0"
    elif change == "private_port":
        broken["services"]["postgres"]["ports"] = [{"host_ip": "127.0.0.1"}]
    elif change == "volume":
        broken["services"]["api"]["volumes"][0]["type"] = "bind"
    elif change == "network":
        broken["networks"]["backend"]["internal"] = False
    elif change == "privileged":
        broken["services"]["worker"]["privileged"] = True
    elif change == "socket":
        broken["services"]["worker"]["volumes"].append(
            {"source": "/var/run/docker.sock"}
        )
    elif change == "secret":
        broken["services"]["api"]["environment"]["APP_SECRET_KEY"] = (
            "replace-with-a-random-secret-at-least-32-characters"
        )
    elif change == "health":
        del broken["services"]["worker"]["healthcheck"]
    elif change == "web_secret":
        broken["services"]["web"]["environment"] = {
            "DATABASE_URL": "postgresql://private"
        }
    with pytest.raises(AssertionError):
        release.check_compose(broken)


@pytest.mark.parametrize(
    "defect", [None, "auth", "origin", "cache", "contract", "health"]
)
def test_runtime_gate_detects_real_regressions(tmp_path, defect):
    contract = {"openapi": "3.1.0", "paths": {}}
    path = tmp_path / "openapi.json"
    path.write_text(json.dumps(contract))

    def respond(request):
        if request.url.path.startswith("/health"):
            return httpx.Response(
                503 if defect == "health" else 200, json={"status": "ok"}
            )
        if request.url.path == "/openapi.json":
            return httpx.Response(200, json={} if defect == "contract" else contract)
        if request.method == "POST":
            assert request.headers["origin"] == "https://untrusted.invalid"
            return httpx.Response(201 if defect == "origin" else 403)
        return httpx.Response(
            200 if defect == "auth" else 401,
            headers={
                "Cache-Control": "public" if defect == "cache" else "no-store",
                "X-Content-Type-Options": "nosniff",
                "X-Request-ID": "test",
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(respond))
    if defect:
        with pytest.raises(AssertionError):
            release.check_runtime("http://api:8000", "http://web:3000", path, client)
    else:
        assert (
            release.check_runtime("http://api:8000", "http://web:3000", path, client)[
                "http_requests"
            ]
            == 10
        )


@pytest.mark.parametrize(
    "service",
    ["web", "worker", "migrate", "test", "postgres", "redis", "ollama", "ai-pull"],
)
def test_openai_key_is_restricted_to_api(service):
    value = config()
    value["services"]["api"]["environment"]["OPENAI_API_KEY"] = "synthetic-test-key"
    assert release.check_compose(value)["status"] == "passed"
    value["services"].setdefault(service, {}).setdefault("environment", {})[
        "OPENAI_API_KEY"
    ] = "synthetic-test-key"
    with pytest.raises(AssertionError):
        release.check_compose(value)


def backend_config():
    value = config()
    del value["services"]["web"]
    value["services"]["api"]["ports"] = [{"host_ip": "127.0.0.1", "published": "8000"}]
    return value


def test_standalone_backend_compose_has_no_frontend_requirement():
    value = backend_config()
    assert set(value["services"]) == {"api", "worker", "postgres", "redis", "migrate"}
    assert release.check_compose(value) == {
        "status": "passed",
        "gate": "compose",
        "services_checked": 5,
    }


@pytest.mark.parametrize("missing", ["api", "worker", "postgres", "redis", "migrate"])
def test_backend_compose_still_requires_each_core_service(missing):
    value = backend_config()
    del value["services"][missing]
    with pytest.raises(AssertionError, match="Core services missing"):
        release.check_compose(value)


@pytest.mark.parametrize(
    "change",
    [
        "api_port",
        "private_port",
        "volume",
        "network",
        "health",
        "api_security",
        "worker_security",
        "secret",
        "worker_key",
    ],
)
def test_backend_only_compose_retains_security_and_persistence_checks(change):
    value = backend_config()
    if change == "api_port":
        value["services"]["api"]["ports"][0]["host_ip"] = "0.0.0.0"
    elif change == "private_port":
        value["services"]["redis"]["ports"] = [{"host_ip": "127.0.0.1"}]
    elif change == "volume":
        value["services"]["postgres"]["volumes"][0]["type"] = "bind"
    elif change == "network":
        value["services"]["worker"]["networks"] = {"default": {}}
    elif change == "health":
        del value["services"]["api"]["healthcheck"]
    elif change == "api_security":
        value["services"]["api"]["security_opt"] = []
    elif change == "worker_security":
        value["services"]["worker"]["security_opt"] = []
    elif change == "secret":
        value["services"]["api"]["environment"]["APP_SECRET_KEY"] = "short"
    else:
        value["services"]["worker"]["environment"] = {
            "OPENAI_API_KEY": "synthetic-test-key"
        }
    with pytest.raises(AssertionError):
        release.check_compose(value)


@pytest.mark.parametrize("change", ["health", "security"])
def test_optional_legacy_web_must_still_pass_security_checks(change):
    value = config()
    if change == "health":
        del value["services"]["web"]["healthcheck"]
    else:
        value["services"]["web"]["security_opt"] = []
    with pytest.raises(AssertionError):
        release.check_compose(value)


@pytest.mark.parametrize(
    "defect",
    [
        None,
        "auth",
        "origin",
        "cache",
        "nosniff",
        "request_id",
        "contract",
        "live",
        "ready",
        "security",
    ],
)
def test_backend_only_runtime_checks_six_requests_without_frontend(tmp_path, defect):
    contract = {
        "openapi": "3.1.0",
        "paths": {
            "/api/v1/projects/": {
                "get": {
                    "security": [] if defect == "security" else [{"APIKeyCookie": []}]
                }
            }
        },
    }
    path = tmp_path / "openapi.json"
    path.write_text(json.dumps(contract))
    calls = []

    def respond(request):
        assert request.url.host == "api" and request.url.port == 8000
        calls.append((request.method, request.url.path))
        if request.url.path in {"/health/live", "/health/ready"}:
            unhealthy = request.url.path == f"/health/{defect}"
            return httpx.Response(503 if unhealthy else 200, json={"status": "ok"})
        if request.url.path == "/openapi.json":
            return httpx.Response(200, json={} if defect == "contract" else contract)
        if request.method == "POST":
            assert request.url.path == "/api/v1/auth/register"
            assert request.headers["origin"] == "https://untrusted.invalid"
            return httpx.Response(201 if defect == "origin" else 403)
        assert request.url.path in {"/api/v1/auth/me", "/api/v1/projects/"}
        headers = {
            "Cache-Control": "public" if defect == "cache" else "no-store",
            "X-Content-Type-Options": "sniff" if defect == "nosniff" else "nosniff",
            "X-Request-ID": "test-only-reference",
        }
        if defect == "request_id":
            del headers["X-Request-ID"]
        return httpx.Response(200 if defect == "auth" else 401, headers=headers)

    client = httpx.Client(transport=httpx.MockTransport(respond))
    if defect:
        with pytest.raises(AssertionError):
            release.check_runtime("http://api:8000", contract_path=path, client=client)
    else:
        assert release.check_runtime(
            "http://api:8000", contract_path=path, client=client
        ) == {
            "status": "passed",
            "gate": "runtime",
            "http_requests": 6,
            "mutations": 0,
        }
        assert calls == [
            ("GET", "/health/live"),
            ("GET", "/health/ready"),
            ("GET", "/api/v1/auth/me"),
            ("GET", "/api/v1/projects/"),
            ("POST", "/api/v1/auth/register"),
            ("GET", "/openapi.json"),
        ]


@pytest.mark.parametrize("web_url", [None, "http://web:3000"])
def test_runtime_cli_defaults_to_backend_and_frontend_requires_explicit_flag(
    monkeypatch, capsys, web_url
):
    args = ["check-release.py", "runtime"]
    if web_url is not None:
        args.extend(["--web-url", web_url])
    monkeypatch.setattr("sys.argv", args)
    calls = []

    def runtime(api_url, requested_web, contract_path):
        calls.append((api_url, requested_web, contract_path))
        return {
            "status": "passed",
            "gate": "runtime",
            "http_requests": 10 if requested_web else 6,
            "mutations": 0,
        }

    monkeypatch.setattr(release, "check_runtime", runtime)
    assert release.main() == 0
    assert calls == [
        (
            "http://api:8000",
            web_url,
            str(Path(release.__file__).resolve().parents[1] / "contracts/openapi.json"),
        )
    ]
    assert json.loads(capsys.readouterr().out)["http_requests"] == (
        10 if web_url else 6
    )
