#!/bin/sh
set -eu

usage() {
    printf 'Usage: %s [--running] [--services] | --help\n' "$0"
    printf '%s\n' 'List this Compose project’s running and stopped containers across all profiles.'
    printf '%s\n' 'Use --running to show only running containers.'
    printf '%s\n' 'Use --services to print service names without the status table.'
}

case "$#:${1-}:${2-}" in
    0::) set -- --all ;;
    1:--running:) set -- --status running ;;
    1:--services:) set -- --all --services ;;
    2:--running:--services|2:--services:--running) set -- --status running --services ;;
    1:-h:|1:--help:)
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
exec docker compose --profile '*' ps "$@"
