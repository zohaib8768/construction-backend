#!/bin/sh
set -eu
cd "$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
export COMPOSE_PARALLEL_LIMIT="${COMPOSE_PARALLEL_LIMIT:-1}"
./scripts/check-compose.sh
docker compose up --build -d --wait
docker compose --profile ai --profile ai-setup --profile test config --format json | docker compose run --no-deps --rm -T -v "$PWD/scripts:/checks:ro" api python /checks/check-release.py compose
docker compose run --no-deps --rm -T -v "$PWD/scripts:/checks:ro" -v "$PWD/contracts:/contracts:ro" api python /checks/check-release.py runtime
docker compose run --no-deps --rm -T -e OPENAI_API_KEY= -v "$PWD/scripts:/checks:ro" api ruff check /checks/agent_eval.py /checks/check-local-ai.py /checks/check-release.py /checks/evaluate-site-registrations.py /checks/evaluate-site-matches.py /checks/build-registration-pair.py /checks/build-textured-registration-pair.py /checks/tests
docker compose run --no-deps --rm -T -e OPENAI_API_KEY= -v "$PWD/scripts:/checks:ro" api ruff format --check --line-length 88 /checks/agent_eval.py /checks/check-local-ai.py /checks/check-release.py /checks/evaluate-site-registrations.py /checks/evaluate-site-matches.py /checks/build-registration-pair.py /checks/build-textured-registration-pair.py /checks/tests
docker compose run --no-deps --rm -T -e OPENAI_API_KEY= -e AI_ENABLED=false -e PYTHONPATH=/app -v "$PWD/scripts:/checks:ro" -v "$PWD/fixtures:/fixtures:ro" api pytest -q -p no:cacheprovider /checks/tests
./scripts/init-test-db.sh
docker compose run --build --rm test
docker compose exec -T api ruff check app migrations tests scripts/seed_demo.py
docker compose exec -T api ruff format --check app migrations tests scripts/seed_demo.py
docker compose exec -T api alembic check
docker compose exec -T api python -c 'import ifcopenshell; print("IfcOpenShell", ifcopenshell.version)'
docker compose exec -T worker celery -A app.worker.celery_app inspect ping --timeout 5
