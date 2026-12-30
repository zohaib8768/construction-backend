#!/bin/sh
set -eu

usage() {
    printf 'Usage: %s [--services | --profiles | --images | --networks | --volumes | --help]\n' "$0"
    printf '%s\n' \
        'Validate Compose configuration across all profiles by default.' \
        'Use --services to list services or --profiles to list profile names.' \
        'Use --images to list the image names without pulling or building them.' \
        'Use --networks or --volumes to list configured network or volume names.'
}

case "$#:${1-}" in
    0:) set -- --quiet ;;
    1:--services|1:--profiles|1:--images|1:--networks|1:--volumes) ;;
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
exec docker compose --profile '*' config "$@"
