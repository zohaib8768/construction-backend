#!/bin/sh
set -eu

usage() {
    printf 'Usage: %s [--help]\n' "$0"
    printf '%s\n' 'List this Compose project’s running and stopped containers across all profiles.'
}

case "$#:$*" in
    0:) ;;
    1:-h|1:--help)
        usage
        exit 0
        ;;
    *)
        usage >&2
        exit 2
        ;;
esac

# Resolve Compose inputs from this checkout even when called elsewhere.
cd "$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
exec docker compose --profile '*' ps --all
