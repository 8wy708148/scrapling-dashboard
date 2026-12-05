#!/bin/sh
set -eu
cd "$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"

case "$#" in
    0) set -- ;;
    1) export SCRAPLING_VPS_HOST="$1"; set -- --profile https ;;
    *) echo "Usage: $0 [https-hostname]" >&2; exit 2 ;;
esac

docker compose -f compose.vps.yaml "$@" up -d --build --wait
