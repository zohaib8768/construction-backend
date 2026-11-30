#!/bin/sh
set -eu

if [ "$#" -eq 0 ]; then
    set -- --quiet
elif [ "$#" -ne 1 ] || [ "$1" != "--services" ]; then
    printf 'Usage: %s [--services]\n' "$0" >&2
    exit 2
fi

# Resolve Compose inputs from this checkout even when called elsewhere.
cd "$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
exec docker compose --profile '*' config "$@"
