#!/bin/sh
# Puts what the cloud hands over as settings into the files that hosted/pgbouncer.ini names, all of them in memory.
set -eu
umask 077
printf '%s\n' "$CA" > /run/deepcut/ca.crt
printf '%s\n' "$CERTIFICATE" > /run/deepcut/tls.crt
printf '%s\n' "$KEY" > /run/deepcut/tls.key
printf '"deepcut_api" "%s"\n"deepcut_worker" "%s"\n' "$API_PASSWORD" "$WORKER_PASSWORD" > /tmp/users.txt
sed "s/host=postgres /host=$DATABASE_HOST /" /etc/deepcut.ini > /tmp/pgbouncer.ini
unset CA CERTIFICATE KEY API_PASSWORD WORKER_PASSWORD
exec pgbouncer /tmp/pgbouncer.ini
