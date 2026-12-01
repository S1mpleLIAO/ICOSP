#!/bin/sh
set -eu
. "$CREDENTIALS_DIRECTORY/db-env"
# libpq requires a passfile with no group bits. PrivateTmp belongs to this service.
umask 077
private_dir=$(mktemp -d)
export PGPASSFILE="$private_dir/pgpass"
install -m 600 "$CREDENTIALS_DIRECTORY/pgpass" "$PGPASSFILE"
exec /research/ICOSP/tools/identity-python/bin/python -m uvicorn icosp.api:app --host 127.0.0.1 --port 18081 --no-access-log --proxy-headers --forwarded-allow-ips=127.0.0.1
