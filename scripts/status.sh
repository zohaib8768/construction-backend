#!/bin/sh
set -eu

usage() {
    printf 'Usage: %s [--running] [--services] [service ...]\n' "$0"
    printf '       %s --help\n' "$0"
    printf '%s\n' 'List this Compose project’s running and stopped containers across all profiles.'
    printf '%s\n' 'Use --running to show only running containers.'
    printf '%s\n' 'Use --services to print service names without the status table.'
    printf '%s\n' 'Put optional service names after the flags to filter the output.'
}

usage_error() {
    usage >&2
    exit 2
}

case "$#:${1-}" in
    1:-h|1:--help)
        usage
        exit 0
        ;;
esac

running=
services_only=
while [ "$#" -gt 0 ]; do
    case "$1" in
        --running)
            [ -z "$running" ] || usage_error
            running=1
            ;;
        --services)
            [ -z "$services_only" ] || usage_error
            services_only=1
            ;;
        *) break ;;
    esac
    shift
done

for service do
    case "$service" in
        ""|-*) usage_error ;;
    esac
done

if [ -n "$services_only" ]; then
    set -- --services "$@"
fi
if [ -n "$running" ]; then
    set -- --status running "$@"
else
    set -- --all "$@"
fi

# Resolve Compose inputs from this checkout even when called elsewhere.
cd "$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
exec docker compose --profile '*' ps "$@"
