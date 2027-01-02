#!/bin/sh
# For compose.yaml: makes the certificates and passwords of this machine once. Each part gets a folder of its own, with nothing of the others.
set -eu
cd /out
[ -e done/done ] && exit 0
umask 077
work=$(mktemp -d)
openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 365 -subj "/CN=Deepcut on this machine" -addext keyUsage=critical,keyCertSign,cRLSign -keyout "$work/ca.key" -out "$work/ca.crt" 2>/dev/null

certificate() {     # folder, user id, names
    openssl req -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -subj "/CN=$1" -keyout "$1/tls.key" -out "$work/$1.csr" 2>/dev/null
    printf 'subjectAltName=%s\nextendedKeyUsage=serverAuth\n' "$3" > "$work/ext"
    openssl x509 -req -in "$work/$1.csr" -CA "$work/ca.crt" -CAkey "$work/ca.key" -CAcreateserial -days 365 -extfile "$work/ext" -out "$1/tls.crt" 2>/dev/null
}
password() { openssl rand -hex 24 > "$work/$1"; }
give() { from=$1; shift; for to in "$@"; do cp "$work/$from" "$to/$from"; done; }

certificate edge 101 DNS:localhost,IP:127.0.0.1
certificate api 10001 DNS:api
certificate postgres 70 DNS:postgres
certificate pgbouncer 70 DNS:pgbouncer
certificate redis 999 DNS:redis
give ca.crt edge api worker migrate postgres pgbouncer redis
if [ ! -e postgres/owner_password ]; then                       # without done/done only the certificates are made again: the database keeps its passwords
    for p in owner_password api_password worker_password redis_password; do password $p; done
    give owner_password postgres migrate
    give api_password api migrate pgbouncer
    give worker_password worker migrate pgbouncer
    give redis_password redis api
fi
chown -R 101:101 edge; chown -R 10001 api worker migrate; chown -R 70 postgres pgbouncer; chown -R 999 redis
if [ -d certificate ]; then mkdir -p certificate/webroot; chown -R 101:101 certificate; fi        # only on a rented server: trial/compose.yaml
rm -rf "$work"
touch done/done
