#!/bin/sh
set -eu
# Resolve this checkout even when invoked from another working directory.
cd "$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
# Only service names are accepted; inspection stays bounded and never follows.
for service do
    case "$service" in
        ""|-*)
            printf 'Usage: %s [service ...] (no options)\n' "$0" >&2
            exit 2
            ;;
    esac
done
exec docker compose logs --no-color --timestamps --tail=100 "$@"
