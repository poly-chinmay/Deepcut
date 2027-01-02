#!/bin/sh
# In the container "edge": the same nginx as in compose.yaml, with this server's name, its certificate, and port 80 for getting one.
# With the word "again" it takes changed settings without a pause, or says what is wrong with them and goes on with the old ones.
set -eu
umask 077
mine="/run/certificate/lego/certificates/$DOMAIN"
take() {                                             # until there is a real certificate, the one made here
    if [ -s "$mine.crt" ] && [ -s "$mine.key" ]; then from=$mine; else from=/run/deepcut/tls; fi
    cat "$from.crt" > /tmp/tls.crt; cat "$from.key" > /tmp/tls.key; cat /tmp/tls.crt /tmp/tls.key | sha256sum > /tmp/taken
}
changed() { [ -s "$mine.crt" ] && [ "$(cat "$mine.crt" "$mine.key" | sha256sum)" != "$(cat /tmp/taken)" ]; }
# shellcheck disable=SC2016  # nginx's own words
sed 's|https://$host:8443|https://$host|' /etc/edge/refusals.conf > /tmp/refusals.conf
sed "s|DOMAIN|$DOMAIN|" /etc/trial/http.conf > /tmp/http.conf
sed -e "s|server_name localhost 127.0.0.1;|server_name $DOMAIN 127.0.0.1; include /etc/trial/up.conf;|" \
    -e 's|/etc/edge/refusals.conf|/tmp/refusals.conf|' -e 's|/run/deepcut/tls\.|/tmp/tls.|' \
    -e 's|^    modsecurity_rules_file .*|&\n    include /tmp/http.conf;|' /etc/edge/nginx.conf > /tmp/nginx.conf
[ "$(grep -cE "server_name $DOMAIN |include /tmp/(http|refusals).conf|/tmp/tls\." /tmp/nginx.conf)" = 5 ] || { echo "edge/nginx.conf has changed, so trial/edge.sh must too." >&2; exit 1; }
if [ "${1:-}" = again ]; then nginx -t -q -c /tmp/nginx.conf; exec nginx -c /tmp/nginx.conf -s reload; fi
take
while sleep "${LOOK:-60}"; do if changed; then take; nginx -c /tmp/nginx.conf -s reload; fi; done &
exec nginx -c /tmp/nginx.conf -g "daemon off;"
